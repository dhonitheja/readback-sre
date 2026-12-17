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
import time
import warnings

from strict_json import loads

PROVIDERS = {"claude": ("ANTHROPIC_API_KEY", "CLAUDE_MODEL"),
             "gemini": ("GEMINI_API_KEY", "GEMINI_MODEL")}
CASES = [("Running", False), ("Pending", False), ("Running", True)]
TOOL = {"name": "verify_pod", "description": "Check the phase of the selected demo pod by local alias."}
SCHEMA = {"type": "object", "properties": {
    "target": {"type": "string", "enum": ["current", "stale"]},
    "expected": {"type": "string", "enum": ["Running", "Pending"]}},
    "required": ["target", "expected"]}


DEFAULT_PAIR = {"openai": ("OPENAI_API_KEY", "OPENAI_MODEL", "gpt-4.1-mini"),
                "claude": ("ANTHROPIC_API_KEY", "CLAUDE_MODEL", "claude-haiku-5-5")}


class ProviderSetupError(Exception):
    """Safe local diagnostics. Never include user input."""


def read_provider_key(provider, variable):
    configured = os.getenv(variable)
    prefix = "sk-ant-" if provider == "claude" else "sk-"
    for attempt in range(3):
        if configured and attempt == 0:
            print(f"Using {variable} from this session.")
            key = configured.strip()
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass(f"{provider} API key (hidden, Enter cancels): ").strip()
            if not key:
                print(f"Empty {provider} key. Cancelled before sending.")
                return None
        if not key.isascii() or any(not 33 <= ord(c) <= 126 for c in key):
            print(f"{provider} key contains spaces or control characters. Paste only the key.")
        elif (key.startswith("sk-ant-") != (provider == "claude") or
              not key.startswith(prefix) or len(key) <= len(prefix)):
            print(f"Expected {provider} key prefix {prefix}. Check the provider and omit quotes.")
        else:
            return key
    raise ProviderSetupError(f"{provider} key format check failed after three attempts.")


def interactive_pair(selected=None):
    if not sys.stdin.isatty():
        raise ProviderSetupError("Use an interactive terminal for hidden input.")
    pair = {}
    for provider, (variable, model_var, default) in DEFAULT_PAIR.items():
        if selected and provider != selected:
            continue
        model = os.getenv(model_var) or default
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", model):
            raise ProviderSetupError(f"Invalid model setting. Check {model_var}.")
        key = read_provider_key(provider, variable)
        if key is None:
            return None
        pair[provider] = (key, model)
    print("Models:", ", ".join(model for _, model in pair.values()))
    print(f"Up to {2 * len(CASES) * len(pair)} billable requests. Shares demo aliases, phase claims, verdicts and random references.")
    while True:
        decision = input("Type SEND to proceed or Enter to cancel: ").strip()
        if decision == "SEND":
            return pair
        if decision.lower() in ("", "no", "n", "cancel", "quit", "stop"):
            print("Provider requests declined at confirmation.")
            return None
        print("Confirmation not recognized. Only uppercase SEND authorizes requests.")


def post(provider, body, credentials=None):
    key, model = credentials or tuple(os.environ[k] for k in PROVIDERS[provider])
    headers = {"Content-Type": "application/json"}
    if provider == "openai":
        host, path = "api.openai.com", "/v1/chat/completions"
        headers["Authorization"] = "Bearer " + key
        body = dict(body, model=model, max_completion_tokens=1024, store=False)
    elif provider == "claude":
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
    if provider == "openai":
        return {"messages": [{"role": "user", "content": prompt}],
                "tools": [{"type": "function", "function": dict(TOOL, strict=True,
                           parameters=dict(SCHEMA, additionalProperties=False))}],
                "tool_choice": {"type": "function", "function": {"name": TOOL["name"]}},
                "parallel_tool_calls": False}
    if provider == "claude":
        return {"messages": [{"role": "user", "content": prompt}],
                "tools": [dict(TOOL, input_schema=SCHEMA)],
                "tool_choice": {"type": "tool", "name": TOOL["name"], "disable_parallel_tool_use": True}}
    return {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"functionDeclarations": [dict(TOOL, parameters=SCHEMA)]}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY"}}}


class ResponseError(ValueError):
    """Fixed diagnostics only. Never interpolate raw provider content."""


def openai_message(reply, stage):
    choices = reply.get("choices") if isinstance(reply, dict) else None
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ResponseError(f"OpenAI {stage}: expected one choice")
    choice = choices[0]
    reason = choice.get("finish_reason")
    allowed = ("tool_calls", "stop") if stage == "tool" else ("stop",)
    if reason not in allowed:
        label = reason if reason in ("length", "content_filter", "tool_calls") else "unexpected"
        raise ResponseError(f"OpenAI {stage}: {label} finish reason")
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("refusal"):
        raise ResponseError(f"OpenAI {stage}: missing message or refusal")
    return message


def openai_json(raw, stage):
    try:
        return loads(raw)
    except (ValueError, TypeError, RecursionError):
        raise ResponseError(f"OpenAI {stage}: invalid JSON") from None


def tool_turn(provider, body, reply, args):
    if provider == "openai":
        message = openai_message(reply, "tool")
        calls = message.get("tool_calls")
        if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
            raise ResponseError("OpenAI tool: expected exactly one call")
        call = calls[0]
        function = call.get("function")
        if (call.get("type") != "function" or not isinstance(function, dict)
                or function.get("name") != TOOL["name"] or not isinstance(call.get("id"), str)
                or not call["id"].strip()):
            raise ResponseError("OpenAI tool: invalid function name, type or call ID")
        raw = function.get("arguments")
        if openai_json(raw, "arguments") != args:
            raise ResponseError("OpenAI tool: arguments differ from requested claim")
        clean_call = {"id": call["id"], "type": "function",
                      "function": {"name": TOOL["name"], "arguments": raw}}

        def finish(result):
            schema = {"type": "object", "additionalProperties": False,
                      "properties": {"verdict": {"type": "string"}, "reference": {"type": "string"}},
                      "required": ["verdict", "reference"]}
            return {"response_format": {"type": "json_schema", "json_schema": {
                        "name": "readback_result", "strict": True, "schema": schema}},
                    "messages": body["messages"] + [
                        {"role": "assistant", "tool_calls": [clean_call], "content": None},
                        {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)}]}
        return finish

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
    if provider == "openai":
        message = openai_message(reply, "answer")
        if message.get("tool_calls"):
            raise ResponseError("OpenAI answer: unexpected extra tool call")
        return openai_json(message.get("content"), "answer")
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


async def check(session, pod, phase, stale, provider=None, credentials=None):
    started = time.monotonic()
    tokens = []

    async def exchange(payload):
        params = (credentials,) if credentials else ()
        reply = await asyncio.to_thread(post, provider, payload, *params)
        usage = reply.get("usage", reply.get("usageMetadata", {}))
        total = usage.get("total_tokens", usage.get("totalTokenCount"))
        if provider == "claude" and "input_tokens" in usage and "output_tokens" in usage:
            total = sum(usage.get(k, 0) for k in ("input_tokens", "output_tokens",
                        "cache_creation_input_tokens", "cache_read_input_tokens"))
        tokens.append(total)
        return reply
    args = {"target": "stale" if stale else "current", "expected": phase}
    if provider:
        body = begin(provider, args)
        follow = tool_turn(provider, body, await exchange(body), args)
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
        reply = await exchange(follow(answer))
        faithful = final_answer(provider, reply) == answer
    expected = "INSUFFICIENT_TELEMETRY" if stale else ("VERIFIED" if phase == "Running" else "CONTRADICTED")
    return {**args, "elapsed_ms": round((time.monotonic()-started)*1000, 1),
            "tokens": sum(tokens) if tokens and all(type(n) is int for n in tokens) else None,
            "provider": provider or "local", "verdict": verdict,
            "demo_state_matches": expected == verdict, "model_echo_matches": faithful,
            "audit_id": receipt["id"], "audit_sha256": receipt["sha256"]}


async def run(token, send, interactive=False, selected=None):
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
        pair = {}
        providers = [selected] if selected else (DEFAULT_PAIR if interactive else PROVIDERS)
        for provider in ([None, *providers] if send else [None]):
            if provider and interactive and not pair:
                print("Local MCP checks: 3/3 passed")
                try:
                    pair = interactive_pair(selected)
                except ProviderSetupError as error:
                    print(error, "No provider requests sent.")
                    return False
                except (EOFError, getpass.GetPassWarning, OSError):
                    print("Private input unavailable. Run in an interactive terminal. No provider requests sent.")
                    return False
                if pair is None:
                    print("No provider requests sent.")
                    return None
            matches = attempted = 0
            for phase, stale in CASES:
                try:
                    attempted += 1
                    row = await check(session, pod, phase, stale, provider, pair.get(provider))
                    matches += row["model_echo_matches"] is True
                    print(json.dumps(row), flush=True)
                    passed &= row["demo_state_matches"] and row["model_echo_matches"] is not False
                except Exception as error:
                    print(provider or "local", phase, stale, "FAILED",
                          str(error) if isinstance(error, ResponseError) or (type(error) is RuntimeError and str(error).startswith(("openai HTTP ", "claude HTTP ", "gemini HTTP "))) else type(error).__name__)
                    passed = False
                    break
            if provider:
                print(f"{provider} exact verdict and reference matches: {matches}/{attempted} attempted, {len(CASES)-attempted} skipped")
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
