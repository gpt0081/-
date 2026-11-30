import json
import unittest
from discover_recovery_history import collect, path_matches, registry_kind

class DiscoveryTests(unittest.TestCase):
    def test_only_exact_record(self):
        raw=json.dumps({"events":[{"id":"x","eventIds":["wanted"]},{"id":"wanted","name":"exact"}]}).encode()
        self.assertEqual(collect(raw,"events",{"wanted"}),[("wanted","/events/1",{"id":"wanted","name":"exact"})])
    def test_doc_alias_collection(self):
        self.assertEqual(collect(b'{"docs":[{"document_id":"d1"}]}',"documents",{"d1"})[0][1],"/docs/0")
    def test_no_embedded_reference(self):
        self.assertEqual(collect(b'{"claims":[{"id":"d1"}]}',"documents",{"d1"}),[])
    def test_target_paths(self):
        t={"events":{"evt-p244g-1960-0503"},"documents":{"d117-aks-baeknakjun"}}
        self.assertTrue(path_matches("data/events/pass-244d-test.json",t))
        self.assertTrue(path_matches("data/documents/run117-a.json",t))
        self.assertFalse(path_matches("data/documents/run1170-a.json",t))
        self.assertFalse(path_matches("data/research/run117-a.json",t))
    def test_root_scope(self):
        self.assertEqual(registry_kind("data/events.json"),"events")
        self.assertIsNone(registry_kind("data/integration/generated/events.json"))
if __name__=="__main__":
    unittest.main()
