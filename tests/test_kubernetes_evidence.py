import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from kubernetes_evidence import collect
from trusted_evidence import retrieve
from benchmark_expanded import fixtures

class KubernetesEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.args=(str(self.root/"kubectl"),"test-context","demo",str(self.root/"config"))
        self.pods=b"NAME READY STATUS RESTARTS AGE\na 1/1 Running 0 1m\n"
        self.resources={"items":[{"kind":"Pod","metadata":{"namespace":"demo","name":"a","uid":"p1"}}]}

    def responses(self):
        return [subprocess.CompletedProcess([],0,self.pods,b""),
                subprocess.CompletedProcess([],0,json.dumps(self.resources).encode(),b"")]

    def test_collect(self):
        with patch("kubernetes_evidence.subprocess.run",side_effect=self.responses()) as run:
            payload,digest,mapping,start,end=collect(*self.args)
        self.assertEqual(run.call_count,2)
        for call in run.call_args_list:
            self.assertIn("get",call.args[0])
            self.assertNotIn("apply",call.args[0])
            self.assertTrue(call.kwargs["check"])
        self.assertEqual(json.loads(payload)["sources"]["kubernetes"]["coverage"],"provided")
        self.assertLessEqual(start,end)

    def test_namespace_mismatch(self):
        self.resources["items"][0]["metadata"]["namespace"]="other"
        with patch("kubernetes_evidence.subprocess.run",side_effect=self.responses()):
            with self.assertRaises(ValueError):
                collect(*self.args)

    def test_invalid_namespace(self):
        with patch("kubernetes_evidence.subprocess.run") as run:
            with self.assertRaises(ValueError):
                collect(self.args[0],self.args[1],"--all-namespaces",self.args[3])
            run.assert_not_called()

    def test_timeout(self):
        with patch("kubernetes_evidence.subprocess.run",side_effect=subprocess.TimeoutExpired("kubectl",20)):
            with self.assertRaises(subprocess.TimeoutExpired):
                collect(*self.args)

    def test_freshness(self):
        payload,digest=fixtures()
        path=self.root/"snapshot.json"
        path.write_bytes(payload)
        env={"READBACK_TRUSTED_PROJECTION":str(path),"READBACK_TRUSTED_SHA256":digest,
             "READBACK_TRUSTED_MAX_AGE_SECONDS":"300"}
        for age,valid in [(10,True),(301,False),(-60,False),(float("nan"),False)]:
            with self.subTest(age=age),patch.dict(os.environ,dict(env,READBACK_TRUSTED_CAPTURED_AT=str(time.time()-age))):
                if valid:
                    self.assertEqual(retrieve(),(payload,digest))
                else:
                    with self.assertRaises(ValueError):
                        retrieve()
