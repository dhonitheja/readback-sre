"""Operator-configured local Prometheus; no caller-supplied PromQL or URL."""
import os
import json
import math
import time
import hashlib
import http.client
from urllib.parse import urlencode
from benchmark_projection import assemble
from benchmark_multisource import compare, rule

# Explicit units; no inferred utilization or rate conversions.
METRICS={"container_memory_working_set_bytes":"bytes","container_cpu_usage_seconds_total":"seconds","kube_pod_container_status_restarts_total":"count"}

def verify_metric(claim):
    if not isinstance(claim,dict) or set(claim)!={"namespace","pod","container","metric","timestamp","unit","expected"}:
        raise ValueError("Invalid metric claim")
    import re
    for key in ("namespace","pod","container"):
        if not isinstance(claim[key],str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}",claim[key]):
            raise ValueError("Invalid label")
    if claim["namespace"]!=os.environ.get("READBACK_LIVE_NAMESPACE"):
        raise ValueError("Outside configured namespace")
    metric=claim["metric"]
    if not isinstance(metric,str) or metric not in METRICS or claim["unit"]!=METRICS[metric]:
        raise ValueError("Unsupported metric or unit")
    ts=claim["timestamp"]
    expected=claim["expected"]
    if type(ts) not in (int,float) or not math.isfinite(ts) or not 0<ts<=time.time() or type(expected) not in (int,float) or not math.isfinite(expected) or abs(expected)>1e100:
        raise ValueError("Invalid sample claim")
    if os.environ.get("READBACK_PROMETHEUS_ENABLED")!="1":
        raise RuntimeError("Prometheus not configured")
    # Range selector returns original sample timestamps, unlike instant-vector lookback.
    selector=metric+'{'+','.join(k+'="'+claim[k]+'"' for k in ("namespace","pod","container"))+'}[1s]'
    query=urlencode({"query":selector,"time":str(ts)})
    started=time.time()
    try:
        rows = _query_matrix(query)
        values=[]
        if len(rows)==1:
            row=rows[0]
            labels=row["metric"]
            if labels.get("__name__")==metric and all(labels.get(k)==claim[k] for k in ("namespace","pod","container")):
                for stamp,value in row["values"]:
                    if stamp==ts:
                        number=float(value)
                        if math.isfinite(number) and abs(number)<=1e100:
                            values.append(number)
        csv="namespace,series,timestamp,value,unit\n"
        if len(values)==1:
            csv+=f"local,metric,sample,{values[0]},{claim['unit']}\n"
        payload,digest,_=assemble(metrics=csv)
        result=compare(payload,digest,{"source":"metrics","entity":"series_1","timestamp":"time_1","unit":claim["unit"],"expected":expected},rule)
        return {"scope":"exact original Prometheus sample; label identity only, not Kubernetes UID; no threshold or causal inference","capture":{"started_unix":started,"finished_unix":time.time()},"projection_sha256":digest,"results":[{"claim_index":0,"verdict":result["deterministic"],"evidence_input_sha256":result["input_sha256"]}]}
    except (KeyError,TypeError,ValueError,AttributeError):
        raise RuntimeError("Prometheus evidence unavailable") from None


def _query_matrix(query):
    conn=http.client.HTTPConnection("127.0.0.1",9090,timeout=10)
    try:
        conn.request("GET","/api/v1/query?"+query)
        response=conn.getresponse()
        raw=response.read(200001)
        if response.status!=200 or len(raw)>200000:
            raise RuntimeError("Prometheus unavailable")
        doc=json.loads(raw)
        if doc.get("status")!="success" or doc.get("data",{}).get("resultType")!="matrix" or doc.get("warnings"):
            raise RuntimeError("Invalid Prometheus response")
        rows=doc["data"]["result"]
        return rows
    except (OSError,http.client.HTTPException,KeyError,TypeError,ValueError,AttributeError):
        raise RuntimeError("Prometheus evidence unavailable") from None
    finally:
        conn.close()


def report_sample(resource, container, metric, timestamp):
    """A UID-bound historical point or latest original sample in a short range."""
    import re
    from resource_identity import identity
    identity(resource)
    if (resource["kind"] != "Pod" or resource["namespace"] != os.getenv("READBACK_LIVE_NAMESPACE")
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", container) or metric not in METRICS):
        raise ValueError("Invalid sample selection")
    if os.getenv("READBACK_PROMETHEUS_ENABLED") != "1":
        return {"reason": "metrics_disabled"}
    labels = {"namespace": resource["namespace"], "pod": resource["name"],
              "container": container, "uid": resource["uid"]}
    now = time.time()
    if timestamp is not None and not 0 < timestamp <= now:
        return {"reason": "invalid_sample_time"}
    end = now if timestamp is None else timestamp
    window = "5m" if timestamp is None else "1s"
    selector = metric + "{" + ",".join(f'{k}="{v}"' for k, v in labels.items()) + "}[" + window + "]"
    rows = _query_matrix(urlencode({"query": selector, "time": str(end)}))
    if len(rows) != 1:
        return {"reason": "ambiguous_series" if rows else "missing_uid_series"}
    row = rows[0]
    expected = {**labels, "__name__": metric}
    if any(row["metric"].get(k) != v for k, v in expected.items()):
        return {"reason": "label_mismatch"}
    samples = {}
    for stamp, raw in row["values"]:
        if type(stamp) not in (int, float) or not 0 < stamp <= end:
            return {"reason": "invalid_sample_time"}
        if timestamp is not None and stamp != timestamp:
            continue
        if stamp in samples:
            return {"reason": "ambiguous_sample"}
        samples[stamp] = raw
    if not samples:
        return {"reason": "missing_sample"}
    stamp = max(samples)
    if timestamp is None and time.time() - stamp > 60:
        return {"reason": "stale_sample", "sample_unix": stamp}
    value = float(samples[stamp])
    if not math.isfinite(value) or not 0 <= value <= 1e100 or (METRICS[metric] == "count" and not value.is_integer()):
        return {"reason": "invalid_sample"}
    return {"sample_unix": stamp, "observed": value}
