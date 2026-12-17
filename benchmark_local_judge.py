"""Synthetic-only local model rehearsal. No private capture loading."""
import hashlib
import http.client
import json
import sys
from benchmark_projection import assemble
from benchmark_multisource import compare,LABELS

def request(raw):
    return json.dumps({"model":"qwen2.5:3b","stream":False,"format":{"type":"object","properties":{"verdict":{"type":"string","enum":sorted(LABELS)}},"required":["verdict"],"additionalProperties":False},"options":{"temperature":0,"num_predict":64,"num_ctx":4096},"prompt":"Compare the claim expected value with the matching projected observations. Missing or conflicting values mean INSUFFICIENT_TELEMETRY. Matching values mean VERIFIED; differing values mean CONTRADICTED. Ownership is unsupported. Return only a verdict object. Data: "+raw.decode()},sort_keys=True).encode()

def infer(body):
    conn=http.client.HTTPConnection("127.0.0.1",11434,timeout=60)
    try:
        conn.request("POST","/api/generate",body,{"Content-Type":"application/json"})
        response=conn.getresponse()
        raw=response.read(65537)
        if response.status!=200 or len(raw)>65536: raise ValueError("Invalid model response")
        obj=json.loads(raw)
        verdict=json.loads(obj["response"])
        if obj.get("done") is not True or not isinstance(verdict,dict) or set(verdict)!={"verdict"} or verdict["verdict"] not in LABELS:
            raise ValueError("Invalid verdict")
        usage={k:obj.get(k) for k in ("prompt_eval_count","eval_count")}
        if any(type(v) is not int or v<0 for v in usage.values()): raise ValueError("Invalid usage")
        return verdict["verdict"],usage
    finally:
        conn.close()

def main():
    payload,digest,_=assemble(metrics="namespace,series,timestamp,value,unit\ndemo,cpu,t1,80,percent\ndemo,cpu,t2,90,percent\ndemo,cpu,t2,95,percent\n")
    cases=[("time_1",80,"VERIFIED"),("time_1",81,"CONTRADICTED"),("time_2",90,"INSUFFICIENT_TELEMETRY"),("time_3",80,"INSUFFICIENT_TELEMETRY")]
    jobs=[]
    for timestamp,value,gold in cases:
        claim={"source":"metrics","entity":"series_1","timestamp":timestamp,"unit":"percent","expected":value}
        bodies=[]
        compare(payload,digest,claim,lambda raw:bodies.append(request(raw)) or "UNSUPPORTED")
        jobs.append((claim,gold,bodies[0]))
    for _,_,body in jobs: print(body.decode())
    if not sys.stdin.isatty() or input("Type APPROVE to send these synthetic requests to local Ollama: ")!="APPROVE":
        return 1
    rows=[]
    for claim,gold,body in jobs:
        usage={}
        def judge(raw):
            if request(raw)!=body: raise ValueError("Request changed")
            verdict,counts=infer(body)
            usage.update(counts)
            return verdict
        row=compare(payload,digest,claim,judge)
        row.update(expected=gold,usage=usage,request_sha256=hashlib.sha256(body).hexdigest())
        rows.append(row)
    print(json.dumps({"scope":"synthetic metric controls; not independent benchmark","rows":rows,"paid_api_calls":0},indent=2))
    return int(any(r["status"]!="completed" for r in rows))

if __name__=="__main__":
    raise SystemExit(main())
