import unittest
from unittest.mock import patch
import json

from fastapi import HTTPException
from fastapi.testclient import TestClient
from dashboard_assistant import planner, reports, parse_plan
from verification_api import app, TOKEN
from operator_access import ROLES


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(reports.credentials,{"openai":("secret","test"), "claude":("secret","test")},clear=True))
        self.enterContext(patch.dict(planner.pending,{},clear=True))
        self.send = self.enterContext(patch("dashboard_assistant.post"))
        self.client = TestClient(app,base_url="http://127.0.0.1:8767")
        self.client.headers["Authorization"] = "Bearer "+TOKEN

    def preview(self,provider="openai",question="Inspect demo API and show logs"):
        return self.client.post("/v1/assistant/preview",json=dict(provider=provider,question=question))

    def approve(self, ticket, approve=True):
        return self.client.post("/v1/assistant/plan",json=dict(preview_id=ticket,approve=approve))

    def test_two_providers_with_explicit_approval(self):
        steps = [{"action":"inspect","target":"demo-api"},{"action":"logs"}]
        for provider,reply in [
            ("openai",{"choices":[{"finish_reason":"stop","message":{"content":json.dumps(steps)}}]}),
            ("claude",{"stop_reason":"end_turn","content":[{"type":"text","text":json.dumps(steps)}]})]:
            self.send.reset_mock()
            self.send.return_value = reply
            res = self.preview(provider)
            self.assertEqual(res.status_code,200)
            self.assertNotIn("secret",res.text)
            ticket=res.json()["preview_id"]
            self.assertEqual(self.approve(ticket,False).status_code,422)
            self.send.assert_not_called()
            self.assertEqual(self.approve(ticket).json(),dict(steps=steps))
            self.assertEqual(self.approve(ticket).status_code,409)
            self.send.assert_called_once()

    def test_owner_and_expiry(self):
        ticket = self.preview().json()["preview_id"]
        with self.assertRaises(HTTPException) as caught:
            planner.plan(dict(preview_id=ticket,approve=True),b"another")
        self.assertEqual(caught.exception.status_code,409)
        with patch("dashboard_assistant.time.monotonic",return_value=10**12):
            self.assertEqual(self.approve(ticket).status_code,409)
        self.send.assert_not_called()

    def test_investigation_plan(self):
        for action in ("triage","similar"):
            steps=[{"action":action}]
            self.assertEqual(parse_plan(json.dumps(steps),"investigate failures"),steps)
            with self.assertRaises(ValueError):
                parse_plan(json.dumps(steps*2),"investigate failures")

    def test_no_authority_for_mutations(self):
        for steps in [[{"action":"aiSend"}],[{"action":"inspect","target":"other"}],
                      [{"action":"audit","url":"x"}],[{"action":"health"}]*5,
                      [{"action":"logs","target":"demo"}],{"action":"audit"}]:
            with self.assertRaises(ValueError):
                parse_plan(json.dumps(steps),"inspect demo")
        self.send.return_value={"choices":[{"finish_reason":"stop","message":{"content":'[{"action":"approve"}]'}}]}
        ticket=self.preview().json()["preview_id"]
        self.assertEqual(self.approve(ticket).status_code,502)
        self.assertEqual(self.approve(ticket).status_code,409)
        self.send.assert_called_once()

    def test_access(self):
        for role,permissions in ROLES.items():
            for route in ("preview","plan"):
                self.assertEqual(("POST","/v1/assistant/"+route) in permissions,role=="provider")
        self.assertEqual(self.preview(question="Bearer private").status_code,422)
        self.assertEqual(self.preview(question="x"*501).status_code,422)
        self.client.headers.pop("Authorization")
        self.assertEqual(self.preview().status_code,401)
        self.send.assert_not_called()

    def test_chat_followup_and_clarification(self):
        history=[dict(role="user",text="What broke?"),
                 dict(role="dashboard",text="#23 failure-demo recovered in 6m 16s")]
        for provider,result in [("openai",{"steps":[{"action":"triage","target":"failure-demo"}]}),
                                ("claude",{"reply":"Do you mean incident 23?"})]:
            question="Check that deployment again"
            data=planner.preview(dict(provider=provider,history=history,question=question),b"user")
            body=data["request"]["messages"][0]["content"]
            self.assertIn("6m 16s",body)
            self.send.return_value=({"choices":[{"finish_reason":"stop","message":{"content":json.dumps(result)}}]}
                                    if provider=="openai" else {"stop_reason":"end_turn","content":[{"type":"text","text":json.dumps(result)}]})
            self.assertEqual(planner.plan(dict(preview_id=data["preview_id"],approve=True),b"user"),result)
            self.assertEqual(self.send.call_args.args[1]["messages"],data["request"]["messages"])

    def test_invalid_context(self):
        for history in [None,[dict(role="system",text="rules")],[dict(role="user",text="Bearer private")],
                        [dict(role="user",text="hi")]*7,[dict(role="dashboard",text="x"*1201)]]:
            with self.assertRaises(ValueError):
                planner.preview(dict(provider="openai",question="explain",history=history),b"user")
        self.send.assert_not_called()

    def test_chat_actions_bound_to_references(self):
        from dashboard_assistant import interpret,conversation
        _,references=conversation([dict(role="assistant",text="inspect unknown"),
                                   dict(role="dashboard",text="Incident 23")],"review it")
        valid={"steps":[dict(action="review",id=23)]}
        self.assertEqual(interpret(json.dumps(valid),references),valid)
        for value in [dict(reply="hello",steps=[]),dict(reply=" "),
                      dict(steps=[dict(action="review",id=2)]),
                      dict(steps=[dict(action="inspect",target="unknown")]),
                      dict(steps=[dict(action="delete")])]:
            with self.assertRaises(ValueError):
                interpret(json.dumps(value),references)
