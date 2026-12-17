"""Offline paired comparison primitive. No automatic model or private file access."""
import json
import hashlib
import time
from benchmark_projection import checked_payload

LABELS={"VERIFIED","CONTRADICTED","INSUFFICIENT_TELEMETRY","UNSUPPORTED"}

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
        return "UNSUPPORTED"
    if not values or any(v!=values[0] for v in values):
        return "INSUFFICIENT_TELEMETRY"
    return "VERIFIED" if values[0]==c["expected"] else "CONTRADICTED"

def compare(payload,digest,claim,judge):
    """Judge callback receives exactly the same immutable bytes as the rule.
    Caller must authorize the callback and review payload before execution.
    """
    projection=checked_payload(payload,digest)
    raw=json.dumps({"projection":projection,"claim":claim},sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    start=time.perf_counter()
    deterministic=rule(raw)
    elapsed=time.perf_counter()-start
    start=time.perf_counter()
    try:
        verdict=judge(raw)
        if not isinstance(verdict,str) or verdict not in LABELS:
            raise ValueError("Invalid judge verdict")
        status="completed"
    except (ValueError,TypeError,RuntimeError,OSError):
        verdict=None
        status="inference_failed"
    return {"scope":"restricted projection comparator; not full verifier",
            "input_sha256":hashlib.sha256(raw).hexdigest(),"deterministic":deterministic,
            "judge":verdict,"status":status,"deterministic_seconds":elapsed,
            "judge_seconds":time.perf_counter()-start}
