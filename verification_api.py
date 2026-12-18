"""Loopback-only verification API. Accepts restricted evidence, never raw captures."""
import hashlib
from incident_signals import inspect_incident
from ai_incident_reports import reports, ProviderSetupError
from live_report_verifier import verify_report
from verification_console import HTML, history
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
import sqlite3
import time
from verification_audit import record_result
from kubernetes_logs import verify_log_claim
from prometheus_evidence import verify_metric
import subprocess
from starlette.concurrency import run_in_threadpool
from live_evidence import retrieve_live, verify_live_named, discover_resources
import json
from strict_json import loads
import os
import secrets
from fastapi import FastAPI, Request, HTTPException
from benchmark_multisource import compare, rule
from benchmark_projection import checked_payload
from trusted_evidence import retrieve

from dashboard_assistant import planner
from workload_monitor import lifespan, current
import incident_analytics
from operator_access import require_role
from verification_audit import actor

app=FastAPI(lifespan=lifespan,title="Readback SRE verification",docs_url=None,redoc_url=None,openapi_url=None)
TOKEN=os.environ.get("READBACK_API_TOKEN") or secrets.token_urlsafe(32)

@app.get("/")
async def root(request: Request):
    if request.headers.get("host") not in ("127.0.0.1:8767","localhost:8767"):
        raise HTTPException(403,"Invalid host")
    return RedirectResponse("/console",headers={"Cache-Control":"no-store"})

@app.get("/console")
async def console(request: Request):
    if request.headers.get("host") not in ("127.0.0.1:8767","localhost:8767"):
        raise HTTPException(403,"Invalid host")
    return HTMLResponse(HTML,headers={"Cache-Control":"no-store","Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'","X-Content-Type-Options":"nosniff"})

class ConsoleLogin:
    """Single-process, opt-in handoff to one local tab."""
    def __init__(self):
        self.code = self.session = None
        self.deadline = 0

    def issue(self):
        self.code = secrets.token_urlsafe(32)
        self.deadline = time.monotonic() + 60
        return self.code

    def redeem(self, code):
        if (not self.code or time.monotonic() >= self.deadline or
                not secrets.compare_digest(code.encode(), self.code.encode())):
            raise HTTPException(401, "Invalid or expired console link")
        self.code = None
        self.session = "Bearer " + secrets.token_urlsafe(32)
        self.expires = time.monotonic() + 3600
        return self.session[7:]

    def accepts(self, header):
        return bool(self.session and time.monotonic() < self.expires and
                    secrets.compare_digest(header, self.session.encode()))


login = ConsoleLogin()


@app.post("/v1/console/login")
async def console_login(request: Request):
    if (request.headers.get("host") != "127.0.0.1:8767" or
            request.headers.get("origin") != "http://127.0.0.1:8767" or request.url.query):
        raise HTTPException(403, "Invalid console origin")
    if "READBACK_USERS_FILE" in os.environ:
        raise HTTPException(403, "Use your individual operator token")
    token = login.redeem(request.headers.get("x-readback-code", ""))
    return JSONResponse({"token": token}, headers={"Cache-Control": "no-store"})


@app.post("/v1/console/logout")
async def console_logout(request: Request):
    if not login.accepts(request.headers.get("authorization", "").encode()):
        raise HTTPException(401, "No active browser session")
    login.session = None
    return JSONResponse({}, headers={"Cache-Control": "no-store"})


def authorize(request: Request):
    if request.headers.get("host") not in ("127.0.0.1:8767","localhost:8767"):
        raise HTTPException(403,"Invalid host")
    actor.set(None)
    if len(request.headers.getlist("authorization")) != 1:
        raise HTTPException(401,"Authorization required")
    header = request.headers.get("authorization","").encode()
    if "READBACK_USERS_FILE" in os.environ:
        return require_role(request, header)
    if not secrets.compare_digest(header, ("Bearer "+TOKEN).encode()) and not login.accepts(header):
        raise HTTPException(401,"Authorization required")

@app.get("/health/live")
@app.get("/health/ready")
async def health(request: Request):
    ok = all(not t.done() for t in getattr(app.state, "tasks", []))
    observer = getattr(app.state, "observer", None)
    if observer and request.url.path.endswith("/ready"):
        view = await run_in_threadpool(current, observer)
        ok = ok and view.get("status") == "Live" and 0 <= time.time()-view["captured"] <= 30
    return JSONResponse({"ok": ok}, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})


@app.get("/v1/monitor/analytics")
async def analytics(request: Request):
    authorize(request)
    observer = getattr(request.app.state, "observer", None)
    if observer is None:
        raise HTTPException(404, "Monitor disabled")
    pairs = list(request.query_params.multi_items())
    options = {}
    if pairs:
        name, value = pairs[0]
        if len(pairs) == 1 and name == "days" and value in ("7", "30"):
            options["days"] = int(value)
        elif (len(pairs) == 1 and name == "id" and len(value) <= 18
              and value.isascii() and value.isdecimal() and int(value) > 0):
            options["key"] = int(value)
        else:
            raise HTTPException(422, "Expected days=7, days=30 or a positive incident id")
    try:
        result = await run_in_threadpool(incident_analytics.read, observer, **options)
    except (sqlite3.Error, OSError, KeyError, ValueError, TypeError):
        raise HTTPException(503, "Incident history unavailable") from None
    if result is None:
        raise HTTPException(404, "Incident unavailable in this namespace")
    return JSONResponse(result, headers={"Cache-Control":"no-store"})


@app.get("/v1/monitor")
async def monitor(request: Request):
    authorize(request)
    observer=getattr(request.app.state,"observer",None)
    view=await run_in_threadpool(current,observer) if observer else {"enabled":False}
    if view.get("status")=="Live" and not 0<=time.time()-view["captured"]<=30:
        view={**view,"status":"Stale","workloads":[]}
    return JSONResponse(view,headers={"Cache-Control":"no-store"})

@app.get("/v1/resources")
async def resources(request: Request):
    authorize(request)
    if request.url.query:
        raise HTTPException(422, "Discovery uses operator configuration only")
    try:
        from fastapi.responses import JSONResponse
        return JSONResponse(await run_in_threadpool(discover_resources),
                            headers={"Cache-Control": "no-store"})
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        raise HTTPException(503, "Resource discovery unavailable") from None

@app.get("/v1/audit/history")
async def audit_history(request: Request):
    authorize(request)
    try:
        from fastapi.responses import JSONResponse
        return JSONResponse(await run_in_threadpool(history),headers={"Cache-Control":"no-store"})
    except (OSError,sqlite3.Error,ValueError,RuntimeError,KeyError,TypeError):
        raise HTTPException(503,"Audit unavailable or integrity check failed") from None

@app.get("/v1/incidents")
@app.post("/v1/incidents")
async def incidents(request: Request):
    from incident_store import archive
    authorize(request)
    if request.url.query:
        raise HTTPException(422,"Unexpected query")
    doc=None
    try:
        if request.method=="POST":
            if request.headers.get("content-type","").split(";")[0].strip().lower()!="application/json":
                raise HTTPException(415,"JSON required")
            body=bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body)>1024:
                    raise HTTPException(413,"Request too large")
            doc=loads(body)
            if not isinstance(doc,dict):
                raise HTTPException(422,"Expected an investigation action")
        return JSONResponse(await run_in_threadpool(archive,doc),headers={"Cache-Control":"no-store"})
    except (TypeError, ValueError, RecursionError):
        raise HTTPException(422,"Invalid investigation request") from None
    except (RuntimeError, sqlite3.Error, OSError, KeyError, IndexError):
        raise HTTPException(503,"Incident storage or integrity check failed") from None

@app.post("/v1/inspect/live")
@app.post("/v1/assistant/preview")
@app.post("/v1/assistant/plan")
@app.post("/v1/ai/preview")
@app.post("/v1/ai/generate")
@app.post("/v1/verify/live/report")
@app.post("/v1/verify/live/logs")
@app.post("/v1/verify/live/metric")
@app.post("/v1/verify/live/named")
@app.post("/v1/verify/live")
@app.post("/v1/verify/trusted")
@app.post("/v1/verify")
async def verify(request: Request):
    authorize(request)
    if request.headers.get("content-type","").split(";")[0].strip().lower()!="application/json":
        raise HTTPException(415,"JSON required")
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>200000:
            raise HTTPException(413,"Request too large")
    try:
        request_started=time.monotonic()
        doc=loads(body)
        if request.url.path == "/v1/inspect/live":
            if request.url.query:
                raise ValueError()
            try:
                data = await run_in_threadpool(inspect_incident, doc)
                data = await run_in_threadpool(record_result, request.url.path, [doc], data,
                                               time.monotonic()-request_started)
                return JSONResponse(data, headers={"Cache-Control":"no-store"})
            except (OSError, RuntimeError, subprocess.SubprocessError):
                raise HTTPException(503, "Incident evidence or audit unavailable") from None
        if request.url.path in ("/v1/assistant/preview","/v1/assistant/plan"):
            if request.url.query:
                raise ValueError()
            owner = hashlib.sha256(request.headers["authorization"].encode()).digest()
            operation = planner.preview if request.url.path.endswith("/preview") else planner.plan
            data = await run_in_threadpool(operation,doc,owner)
            return JSONResponse(data,headers={"Cache-Control":"no-store"})
        if request.url.path in ("/v1/ai/preview", "/v1/ai/generate"):
            owner = hashlib.sha256(request.headers["authorization"].encode()).digest()
            operation = reports.preview if request.url.path.endswith("/preview") else reports.generate
            try:
                data = await run_in_threadpool(operation, doc, owner)
                return JSONResponse(data, headers={"Cache-Control":"no-store"})
            except (OSError, RuntimeError, subprocess.SubprocessError):
                raise HTTPException(503, "AI report evidence unavailable") from None
        if request.url.path == "/v1/verify/live/report":
            if not isinstance(doc, dict) or not isinstance(doc.get("resource"), dict) or doc["resource"].get("namespace") != os.environ.get("READBACK_LIVE_NAMESPACE"):
                raise ValueError()
            try:
                report = await run_in_threadpool(verify_report, doc)
                return await run_in_threadpool(record_result, request.url.path, [doc], report,
                                               time.monotonic()-request_started)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                raise HTTPException(503, "Report evidence or audit unavailable") from None
        logs=request.url.path=="/v1/verify/live/logs"
        metric=request.url.path=="/v1/verify/live/metric"
        named=request.url.path=="/v1/verify/live/named"
        live=request.url.path=="/v1/verify/live"
        trusted=request.url.path=="/v1/verify/trusted"
        capture=None
        if not isinstance(doc,dict) or set(doc)!=({"claims"} if trusted or live or named or metric or logs else {"projection","claims"}):
            raise ValueError()
        claims=doc["claims"]
        if not isinstance(claims,list) or not 1<=len(claims)<=50:
            raise ValueError()
        async def audited(result):
            try:
                return await run_in_threadpool(record_result,request.url.path,claims,result,time.monotonic()-request_started)
            except RuntimeError:
                raise HTTPException(503,"Audit unavailable") from None
        if logs:
            if len(claims)!=1:
                raise ValueError("One log claim required")
            try:
                return await audited(await run_in_threadpool(verify_log_claim,claims[0]))
            except RuntimeError:
                raise HTTPException(503,"Log evidence unavailable") from None
        if metric:
            if len(claims)!=1:
                raise ValueError("One metric claim required")
            try:
                return await audited(await run_in_threadpool(verify_metric,claims[0]))
            except RuntimeError:
                raise HTTPException(503,"Metric evidence unavailable") from None
        if named:
            try:
                return await audited(await run_in_threadpool(verify_live_named,claims))
            except (OSError,RuntimeError,subprocess.SubprocessError):
                raise HTTPException(503,"Live evidence unavailable") from None
        if live:
            try:
                payload,digest,started,finished=await run_in_threadpool(retrieve_live)
                capture={"started_unix":started,"finished_unix":finished}
            except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
                raise HTTPException(503,"Live evidence unavailable") from None
        elif trusted:
            try:
                payload,digest=retrieve()
            except (OSError,RuntimeError,ValueError):
                raise HTTPException(503,"Trusted evidence unavailable") from None
        else:
            payload=json.dumps(doc["projection"],sort_keys=True,separators=(",",":"),allow_nan=False).encode()
            digest=hashlib.sha256(payload).hexdigest()
        checked_payload(payload,digest)
        results=[]
        for index,claim in enumerate(claims):
            result=compare(payload,digest,claim,rule)
            results.append({"claim_index":index,"verdict":result["deterministic"],
                            "evidence_input_sha256":result["input_sha256"],
                            "comparator_seconds":result["deterministic_seconds"]})
        return await audited({**({"capture":capture} if live else {}),"scope":"fresh operator-configured Kubernetes capture; separate list calls not atomic" if live else "operator-pinned snapshot; freshness and original capture authenticity not established" if trusted else "caller-supplied restricted evidence; authenticity not independently established",
                "projection_sha256":digest,"results":results})
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
        raise HTTPException(422,"Invalid claim or evidence") from None

if __name__=="__main__":
    import uvicorn
    if not os.environ.get("READBACK_API_TOKEN") and "READBACK_USERS_FILE" not in os.environ:
        raise SystemExit("Set READBACK_API_TOKEN before starting the API")
    import sys
    if "--ai-reports" in sys.argv:
        try:
            reports.configure(sys.argv[sys.argv.index("--ai-reports")+1])
        except ProviderSetupError as error:
            raise SystemExit(str(error)) from None
    if "--open-console" in sys.argv:
        import asyncio
        import webbrowser

        class ConsoleServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started and not self.should_exit:
                    url = "http://127.0.0.1:8767/console#login=" + login.issue()
                    try:
                        opened = await asyncio.to_thread(webbrowser.open, url, new=2)
                    except Exception:
                        opened = False
                    if not opened:
                        print("Browser launch failed. Restart without -OpenConsole for manual login.")
        ConsoleServer(uvicorn.Config(app, host="127.0.0.1", port=8767)).run()
    else:
        uvicorn.run(app,host="127.0.0.1",port=8767)
