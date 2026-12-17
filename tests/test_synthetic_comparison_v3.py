import json
import unittest
from synthetic_benchmark import run
from synthetic_comparison_v3 import variants, majority

class DiagnosticTests(unittest.TestCase):
    def test_schema_order(self):
        d=run(include_evidence=True)
        v={k:json.loads(r) for k,r in variants(d["rows"][0]["claim"],d["evidence"]).items()}
        self.assertEqual(v["schema"]["prompt"],v["reverse_schema"]["prompt"])
        self.assertEqual(v["schema"]["format"]["properties"]["verdict"]["enum"],
                         list(reversed(v["reverse_schema"]["format"]["properties"]["verdict"]["enum"])))
        self.assertEqual(v["plain_json"]["format"],"json")
        self.assertEqual(v["plain_json"]["prompt"],v["schema"]["prompt"])
    def test_majority(self):
        self.assertEqual(majority(run()["rows"])["accuracy"],9/16)
