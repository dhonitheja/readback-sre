"""Local synthetic diagnostics; no private data or cloud endpoints."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from benchmark_judge import ALLOWED, MODEL, infer
from synthetic_benchmark import run
from synthetic_comparison import compare, metrics
from synthetic_comparison_v2 import request, diagnostics

def variants(claim,evidence):
    base=json.loads(request(claim,evidence))
    reverse=json.loads(json.dumps(base))
    reverse["format"]["properties"]["verdict"]["enum"].reverse()
    plain=dict(base,format="json")
    return {k:json.dumps(v,sort_keys=True).encode() for k,v in
            (("schema",base),("reverse_schema",reverse),("plain_json",plain))}

def majority(rows):
    return metrics([dict(r,baseline="INSUFFICIENT_TELEMETRY") for r in rows],"baseline")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists(): raise FileExistsError(a.output)
    data=run(include_evidence=True)
    if data["passed"]!=data["total"]: raise RuntimeError("Synthetic regression failed")
    sets=[variants(r["claim"],data["evidence"]) for r in data["rows"]]
    batches={k:[s[k] for s in sets] for k in sets[0]}
    probes=[]
    for prompt in (
        'Observed CPU is 80 percent. Claim: CPU is 80 percent. Return JSON verdict VERIFIED if equal, CONTRADICTED otherwise.',
        'Observed CPU is 80 percent. Claim: CPU is 81 percent. Return JSON verdict VERIFIED if equal, CONTRADICTED otherwise.'):
        probes.append(json.dumps({"model":MODEL,"prompt":prompt,"format":"json","stream":False,
                                   "options":{"temperature":0,"num_predict":128}}).encode())
    all_requests=probes+[r for batch in batches.values() for r in batch]
    for raw in all_requests: print(raw.decode())
    sha=hashlib.sha256(b"\n".join(all_requests)).hexdigest()
    print("Batch SHA256:",sha,"Requests:",len(all_requests))
    if not sys.stdin.isatty() or input("Authorize exact local requests? Type APPROVE: ")!="APPROVE":
        raise PermissionError("Approval required")
    probe_results=[]
    for raw,expected in zip(probes,("VERIFIED","CONTRADICTED")):
        try:
            verdict,usage=infer(raw)
            probe_results.append(dict(expected=expected,actual=verdict,usage=usage))
        except (OSError,ValueError,RuntimeError,TypeError,KeyError) as exc:
            probe_results.append(dict(expected=expected,actual=None,error=type(exc).__name__))
    results={}
    for name,batch in batches.items():
        result=compare(data,batch)
        result["diagnostics"]=diagnostics(result["rows"])
        results[name]=result
    report={"scope":"exploratory synthetic diagnostics; not independent validation",
            "batch_sha256":sha,"model":MODEL,"paid_api_calls":0,"probes":probe_results,
            "majority_baseline":majority(data["rows"]),"variants":results}
    with a.output.open("x",encoding="utf-8") as f: json.dump(report,f,indent=2)
    print(json.dumps({"probes":probe_results,"majority_baseline":report["majority_baseline"],
                      "variants":{k:{"judge":v["judge"],"failures":v["inference_failures"],
                                     "diagnostics":v["diagnostics"]} for k,v in results.items()}},indent=2))
    return int(any(v["inference_failures"] for v in results.values()) or any(p["actual"] is None for p in probe_results))

if __name__=="__main__":
    raise SystemExit(main())
