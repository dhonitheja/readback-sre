"""Loopback-only verification API. Accepts restricted evidence, never raw captures."""
import hashlib
from live_report_verifier import verify_report
from verification_console import HTML, history
from fastapi.responses import HTMLResponse, RedirectResponse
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

app=FastAPI(title="Readback SRE verification",docs_url=None,redoc_url=None,openapi_url=None)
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

def authorize(request: Request):
    if request.headers.get("host") not in ("127.0.0.1:8767","localhost:8767"):
        raise HTTPException(403,"Invalid host")
    if not secrets.compare_digest(request.headers.get("authorization","").encode(),("Bearer "+TOKEN).encode()):
        raise HTTPException(401,"Authorization required")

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
    if not os.environ.get("READBACK_API_TOKEN"):
        raise SystemExit("Set READBACK_API_TOKEN before starting the API")
    uvicorn.run(app,host="127.0.0.1",port=8767)
