import unittest
from resource_identity import verify_named

class ResourceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.items=[{"kind":"Pod","metadata":{"namespace":"demo","name":"api","uid":"new-uid"},"spec":{"containers":[{"name":"app"}]},"status":{"phase":"Running","containerStatuses":[{"name":"app","restartCount":0}]}}]
        self.claim={"source":"kubernetes","resource":{"namespace":"demo","kind":"Pod","name":"api","uid":"new-uid"},"predicate":"phase","expected":"Running"}

    def verdict(self):
        return verify_named(self.items,[self.claim],"demo")[1][0]["verdict"]

    def test_matching_uid(self):
        self.assertEqual(self.verdict(),"VERIFIED")

    def test_stale_uid(self):
        self.claim["resource"]["uid"]="old-uid"
        self.assertEqual(self.verdict(),"INSUFFICIENT_TELEMETRY")

    def test_wrong_phase(self):
        self.claim["expected"]="Pending"
        self.assertEqual(self.verdict(),"CONTRADICTED")

    def test_namespace(self):
        self.claim["resource"]["namespace"]="other"
        with self.assertRaises(ValueError):
            self.verdict()

    def test_ambiguous_name(self):
        self.items.append({**self.items[0],"metadata":{"namespace":"demo","name":"api","uid":"another"}})
        self.assertEqual(self.verdict(),"INSUFFICIENT_TELEMETRY")

    def test_restart_count(self):
        self.claim.update(predicate="pod_restart_count",expected=0)
        self.assertEqual(self.verdict(),"VERIFIED")
        self.items[0]["status"]["containerStatuses"]=[]
        self.assertEqual(self.verdict(),"INSUFFICIENT_TELEMETRY")
