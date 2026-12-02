#!/usr/bin/env python3
"""Index exact occurrences of unresolved references and conflicting document IDs.
Read-only; occurrence is not proof of referent identity or historical accuracy.
"""
import hashlib
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ID_KEYS = {"id", "documentId", "document_id", "eventId", "event_id", "actionId"}
CONTEXT_KEYS = ("id","documentId","eventId","title","name","date","url","originalLocation","documentNumber","status")

def escape(key):
    return str(key).replace("~", "~0").replace("/", "~1")

def blob_sha(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()

def pattern_for(targets):
    return re.compile(r"(?<![A-Za-z0-9_-])(?:" + "|".join(re.escape(t) for t in sorted(targets, key=lambda s:(-len(s),s))) + r")(?![A-Za-z0-9_-])")

def find_json(obj, pattern, targets):
    def visit(value, pointer, parent, key):
        if isinstance(value, dict):
            for k,v in value.items():
                path = pointer + "/" + escape(k)
                if k in targets:
                    yield {"targetId":k,"pointer":path,"occurrenceType":"EXACT_OBJECT_KEY"}
                yield from visit(v,path,value,k)
        elif isinstance(value,list):
            for i,v in enumerate(value):
                yield from visit(v,pointer+"/"+str(i),parent,key)
        elif isinstance(value,str):
            context = {k:parent[k][:250] for k in CONTEXT_KEYS
                       if isinstance(parent,dict) and isinstance(parent.get(k),str)}
            if value in targets:
                yield {"targetId":value,"pointer":pointer,
                       "occurrenceType":"POSSIBLE_DECLARATION" if key in ID_KEYS else "EXACT_VALUE",
                       "field":key,"context":context}
            else:
                for match in pattern.finditer(value):
                    yield {"targetId":match.group(),"pointer":pointer,"occurrenceType":"EMBEDDED_TEXT",
                           "field":key,"context":context,"characterOffset":match.start(),
                           "excerpt":value[max(0,match.start()-65):match.end()+65]}
    return list(visit(obj,"",None,""))

def find_text(text,pattern):
    return [{"targetId":m.group(),"line":i,"occurrenceType":"TEXT_TOKEN",
             "excerpt":line[max(0,m.start()-65):m.end()+65]}
            for i,line in enumerate(text.splitlines(),1) for m in pattern.finditer(line)]

def scan(root, inventory, targets, tracked):
    rows=inventory["sources"]
    paths={r["path"] for r in rows}
    if len(paths)!=len(rows) or paths!=set(tracked):
        raise ValueError("inventory differs from tracked source paths")
    results={target:[] for target in sorted(targets)}
    errors=[]
    if not targets:
        return results,errors,len(rows)
    pattern=pattern_for(targets)
    for row in sorted(rows,key=lambda r:r["path"]):
        path=row["path"]
        try:
            source=(root/path).resolve()
            if not source.is_relative_to(root/"data") or source.is_relative_to(root/"data/integration"):
                raise ValueError("source path outside allowed scope")
            raw=source.read_bytes()
            if blob_sha(raw)!=row["gitBlobSha"]:
                raise ValueError("inventory blob hash mismatch")
            text=raw.decode("utf-8-sig",errors="replace")
            if not pattern.search(text):
                continue
            if path.endswith(".json"):
                try:
                    hits=find_json(json.loads(text),pattern,targets)
                except ValueError:
                    hits=find_text(text,pattern)
                    errors.append({"path":path,"error":"JSON parse failed; text fallback is not complete JSON pointer audit"})
            else:
                hits=find_text(text,pattern)
            for hit in hits:
                results[hit["targetId"]].append({"path":path,"gitBlobSha":row["gitBlobSha"],**hit})
        except (OSError,ValueError) as exc:
            errors.append({"path":path,"error":str(exc)[:250]})
    return results,errors,len(rows)

def main():
    out=ROOT/"data/integration/generated"
    read=lambda name:json.loads((out/name).read_text(encoding="utf-8"))
    inventory=read("source-triage.json")
    report=read("report.json")
    queue=read("reference-repair-queue.json")
    if inventory["sourceSnapshotCommit"]!=queue["sourceSnapshotCommit"]:
        raise ValueError("stale reference queue")
    targets={r["id"] for r in report["conflictingIds"] if r["type"]=="documents"}
    targets.update(g["targetId"] for g in queue["groups"] if isinstance(g["targetId"],str))
    tracked=[p for p in subprocess.check_output(["git","ls-files","-z"],cwd=ROOT).decode().split("\0")
             if p.startswith("data/") and not p.startswith("data/integration/")]
    results,errors,count=scan(ROOT,inventory,targets,tracked)
    summary=[{"id":ident,"occurrences":len(hits),"files":len({h["path"] for h in hits}),
              "types":dict(sorted(Counter(h["occurrenceType"] for h in hits).items()))}
             for ident,hits in results.items()]
    result={"schemaVersion":1,"sourceSnapshotCommit":inventory["sourceSnapshotCommit"],
            "sourceFilesChecked":count,"targetCount":len(targets),"summary":summary,"errors":errors,
            "occurrences":results,"policy":"Exact lexical occurrences; not a semantic assignment. Only tracked current sources; historical branches and external references excluded. Do not rewrite automatically."}
    dest=out/"collision-reference-index.json"
    tmp=dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    tmp.replace(dest)
    print(json.dumps({"sourceFilesChecked":count,"targets":summary,"errors":len(errors)},ensure_ascii=False))
    if errors:
        raise SystemExit(2)

if __name__=="__main__":
    main()
