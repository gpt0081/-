#!/usr/bin/env python3
"""Deterministic missing-event recovery planner; no historical claims are invented."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

KINDS = ("documents", "claims", "events", "politicians", "organizations", "roles")
FIELDS = {}
for kind, stems in {
    "documents": ("relatedDocument", "document", "evidenceDocument", "linkedDocument",
                  "supportingDocument", "contradictingDocument", "sourceDocument"),
    "events": ("relatedEvent", "event", "linkedEvent"),
    "claims": ("relatedClaim", "claim"),
    "politicians": ("relatedPolitician", "politician", "linkedPolitician"),
    "organizations": ("relatedOrganization", "organization"),
    "roles": ("relatedRole", "role"),
}.items():
    import re
    for stem in stems:
        FIELDS[stem + "Ids"] = kind
        FIELDS[re.sub(r"(?<!^)(?=[A-Z])", "_", stem).lower() + "_ids"] = kind

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])

def digest(row):
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()

def ident(row):
    return row.get("id") or row.get("eventId") or row.get("event_id") or row.get("actionId")

def index(root):
    out = root / "data/integration/generated"
    ids = {kind: {r["id"] for r in read(out / (kind + ".json"))["records"]}
           for kind in KINDS}
    for kind in ("events", "politicians"):
        ids[kind].update(ident(r) for r in read(root / ("data/" + kind + ".json"))[kind])
        ids[kind].discard(None)
    presidents = read(root / "data/presidents.json")
    if isinstance(presidents, list):
        ids["politicians"].update(r["id"] for r in presidents if isinstance(r.get("id"), str))
    for r in read(root / "data/integration/canonical/documents.json")["records"]:
        ids["documents"].update(x for x in r.get("legacyIds", []) if isinstance(x, str))
    return ids

def plan(groups, ids, snapshots):
    results = []
    for g in groups:
        target = g.get("targetId")
        if g.get("targetKind") != "events" or not isinstance(target, str):
            continue
        found = {}
        for source, rows in snapshots:
            for i, row in enumerate(rows):
                if not isinstance(row, dict) or ident(row) != target:
                    continue
                key = digest(row)
                item = found.setdefault(key, {"record": row, "sources": []})
                item["sources"].append(dict(source, pointer="/events/" + str(i)))
        item = {"id": target, "occurrenceCount": g["occurrenceCount"],
                "variants": [dict(v, sha256=k) for k, v in sorted(found.items())]}
        if target in ids["events"]:
            status = "ALREADY_PRESENT"
        elif any(target in ids[k] for k in KINDS if k != "events"):
            status = "CROSS_KIND_COLLISION"
        elif not found:
            status = "NOT_FOUND"
        elif len(found) != 1:
            status = "CONFLICTING_SOURCE_VARIANTS"
        else:
            v = next(iter(found.values()))
            row = v["record"]
            bad = []
            for field, kind in FIELDS.items():
                if field not in row:
                    continue
                refs = row[field]
                if not isinstance(refs, list):
                    bad.append({"field": field, "reason": "INVALID_LIST"})
                    continue
                for ref in refs:
                    if not isinstance(ref, str) or ref not in ids[kind]:
                        bad.append({"field": field, "targetKind": kind, "targetId": ref})
            item["unresolvedReferences"] = bad
            if len({s["commit"] for s in v["sources"]}) < 2:
                status = "SINGLE_SNAPSHOT_REVIEW"
            elif row.get("id") != target or not row.get("date") or not any(row.get(k) for k in ("name", "title", "description", "event")):
                status = "SCHEMA_REVIEW"
            elif bad:
                status = "REFERENCE_REVIEW"
            elif not any(row.get(k) for k, kind in FIELDS.items() if kind == "documents"):
                status = "PROVENANCE_REVIEW"
            else:
                status = "READY_FOR_REVIEW"
        item["status"] = status
        results.append(item)
    return results

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--source", action="append", required=True, help="Immutable full commit SHA")
    args = p.parse_args()
    root = args.root.resolve()
    out = root / "data/integration/generated"
    groups = read(out / "reference-repair-queue.json")["groups"]
    snapshots = []
    for sha in sorted(set(args.source)):
        if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("source must be a full commit SHA")
        path = "data/events.json"
        raw = git(root, "show", sha + ":" + path)
        blob = git(root, "rev-parse", sha + ":" + path).decode().strip()
        snapshots.append(({"commit": sha, "path": path, "blobSha": blob},
                          json.loads(raw.decode("utf-8-sig"))["events"]))
    results = plan(groups, index(root), snapshots)
    report = {"schemaVersion": 1, "mode": "PLAN_ONLY",
              "checkoutCommit": git(root, "rev-parse", "HEAD").decode().strip(),
              "sourceCommits": sorted(set(args.source)),
              "queueSha256": hashlib.sha256((out / "reference-repair-queue.json").read_bytes()).hexdigest(),
              "groups": results, "statusCounts": {},
              "historicalVerification": "NOT_PERFORMED",
              "policy": "Two matching snapshots are not independent historical evidence. No source data modified."}
    for item in results:
        status = item["status"]
        report["statusCounts"][status] = report["statusCounts"].get(status, 0) + 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report["statusCounts"], sort_keys=True))
    print("Candidate reference occurrences:", sum(x["occurrenceCount"] for x in results if x["status"] == "READY_FOR_REVIEW"))

if __name__ == "__main__":
    main()
