"""Offline paired comparison primitive. No automatic model or private file access."""
import json
import hashlib
import time
from benchmark_projection import checked_payload

LABELS={"VERIFIED","CONTRADICTED","INSUFFICIENT_TELEMETRY","UNSUPPORTED"}

import re
import math
from benchmark_sanitizer import UNITS
from secure_gateway import ENUMS, NUMERIC

def validate_claim(c):
    if not isinstance(c,dict):
        raise ValueError("Invalid claim")
    source=c.get("source")
    fields={"metrics":{"timestamp","unit"},"kubernetes":{"predicate"},"logs":{"predicate"},"ownership":{"predicate"}}
    if not isinstance(source,str) or source not in fields or set(c)!=({"source","entity","expected"}|fields[source]):
        raise ValueError("Invalid claim fields")
    prefix={"metrics":"series","kubernetes":"entity","logs":"stream","ownership":"resource"}[source]
    def alias(value,prefix):
        return isinstance(value,str) and re.fullmatch(prefix+r"_[1-9][0-9]{0,5}",value)
    if not alias(c["entity"],prefix):
        raise ValueError("Invalid alias")
    v=c["expected"]
    if source=="metrics":
        if not alias(c["timestamp"],"time") or not isinstance(c["unit"],str) or c["unit"] not in UNITS or type(v) not in (int,float) or abs(v)>1e100 or not math.isfinite(v):
            raise ValueError("Invalid metric claim")
    elif source=="logs":
        if c["predicate"] not in ("timeout","connection_refused","oom","error") or type(v) is not int or not 0<=v<=2000000:
            raise ValueError("Invalid log claim")
    elif source=="kubernetes":
        p=c["predicate"]
        if not isinstance(p,str) or not ((p in NUMERIC and type(v) is int and 0<=v<=1000000) or (p in ENUMS and isinstance(v,str) and v in ENUMS[p])):
            raise ValueError("Invalid Kubernetes claim")
    elif c["predicate"]!="controller_parent" or not alias(v,"resource"):
        raise ValueError("Invalid ownership claim")

def rule(raw):
    p=json.loads(raw)
    c=p["claim"]
    source=p["projection"]["sources"][c["source"]]
    if source["coverage"]!="provided":
        return "INSUFFICIENT_TELEMETRY"
    data=source["data"]
    if c["source"]=="kubernetes":
        values=[r["value"] for r in data["observations"] if r["entity"]==c["entity"] and r["predicate"]==c["predicate"]]
    elif c["source"]=="metrics":
        values=[r["value"] for r in data if r["series"]==c["entity"] and r["timestamp"]==c["timestamp"] and r["unit"]==c["unit"]]
    elif c["source"]=="logs":
        values=[r["counts"][c["predicate"]] for r in data["observations"] if r["stream"]==c["entity"]]
    else:
        nodes={r["entity"]:r["kind"] for r in data["nodes"]}
        parents={r["parent"] for r in data["owner_references"] if r["child"]==c["entity"]}
        if c["entity"] not in nodes or c["expected"] not in nodes or len(parents)!=1 or not parents.issubset(nodes):
            return "INSUFFICIENT_TELEMETRY"
        parent=next(iter(parents))
        if (nodes[c["entity"]],nodes[parent]) not in {("Pod","ReplicaSet"),("ReplicaSet","Deployment")}:
            return "INSUFFICIENT_TELEMETRY"
        values=[parent]
    if not values or any(v!=values[0] for v in values):
        return "INSUFFICIENT_TELEMETRY"
    return "VERIFIED" if values[0]==c["expected"] else "CONTRADICTED"

def compare(payload,digest,claim,judge):
    """Judge callback receives exactly the same immutable bytes as the rule.
    Caller must authorize the callback and review payload before execution.
    """
    validate_claim(claim)
    projection=checked_payload(payload,digest)
    projection={"schema":projection["schema"],"sources":{claim["source"]:projection["sources"][claim["source"]]}}
    raw=json.dumps({"projection":projection,"claim":claim},sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    if len(raw)>12000: raise ValueError("Request too large")
    start=time.perf_counter()
    deterministic=rule(raw)
    elapsed=time.perf_counter()-start
    start=time.perf_counter()
    try:
        verdict=judge(raw)
        if not isinstance(verdict,str) or verdict not in LABELS:
            raise ValueError("Invalid judge verdict")
        status="completed"
    except (ValueError,TypeError,RuntimeError,OSError,KeyError):
        verdict=None
        status="inference_failed"
    return {"scope":"restricted projection comparator; not full verifier",
            "input_sha256":hashlib.sha256(raw).hexdigest(),"deterministic":deterministic,
            "judge":verdict,"status":status,"deterministic_seconds":elapsed,
            "judge_seconds":time.perf_counter()-start}
