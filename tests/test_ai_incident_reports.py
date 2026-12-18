import os
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from verification_api import app, TOKEN
from verification_console import history
from ai_incident_reports import reports, RESTARTS

POD = dict(namespace="private-ns", kind="Pod", name="private-name", uid="private-uid")
DRAFT = ("The pod is Running. The pod has 5 restarts. The database caused the outage. "
         "The pod container app logs contain timeout in the last 300 seconds.")


class AIReportTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(temp)/"audit.db"
        config = {"READBACK_LIVE_"+k:"private-ns" for k in ("KUBECTL","CONTEXT","KUBECONFIG","NAMESPACE")}
        self.enterContext(patch.dict(os.environ,config,READBACK_AUDIT_PATH=str(self.db)))
        self.enterContext(patch.dict(reports.credentials, {"openai":("key-secret","model-a"),
                                                            "claude":("key-secret","model-b")},clear=True))
        self.enterContext(patch.dict(reports.pending,{},clear=True))
        self.client=TestClient(app,base_url="http://127.0.0.1:8767")
        self.headers={"Authorization":"Bearer "+TOKEN}
        self.doc=dict(provider="openai",resource=POD,container="private-container")
        self.pod={"kind":"Pod","metadata":dict(POD),"spec":{"containers":[{"name":"private-container"}]},
                  "status":{"phase":"Running","containerStatuses":[{"name":"private-container","restartCount":0}]}}
        self.collect=self.enterContext(patch("live_evidence.collect",side_effect=lambda *a,**kw:([self.pod],time.time(),time.time())))
        self.metric=self.enterContext(patch("live_report_verifier.report_sample",
                                            return_value={"observed":0,"sample_unix":time.time()}))
        self.logs=self.enterContext(patch("live_report_verifier.verify_log_claim",return_value={
            "capture":{},"results":[{"evidence_input_sha256":"a"*64,"verdict":"VERIFIED"}]}))
        self.post=self.enterContext(patch("ai_incident_reports.post",return_value={
            "choices":[{"finish_reason":"stop","message":{"content":DRAFT}}]}))

    def preview(self):
        res=self.client.post("/v1/ai/preview",json=self.doc,headers=self.headers)
        self.assertEqual(res.status_code,200,res.text)
        return res.json()

    def generate(self,ticket,**extra):
        return self.client.post("/v1/ai/generate",json={"preview_id":ticket,"approve":True,**extra},headers=self.headers)

    def test_preview_redacted_and_independent(self):
        data=self.preview()
        self.post.assert_not_called()
        for sensitive in (*POD.values(),"private-container","key-secret","a"*64):
            self.assertNotIn(sensitive,str(data["request"]))
        self.pod["status"]["phase"]="Pending"
        response=self.generate(data["preview_id"])
        self.assertEqual(response.status_code,200,response.text)
        doc=response.json()
        self.assertEqual(doc["original_report"],DRAFT)
        self.assertEqual([r["verdict"] for r in doc["results"]],
                         ["CONTRADICTED","CONTRADICTED","NOT_VERIFIABLE","VERIFIED"])
        self.assertIn("Pending",doc["corrected_report"])
        self.assertNotIn("database",doc["corrected_report"])
        self.assertEqual(self.collect.call_count,2)
        self.assertEqual(self.logs.call_count,2)
        self.assertEqual(history()["head_sha256"],doc["audit"]["sha256"])
        self.assertNotIn(b"database",self.db.read_bytes())
        self.assertEqual(self.generate(data["preview_id"]).status_code,409)
        self.post.assert_called_once()

    def test_approval_and_binding(self):
        ticket=self.preview()["preview_id"]
        self.assertEqual(self.generate(ticket,approve=1).status_code,422)
        self.assertEqual(self.generate(ticket,resource=POD).status_code,422)
        self.assertEqual(self.generate("other").status_code,409)
        ticket2=self.preview()["preview_id"]
        self.assertEqual(self.generate(ticket).status_code,409)
        with patch("ai_incident_reports.time.monotonic",return_value=time.monotonic()+61):
            self.assertEqual(self.generate(ticket2).status_code,409)
        self.post.assert_not_called()

    def test_disabled_unauthorized_and_wrong_namespace(self):
        url="/v1/ai/preview"
        self.assertEqual(self.client.post(url,json=self.doc).status_code,401)
        self.assertEqual(self.client.post(url,json=dict(self.doc,resource=dict(POD,namespace="other")),
                                          headers=self.headers).status_code,422)
        reports.credentials.clear()
        self.assertEqual(self.client.post(url,json=self.doc,headers=self.headers).status_code,409)
        self.collect.assert_not_called()

    def test_claude_cannot_select_another_container_or_window(self):
        self.doc["provider"]="claude"
        draft=("The pod container other logs contain timeout in the last 300 seconds. "
               "The pod container app logs contain timeout in the last 600 seconds. "
               f"The pod container app metric {RESTARTS} is 0 count latest.")
        self.post.return_value={"stop_reason":"end_turn","content":[{"type":"text","text":draft}]}
        doc=self.generate(self.preview()["preview_id"]).json()
        self.assertEqual([r["verdict"] for r in doc["results"]],["NOT_VERIFIABLE","NOT_VERIFIABLE","VERIFIED"])
        self.assertEqual(self.logs.call_count,1)
        self.assertEqual(self.metric.call_count,2)
        self.assertEqual(self.metric.call_args.args[1],"private-container")

    def test_stale_uid_before_generation(self):
        self.pod["metadata"]["uid"]="new"
        res=self.client.post("/v1/ai/preview",json=self.doc,headers=self.headers)
        self.assertEqual(res.status_code,409)
        self.post.assert_not_called()

    def test_failed_request_consumes_preview(self):
        ticket=self.preview()["preview_id"]
        self.post.side_effect=RuntimeError("private-key")
        res=self.generate(ticket)
        self.assertEqual(res.status_code,502)
        self.assertNotIn("private-key",res.text)
        self.assertEqual(self.generate(ticket).status_code,409)
        self.post.assert_called_once()

    def test_preview_matches_wire_body(self):
        import json
        import paired_mcp
        for provider in ("openai", "claude"):
            self.doc["provider"] = provider
            preview = self.preview()
            if provider == "claude":
                self.post.return_value={"stop_reason":"end_turn","content":[{"type":"text","text":DRAFT}]}
            self.assertEqual(self.generate(preview["preview_id"]).status_code,200)
            with patch("paired_mcp.http.client.HTTPSConnection") as connection:
                response = connection.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = b"{}"
                paired_mcp.post(*self.post.call_args.args)
                raw = connection.return_value.request.call_args.args[2]
                self.assertEqual(json.loads(raw), preview["request"])

    def test_changed_uid_after_preview(self):
        ticket=self.preview()["preview_id"]
        self.pod["metadata"]["uid"]="replaced"
        result=self.generate(ticket).json()
        self.assertEqual(result["results"][0]["verdict"],"INSUFFICIENT_TELEMETRY")
        self.assertNotIn("Observed phase",result["corrected_report"])
        self.assertEqual(self.logs.call_count,1)

    def test_disabled_external_claim_on_real_named_container(self):
        self.post.return_value["choices"][0]["message"]["content"]=(
            "The pod is Running. The pod container private-container logs contain error in the last 600 seconds.")
        data=self.generate(self.preview()["preview_id"]).json()
        self.assertEqual(data["results"][1]["reason"],"outside_approved_scope")
        self.assertEqual(data["results"][1]["verdict"],"NOT_VERIFIABLE")
        self.logs.assert_called_once()

    def test_claude_only_verifies_final_text(self):
        self.doc["provider"] = "claude"
        self.post.return_value = {"stop_reason":"end_turn", "content":[
            {"type":"thinking", "thinking":"private-marker"},
            {"type":"redacted_thinking", "data":"private-marker"},
            {"type":"text", "text":"The pod is Running."},
            {"type":"text", "text":"The pod has 5 restarts."}]}
        res = self.generate(self.preview()["preview_id"])
        self.assertEqual(res.status_code, 200, res.text)
        self.assertNotIn("private-marker", res.text)
        self.assertNotIn(b"private-marker", self.db.read_bytes())
        self.assertEqual(res.json()["original_report"], "The pod is Running.\nThe pod has 5 restarts.")
        self.assertEqual([r["verdict"] for r in res.json()["results"]], ["VERIFIED","CONTRADICTED"])

    def test_claude_incomplete_or_unsupported_draft(self):
        self.doc["provider"] = "claude"
        partial = {"type":"text","text":"private-marker"}
        for reason, blocks, detail in [
            ("max_tokens",[partial],"token limit"),
            ("refusal",[partial],"declined"),
            ("tool_use",[partial],"did not finish"),
            ("end_turn",[partial,{"type":"tool_use"}],"Unexpected"),
            ("end_turn",[{"type":"thinking"}],"no report text"),
            ("end_turn",[None],"Invalid"),
            ("end_turn",{},"Invalid")]:
            with self.subTest(reason=reason, detail=detail):
                self.post.return_value = {"stop_reason":reason, "content":blocks}
                ticket = self.preview()["preview_id"]
                res = self.generate(ticket)
                self.assertEqual(res.status_code, 502)
                self.assertIn(detail, res.text)
                self.assertNotIn("private-marker", res.text)
                self.assertEqual(self.generate(ticket).status_code, 409)
        self.assertFalse(self.db.exists())

    def test_safe_provider_diagnostics(self):
        for error, message in [(TimeoutError,"timed out"), (ConnectionError,"connection failed"),
                               (ValueError,"JSON")]:
            self.post.side_effect = error("private-marker")
            res = self.generate(self.preview()["preview_id"])
            self.assertEqual(res.status_code, 502)
            self.assertIn(message, res.text)
            self.assertNotIn("private-marker", res.text)
        self.assertEqual(self.post.call_count, 3)

    def test_report_categories_and_paraphrases(self):
        self.post.return_value["choices"][0]["message"]["content"] = (
            "The pod is currently in the Running phase. The pod's restart count is five. "
            "The pod has no restarts. The database caused the outage. "
            "The log check for timeout results are unavailable, so log evidence is not assessed. "
            "No timeout information is available in the pod container app logs. "
            "The report is limited by unavailable timeout log data. "
            "The pod might be Running. The pod is not Running.")
        result = self.generate(self.preview()["preview_id"]).json()
        self.assertEqual([r["category"] for r in result["results"]],
                         ["supported","contradiction","supported","unsupported_cause",
                          "caveat","caveat","caveat","unclassified","unclassified"])
        self.assertTrue(all(r["verdict"]=="NOT_VERIFIABLE" for r in result["results"][3:]))
        self.assertIn("Needs review: 4, 8, 9",result["corrected_report"])
        self.logs.assert_called_once()

    def test_evidence_gap_is_distinct_from_caveat(self):
        self.logs.return_value["results"][0]["verdict"]="INSUFFICIENT_TELEMETRY"
        self.post.return_value["choices"][0]["message"]["content"] = (
            "The pod has a restart count of zero. "
            "The pod container app logs contain timeout in the last 300 seconds. "
            "Timeout log data is unavailable. Root cause is not established.")
        result = self.generate(self.preview()["preview_id"]).json()
        self.assertEqual([r["category"] for r in result["results"]],
                         ["supported","evidence_gap","caveat","caveat"])
        self.assertEqual(result["results"][1]["verdict"],"INSUFFICIENT_TELEMETRY")

    def test_live_provider_caveat_variants(self):
        facts = ("The pod is Running.\nThe pod has 0 restarts.\n"
                 f"The pod container app metric {RESTARTS} is 0 count latest.\n")
        for name, ending, count in [
            ("openai", "No timeout information is available in the app container logs.\n"
                       "The report is limited due to unavailable timeout status.", 2),
            ("claude", "The log check for timeout results were unavailable, "
                       "so log evidence cannot be assessed.", 1),
            ("claude", "The timeout log check is inconclusive.", 1)]:
            with self.subTest(provider=name, ending=ending):
                self.doc["provider"] = name
                draft = facts + ending
                self.post.return_value = (
                    {"choices":[{"finish_reason":"stop","message":{"content":draft}}]}
                    if name == "openai" else
                    {"stop_reason":"end_turn","content":[{"type":"text","text":draft}]})
                result = self.generate(self.preview()["preview_id"]).json()
                rows = result["results"]
                self.assertEqual([r["category"] for r in rows], ["supported"]*3 + ["caveat"]*count)
                self.assertTrue(all(r["verdict"] == "NOT_VERIFIABLE" for r in rows[3:]))
                self.assertNotIn("Unsupported causal wording", result["corrected_report"])
                self.assertEqual(rows[-1]["text"], ending.splitlines()[-1])

    def test_limitation_cannot_hide_incident_cause_or_prove_absence(self):
        self.post.return_value["choices"][0]["message"]["content"] = (
            "The outage was due to unavailable timeout status. "
            "The report is limited due to unavailable timeout status and the database caused the outage. "
            "No timeouts occurred.")
        rows = self.generate(self.preview()["preview_id"]).json()["results"]
        self.assertEqual([r["category"] for r in rows],
                         ["unsupported_cause","caveat","unsupported_cause","unclassified"])
        self.assertTrue(all(r["verdict"] == "NOT_VERIFIABLE" for r in rows))
