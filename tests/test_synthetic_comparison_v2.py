import json
import unittest
from synthetic_benchmark import run
from synthetic_comparison import compare
from synthetic_comparison_v2 import request, diagnostics

class ComparisonV2Tests(unittest.TestCase):
    def test_request(self):
        data=run(include_evidence=True)
        raw=json.loads(request(data["rows"][0]["claim"],data["evidence"]))
        self.assertEqual(len(raw["format"]["properties"]["verdict"]["enum"]),6)
        captures=json.loads(raw["prompt"].split("\nCAPTURES:\n",1)[1])
        self.assertIsInstance(captures["kubernetes"],dict)
        self.assertEqual(captures["logs"],json.loads(data["evidence"]["logs.json"]))
        self.assertNotIn("synthetic-001",raw["prompt"])
    def test_abstention(self):
        data=run(include_evidence=True)
        result=compare(data,[b"{}"]*16,lambda raw: ("NOT_VERIFIABLE",{}))
        self.assertEqual(result["judge"]["accuracy"],0)
        self.assertEqual(diagnostics(result["rows"])["not_verifiable_rate"],1)
    def test_failure(self):
        data=run(include_evidence=True)
        def fail(raw): raise OSError("offline")
        result=compare(data,[b"{}"]*16,fail)
        self.assertEqual(result["inference_failures"],16)
        self.assertEqual(diagnostics(result["rows"])["abstention_rate"],0)
    def test_perfect_scoring(self):
        data=run(include_evidence=True)
        labels=iter(r["expected"] for r in data["rows"])
        result=compare(data,[b"{}"]*16,lambda raw:(next(labels),{}))
        self.assertEqual(result["judge"]["macro_f1"],1)
        self.assertEqual(result["judge"]["accuracy"],1)
