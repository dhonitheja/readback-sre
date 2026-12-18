"""Review a restricted snapshot, request one AI draft, then verify it independently."""
import http.client
import json
import os
import re
import secrets
import threading
import time

from fastapi import HTTPException
from live_evidence import verify_live_named
from live_report_verifier import RESTARTS, read_external, verify_report
from paired_mcp import DEFAULT_PAIR, post, read_provider_key, ProviderSetupError
from resource_identity import identity
from verification_audit import digest, record_result

PROMPT = """Write a concise incident report based only on the observations below.
Return plain text, one assertion per line. Do not invent missing values, infer readiness,
claim a root cause, infer absence from missing logs, or recommend actions.
Use these exact sentence forms with the actual values. Omit unavailable observations.
The pod is PHASE.
The pod has N restarts.
The pod container app metric kube_pod_container_status_restarts_total is N count latest.
The pod container app logs contain timeout in the last 300 seconds.
Use the log sentence only if timeout_matched is true. Keep the name app as an alias.
If timeout_matched is null, finish with exactly: The timeout log check is inconclusive.
Otherwise finish with exactly: Root cause is not established.
Do not add other limitation sentences or claim logs are unavailable.
Observations: """


def snapshot(resource, container):
    # The comparison targets are probes. Only observed values enter the prompt.
    claims = [dict(source="kubernetes", resource=resource, predicate=p, expected=v)
              for p, v in (("phase", "Running"), ("pod_restart_count", 0))]
    data = verify_live_named(claims, include_observed=True, container_refs=[resource])
    counts = data["container_state"].get(resource["name"], {})
    if container not in counts:
        raise HTTPException(409, "Pod or container changed. Reload resources.")
    phase, count = (row.get("observed") for row in data["results"])
    if phase is None and count is None:
        raise HTTPException(409, "No current pod observations available.")
    base = dict(resource=resource, container=container)
    metric = read_external(dict(base, source="metrics", predicate=RESTARTS, timestamp=None))
    log = read_external(dict(base, source="logs", predicate="timeout", since_seconds=300))
    values = {"phase": phase, "regular_container_restart_total": count,
              "app_latest_prometheus_restarts": metric.get("observed"),
              "timeout_matched": True if "observed" in log else None}
    if time.time() - metric.get("sample_unix", 0) > 60:
        values["app_latest_prometheus_restarts"] = None
    return values, data["capture"]


class DraftError(ValueError):
    """Only fixed local messages may be shown to the operator."""


def claude_text(reply):
    reason = reply.get("stop_reason")
    if reason == "max_tokens":
        raise DraftError("Claude reached the output token limit. Partial draft discarded")
    if reason == "refusal":
        raise DraftError("Claude declined to generate the report")
    if reason != "end_turn":
        raise DraftError("Claude did not finish the report")
    blocks = reply["content"]
    if not isinstance(blocks, list):
        raise DraftError("Invalid Claude content format")
    parts = []
    for block in blocks:
        kind = block["type"]
        if kind in ("thinking", "redacted_thinking"):
            continue
        if kind != "text" or not isinstance(block.get("text"), str):
            raise DraftError("Unexpected Claude content block. Draft discarded")
        parts.append(block["text"])
    return "\n".join(parts)


def draft_text(provider, reply):
    if provider == "openai":
        choice, = reply["choices"]
        message = choice["message"]
        if choice["finish_reason"] != "stop" or message.get("refusal") or message.get("tool_calls"):
            raise ValueError()
        text = message["content"]
    else:
        text = claude_text(reply)
    if not isinstance(text, str) or not text.strip():
        raise DraftError("Provider returned no report text")
    if len(text) > 12000:
        raise DraftError("Draft exceeds the 12000 character limit")
    text.encode("utf-8")
    return text.strip()


class AIReports:
    def __init__(self):
        self.credentials = {}
        self.pending = {}
        self.lock = threading.Lock()

    def configure(self, selection):
        for name, (variable, model_var, default) in DEFAULT_PAIR.items():
            if selection not in (name, "both"):
                continue
            model = os.getenv(model_var) or default
            if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", model):
                raise ProviderSetupError("Invalid model setting: " + model_var)
            key = read_provider_key(name, variable)
            if not key:
                raise ProviderSetupError("AI reports cancelled.")
            self.credentials[name] = (key, model)

    def preview(self, doc, owner):
        if not isinstance(doc, dict) or set(doc) != {"provider", "resource", "container"}:
            raise ValueError()
        ref, container, provider = identity(doc["resource"]), doc["container"], doc["provider"]
        if (ref["kind"] != "Pod" or "uid" not in ref or ref["namespace"] != os.getenv("READBACK_LIVE_NAMESPACE")
                or not isinstance(container, str) or not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", container)
                or not isinstance(provider, str) or provider not in DEFAULT_PAIR):
            raise ValueError()
        if provider not in self.credentials:
            raise HTTPException(409, "Provider disabled. Restart with -AIReports and select this provider.")
        values, capture = snapshot(ref, container)
        body = {"messages": [{"role": "user", "content": PROMPT + json.dumps(values, sort_keys=True)}]}
        model = self.credentials[provider][1]
        request = dict(body, model=model)
        if provider == "openai":
            request.update(max_completion_tokens=1024, store=False)
        else:
            request.update(max_tokens=1024)
        ticket = secrets.token_urlsafe(32)
        with self.lock:
            now = time.monotonic()
            self.pending = {k:v for k,v in self.pending.items() if v[0] > now}
            if len(self.pending) >= 32:
                self.pending.pop(next(iter(self.pending)))
            self.pending[owner] = (now+60, ticket, doc, body, capture, digest(request))
        return {"preview_id":ticket, "provider":provider, "request":request, "capture":capture}

    def generate(self, doc, owner):
        if (not isinstance(doc, dict) or set(doc) != {"preview_id","approve"}
                or doc["approve"] is not True or not isinstance(doc["preview_id"], str)):
            raise ValueError()
        with self.lock:
            item = self.pending.get(owner)
            if not item or item[0] <= time.monotonic() or not secrets.compare_digest(item[1].encode(), doc["preview_id"].encode()):
                raise HTTPException(409, "Preview expired or already used. Preview again.")
            del self.pending[owner]
        _, _, selection, body, capture, request_hash = item
        provider = selection["provider"]
        credentials = self.credentials[provider]
        started = time.monotonic()
        try:
            reply = post(provider, body, credentials)
        except TimeoutError:
            status = "Provider request timed out"
        except (OSError, http.client.HTTPException):
            status = "Provider connection failed"
        except ValueError:
            status = "Invalid provider response encoding or JSON"
        except Exception as error:
            status = str(error) if isinstance(error, RuntimeError) and re.fullmatch(
                r"(openai|claude) HTTP [0-9]{3}", str(error)) else "Provider request failed"
        else:
            try:
                draft = draft_text(provider, reply)
            except DraftError as error:
                status = str(error)
            except (ValueError, TypeError, KeyError, AttributeError):
                status = "Invalid or incomplete provider response"
            else:
                status = None
        if status:
            raise HTTPException(502, status + ". No automatic retry.")
        meta = dict(provider=provider, model=credentials[1], preview_capture=capture,
                    request_sha256=request_hash, draft_sha256=digest(draft),
                    generation_ms=round((time.monotonic()-started)*1000, 1))
        try:
            result = verify_report({"resource":selection["resource"],"report":draft},
                                   agent_container=selection["container"])
            result["generation"] = meta
            result["original_report"] = draft
            return record_result("/v1/ai/"+provider, [selection, meta], result, time.monotonic()-started)
        except (ValueError, TypeError, KeyError, RuntimeError, OSError, AttributeError):
            raise HTTPException(503, "Draft received but verification or audit failed. No automatic retry.") from None


reports = AIReports()
