import unittest
from recover_missing import plan, KINDS

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.ids = {k: set() for k in KINDS}
        self.ids["documents"].add("doc-1")
        self.ids["politicians"].add("pol-1")
        self.groups = [{"targetKind":"events","targetId":"evt-1","occurrenceCount":14}]
        self.row = {"id":"evt-1","date":"1954-09-08","name":"Example",
                    "documentIds":["doc-1"],"politicianIds":["pol-1"]}
    def result(self, a=None, b=None):
        a = [self.row] if a is None else a
        b = [self.row] if b is None else b
        return plan(self.groups,self.ids,[({"commit":"a"},a),({"commit":"b"},b)])[0]
    def test_identical(self):
        r = self.result()
        self.assertEqual(r["status"],"READY_FOR_REVIEW")
        self.assertEqual(r["variants"][0]["record"],self.row)
        self.assertEqual(len(r["variants"][0]["sources"]),2)
    def test_conflict(self):
        self.assertEqual(self.result(b=[dict(self.row,name="Different")])["status"],"CONFLICTING_SOURCE_VARIANTS")
    def test_existing(self):
        self.ids["events"].add("evt-1")
        self.assertEqual(self.result()["status"],"ALREADY_PRESENT")
    def test_missing(self):
        self.assertEqual(self.result([],[])["status"],"NOT_FOUND")
    def test_single(self):
        self.assertEqual(self.result(b=[])["status"],"SINGLE_SNAPSHOT_REVIEW")
    def test_bad_ref(self):
        self.ids["documents"].clear()
        self.assertEqual(self.result()["status"],"REFERENCE_REVIEW")
    def test_cross_kind(self):
        self.ids["claims"].add("evt-1")
        self.assertEqual(self.result()["status"],"CROSS_KIND_COLLISION")
    def test_nested_ref(self):
        self.row["documentIds"] = [["doc-1"]]
        self.assertEqual(self.result()["status"],"REFERENCE_REVIEW")
    def test_no_document(self):
        self.row.pop("documentIds")
        self.assertEqual(self.result()["status"],"PROVENANCE_REVIEW")
    def test_deterministic(self):
        self.assertEqual(self.result(),self.result())

if __name__ == "__main__":
    unittest.main()
