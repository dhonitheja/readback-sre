import json
import unittest
from synthetic_benchmark import run
from synthetic_comparison_v4 import request,decode,LABELS

class V4Tests(unittest.TestCase):
    def test_numeric(self):
        for i,label in enumerate(LABELS,1):
            self.assertEqual(decode(json.dumps({"verdict":i})),label)
    def test_invalid(self):
        for value in (True,0,7,"1",1.5):
            with self.assertRaises(ValueError): decode(json.dumps({"verdict":value}))
    def test_routing(self):
        d=run(include_evidence=True)
        for r in d["rows"]:
            raw=json.loads(request(r["claim"],d["evidence"]))
            evidence=json.loads(raw["prompt"].split("\nEvidence: ",1)[1])
            if r["claim"]["predicate"]=="sample_equals":
                self.assertEqual(evidence,{"metrics_csv":d["evidence"]["metrics.csv"]})
            elif r["claim"]["predicate"]=="log_contains":
                self.assertEqual(evidence,{"logs":json.loads(d["evidence"]["logs.json"])})
    def test_model(self):
        d=run(include_evidence=True)
        self.assertEqual(json.loads(request(d["rows"][0]["claim"],d["evidence"],"test:3b"))["model"],"test:3b")
