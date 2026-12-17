import json
import unittest
from benchmark_projection import assemble,checked_payload

class ProjectionTests(unittest.TestCase):
    def test_missing(self):
        raw,digest,mapping=assemble()
        self.assertEqual(mapping,{})
        self.assertTrue(all(s["coverage"]=="missing" for s in checked_payload(raw,digest)["sources"].values()))

    def test_combined(self):
        raw,digest,mapping=assemble(
            kubernetes=json.dumps({"kubectl get pods -n private-ns":"NAME READY STATUS RESTARTS AGE\nprivate-pod 1/1 Running 0 5m","kubectl get secrets -o yaml":"private-secret"}),
            metrics="namespace,series,timestamp,value,unit\nprivate-ns,private-series,private-time,90,percent\n",
            logs=json.dumps({"private-stream":"private-token error no timeout"}),
            resources=[{"kind":"Pod","metadata":{"namespace":"private-ns","name":"private-pod","uid":"private-uid","ownerReferences":[{"kind":"ReplicaSet","name":"private-parent","uid":"private-parent-uid","controller":True}]}},{"kind":"Secret","metadata":{"name":"private-secret"}}])
        self.assertNotIn(b"private-",raw)
        sources=checked_payload(raw,digest)["sources"]
        self.assertTrue(all(s["coverage"]=="provided" for s in sources.values()))
        self.assertEqual(sources["logs"]["data"]["observations"][0]["counts"]["timeout"],1)
        self.assertEqual(len(sources["ownership"]["data"]["owner_references"]),1)
        self.assertEqual(len(sources["ownership"]["data"]["nodes"]),1)
        self.assertEqual(len(mapping),4)
        with self.assertRaises(ValueError):
            checked_payload(raw+b" ",digest)

    def test_invalid_source_fails(self):
        with self.assertRaises(ValueError):
            assemble(logs='{"stream":42}')
