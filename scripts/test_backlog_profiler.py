import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from profile_integration_backlog import build, inspect, compact_summary

class BacklogTests(unittest.TestCase):
    def fixture(self, root, values):
        inv, debt = [], []
        for i,value in enumerate(values):
            path = f"data/documents/{i}.json"
            raw = json.dumps(value).encode()
            dest = root/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(raw)
            inv.append({"path":path,"sha256":hashlib.sha256(raw).hexdigest(),
                "targetLayer":"document_registry_source","targetRegistries":["documents"]})
            debt.append({"path":path,"reason":"AUXILIARY"})
        return {"sources":inv,"sourceSnapshotCommit":"fixture"},{"sourceFiles":len(inv),"unintegratedSources":debt,"conflictingIds":[]}
    def test_group_and_determinism(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            t,r = self.fixture(root,[{"entries":[{"id":"d1","url":"x"}]},{"entries":[{"id":"d2","url":"y"}]}])
            a = build(root,t,r)
            self.assertEqual(a,build(root,t,r))
            self.assertEqual(a["unresolvedFileCount"],2)
            self.assertEqual(a["schemaGroupCount"],1)
            self.assertEqual(a["schemaGroups"][0]["candidateRowOccurrences"],2)
    def test_mixed(self):
        _,c = inspect({"entries":[{"id":"d1","url":"x"},{"id":"d2"},"d3"]},["documents"])
        self.assertEqual(c[0]["candidateRows"],1)
        self.assertEqual(c[0]["rows"],3)
        self.assertEqual(c[0]["rowShapes"]["ID_WITHOUT_DESCRIPTOR"],1)
    def test_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            t,r = self.fixture(root,[{"entries":[]}])
            (root/"data/documents/0.json").write_text("{}")
            a = build(root,t,r)
            self.assertEqual(a["statusCounts"],{"BLOCKED_READ_OR_HASH":1})
            self.assertEqual(len(a["errors"]),1)
    def test_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            t,r = self.fixture(Path(tmp),[])
            r["conflictingIds"] = [{"type":"events","id":"evt-1","sources":["a","b"],"mergeReview":{"reason":"CONFLICTING_EVENT_DATES"}}]
            a = build(Path(tmp),t,r)
            self.assertEqual(a["conflictQueue"],r["conflictingIds"])
            self.assertEqual(a["conflictReasons"],{"CONFLICTING_EVENT_DATES":1})
    def test_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            t,r = self.fixture(Path(tmp),[])
            r["unintegratedSources"] = [{"path":"data/missing.json"}]
            with self.assertRaises(ValueError):
                build(Path(tmp),t,r)
    def test_compact_summary_keeps_priorities_and_full_report_pointer(self):
        with tempfile.TemporaryDirectory() as tmp:
            t,r = self.fixture(Path(tmp),[{"entries":[{"id":"d1","url":"x"}]},{"entries":[{"id":"d2","url":"y"}]}])
            result = build(Path(tmp),t,r)
            s = compact_summary(result)
            self.assertEqual(s["unresolvedFileCount"],2)
            self.assertEqual(s["topFieldPriorities"][0]["fileCount"],2)
            self.assertEqual(s["topFieldPriorities"][0]["candidateRowOccurrences"],2)
            self.assertNotIn("files",s)
            self.assertEqual(s,compact_summary(result))
    def test_document_and_actor_collections_not_cross_classified(self):
        row = {"id":"doc-a","title":"document","url":"https://example.invalid","date":"1952-01-01"}
        _, c = inspect({"documents_opened":[row]},["documents","organizations","events","roles"])
        self.assertEqual([x["kind"] for x in c],["documents"])
        _, c = inspect({"documents_opened":[row]},["politicians","roles"])
        self.assertEqual(c,[])
        actor = {"id":"cand-a","name":"actor","role":"minister"}
        _, c = inspect({"actor_nodes_to_deepen":[actor]},["politicians","roles","organizations"])
        self.assertEqual([x["kind"] for x in c],["politicians"])
        _, c = inspect({"researchLines":[row]},["documents"])
        self.assertEqual(c,[])
if __name__ == "__main__":
    unittest.main()
