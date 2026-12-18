import os
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from verification_api import app, TOKEN
from verification_console import history

NS = "demo"
REF = dict(name="api", kind="Pod", namespace=NS, uid="pod-1")
RS = dict(name="rs", kind="ReplicaSet", namespace=NS, uid="rs-1")
DEP = dict(name="deployment", kind="Deployment", namespace=NS, uid="dep-1")
STAMP = "2026-12-17T22:30:00Z"


def obj(ref, owner=None):
    meta = dict(ref)
    if owner:
        meta["ownerReferences"] = [dict(owner, controller=True)]
    return dict(kind=ref["kind"], metadata=meta)


def event(ref):
    return dict(metadata={"namespace":NS}, involvedObject=ref, reason="BackOff", type="Warning",
                lastTimestamp=STAMP, message="private-message", series=dict(count=3,lastObservedTime=STAMP))


class IncidentTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        env = {"READBACK_LIVE_"+k:NS for k in ("NAMESPACE","CONTEXT","KUBECTL","KUBECONFIG")}
        self.enterContext(patch.dict(os.environ,env,READBACK_AUDIT_PATH=os.path.join(directory,"audit.db")))
        self.client = TestClient(app,base_url="http://127.0.0.1:8767",headers={"Authorization":"Bearer "+TOKEN})
        self.pod = obj(REF,RS)
        self.pod["spec"] = dict(containers=[dict(name="app")],initContainers=[dict(name="init")])
        self.container = dict(name="app",state=dict(waiting=dict(reason="CrashLoopBackOff")),
                              lastState=dict(terminated=dict(reason="OOMKilled",finishedAt="2026-12-17T22:28:00Z")),
                              restartCount=4)
        self.pod["status"] = dict(containerStatuses=[self.container],
            initContainerStatuses=[dict(name="init",state=dict(waiting=dict(reason="ImagePullBackOff")))],
            conditions=[dict(type="Ready",status="False",lastTransitionTime="2026-12-17T22:29:00Z")])
        self.dep = obj(DEP)
        self.dep["metadata"]["generation"]=2
        self.dep.update(spec=dict(replicas=3),status=dict(observedGeneration=2,replicas=3,readyReplicas=1,availableReplicas=1))
        self.items = [self.pod,obj(RS,DEP),self.dep]
        self.collect = self.enterContext(patch("incident_signals.collect",return_value=(self.items,time.time(),time.time())))
        self.events = self.enterContext(patch("incident_signals.event_page",return_value=dict(items=[
            event(REF),event(dict(REF,uid="old")),event(DEP),event(dict(RS,namespace="other"))])))

    def inspect(self):
        response = self.client.post("/v1/inspect/live",json={"resource":REF})
        self.assertEqual(response.status_code,200,response.text)
        self.assertNotIn("private-message",response.text)
        return response.json()

    def test_chain_timeline_audit(self):
        data = self.inspect()
        self.assertEqual(data["ready"],"False")
        self.assertEqual(data["replicas"]["state"],"mismatch")
        self.assertEqual([c["state"] for c in data["containers"]],["CrashLoopBackOff","ImagePullBackOff"])
        self.assertEqual(data["containers"][0]["previous"],"OOMKilled")
        self.assertEqual([e["signal"] for e in data["timeline"]],
                         ["Previous termination · OOMKilled","Ready · False","BackOff","BackOff"])
        self.assertEqual(data["timeline"][-1]["count"],3)
        self.assertEqual(history()["head_sha256"],data["audit"]["sha256"])

    def test_missing_event_permission(self):
        self.events.side_effect = PermissionError()
        self.container.update(state=dict(terminated=dict(reason="OOMKilled")),lastState={})
        data = self.inspect()
        self.assertEqual(data["events"],"unavailable")
        self.assertEqual(data["containers"][0]["state"],"OOMKilled")
        self.assertIsNone(data["containers"][0]["previous"])

    def test_stale_generation_unknown_readiness_and_duplicate_status(self):
        self.dep["status"]["observedGeneration"]=1
        self.pod["status"]["conditions"]=[]
        self.pod["status"]["containerStatuses"].append(self.container)
        data=self.inspect()
        self.assertEqual(data["ready"],"Unknown")
        self.assertEqual(data["replicas"]["state"],"generation unconfirmed")
        self.assertEqual(data["containers"][0]["state"],"unknown")

    def test_replaced_controller_and_partial_events(self):
        self.dep["metadata"]["uid"]="replacement"
        self.events.return_value["metadata"]={"continue":"private-token"}
        data=self.inspect()
        self.assertEqual(data["events"],"partial")
        self.assertEqual(data["replicas"]["state"],"unresolved")
        self.assertEqual(len(data["chain"]),2)
        self.assertEqual(sum(x["source"]=="event" for x in data["timeline"]),1)
        self.assertNotIn("private-token",str(data))

    def test_identity_and_access(self):
        url="/v1/inspect/live"
        for doc in (dict(resource=dict(REF,namespace="other")),dict(resource=REF,command="anything"),
                    dict(resource=RS),dict(resource=dict(name="api",kind="Pod",namespace=NS))):
            self.assertEqual(self.client.post(url,json=doc).status_code,422)
        self.assertEqual(self.client.post(url,json=dict(resource=REF),headers={"Authorization":"Bearer bad"}).status_code,401)
        self.collect.assert_not_called()
        self.assertEqual(self.client.post(url,json=dict(resource=dict(REF,uid="old"))).status_code,409)
        self.events.assert_not_called()

    def test_freshness(self):
        self.collect.return_value=(self.items,time.time()-61,time.time())
        self.assertEqual(self.client.post("/v1/inspect/live",json=dict(resource=REF)).status_code,503)

    def test_report_uses_single_capture_and_no_event_text(self):
        report = ("The pod is Ready. The pod is not Ready. "
                  "The pod container app is in CrashLoopBackOff. "
                  "The pod container app is in ImagePullBackOff. "
                  "The pod container app last terminated with OOMKilled. "
                  "The pod deployment has 2 available replicas. "
                  "The pod container missing last terminated with OOMKilled. "
                  "The database caused the outage.")
        with patch("live_evidence.collect",return_value=self.collect.return_value) as read:
            response = self.client.post("/v1/verify/live/report",json=dict(resource=REF,report=report))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual([r["verdict"] for r in response.json()["results"]],
                         ["CONTRADICTED","VERIFIED","VERIFIED","CONTRADICTED","VERIFIED",
                          "CONTRADICTED","INSUFFICIENT_TELEMETRY","NOT_VERIFIABLE"])
        read.assert_called_once()
        self.events.assert_not_called()

    def test_event_reader_uses_fixed_namespace_and_page_limit(self):
        from kubernetes_evidence import event_page
        from pathlib import Path
        path = str(Path.cwd()/"test")
        with patch("kubernetes_evidence.subprocess.run") as run:
            run.return_value.stdout = b'{"kind":"EventList","items":[]}'
            event_page(path,"reader",NS,path)
            self.assertEqual(run.call_args.args[0][-3:],["get","--raw","/api/v1/namespaces/demo/events?limit=500"])

    def test_export_preserves_zero_rate_hash(self):
        from incident_history import History
        from verification_audit import digest
        with patch("incident_signals.history", History()):
            self.collect.return_value = (self.items, time.time()-10, time.time()-9)
            self.inspect()
            self.collect.return_value = (self.items, time.time(), time.time())
            data = self.inspect()
        rate = data["containers"][0]["history"]["restarts_per_minute"]
        self.assertIs(type(rate), float)
        self.assertEqual(rate, 0.0)
        expected = data.pop("results")[0]["evidence_input_sha256"]
        data.pop("audit")
        self.assertEqual(digest(data), expected)
        data["containers"][0]["history"]["restarts_per_minute"] = 0
        self.assertNotEqual(digest(data), expected)
