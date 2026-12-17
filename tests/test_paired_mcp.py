import unittest
import json
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
import paired_mcp as runner


def scripted(provider, body):
    raw = json.dumps(body)
    for local in ("private-pod", "private-uid", "private-token", "a"*32):
        if local in raw:
            raise AssertionError("Private data leaked")
    if provider == "claude":
        if len(body["messages"]) == 1:
            args = json.loads(body["messages"][0]["content"].split("arguments ")[1].split(". After")[0])
            return {"content": [{"type": "tool_use", "id": "abc", "name": "verify_pod", "input": args}]}
        result = body["messages"][-1]["content"][0]["content"]
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": result}]}
    if len(body["contents"]) == 1:
        args = json.loads(body["contents"][0]["parts"][0]["text"].split("arguments ")[1].split(". After")[0])
        part = {"functionCall": {"id": "xyz", "name": "verify_pod", "args": args}, "thoughtSignature": "sig"}
        return {"candidates": [{"content": {"role": "model", "parts": [part]}}]}
    if body["contents"][1]["parts"][0]["thoughtSignature"] != "sig":
        raise AssertionError()
    result = body["contents"][-1]["parts"][0]["functionResponse"]["response"]
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(result)}]}}]}


class PairedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pod = dict(namespace="demo", name="private-pod", uid="private-uid")
        self.session = AsyncMock()
        self.session.call_tool.return_value = SimpleNamespace(isError=False, structuredContent={
            "results": [{"verdict": "VERIFIED"}], "audit": {"id": "a"*32, "sha256": "b"*64}})

    async def test_both(self):
        for provider in runner.PROVIDERS:
            with patch("paired_mcp.post", side_effect=scripted) as post:
                row = await runner.check(self.session, self.pod, "Running", False, provider)
                self.assertTrue(row["model_echo_matches"])
                self.assertEqual(post.call_count, 2)

    async def test_changed_arguments(self):
        with patch("paired_mcp.post", return_value={"content": [
                {"type": "tool_use", "name": "verify_pod", "input": {"target": "another"}}]}):
            with self.assertRaises(ValueError):
                await runner.check(self.session, self.pod, "Running", False, "claude")
        self.session.call_tool.assert_not_called()

    async def test_fabricated_reference(self):
        def fake(provider, body):
            if len(body["messages"]) == 1:
                return scripted(provider, body)
            return {"stop_reason": "end_turn", "content": [{"type": "text", "text": '{"verdict":"VERIFIED"}'}]}
        with patch("paired_mcp.post", side_effect=fake):
            row = await runner.check(self.session, self.pod, "Running", False, "claude")
            self.assertFalse(row["model_echo_matches"])

    async def test_default_local(self):
        with patch("paired_mcp.post") as post:
            row = await runner.check(self.session, self.pod, "Running", True)
            self.assertFalse(row["demo_state_matches"])
            post.assert_not_called()

    def test_discovery_diagnostics(self):
        for status, message in [(401, "token rejected"), (503, "discovery unavailable")]:
            with patch("paired_mcp.http.client.HTTPConnection") as connection:
                connection.return_value.getresponse.return_value.status = status
                with self.assertRaisesRegex(runner.DiscoveryError, message) as raised:
                    runner.discover("private-token")
                self.assertNotIn("private-token", str(raised.exception))
                connection.return_value.close.assert_called_once()
