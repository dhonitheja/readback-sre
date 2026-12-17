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


def openai_turn(provider, body, credentials=None):
    if len(body["messages"]) == 1:
        args = body["messages"][0]["content"].split("arguments ")[1].split(". After")[0]
        message = {"tool_calls": [{"id": "test", "type": "function",
                   "function": {"name": "verify_pod", "arguments": args}}]}
        reason = "tool_calls"
    else:
        if body["messages"][-1]["tool_call_id"] != "test":
            raise AssertionError()
        message = {"content": body["messages"][-1]["content"]}
        reason = "stop"
    return {"usage": {"total_tokens": 20}, "choices": [{"message": message, "finish_reason": reason}]}


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def test_cancel_and_swapped(self):
        with patch.dict(runner.os.environ, {}, clear=True), patch("paired_mcp.sys.stdin.isatty", return_value=True), \
                patch("paired_mcp.getpass.getpass", side_effect=["sk-ant-test", "sk-test", "sk-ant-test"]), \
                patch("builtins.input", return_value="no"), patch("paired_mcp.post") as send:
            self.assertIsNone(runner.interactive_pair())
            send.assert_not_called()

    def test_no_redirected_key_entry(self):
        with patch("paired_mcp.sys.stdin.isatty", return_value=False), patch("paired_mcp.getpass.getpass") as prompt:
            with self.assertRaises(runner.ProviderSetupError):
                runner.interactive_pair()
            prompt.assert_not_called()

    def test_retry_only_bad_key_and_confirmation(self):
        with patch.dict(runner.os.environ, {}, clear=True), patch("paired_mcp.sys.stdin.isatty", return_value=True), \
                patch("paired_mcp.getpass.getpass", side_effect=["sk-test", "sk-wrong", "sk-ant-demo"]) as prompt, \
                patch("builtins.input", side_effect=["send", "SEND"]) as confirm:
            pair = runner.interactive_pair()
            self.assertEqual(pair["claude"][0], "sk-ant-demo")
            self.assertEqual(prompt.call_count, 3)
            self.assertEqual(confirm.call_count, 2)

    def test_invalid_key_is_redacted(self):
        with patch.dict(runner.os.environ, {}, clear=True), patch("builtins.print") as output, \
                patch("paired_mcp.getpass.getpass", return_value="private-value"):
            with self.assertRaises(runner.ProviderSetupError):
                runner.read_provider_key("openai", "OPENAI_API_KEY")
            self.assertNotIn("private-value", str(output.call_args_list))

    def test_empty_key_cancels(self):
        with patch.dict(runner.os.environ, {}, clear=True), patch("paired_mcp.getpass.getpass", return_value=""):
            self.assertIsNone(runner.read_provider_key("openai", "OPENAI_API_KEY"))

    def test_openai_changed_args(self):
        body = runner.begin("openai", {"target":"current","expected":"Running"})
        reply = openai_turn("openai", body)
        with self.assertRaises(ValueError):
            runner.tool_turn("openai", body, reply, {"target":"current","expected":"Pending"})

    async def test_openai_result_and_usage(self):
        session = AsyncMock()
        session.call_tool.return_value = SimpleNamespace(isError=False, structuredContent={
            "results": [{"verdict":"VERIFIED"}], "audit":{"id":"a"*32,"sha256":"b"*64}})
        with patch("paired_mcp.post", side_effect=openai_turn) as post:
            row = await runner.check(session, dict(namespace="demo", name="private-pod", uid="secret-uid"),
                                     "Running", False, "openai", ("sk-test", "test-model"))
        self.assertTrue(row["model_echo_matches"])
        self.assertEqual(row["tokens"], 40)
        for call in post.call_args_list:
            raw = json.dumps(call.args[1])
            for value in ("private-pod", "secret-uid", "sk-test", "b"*64):
                self.assertNotIn(value, raw)

    def test_openai_stop_with_exact_call(self):
        args = {"target": "current", "expected": "Running"}
        body = runner.begin("openai", args)
        reply = openai_turn("openai", body)
        choice = reply["choices"][0]
        choice["finish_reason"] = "stop"
        follow = runner.tool_turn("openai", body, reply, args)
        final = follow({"verdict": "VERIFIED", "reference": "sample"})
        self.assertTrue(final["response_format"]["json_schema"]["strict"])
        self.assertNotIn("tools", final)
        choice["message"]["tool_calls"] = []
        with self.assertRaisesRegex(runner.ResponseError, "exactly one"):
            runner.tool_turn("openai", body, reply, args)

    def test_openai_truncated_and_malformed(self):
        args = {"target": "current", "expected": "Running"}
        body = runner.begin("openai", args)
        reply = openai_turn("openai", body)
        choice = reply["choices"][0]
        choice["finish_reason"] = "length"
        with self.assertRaisesRegex(runner.ResponseError, "length"):
            runner.tool_turn("openai", body, reply, args)
        choice["finish_reason"] = "stop"
        choice["message"]["tool_calls"][0]["function"]["arguments"] = "private"
        with self.assertRaisesRegex(runner.ResponseError, "arguments: invalid JSON") as err:
            runner.tool_turn("openai", body, reply, args)
        self.assertNotIn("private", str(err.exception))

    def test_only_openai_key(self):
        with patch.dict(runner.os.environ, {}, clear=True), patch("paired_mcp.sys.stdin.isatty", return_value=True), \
                patch("paired_mcp.getpass.getpass", return_value="sk-test") as prompt, \
                patch("builtins.input", return_value="SEND"):
            self.assertEqual(list(runner.interactive_pair("openai")), ["openai"])
            prompt.assert_called_once()
