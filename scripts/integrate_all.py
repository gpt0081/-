#!/usr/bin/env python3
"""Lossless, deterministic central registry migration; never overwrite source evidence."""
import collections
import hashlib
import json
import pathlib
import sys

from integration_merge import safe_merge_variants, extract_additional_registry_collections

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "integration" / "generated"
OUT.mkdir(parents=True, exist_ok=True)
CANONICAL = DATA / "integration" / "canonical"
CANONICAL.mkdir(parents=True, exist_ok=True)
KINDS = ("documents", "claims", "events", "politicians", "organizations", "roles")
records = {k: collections.defaultdict(list) for k in KINDS}
sources, parse_errors, unstructured, auxiliary, partial_sources = [], [], [], [], []
id_fields = (
    "id", "documentId", "document_id", "candidateDocumentId", "candidate_document_id",
    "claimId", "claim_id", "candidateClaimId", "candidate_claim_id",
    "eventId", "event_id", "candidateEventId", "candidate_event_id",
    "politicianId", "politician_id", "candidateId", "candidate_id",
    "proposedPoliticianId", "proposed_politician_id",
    "organizationId", "organization_id", "candidateOrganizationId", "candidate_organization_id",
    "actionId", "action_id", "candidateActionId", "candidate_action_id",
    "stableId", "stable_id"
)
role_id_fields = (
    "candidateRoleId", "candidate_role_id",
    "candidateGroupId", "candidate_group_id",
    "roleId", "role_id", "actorSlotId", "actor_slot_id"
)

def classify_source(rel):
    if rel == "data/events.json":
        return "operational_root", ["events"]
    if rel == "data/politicians.json":
        return "operational_root", ["politicians"]
    if rel == "data/presidents.json":
        return "presidential_backbone", ["presidents", "politicians"]
    if rel.startswith("data/documents/"):
        return "document_registry_source", ["documents"]
    if rel.startswith("data/claims/"):
        return "claim_registry_source", ["claims"]
    if rel.startswith("data/events/"):
        return "event_registry_source", ["events"]
    if rel.startswith("data/politicians/") or rel.startswith("data/research/candidates/") or rel.startswith("data/research/politicians/"):
        return "politician_candidate_source", ["politicians", "roles"]
    if rel.startswith("data/organizations/"):
        return "organization_registry_source", ["organizations"]
    if rel.startswith("data/research/branch-snapshots/"):
        return "branch_snapshot_source", ["politicians"]
    if rel.startswith("data/evidence/"):
        return "evidence_layer", ["evidence", "politicians", "documents", "claims", "events"]
    if rel.startswith("data/annals/"):
        return "annals_layer", ["annals", "politicians", "documents", "events"]
    if rel.startswith("data/research/coverage/") or rel.endswith("-coverage.json"):
        return "coverage_layer", ["coverage", "politicians", "events"]
    if rel.startswith("data/research/leads/") or rel.startswith("data/research/lead-queues/") or rel.endswith("-open-leads.json"):
        return "open_lead_layer", ["open_leads", "politicians", "documents", "events", "claims"]
    if rel.startswith("data/research/debt/") or rel.startswith("data/research/history-debt/") or rel.endswith("HISTORY_DEBT.md"):
        return "history_debt_layer", ["history_debt", "politicians", "documents", "events", "claims"]
    if rel.startswith("data/research/runs/") or rel.startswith("data/research/run-reports/") or rel.startswith("data/research/run-ledger/") or "execution-ledger" in rel:
        return "execution_ledger_layer", ["execution_ledger", "documents", "claims", "events", "politicians"]
    if rel.startswith("data/research/graphs/") or rel.startswith("data/research/registry/"):
        return "cross_registry_graph", ["documents", "claims", "events", "politicians", "organizations"]
    if rel.startswith("data/research/"):
        return "research_supporting_layer", ["documents", "claims", "events", "politicians", "organizations"]
    return "other", []
for path in sorted(DATA.rglob("*")):
    if not path.is_file() or path.is_relative_to(DATA / "integration"):
        continue
    rel = path.relative_to(ROOT).as_posix()
    raw = path.read_bytes()
    layer, targets = classify_source(rel)
    source = {"path": rel, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
              "status": "INVENTORIED", "targetLayer": layer, "targetRegistries": targets,
              "recordCounts": {k: 0 for k in KINDS}, "unmappedRecordCount": 0}
    sources.append(source)
    # These are mutable operational roots, not competing research-source variants.
    # Their contents are preserved and audited after reconciliation.
    if rel in ("data/events.json", "data/politicians.json"):
        source["status"] = "OPERATIONAL_ROOT_PRESERVED"
        source["note"] = "Excluded from source-variant conflict analysis; reconciled in place."
        continue
    if rel == "data/presidents.json":
        source["status"] = "PRESIDENTIAL_BACKBONE_PRESERVED"
        source["note"] = "Chronological overlay preserved separately from politician registry."
        continue
    if path.suffix.lower() != ".json":
        source["status"] = "NON_JSON_SOURCE_PRESERVED"
        continue
    try:
        obj = json.loads(raw.decode("utf-8-sig"))
    except Exception as exc:
        source["status"] = "PARSE_ERROR"
        parse_errors.append({"path": rel, "error": str(exc)[:250]})
        continue
    kind = path.relative_to(DATA).parts[0]
    found = unmapped = 0
    collections_to_read = []
    processed_fields = set()
    allowed_kinds = set(targets)
    if isinstance(obj, dict):
        # Only read registry collections declared by classify_source(). This
        # prevents a person-role description inside an evidence bundle from
        # being misregistered as a standalone role node.
        for typ in KINDS:
            if typ not in allowed_kinds:
                continue
            items = obj.get(typ)
            if isinstance(items, list):
                collections_to_read.append((typ, typ, items))
                processed_fields.add(typ)
        # Older archival batches use "docs" rather than "documents".
        if "documents" in allowed_kinds and "documents" not in processed_fields:
            items = obj.get("docs")
            if isinstance(items, list):
                collections_to_read.append(("documents", "docs", items))
                processed_fields.add("docs")
        if "politicians" in allowed_kinds:
            for field in ("actors", "nodes", "people", "candidates", "newCandidates",
                          "newPoliticians", "deepenedExisting", "existingDeepened",
                          "existing_deepened", "promoted", "deepened", "candidateNodes",
                          "koreanPoliticianUpdates", "externalActors", "politicianUpdates",
                          "actorNodes", "newActors", "newPoliticianCandidates",
                          "politicianCandidates", "candidatePoliticians"):
                items = obj.get(field)
                if field not in processed_fields and isinstance(items, list):
                    collections_to_read.append(("politicians", field, items))
                    processed_fields.add(field)
        provenance_items = obj.get("provenance")
        if "documents" in allowed_kinds and isinstance(provenance_items, list) and any(
            isinstance(item, dict)
            and any(key in item for key in ("document_id", "documentId", "candidate_document_id", "id"))
            and any(key in item for key in ("title", "original_location", "originalLocation", "url"))
            for item in provenance_items
        ):
            collections_to_read.append(("documents", "provenance", provenance_items))
            processed_fields.add("provenance")
        # Preserve older document bundles stored in "sources"/"metadataOnly"
        # and event corrections carrying one nested "additionalEvent".
        collections_to_read.extend(
            extract_additional_registry_collections(obj, allowed_kinds, rel)
        )
    elif isinstance(obj, list) and kind in KINDS and kind in allowed_kinds:
        collections_to_read.append((kind, kind, obj))

    for typ, field, items in collections_to_read:
        for idx, item in enumerate(items):
            pointer = f"/{field}/{idx}"
            if not isinstance(item, dict):
                auxiliary.append({"source": rel, "pointer": pointer, "payload": item,
                                  "reason": "NON_OBJECT_REGISTRY_ITEM", "provenance": source["sha256"]})
                unmapped += 1
                continue
            role_ident = next((item[key] for key in role_id_fields
                               if isinstance(item.get(key), str) and item[key]), None) if typ == "politicians" else None
            if role_ident and "roles" in allowed_kinds:
                ident = role_ident if role_ident.startswith("role-") else "role-" + role_ident
                target_type = "roles"
            else:
                ident = next((item[key] for key in id_fields
                              if isinstance(item.get(key), str) and item[key]), None)
                target_type = "organizations" if typ == "politicians" and ident and ident.startswith("org-") else typ
                # A candidate/politician ID inside a legacy "roles" collection
                # is a person record with a role description, not a role entity.
                if typ == "roles" and ident and ident.startswith(("cand-", "pol-", "actor-")) and "politicians" in allowed_kinds:
                    target_type = "politicians"
            if not ident and typ == "politicians":
                auxiliary.append({"source": rel, "pointer": pointer, "payload": item,
                                  "reason": "POLITICIAN_ITEM_WITHOUT_STABLE_ID", "provenance": source["sha256"]})
                unmapped += 1
                continue
            if not ident:
                ident = "urn:source:" + hashlib.sha256((rel + ":" + target_type + ":" + pointer).encode()).hexdigest()[:24]
            payload = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            records[target_type][ident].append({
                "data": item, "digest": hashlib.sha256(payload.encode()).hexdigest(),
                "source": {"path": rel, "pointer": pointer}
            })
            source["recordCounts"][target_type] += 1
            found += 1

    if found == 0 and kind in KINDS and kind in allowed_kinds and isinstance(obj, dict) and isinstance(obj.get("id") or obj.get({"documents": "documentId", "claims": "claimId", "events": "eventId", "politicians": "politicianId", "organizations": "organizationId"}[kind]), str):
        typ = kind
        item = obj
        ident = item.get("id") or item[{"documents": "documentId", "claims": "claimId", "events": "eventId", "politicians": "politicianId", "organizations": "organizationId"}[kind]]
        payload = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        records[typ][ident].append({
            "data": item, "digest": hashlib.sha256(payload.encode()).hexdigest(),
            "source": {"path": rel, "pointer": "/"}})
        source["recordCounts"][typ] += 1
        found += 1

    # Research candidate folders also contain one-record-per-file objects.
    # Infer the registry from the folder and stable ID field, never from filename.
    if found == 0 and isinstance(obj, dict):
        ident = next((obj[key] for key in id_fields if isinstance(obj.get(key), str) and obj[key]), None)
        inferred = None
        if rel.startswith(("data/research/candidates/", "data/research/politicians/", "data/politicians/")):
            if any(obj.get(key) for key in ("name", "name_ko", "nameKo", "displayName")):
                inferred = "politicians"
        elif rel.startswith(("data/research/documents/",)):
            inferred = "documents" if any(obj.get(key) for key in ("title", "documentNumber", "document_number")) else None
        elif rel.startswith(("data/research/events/",)):
            inferred = "events" if any(obj.get(key) for key in ("date", "event", "description", "title")) else None
        elif rel.startswith(("data/research/claims/",)):
            inferred = "claims" if any(obj.get(key) for key in ("claim", "statement", "status")) else None
        elif rel.startswith(("data/research/organizations/",)):
            inferred = "organizations" if any(obj.get(key) for key in ("name", "title")) else None
        if ident and inferred and inferred in allowed_kinds:
            payload = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            records[inferred][ident].append({
                "data": obj, "digest": hashlib.sha256(payload.encode()).hexdigest(),
                "source": {"path": rel, "pointer": "/"}
            })
            source["recordCounts"][inferred] += 1
            found += 1

    source["unmappedRecordCount"] = unmapped
    if found and unmapped:
        source["status"] = "PARTIAL_RECORDS_INDEXED"
        partial_sources.append(rel)
    elif found:
        source["status"] = "RECORDS_INDEXED"
    else:
        source["status"] = "AUXILIARY_JSON_INDEXED"
    if not found:
        unstructured.append(rel)
        if not unmapped:
            auxiliary.append({"source": rel, "payload": obj, "provenance": source["sha256"],
                              "reason": "NO_RECOGNIZED_REGISTRY_RECORDS"})
            source["unmappedRecordCount"] = 1


(OUT / "auxiliary.json").write_text(
    json.dumps({"schemaVersion": 2, "records": auxiliary}, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
conflicts, exact_duplicates, totals, safe_merged_ids = [], [], {}, []
source_outcomes = collections.defaultdict(lambda: {"integrated": 0, "conflicted": 0, "records": []})
for typ, groups in records.items():
    central = []
    for ident in sorted(groups):
        versions = groups[ident]
        unique = {}
        for version in versions:
            unique.setdefault(version["digest"], []).append(version)
        alternatives = [
            {"digest": digest, "data": variants[0]["data"],
             "provenance": [v["source"] for v in variants]}
            for digest, variants in sorted(unique.items())]
        safe_merge, merge_block_reason = (None, None)
        if len(alternatives) > 1:
            safe_merge, merge_block_reason = safe_merge_variants(typ, ident, alternatives)
        status = ("SAFE_FIELDWISE_MERGE" if safe_merge else "CONFLICTED") if len(alternatives) > 1 else "INTEGRATED"
        row = {"id": ident, "integrationStatus": status,
               "alternatives": alternatives,
               "canonicalSelection": alternatives[0]["digest"] if len(alternatives) == 1 else None}
        if safe_merge:
            row["safeMerge"] = safe_merge
            safe_merged_ids.append({"type": typ, "id": ident,
                "variantCount": safe_merge["sourceVariantCount"],
                "fieldVariantCount": safe_merge["fieldVariantCount"],
                "identityBasis": safe_merge["identityBasis"].get("basis")})
        elif merge_block_reason:
            row["mergeReview"] = {"status": "BLOCKED", "reason": merge_block_reason}
        central.append(row)
        for version in versions:
            outcome = source_outcomes[version["source"]["path"]]
            outcome["conflicted" if status == "CONFLICTED" else "integrated"] += 1
            outcome["records"].append({"kind": typ, "id": ident,
                                       "pointer": version["source"]["pointer"],
                                       "status": status})
        if status == "CONFLICTED":
            conflicts.append({"type": typ, "id": ident,
                              "variantCount": len(alternatives),
                              "sources": sorted(set(v["source"]["path"] for v in versions)),
                              "mergeReview": row.get("mergeReview", {})})
        if len(versions) > len(alternatives):
            exact_duplicates.append({"type": typ, "id": ident, "copies": len(versions),
                                     "uniqueVersions": len(alternatives)})
    totals[typ] = {"sourceRecords": sum(map(len, groups.values())),
                   "uniqueIds": len(groups),
                   "conflictedIds": sum(1 for c in central if c["integrationStatus"] == "CONFLICTED")}
    # Materialize unambiguous records and conservative field-wise merges.
    # All original alternatives remain available in the generated lossless registry.
    canonical_rows = []
    for row in central:
        status = row["integrationStatus"]
        if status == "INTEGRATED":
            alternative = row["alternatives"][0]
            payload = dict(alternative["data"])
            payload["id"] = row["id"]
            digest = row["canonicalSelection"]
            source_provenance = alternative["provenance"]
            merge_meta = {}
        elif status == "SAFE_FIELDWISE_MERGE":
            safe = row["safeMerge"]
            payload = dict(safe["data"])
            payload["id"] = row["id"]
            digest = safe["digest"]
            source_provenance = safe["provenance"]
            merge_meta = {"mergePolicy": safe["mergePolicy"],
                          "fieldVariantHistory": safe["fieldVariants"],
                          "sourceVariantCount": safe["sourceVariantCount"],
                          "identityBasis": safe["identityBasis"]}
        else:
            continue
        payload["_integration"] = {"id": row["id"], "digest": digest,
                                   "provenance": source_provenance, **merge_meta}
        canonical_rows.append(payload)
    (CANONICAL / (typ + ".json")).write_text(
        json.dumps({"schemaVersion": 2, "registryType": typ,
                    "selectionPolicy": "UNAMBIGUOUS_OR_SAFE_FIELDWISE_MERGE_WITH_VARIANTS_PRESERVED",
                    "records": canonical_rows}, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    (OUT / (typ + ".json")).write_text(
        json.dumps({"schemaVersion": 2, "registryType": typ, "records": central},
                   ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
for source in sources:
    outcome = source_outcomes.get(source["path"])
    if outcome:
        source["centralMapping"] = {"integrated": outcome["integrated"],
                                    "conflicted": outcome["conflicted"]}
        source["status"] = ("PARTIAL_CANONICAL_MATERIALIZED" if source.get("unmappedRecordCount") else
                            "CONFLICT_REVIEW_REQUIRED" if outcome["conflicted"] else "CANONICAL_MATERIALIZED")
    elif source["status"] == "AUXILIARY_JSON_INDEXED":
        source["centralMapping"] = {"integrated": 0, "conflicted": 0,
                                    "reason": "NO_RECOGNIZED_REGISTRY_RECORDS"}
(OUT / "source-record-mapping.json").write_text(
    json.dumps({"schemaVersion": 1, "mapping": dict(sorted(source_outcomes.items()))},
               ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
(OUT / "sources.json").write_text(
    json.dumps({"schemaVersion": 3, "sources": sources}, ensure_ascii=False, indent=2) + chr(10),
    encoding="utf-8")
source_status_counts = collections.Counter(s["status"] for s in sources)
target_layer_counts = collections.Counter(s["targetLayer"] for s in sources)
report = {"canonicalMaterialized": {k: v["uniqueIds"] - v["conflictedIds"] for k, v in totals.items()},
          "canonicalDirectory": "data/integration/canonical",
          "sourceFiles": len(sources), "sourceStatusCounts": dict(sorted(source_status_counts.items())),
          "targetLayerCounts": dict(sorted(target_layer_counts.items())), "totals": totals,
          "parseErrors": parse_errors, "conflictingIds": conflicts,
          "safeMergedIds": safe_merged_ids, "safeMergeCount": len(safe_merged_ids),
          "exactDuplicateIds": exact_duplicates, "auxiliaryIndexedSources": sorted(set(unstructured + partial_sources)),
          "auxiliaryRecords": len(auxiliary), "partialSources": sorted(partial_sources),
          "status": "FULL_INTEGRATION_INCOMPLETE" if parse_errors or conflicts or unstructured or partial_sources or auxiliary else "CENTRAL_SYNC_PASS",
          "unintegratedSources": [{"path": p, "reason": "AUXILIARY_OR_PARTIAL_RECORDS"} for p in sorted(set(unstructured + partial_sources))],
          "policy": "Stable IDs with a shared identity key are materialized through conservative field-wise merge. Additive arrays are unioned; conflicting scalar values are omitted from the merged projection and preserved with per-source provenance. Identity-critical conflicts remain CONFLICTED. Original alternatives are never deleted."}
(OUT / "report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
print(json.dumps({"status": report["status"], "files": len(sources), "totals": totals,
                  "safeMerges": len(safe_merged_ids), "conflicts": len(conflicts), "parseErrors": len(parse_errors),
                  "auxiliaryIndexedSources": len(unstructured)}, ensure_ascii=False))
if parse_errors or conflicts or unstructured or partial_sources or auxiliary:
    sys.exit(1)
