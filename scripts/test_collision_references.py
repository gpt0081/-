import json
import tempfile
import unittest
from pathlib import Path
from index_collision_references import pattern_for, find_json, find_text, scan, blob_sha

class OccurrenceTests(unittest.TestCase):
    def test_exact_and_embedded_not_prefix(self):
        ids={"doc-a"}
        hits=find_json({"id":"doc-a","refs":["doc-a","doc-a2","see doc-a."],"doc-a":{"name":"x"}},pattern_for(ids),ids)
        self.assertEqual(len(hits),4)
        self.assertEqual({h["occurrenceType"] for h in hits},{"POSSIBLE_DECLARATION","EXACT_VALUE","EMBEDDED_TEXT","EXACT_OBJECT_KEY"})
        self.assertEqual(find_text("doc-a2\nsee doc-a.",pattern_for(ids))[0]["line"],2)
    def test_pointer_escape(self):
        ids={"doc-a"}
        hits=find_json({"a/b~c":["doc-a"]},pattern_for(ids),ids)
        self.assertEqual(hits[0]["pointer"],"/a~1b~0c/0")
    def test_inventory_hash_and_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            path="data/test.json"
            dest=root/path
            dest.parent.mkdir()
            raw=json.dumps({"id":"doc-a"}).encode()
            dest.write_bytes(raw)
            inv={"sources":[{"path":path,"gitBlobSha":blob_sha(raw)}]}
            hits,errors,count=scan(root,inv,{"doc-a"},[path])
            self.assertEqual((len(hits["doc-a"]),errors,count),(1,[],1))
            dest.write_text("{}")
            self.assertEqual(len(scan(root,inv,{"doc-a"},[path])[1]),1)
            with self.assertRaises(ValueError):
                scan(root,inv,{"doc-a"},[path,"data/missing.json"])

if __name__=="__main__":
    unittest.main()
