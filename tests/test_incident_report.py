import os
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from verification_api import app, TOKEN
from verification_console import history
from incident_report import extract
from readback_mcp import verify_incident_report

RESOURCE = dict(kind="Pod", namespace="demo", name="demo-api-123", uid="current-uid")
EXAMPLE = "The API pod is running, restarted five times, and the database caused the outage."


class ReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"audit.db"
        env = {"READBACK_LIVE_"+k: "demo" for k in ("NAMESPACE","KUBECTL","CONTEXT","KUBECONFIG")}
        env["READBACK_AUDIT_PATH"] = str(self.path)
        self.enterContext(patch.dict(os.environ, env))
        self.collect = self.enterContext(patch("live_evidence.collect"))
        self.pod = {"kind":"Pod", "metadata":dict(RESOURCE), "spec":{"containers":[{"name":"web"}]},
                    "status":{"phase":"Running","containerStatuses":[{"name":"web","restartCount":0}]}}
        self.collect.return_value = ([self.pod], time.time(), time.time())
        self.client = TestClient(app,base_url="http://127.0.0.1:8767")
        self.doc = dict(resource=RESOURCE, report=EXAMPLE, alias="API")

    def post(self, **overrides):
        return self.client.post("/v1/verify/live/report",json={**self.doc,**overrides},
                                headers={"Authorization":"Bearer "+TOKEN})

    def test_example(self):
        response = self.post()
        self.assertEqual(response.status_code,200,response.text)
        data = response.json()
        self.assertEqual([r["verdict"] for r in data["results"]],["VERIFIED","CONTRADICTED","NOT_VERIFIABLE"])
        self.assertEqual(data["results"][1]["observed"],0)
        self.assertIn("restart count: 0",data["corrected_report"])
        self.assertNotIn("database",data["corrected_report"])
        self.assertIn("Root cause is not established",data["corrected_report"])
        self.collect.assert_called_once()
        audit = history()
        self.assertEqual(audit["head_sha256"],data["audit"]["sha256"])
        self.assertNotIn(b"database",self.path.read_bytes())

    def test_identity(self):
        data = self.post(resource=dict(RESOURCE,uid="stale")).json()
        self.assertEqual(data["results"][0]["verdict"],"INSUFFICIENT_TELEMETRY")
        self.assertNotIn("Running",data["corrected_report"])

    def test_unrecognized(self):
        for text in ["The pod is not running.", "The pod is running?", "If the pod is running, restart it.",
                     "Yesterday, the pod is running.", "Redis is running.", "The pod has restarted 1,000 times.",
                     "Pod other is running.", "The API pod is running.", "The pod may be running."]:
            with self.subTest(text=text):
                rows = self.post(report=text,alias="").json()["results"]
                self.assertTrue(all(r["verdict"]=="NOT_VERIFIABLE" for r in rows))
        self.collect.assert_not_called()

    def test_missing_restart_evidence(self):
        self.pod["status"]["containerStatuses"] = []
        self.assertEqual(self.post().json()["results"][1]["verdict"],"INSUFFICIENT_TELEMETRY")

    def test_multiple_sentences_and_order(self):
        data = self.post(report="Unknown. Pod demo-api-123 is Pending. The pod has 0 restarts. The pod is Running.").json()
        self.assertEqual([r["claim_index"] for r in data["results"]],[0,1,2,3])
        self.assertEqual([r["verdict"] for r in data["results"]],["NOT_VERIFIABLE","CONTRADICTED","VERIFIED","VERIFIED"])
        self.assertIn("Running [claims 2, 4]",data["corrected_report"])

    def test_bounds_and_scope(self):
        for fields in [dict(report=" "),dict(report="x"*12001),dict(report="Running. "*51),
                       dict(resource=dict(RESOURCE,namespace="other")),dict(alias="invalid alias"),
                       dict(resource={k:v for k,v in RESOURCE.items() if k!="uid"}),dict(projection={})]:
            self.assertEqual(self.post(**fields).status_code,422)
        self.assertEqual(self.client.post("/v1/verify/live/report",json=self.doc).status_code,401)
        self.collect.assert_not_called()

    def test_unavailable(self):
        self.collect.side_effect = RuntimeError("private")
        response=self.post()
        self.assertEqual(response.status_code,503)
        self.assertNotIn("private",response.text)

    def test_mcp_omits_untrusted_text(self):
        with patch("readback_mcp._post",return_value=self.post().json()) as post:
            result=verify_incident_report("demo","demo-api-123","current-uid",EXAMPLE,"API")
            post.assert_called_once_with(self.doc,"/v1/verify/live/report")
            self.assertTrue(all("text" not in r for r in result["results"]))
