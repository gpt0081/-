#!/usr/bin/env python3
"""Find exact missing registry records across bounded Git history; read-only."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import subprocess
from recover_missing import digest, index, KINDS

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])

def rows(raw, kind):
    obj = json.loads(raw.decode("utf-8-sig"))
    if isinstance(obj, list):
        return [(str(i), r) for i, r in enumerate(obj) if isinstance(r, dict)]
    if not isinstance(obj, dict):
        return []
    result = []
    for key in ((kind, "docs") if kind == "documents" else (kind,)):
        if isinstance(obj.get(key), list):
            result.extend((key + "/" + str(i), r) for i, r in enumerate(obj[key]) if isinstance(r, dict))
    if not result and any(isinstance(obj.get(k), str) for k in ("id", "eventId", "event_id", "documentId", "document_id", "actionId")):
        result.append(("", obj))
    return result

def record_id(row, kind):
    keys = ("id", "eventId", "event_id", "actionId") if kind == "events" else ("id", "documentId", "document_id")
    return next((row[k] for k in keys if isinstance(row.get(k), str) and row[k]), None)

def registry_kind(path):
    for k in ("events", "documents"):
        if path == "data/" + k + ".json" or (path.startswith("data/" + k + "/") and path.endswith(".json")):
            return k
    return None

def path_matches(path, targets):
    kind = registry_kind(path)
    if kind is None:
        return False
    if path == "data/" + kind + ".json":
        return True
    name = path.lower()
    for ident in targets.get(kind, set()):
        m = re.search(r"(?:evt-r|evt-p|evt|^d)(\d+)", ident.lower())
        if m and re.search(r"(?:run|pass[-_]?)" + m.group(1) + r"(?!\d)", name):
            return True
        if "frus" in ident.lower() and "frus" in name:
            return True
    return False

def collect(raw, kind, targets):
    result = []
    for pointer, row in rows(raw, kind):
        ident = record_id(row, kind)
        if ident in targets:
            result.append((ident, "/" + pointer, row))
    return result

def discover(root, commits, targets, ids, max_blobs):
    checked = set()
    found = defaultdict(dict)
    errors = []
    truncated = False
    for ci, sha in enumerate(commits):
        listing = git(root, "ls-tree", "-r", "-z", sha, "--", "data/events.json", "data/documents.json", "data/events", "data/documents")
        for entry in listing.split(b"\0"):
            if not entry:
                continue
            meta, path_b = entry.split(b"\t", 1)
            path = path_b.decode("utf-8")
            kind = registry_kind(path)
            if not kind or (ci != 0 and not path_matches(path, targets)):
                continue
            blob = meta.decode().split()[2]
            key = (kind, blob)
            if key in checked:
                continue
            if len(checked) >= max_blobs:
                truncated = True
                break
            checked.add(key)
            try:
                raw = git(root, "cat-file", "blob", blob)
                for ident, pointer, row in collect(raw, kind, targets.get(kind, set())):
                    variant = found[(kind, ident)].setdefault(digest(row), {"record": row, "sources": []})
                    variant["sources"].append({"commit": sha, "path": path, "blobSha": blob, "pointer": pointer})
            except (ValueError, UnicodeError, subprocess.CalledProcessError) as exc:
                errors.append({"commit":sha,"path":path,"error":str(exc)[:200]})
        if truncated:
            break
    result = []
    for kind in sorted(targets):
        for ident in sorted(targets[kind]):
            variants = [dict(v, sha256=k) for k, v in sorted(found[(kind, ident)].items())]
            if ident in ids[kind]:
                status = "ALREADY_PRESENT"
            elif any(ident in ids[k] for k in KINDS if k != kind):
                status = "CROSS_KIND_COLLISION"
            elif not variants:
                status = "NOT_FOUND_IN_SCANNED_SCOPE"
            elif len(variants) > 1:
                status = "CONFLICTING_SOURCE_VARIANTS"
            else:
                status = "EXACT_SOURCE_FOUND_REVIEW_REQUIRED"
            result.append({"kind":kind,"id":ident,"status":status,"variants":variants})
    return result, len(checked), errors, truncated

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--refs-file",type=Path,required=True)
    p.add_argument("--max-history",type=int,default=200)
    p.add_argument("--max-blobs",type=int,default=12000)
    args=p.parse_args()
    root=args.root.resolve()
    queue=root/"data/integration/generated/reference-repair-queue.json"
    groups=json.loads(queue.read_text())["groups"]
    targets=defaultdict(set)
    for g in groups:
        if g["targetKind"] in ("events","documents") and isinstance(g["targetId"],str):
            targets[g["targetKind"]].add(g["targetId"])
    head=git(root,"rev-parse","HEAD").decode().strip()
    refs=json.loads(args.refs_file.read_text())
    commits=[head]
    commits.extend(s for s in refs["fetched"] if s not in commits)
    paths=["data/events.json","data/documents.json"]
    for path in git(root,"ls-files","-z","data/events","data/documents").decode().split("\0"):
        if path_matches(path,targets):
            paths.append(path)
    history=git(root,"log","--format=%H","-n",str(args.max_history+1),"HEAD","--",*paths).decode().splitlines()
    history_capped=len(history)>args.max_history
    commits.extend(s for s in history[:args.max_history] if s not in commits)
    result, blobs, errors, capped=discover(root,commits,targets,index(root),args.max_blobs)
    counts={}
    for item in result:
        status=item["status"]
        counts[status]=counts.get(status,0)+1
    report={"schemaVersion":1,"mode":"DISCOVERY_ONLY","checkoutCommit":head,
            "queueSha256":hashlib.sha256(queue.read_bytes()).hexdigest(),
            "branchFetch":refs,"historyCommitLimit":args.max_history,"historyCapped":history_capped,
            "shallowHistory":git(root,"rev-parse","--is-shallow-repository").decode().strip()=="true",
            "candidateCommitCount":len(commits),"uniqueRegistryBlobsScanned":blobs,
            "blobLimitReached":capped,"readErrors":errors,"statusCounts":counts,"groups":result,
            "policy":"Only exact registry IDs, never inferred records; historical claims and source data untouched. Bounded scope is not proof of absence."}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"counts":counts,"blobs":blobs,"errors":len(errors),"capped":capped},sort_keys=True))
    if errors or capped or refs["failed"] or refs["historyFetchFailed"]:
        raise SystemExit(2)

if __name__=="__main__":
    main()
