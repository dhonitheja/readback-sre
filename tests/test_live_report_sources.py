import os
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from live_report_verifier import verify_report, RESTARTS

POD = dict(namespace="demo", kind="Pod", name="api-123", uid="abc")
OTHER = dict(POD, name="worker-456", uid="def")
RS = dict(POD, kind="ReplicaSet", name="api-rs", uid="rs")
DEP = dict(POD, kind="Deployment", name="api", uid="dep")
METRIC = f"The pod container web metric {RESTARTS} is 0 count latest."
LOG = "Pod worker-456 container web logs contain error in the last 300 seconds."


def resource(ref, parent=None):
    item = {"kind":ref["kind"],"metadata":dict(ref)}
    if parent:
        item["metadata"]["ownerReferences"] = [dict(parent,controller=True)]
    if ref["kind"] == "Pod":
        item["spec"] = {"containers":[{"name":"web"}]}
        item["status"] = {"phase":"Running","containerStatuses":[{"name":"web","restartCount":0}]}
    return item


class Sources(unittest.TestCase):
    def setUp(self):
        env = {"READBACK_LIVE_"+k:"demo" for k in ("KUBECTL","KUBECONFIG","CONTEXT","NAMESPACE")}
        self.enterContext(patch.dict(os.environ, env, READBACK_PROMETHEUS_ENABLED="1"))
        self.items = [resource(POD, RS),resource(OTHER),resource(RS,DEP),resource(DEP)]
        self.now = time.time()
        self.collect = self.enterContext(patch("live_evidence.collect",return_value=(self.items,self.now,self.now)))
        self.series = {"metric":{"__name__":RESTARTS,"namespace":"demo","pod":"api-123",
                                 "uid":"abc","container":"web"},"values":[[self.now-5,"0"]]}
        self.prom = self.enterContext(patch("prometheus_evidence._query_matrix",return_value=[self.series]))
        self.logs = self.enterContext(patch("live_report_verifier.verify_log_claim",return_value={
            "capture":{"started_unix":self.now,"finished_unix":self.now},
            "results":[{"verdict":"VERIFIED","evidence_input_sha256":"a"*64}]}))

    def report(self,text,extras=None):
        return verify_report(dict(resource=POD, resources=[OTHER,RS,DEP] if extras is None else extras, report=text))

    def test_mixed(self):
        doc = self.report("The pod is Running, restarted five times. Pod worker-456 is Pending. "
                          "Pod api-123 is controlled by ReplicaSet api-rs. ReplicaSet api-rs is owned by Deployment api. "
                          +METRIC+" "+LOG+" The database caused the outage.")
        self.assertEqual([r["verdict"] for r in doc["results"]],
                         ["VERIFIED","CONTRADICTED","CONTRADICTED","VERIFIED","VERIFIED","VERIFIED","VERIFIED","NOT_VERIFIABLE"])
        self.collect.assert_called_once()
        self.assertIn('uid="abc"',parse_qs(self.prom.call_args.args[0])["query"][0])
        self.assertEqual(self.logs.call_args.args[0]["uid"],"def")
        for term in ("worker-456","ReplicaSet api-rs","Deployment api","Prometheus","Log excerpt"):
            self.assertIn(term,doc["corrected_report"])
        self.assertNotIn("database",doc["corrected_report"])

    def test_conflict(self):
        self.series["values"][0][1]="3"
        result=self.report("The pod has 0 restarts. "+METRIC)
        for row in result["results"]:
            self.assertEqual(row["reason"],"source_disagreement")
            self.assertEqual(row["verdict"],"INSUFFICIENT_TELEMETRY")
        self.assertNotIn("Regular-container restart count",result["corrected_report"])
        self.assertIn("Review claim",result["corrected_report"])

    def test_historical_is_independent(self):
        stamp=int(self.now)-5000
        self.series["values"]=[[stamp,"4"]]
        rows=self.report("The pod has 0 restarts. "+METRIC.replace("latest",f"at {stamp}"))["results"]
        self.assertEqual([r["verdict"] for r in rows],["VERIFIED","CONTRADICTED"])
        self.assertEqual(rows[1]["observed"],4)

    def test_deduplicate(self):
        rows=self.report(METRIC+" "+METRIC.replace("0 count","2 count"))["results"]
        self.prom.assert_called_once()
        self.assertEqual([r["verdict"] for r in rows],["VERIFIED","CONTRADICTED"])

    def test_stale_missing_and_ambiguous(self):
        self.series["values"]=[[self.now-120,"0"]]
        self.assertEqual(self.report(METRIC)["results"][0]["reason"],"stale_sample")
        self.series["metric"]["uid"]="replaced"
        self.assertEqual(self.report(METRIC)["results"][0]["reason"],"label_mismatch")
        self.prom.return_value=[self.series]*2
        self.assertEqual(self.report(METRIC)["results"][0]["reason"],"ambiguous_series")

    def test_invalid_bindings(self):
        for extras in ([dict(OTHER,namespace="different")],[OTHER,OTHER],[POD]):
            with self.assertRaises(ValueError):
                self.report(LOG,extras)
        self.collect.assert_not_called()

    def test_wrong_uid_or_container_never_reads(self):
        rows=self.report(LOG+" "+METRIC.replace(" web "," sidecar "),[dict(OTHER,uid="old")])["results"]
        self.assertEqual([r["reason"] for r in rows],["identity_unresolved","container_unresolved"])
        self.prom.assert_not_called()
        self.logs.assert_not_called()

    def test_partial_failure_and_no_log_absence_claim(self):
        self.prom.side_effect=RuntimeError("private error")
        self.logs.return_value["results"][0]["verdict"]="INSUFFICIENT_TELEMETRY"
        doc=self.report("The pod is Running. "+METRIC+" "+LOG)
        self.assertEqual([r["verdict"] for r in doc["results"]],["VERIFIED","INSUFFICIENT_TELEMETRY","INSUFFICIENT_TELEMETRY"])
        self.assertNotIn("private error",str(doc))
        self.assertNotIn("Log excerpt",doc["corrected_report"])

    def test_container_not_aggregate(self):
        self.items[0]["spec"]["containers"].append({"name":"sidecar"})
        self.items[0]["status"]["containerStatuses"].append({"name":"sidecar","restartCount":4})
        rows=self.report("The pod has 4 restarts. "+METRIC)["results"]
        self.assertEqual([r["verdict"] for r in rows],["VERIFIED","VERIFIED"])

    def test_external_limit(self):
        with self.assertRaises(ValueError):
            self.report(" ".join(LOG.replace("300",str(i)) for i in range(1,8)))
        self.logs.assert_not_called()

    def test_api_and_mcp_mixed_report(self):
        import tempfile
        from pathlib import Path
        from fastapi.testclient import TestClient
        from verification_api import app, TOKEN
        from verification_console import history
        from readback_mcp import verify_incident_report

        client = TestClient(app,base_url="http://127.0.0.1:8767")
        def transport(payload,path):
            response=client.post(path,headers={"Authorization":"Bearer "+TOKEN},json=payload)
            self.assertEqual(response.status_code,200,response.text)
            return response.json()
        with tempfile.TemporaryDirectory() as directory, patch("readback_mcp._post",side_effect=transport), \
                patch.dict(os.environ, READBACK_AUDIT_PATH=str(Path(directory)/"journal.db")):
            report="The pod is Pending. "+METRIC+" "+LOG+" A private event caused this."
            result=verify_incident_report("demo","api-123","abc",report,resources=[OTHER])
            self.assertEqual([r["verdict"] for r in result["results"]],
                             ["CONTRADICTED","VERIFIED","VERIFIED","NOT_VERIFIABLE"])
            self.assertEqual(result["audit"]["sha256"],history()["head_sha256"])
            self.assertNotIn("private event",str(result))
            self.assertNotIn("private event",str(history()))
