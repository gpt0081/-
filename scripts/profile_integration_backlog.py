#!/usr/bin/env python3
"""Read-only schema and conflict queue for all unresolved sources."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

FIELDS = {
    "documents": (("id","documentId","document_id"), ("title","url","originalLocation","original_location","sourceUrl","documentNumber")),
    "events": (("id","eventId","event_id","actionId"), ("name","title","description","scope")),
    "politicians": (("id","politicianId","politician_id","candidateId"), ("name","name_ko","nameKo","displayName")),
    "claims": (("id","claimId","claim_id"), ("claim","statement","assertion","claimText")),
    "organizations": (("id","organizationId"), ("name","title")),
    "roles": (("id","roleId"), ("title","role","position")),
}

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def present(row, keys):
    return any(isinstance(row.get(k), str) and row[k].strip() for k in keys)

def row_shape(row, kind):
    if not isinstance(row, dict):
        return "NON_OBJECT"
    ids, descriptors = FIELDS[kind]
    if not present(row, ids):
        return "NO_EXPLICIT_ID"
    if not present(row, descriptors):
        return "ID_WITHOUT_DESCRIPTOR"
    if kind == "events" and not present(row, ("date","eventDate","occurred_at")):
        return "MISSING_EVENT_DATE"
    return "CANDIDATE"

def shape_of(value):
    if isinstance(value, list):
        return "array:" + ",".join(sorted({type(x).__name__ for x in value})) if value else "array:empty"
    return type(value).__name__

def field_kinds(field, targets):
    # Explicit semantic collection names take precedence over weak row shape.
    # Unknown fields remain heuristic review candidates, never auto-integrated.
    key = field.lower().replace("_", "").replace("-", "")
    if key in {"documents", "documentsopened", "documentsdirectlyverified",
               "documentsdirectlyopened", "directopened", "directlyopened",
               "sourcedocuments", "documentsources"}:
        return {"documents"} & set(targets)
    if key in {"actorrecords", "actorstodeepen", "actornodestodeepen",
               "actornetworkupdates", "newcandidateactors", "existingcanonicalactors",
               "existingactors", "actornodes", "politicians"}:
        return {"politicians"} & set(targets)
    if key in {"researchlines", "independentresearchlines", "debts", "historydebtupdates"}:
        return set()
    return set(targets) & set(FIELDS)

def inspect(obj, targets):
    shape, candidates = [], []
    for field, value in sorted(obj.items() if isinstance(obj, dict) else [("$", obj)]):
        shape.append([field, shape_of(value)])
        if not isinstance(value, list) or not value:
            continue
        for kind in sorted(field_kinds(field, targets)):
            counts = Counter(row_shape(row, kind) for row in value)
            if counts["CANDIDATE"]:
                candidates.append({"field":field,"kind":kind,"rows":len(value),
                    "candidateRows":counts["CANDIDATE"],"rowShapes":dict(sorted(counts.items()))})
    return shape, candidates

def build(root, triage, report):
    inventory = triage["sources"]
    lookup = {row["path"]: row for row in inventory}
    if len(lookup) != len(inventory) or len(inventory) != report["sourceFiles"]:
        raise ValueError("inventory not a complete unique set")
    unresolved = report["unintegratedSources"]
    paths = [row["path"] for row in unresolved]
    if len(set(paths)) != len(paths) or not set(paths) <= set(lookup):
        raise ValueError("unresolved sources inconsistent with inventory")
    groups, entries, errors = defaultdict(list), [], []
    for debt in sorted(unresolved, key=lambda x:x["path"]):
        path = debt["path"]
        inv = lookup[path]
        source = (root / path).resolve()
        if not source.is_relative_to(root / "data") or source.is_relative_to(root / "data/integration"):
            raise ValueError("invalid source path: " + path)
        row = {"path":path,"reason":debt.get("reason"),"targetLayer":inv.get("targetLayer"),
               "targetRegistries":inv.get("targetRegistries",[]),"sha256":inv.get("sha256")}
        try:
            raw = source.read_bytes()
            if hashlib.sha256(raw).hexdigest() != inv.get("sha256"):
                raise ValueError("source hash differs from inventory")
            if path.endswith(".json"):
                row["shape"], row["candidates"] = inspect(json.loads(raw.decode("utf-8-sig")), row["targetRegistries"])
                row["status"] = "CANDIDATE_SCHEMA_REVIEW" if row["candidates"] else "SPECIALIZED_OR_UNMAPPED_REVIEW"
            else:
                row.update(shape=[["$","non-json"]],candidates=[],status="NON_JSON_REVIEW")
        except (OSError,ValueError,UnicodeError) as exc:
            row.update(shape=[],candidates=[],status="BLOCKED_READ_OR_HASH")
            errors.append({"path":path,"detail":str(exc)[:250]})
        key = json.dumps([row["targetLayer"],row["shape"]],ensure_ascii=False,sort_keys=True)
        row["schemaGroupId"] = "schema-" + hashlib.sha256(key.encode()).hexdigest()[:20]
        groups[row["schemaGroupId"]].append(row)
        entries.append(row)
    summaries = [{"id":ident,"targetLayer":rows[0]["targetLayer"],"shape":rows[0]["shape"],
                  "fileCount":len(rows),"files":[r["path"] for r in rows],
                  "candidateFileCount":sum(bool(r["candidates"]) for r in rows),
                  "candidateRowOccurrences":sum(c["candidateRows"] for r in rows for c in r["candidates"])}
                 for ident,rows in groups.items()]
    summaries.sort(key=lambda r:(-r["candidateFileCount"],-r["fileCount"],r["id"]))
    conflicts = sorted(report["conflictingIds"],key=lambda r:(-len(r.get("sources",[])),r["type"],r["id"]))
    if len({(r["type"],r["id"]) for r in conflicts}) != len(conflicts):
        raise ValueError("duplicate conflict IDs")
    return {"schemaVersion":1,"sourceSnapshotCommit":triage["sourceSnapshotCommit"],
            "sourceInventoryCount":len(inventory),"unresolvedFileCount":len(entries),
            "statusCounts":dict(sorted(Counter(r["status"] for r in entries).items())),
            "schemaGroupCount":len(summaries),"schemaGroups":summaries,"files":entries,
            "conflictCount":len(conflicts),"conflictQueue":conflicts,
            "conflictReasons":dict(sorted(Counter(r.get("mergeReview",{}).get("reason") or "UNKNOWN" for r in conflicts).items())),
            "errors":errors,"policy":"Read-only candidate hints; counts may overlap across registry types. No integration or historical verification implied."}

def compact_summary(result):
    # Keep the full per-file evidence queue; expose small navigable priorities.
    buckets = defaultdict(lambda: {"files": set(), "rows": 0, "examples": []})
    for row in result["files"]:
        for candidate in row["candidates"]:
            key = (row["targetLayer"], candidate["field"], candidate["kind"])
            b = buckets[key]
            b["files"].add(row["path"])
            b["rows"] += candidate["candidateRows"]
            if len(b["examples"]) < 5:
                b["examples"].append(row["path"])
    priorities = [{"targetLayer":key[0],"field":key[1],"kind":key[2],
                   "fileCount":len(b["files"]),"candidateRowOccurrences":b["rows"],
                   "examples":b["examples"]} for key,b in buckets.items()]
    priorities.sort(key=lambda x:(-x["fileCount"],-x["candidateRowOccurrences"],str(x["targetLayer"]),x["field"],x["kind"]))
    return {**{k:result[k] for k in ("schemaVersion","sourceSnapshotCommit","sourceInventoryCount",
                "unresolvedFileCount","statusCounts","schemaGroupCount","conflictCount","conflictReasons")},
            "fieldPriorityCount":len(priorities),"topFieldPriorities":priorities[:25],
            "topSchemaGroups":[{k:v for k,v in g.items() if k!="files"} | {"examples":g["files"][:3]}
                               for g in result["schemaGroups"][:10]],
            "errorCount":len(result["errors"]),"fullReport":"data/integration/generated/backlog-schema-queue.json",
            "policy":result["policy"]}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    root = parser.parse_args().root.resolve()
    out = root / "data/integration/generated"
    result = build(root,read(out/"source-triage.json"),read(out/"report.json"))
    dest = out/"backlog-schema-queue.json"
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    tmp.replace(dest)
    summary = out/"backlog-schema-summary.json"
    summary_tmp = summary.with_suffix(".tmp")
    summary_tmp.write_text(json.dumps(compact_summary(result),ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    summary_tmp.replace(summary)
    print(json.dumps({k:result[k] for k in ("unresolvedFileCount","schemaGroupCount","statusCounts","conflictCount","conflictReasons")},ensure_ascii=False))
    if result["errors"]:
        raise SystemExit(2)

if __name__ == "__main__":
    main()
