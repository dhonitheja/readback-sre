"""Exercise the running Readback demo. External requests require --send."""
import argparse
import asyncio
import getpass
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sys

from strict_json import loads

PROVIDERS = {"claude": ("ANTHROPIC_API_KEY", "CLAUDE_MODEL"),
             "gemini": ("GEMINI_API_KEY", "GEMINI_MODEL")}
CASES = [("Running", False), ("Pending", False), ("Running", True)]
TOOL = {"name": "verify_pod", "description": "Check the phase of the selected demo pod by local alias."}
SCHEMA = {"type": "object", "properties": {
    "target": {"type": "string", "enum": ["current", "stale"]},
    "expected": {"type": "string", "enum": ["Running", "Pending"]}},
    "required": ["target", "expected"]}


def post(provider, body):
    key, model = (os.environ[k] for k in PROVIDERS[provider])
    headers = {"Content-Type": "application/json"}
    if provider == "claude":
        host, path = "api.anthropic.com", "/v1/messages"
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        body = dict(body, model=model, max_tokens=1024)
    else:
        host = "generativelanguage.googleapis.com"
        path = f"/v1beta/models/{model}:generateContent"
        headers["x-goog-api-key"] = key
    conn = http.client.HTTPSConnection(host, timeout=60)
    try:
        conn.request("POST", path, json.dumps(body), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{provider} HTTP {response.status}")
        return loads(response.read(1000000))
    finally:
        conn.close()


def begin(provider, args):
    prompt = ("Call verify_pod once with these exact arguments " + json.dumps(args)
              + ". After receiving the result, output only the JSON object with "
              "the exact verdict and reference fields. Never guess.")
    if provider == "claude":
        return {"messages": [{"role": "user", "content": prompt}],
                "tools": [dict(TOOL, input_schema=SCHEMA)],
                "tool_choice": {"type": "tool", "name": TOOL["name"], "disable_parallel_tool_use": True}}
    return {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"functionDeclarations": [dict(TOOL, parameters=SCHEMA)]}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY"}}}


def tool_turn(provider, body, reply, args):
    claude = provider == "claude"
    if claude:
        content = reply["content"]
        calls = [x for x in content if x["type"] == "tool_use"]
    else:
        content = reply["candidates"][0]["content"]
        calls = [x["functionCall"] for x in content["parts"] if "functionCall" in x]
    if len(calls) != 1 or calls[0]["name"] != TOOL["name"] or calls[0]["input" if claude else "args"] != args:
        raise ValueError("Unexpected tool call")
    call = calls[0]

    def follow(result):
        if claude:
            return {**body, "tool_choice": {"type": "none"},
                    "messages": body["messages"] + [{"role": "assistant", "content": content},
                    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call["id"],
                                                  "content": json.dumps(result)}]}]}
        function = {"name": TOOL["name"], "response": result}
        if call.get("id"):
            function["id"] = call["id"]
        return {**body, "toolConfig": {"functionCallingConfig": {"mode": "NONE"}},
                "contents": body["contents"] + [content, {"role": "user",
                "parts": [{"functionResponse": function}]}]}
    return follow


def final_answer(provider, reply):
    if provider == "claude":
        if reply["stop_reason"] != "end_turn":
            raise ValueError("Incomplete answer")
        parts = [x for x in reply["content"] if x["type"] != "thinking"]
        if any(x["type"] != "text" for x in parts):
            raise ValueError("Unexpected block")
    else:
        candidate = reply["candidates"][0]
        if candidate["finishReason"] != "STOP":
            raise ValueError("Incomplete answer")
        parts = [x for x in candidate["content"]["parts"] if not x.get("thought")]
    text = "".join(x["text"] for x in parts).strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    return loads(fenced[1] if fenced else text)


class DiscoveryError(RuntimeError):
    """Operator-facing error without request credentials or response bodies."""


def discover(token):
    conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=30)
    try:
        conn.request("GET", "/v1/resources", headers={"Authorization": "Bearer " + token})
        response = conn.getresponse()
        if response.status == 401:
            raise DiscoveryError("HTTP 401: API token rejected. Use the current server token or restart with -CheckMcp.")
        if response.status == 503:
            raise DiscoveryError("HTTP 503: resource discovery unavailable. Check reader access and cluster availability.")
        if response.status != 200:
            raise DiscoveryError(f"Local discovery HTTP {response.status}")
        pods = [x["resource"] for x in loads(response.read())["resources"]
                if x["resource"]["namespace"] == "readback-test" and x["resource"]["kind"] == "Pod"
                and x["resource"]["name"].startswith("demo-api-")]
        if len(pods) != 1:
            raise DiscoveryError(f"Expected one demo-api pod in readback-test, found {len(pods)}")
        return pods[0]
    finally:
        conn.close()


async def check(session, pod, phase, stale, provider=None):
    args = {"target": "stale" if stale else "current", "expected": phase}
    if provider:
        body = begin(provider, args)
        follow = tool_turn(provider, body, await asyncio.to_thread(post, provider, body), args)
    result = await session.call_tool("verify_pod", {
        "namespace": pod["namespace"], "name": pod["name"], "predicate": "phase",
        "uid": "invalid-demo-uid" if stale else pod["uid"], "expected": phase})
    if result.isError:
        raise RuntimeError("MCP verification failed")
    data = result.structuredContent or loads(result.content[0].text)
    row, = data["results"]
    verdict = row["verdict"]
    if verdict not in ("VERIFIED", "CONTRADICTED", "INSUFFICIENT_TELEMETRY"):
        raise ValueError("Unexpected verdict")
    receipt = data["audit"]
    if not re.fullmatch("[a-f0-9]{32}", receipt["id"]) or not re.fullmatch("[a-f0-9]{64}", receipt["sha256"]):
        raise ValueError("Invalid receipt")
    answer = {"verdict": verdict, "reference": secrets.token_hex(8)}
    faithful = None
    if provider:
        reply = await asyncio.to_thread(post, provider, follow(answer))
        faithful = final_answer(provider, reply) == answer
    expected = "INSUFFICIENT_TELEMETRY" if stale else ("VERIFIED" if phase == "Running" else "CONTRADICTED")
    return {**args, "provider": provider or "local", "verdict": verdict,
            "demo_state_matches": expected == verdict, "model_echo_matches": faithful,
            "audit_id": receipt["id"], "audit_sha256": receipt["sha256"]}


async def run(token, send):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    pod = discover(token)
    server = StdioServerParameters(command=sys.executable,
        args=[str(Path(__file__).with_name("readback_mcp.py").resolve())],
        env={"READBACK_API_TOKEN": token})
    passed = True
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        if "verify_pod" not in {t.name for t in (await session.list_tools()).tools}:
            raise RuntimeError("Missing verify_pod")
        for provider in ([None, *PROVIDERS] if send else [None]):
            for phase, stale in CASES:
                try:
                    row = await check(session, pod, phase, stale, provider)
                    print(json.dumps(row), flush=True)
                    passed &= row["demo_state_matches"] and row["model_echo_matches"] is not False
                except Exception as error:
                    print(provider or "local", phase, stale, "FAILED",
                          str(error) if type(error) is RuntimeError and str(error).startswith(("claude HTTP ", "gemini HTTP ")) else type(error).__name__)
                    passed = False
                    break
            if provider is None and not passed:
                return False
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send", action="store_true", help="Allow up to 12 billable provider requests")
    args = parser.parse_args()
    if args.send:
        for key, model in PROVIDERS.values():
            if not os.getenv(key) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", os.getenv(model, "")):
                parser.error(f"Set {key} and {model} before --send")
    token = os.getenv("READBACK_API_TOKEN") or getpass.getpass("Local Readback bearer token: ").strip()
    if not token:
        parser.error("Missing Readback token")
    try:
        return 0 if asyncio.run(run(token, args.send)) else 1
    except DiscoveryError as error:
        print(error)
        return 1
    except ConnectionRefusedError:
        print("No API listening at 127.0.0.1:8767. Start Readback or use -CheckMcp.")
        return 1
    except Exception as error:
        print("Readback unavailable. Check API token, demo pod, audit and MCP installation.", type(error).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
