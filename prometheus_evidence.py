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
    conn=http.client.HTTPConnection("127.0.0.1",9090,timeout=10)
    started=time.time()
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
    except (OSError,http.client.HTTPException,KeyError,TypeError,ValueError,AttributeError):
        raise RuntimeError("Prometheus evidence unavailable") from None
    finally:
        conn.close()
