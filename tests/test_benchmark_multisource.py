import unittest
import hashlib
import json
from benchmark_projection import assemble
from benchmark_multisource import compare,rule

class PairedTests(unittest.TestCase):
    def setUp(self):
        self.raw,self.digest,_=assemble(metrics="namespace,series,timestamp,value,unit\na,b,t1,80,percent\na,b,t2,90,percent\na,b,t2,95,percent\n")
        self.claim={"source":"metrics","entity":"series_1","timestamp":"time_1","unit":"percent","expected":80}

    def test_parity(self):
        seen=[]
        def judge(raw):
            seen.append(raw)
            return rule(raw)
        r=compare(self.raw,self.digest,self.claim,judge)
        self.assertEqual(r["deterministic"],"VERIFIED")
        self.assertEqual(r["judge"],"VERIFIED")
        self.assertEqual(r["input_sha256"],hashlib.sha256(seen[0]).hexdigest())
        self.assertNotIn("verdict",json.loads(seen[0]))

    def test_conflict(self):
        r=compare(self.raw,self.digest,dict(self.claim,timestamp="time_2"),rule)
        self.assertEqual(r["deterministic"],"INSUFFICIENT_TELEMETRY")

    def test_invalid_response(self):
        r=compare(self.raw,self.digest,self.claim,lambda raw:"invented")
        self.assertIsNone(r["judge"])
        self.assertEqual(r["status"],"inference_failed")

    def test_tampering(self):
        with self.assertRaises(ValueError):
            compare(self.raw+b" ",self.digest,self.claim,rule)
