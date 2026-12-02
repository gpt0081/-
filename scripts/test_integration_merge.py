#!/usr/bin/env python3
"""Focused regression tests for conservative integration merges."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from integration_merge import safe_merge_variants, existing_status_is_more_mature, extract_additional_registry_collections


def alt(data, path):
    return {"data": data, "provenance": [{"path": path, "pointer": "/"}]}


def test_politician_additive_and_conservative():
    rows = [
        alt({"id": "pol-test", "name": "홍길동", "hanja": "洪吉童",
             "lifespan": {"born": "1900", "died": "1970", "verification": "연도 확인"},
             "roles": ["국회의원"], "researchStatus": "VERIFIED",
             "openLead": "원관보 확인"}, "data/politicians/a.json"),
        alt({"id": "pol-test", "name": "홍길동", "hanja": "洪吉童",
             "lifespan": {"born": "1900-03-02", "died": "1970-04-01", "verification": "일자 확인"},
             "roles": ["내무부 장관"], "researchStatus": "IDENTIFIED",
             "openLeads": ["임명 원문"]}, "data/politicians/b.json")
    ]
    merged, reason = safe_merge_variants("politicians", "pol-test", rows)
    assert reason is None and merged
    data = merged["data"]
    assert data["name"] == "홍길동"
    assert data["lifespan"]["born"] == "1900-03-02"
    assert data["lifespan"]["died"] == "1970-04-01"
    assert data["researchStatus"] == "IDENTIFIED"
    assert set(data["roles"]) == {"국회의원", "내무부 장관"}
    assert merged["fieldVariantCount"] >= 2
    assert len(merged["provenance"]) == 2


def test_birth_conflict_is_blocked():
    rows = [
        alt({"id": "pol-test", "name": "홍길동", "lifespan": {"born": "1898"}}, "a.json"),
        alt({"id": "pol-test", "name": "홍길동", "lifespan": {"born": "1899"}}, "b.json")
    ]
    merged, reason = safe_merge_variants("politicians", "pol-test", rows)
    assert merged is None and reason == "CONFLICTING_BIRTH_DATES"


def test_hanja_conflict_is_blocked():
    rows = [
        alt({"id": "pol-test", "name": "홍길동", "hanja": "洪吉童"}, "a.json"),
        alt({"id": "pol-test", "name": "홍길동", "hanja": "洪吉東"}, "b.json")
    ]
    merged, reason = safe_merge_variants("politicians", "pol-test", rows)
    assert merged is None and reason == "CONFLICTING_HANJA_VARIANTS"


def test_document_shared_number_and_url():
    rows = [
        alt({"documentNumber": "법률 제388호", "title": "관보 1591호 법률388 지방자치법",
             "url": "https://example.org/law/388"}, "a.json"),
        alt({"document_number": "법률388", "title": "법률388 지방자치법 개정",
             "url": "https://example.org/law/388"}, "b.json")
    ]
    merged, reason = safe_merge_variants("documents", "DOC-388", rows)
    assert reason is None and merged
    assert merged["data"]["id"] == "DOC-388"
    assert merged["data"]["url"] == "https://example.org/law/388"


def test_document_number_conflict_is_blocked():
    rows = [
        alt({"documentNumber": "법률 제388호", "title": "지방자치법"}, "a.json"),
        alt({"documentNumber": "법률 제389호", "title": "지방자치법"}, "b.json")
    ]
    merged, reason = safe_merge_variants("documents", "DOC-X", rows)
    assert merged is None and reason == "CONFLICTING_DOCUMENT_NUMBERS"


def test_claim_requires_shared_statement():
    rows = [
        alt({"statement": "국회에서 법률안이 가결됐다."}, "a.json"),
        alt({"statement": "국회에서 법률안이 부결됐다."}, "b.json")
    ]
    merged, reason = safe_merge_variants("claims", "CLM-X", rows)
    assert merged is None and reason == "NO_COMMON_CLAIM_STATEMENT"


def test_event_date_identity_and_variant_preservation():
    rows = [
        alt({"date": "1949-06-06", "description": "특별위원회 경찰 진입"}, "a.json"),
        alt({"date": "1949-06-06", "description": "경찰의 특별위원회 급습"}, "b.json")
    ]
    merged, reason = safe_merge_variants("events", "evt-1949-06-06-test", rows)
    assert reason is None and merged
    assert "description" not in merged["data"]
    assert any(row["fieldPath"] == "description" for row in merged["fieldVariants"])


def test_event_date_conflict_is_blocked():
    rows = [
        alt({"date": "1953-06", "description": "로버트슨 사절단"}, "a.json"),
        alt({"date": "1953-07", "description": "로버트슨 사절단"}, "b.json")
    ]
    merged, reason = safe_merge_variants("events", "evt-robertson-mission", rows)
    assert merged is None and reason == "CONFLICTING_EVENT_DATES"



def test_existing_higher_status_is_preserved_without_auto_promotion():
    assert existing_status_is_more_mature("ANNALS_ACTIVE", "DISCOVERED")
    assert existing_status_is_more_mature("VERIFIED", "IDENTIFIED")
    assert not existing_status_is_more_mature("DISCOVERED", "ANNALS_ACTIVE")
    assert not existing_status_is_more_mature("VERIFIED", "VERIFIED")


def test_extract_legacy_document_sources_metadata_and_nested_event():
    obj = {
        "sources": [
            {"id": "d150-test-source", "url": "https://example.invalid/source"},
            {"id": "not-a-document", "note": "no title, URL, or location"},
        ],
        "metadataOnly": [
            {"id": "d152-test-law", "number": 436, "date": "1957-02-14", "title": "농업협동조합법"},
        ],
        "additionalEvent": {
            "id": "evt-r150-test-election",
            "date": "1956-08-13",
            "name": "1956 시·도의회 의원 선거",
        },
    }
    extracted = extract_additional_registry_collections(obj, {"documents", "events"})
    by_field = {field: rows for kind, field, rows in extracted}
    assert by_field["sources"][0]["id"] == "d150-test-source"
    assert len(by_field["sources"]) == 1
    assert by_field["metadataOnly"][0]["id"] == "d152-test-law"
    assert by_field["additionalEvent"][0]["id"] == "evt-r150-test-election"
    assert extract_additional_registry_collections(obj, {"events"}) == [
        ("events", "additionalEvent", [obj["additionalEvent"]])
    ]

def test_extract_document_records_and_singular_or_nested_events():
    obj = {
        "records": [
            {"id": "d141-test-record", "title": "지방의회 회의록", "date": "1956-09-05"},
            {"id": "not-a-record", "note": "no identifying metadata"},
        ],
        "event": {"id": "evt110b-test", "date": "1952-01-18", "title": "헌법 개정안 표결"},
        "subEvents": [
            {"id": "evt-r150-sub-1", "date": "1955-01-01", "name": "예산안 제출"},
            {"id": "no-id", "name": "not indexed"},
        ],
        "additionalEvents": [
            {"id": "evt-r150-sub-2", "date": "1955-02-01", "title": "보건 정책 시행"},
        ],
    }
    extracted = extract_additional_registry_collections(obj, {"documents", "events"})
    by_field = {field: rows for kind, field, rows in extracted}
    assert by_field["records"][0]["id"] == "d141-test-record"
    assert len(by_field["records"]) == 1
    assert by_field["event"][0]["id"] == "evt110b-test"
    assert by_field["subEvents"][0]["id"] == "evt-r150-sub-1"
    assert by_field["additionalEvents"][0]["id"] == "evt-r150-sub-2"

def test_frus_direct_opened_preserves_exact_rows_and_offsets():
    records = [
        {"id": "frus-1953-605", "url": "https://history.state.gov/historicaldocuments/frus1952-54v15p2/d605", "kind": "original"},
        {"id": "frus-1953-606", "url": "https://history.state.gov/historicaldocuments/frus1952-54v15p2/d606", "kind": "editorial"},
    ]
    obj = {"source": "FRUS", "directOpened": records}
    assert extract_additional_registry_collections(obj, {"documents"}) == [("documents", "directOpened", records)]
    assert extract_additional_registry_collections(obj, {"events"}) == []
    assert extract_additional_registry_collections({"source": "FRUS", "directOpened": records + [records[0]]}, {"documents"}) == []
    bad = dict(records[0], url="https://example.invalid/d605")
    assert extract_additional_registry_collections({"source": "FRUS", "directOpened": [records[0], bad]}, {"documents"}) == []
    assert extract_additional_registry_collections({"source": "other", "directOpened": records}, {"documents"}) == []



def test_reviewed_legacy_frus_catalog_is_exact_and_scoped():
    row = {"id": "r128-frus-179", "date": "1952-06-14", "title": "test",
           "originalLocation": "https://history.state.gov/historicaldocuments/frus1952-54v15p1/d179",
           "provenance": "US FRUS"}
    path = "data/documents/run128-frus-metadata-a.json"
    obj = {"entries": [row]}
    assert extract_additional_registry_collections(obj, {"documents"}, path) == [("documents", "entries", [row])]
    assert extract_additional_registry_collections(obj, {"documents"}, "data/research/test.json") == []
    assert extract_additional_registry_collections({"entries": [row, row]}, {"documents"}, path) == []
    bad = dict(row, originalLocation="https://history.state.gov/historicaldocuments/frus1952-54v15p1/d180")
    assert extract_additional_registry_collections({"entries": [row, bad]}, {"documents"}, path) == []

def test_reviewed_legacy_korean_catalog_and_armistice_collection():
    row = {"id": "r128-dh-0020", "date": "1952-06-14", "title": "test",
           "originalLocation": "https://db.history.go.kr/contemp/level.do?levelId=dh_025_1952_06_14_0020"}
    assert extract_additional_registry_collections({"entries": [row]}, {"documents"}, "data/documents/run128-korean-metadata.json") == [("documents", "entries", [row])]
    frus = {"id": "FRUS-XV2-d640", "url": "https://history.state.gov/historicaldocuments/frus1952-54v15p2/d640", "officialPrimary": False}
    assert extract_additional_registry_collections({"directlyOpened": [frus]}, {"documents"}, "data/documents/run51-robertson-armistice-bargain.json") == [("documents", "directlyOpened", [frus])]

def test_reviewed_action_batches_preserve_payload_and_reject_mixed():
    row = {"id": "act114b-test", "date": "1950-04-21", "title": "test", "documentIds": ["d114b-01"], "executed_by": []}
    path = "data/events/run114b-april21-actions.json"
    obj = {"run": "114b", "actions": [row]}
    assert extract_additional_registry_collections(obj, {"events"}, path) == [("events", "actions", [row])]
    assert extract_additional_registry_collections(obj, {"documents"}, path) == []
    assert extract_additional_registry_collections(dict(obj, run=114), {"events"}, path) == []
    assert extract_additional_registry_collections(dict(obj, actions=[row, dict(row, id="unrelated")]), {"events"}, path) == []
    assert extract_additional_registry_collections(dict(obj, actions=[row, dict(row, id="act114b-invalid", documentIds=[])]), {"events"}, path) == []


def test_reviewed_actor_overlay_preserves_exact_records_without_name_merge():
    first = {"id": "cand-test-a", "name": "동명이인", "researchStatus": "DISCOVERED",
             "evidenceDocumentIds": ["doc-a"], "eventIds": ["evt-a"]}
    second = dict(first, id="cand-test-b", researchStatus="IDENTIFIED")
    path = "data/politicians/run215-oct1951-actors.json"
    obj = {"run": 215, "actorRecords": [first, second]}
    assert extract_additional_registry_collections(obj, {"politicians"}, path) == [
        ("politicians", "actorRecords", [first, second])]
    assert extract_additional_registry_collections(obj, {"documents"}, path) == []
    assert extract_additional_registry_collections(obj, {"politicians"}, "data/research/test.json") == []
    assert extract_additional_registry_collections(dict(obj, run=216), {"politicians"}, path) == []
    assert extract_additional_registry_collections(dict(obj, actorRecords=[first, first]), {"politicians"}, path) == []
    for bad in (dict(second, eventIds=[]), dict(second, evidenceDocumentIds=[["doc-b"]]),
                dict(second, name=""), dict(second, id="org-test")):
        assert extract_additional_registry_collections(dict(obj, actorRecords=[first, bad]), {"politicians"}, path) == []

def test_reviewed_actor_addendum_keeps_original_field_and_status():
    row = {"id": "pol-test-a", "name": "test", "researchStatus": "REUSE_EXISTING_ID",
           "evidenceDocumentIds": ["doc-a"], "eventIds": ["evt-a"], "role": "reported"}
    obj = {"run": 215, "records": [row]}
    path = "data/politicians/run215-oct05-28-second-wave-actors.json"
    assert extract_additional_registry_collections(obj, {"politicians"}, path) == [("politicians", "records", [row])]

def test_reviewed_evidence_document_source_not_misclassified():
    row = {"id":"doc-test","title":"test","url":"https://example.invalid/d","verifiedFacts":["reported"]}
    path = "data/research/evidence/pass-160-august31-disposition-audit.json"
    obj = {"pass":160,"documentsOpened":[row]}
    assert extract_additional_registry_collections(obj, {"documents","organizations"}, path) == [("documents","documentsOpened",[row])]
    assert extract_additional_registry_collections(obj, {"organizations"}, path) == []
    assert extract_additional_registry_collections(dict(obj, documentsOpened=[row,dict(row,id="doc-b",url="")]), {"documents"}, path) == []

def test_reviewed_network_requires_both_batches_and_distinct_ids():
    row = {"id":"pol-test","name":"test","evidenceDocumentIds":["doc-a"],"eventIds":["evt-a"]}
    candidate = dict(row,id="cand-test",researchStatus="DISCOVERED")
    path = "data/politicians/run198-october-actor-network.json"
    obj = {"run":198,"existingCanonicalActors":[row],"newCandidateActors":[candidate]}
    assert extract_additional_registry_collections(obj, {"politicians"}, path) == [
        ("politicians","existingCanonicalActors",[row]),("politicians","newCandidateActors",[candidate])]
    assert extract_additional_registry_collections(dict(obj,newCandidateActors=[row]), {"politicians"}, path) == []
    assert extract_additional_registry_collections(dict(obj,newCandidateActors=[]), {"politicians"}, path) == []

def test_reviewed_run218_root_reference_split():
    from integration_merge import repair_reviewed_root_reference
    old = "doc-r218-nahf-0121"
    new = "doc-r218-nahf-0002-0020-0121"
    root = {"id":"evt-r218-28","date":"1951-11-12","evidenceDocumentIds":[old,"other"]}
    incoming = {"id":"evt-r218-28","date":"1951-11-12","evidenceDocumentIds":[new],
        "_integration":{"provenance":[{"path":"data/events/run218-legal-status-subcommittee.json","pointer":"/events/0"}]}}
    assert repair_reviewed_root_reference(dict(root,id="evt-r218-20"),incoming) is None
    assert repair_reviewed_root_reference(root,dict(incoming,date="1951-11-28")) is None
    assert repair_reviewed_root_reference(root,dict(incoming,_integration={})) is None
    assert repair_reviewed_root_reference(root,incoming) == ([old,"other"],[new,"other"])
    assert repair_reviewed_root_reference(root,incoming) is None

if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items())
             if name.startswith("test_") and callable(value)]
    for test_case in tests:
        test_case()
    print({"tests": len(tests), "status": "PASS"})
