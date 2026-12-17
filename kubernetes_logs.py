"""Verify lexical presence only; absent or incomplete logs never prove absence."""
import os
import re
import json
import hashlib
import subprocess
import time
from resource_identity import identity

PATTERNS={"timeout":r"\btimeout\b","connection_refused":r"\bconnection refused\b","oom":r"\b(?:oom|oomkilled|out of memory)\b","error":r"\berror\b"}
LIMIT=65536

def verify_log_claim(claim):
    if not isinstance(claim,dict) or set(claim)!={"namespace","pod","uid","container","indicator","since_seconds"}:
        raise ValueError("Invalid log claim")
    identity({"namespace":claim["namespace"],"kind":"Pod","name":claim["pod"],"uid":claim["uid"]})
    if claim["namespace"]!=os.environ.get("READBACK_LIVE_NAMESPACE"):
        raise ValueError("Outside configured namespace")
    if not isinstance(claim["container"],str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}",claim["container"]):
        raise ValueError("Invalid container")
    if claim["indicator"] not in PATTERNS or type(claim["since_seconds"]) is not int or not 1<=claim["since_seconds"]<=3600:
        raise ValueError("Invalid indicator or window")
    exe,context,config=[os.environ.get("READBACK_LIVE_"+k) for k in ("KUBECTL","CONTEXT","KUBECONFIG")]
    if not all((exe,context,config)) or not os.path.isabs(exe) or not os.path.isabs(config):
        raise RuntimeError("Collector not configured")
    base=[exe,"--kubeconfig",config,"--context",context,"--namespace",claim["namespace"],"--request-timeout=10s"]
    started=time.time()
    def run(args):
        return subprocess.run(base+args,stdin=subprocess.DEVNULL,capture_output=True,timeout=15,check=True).stdout
    def instance():
        raw=run(["get","pod",claim["pod"],"-o","json"])
        if len(raw)>1000000:
            return None
        pod=json.loads(raw)
        meta=pod["metadata"]
        if (meta.get("namespace"),meta.get("name"),meta.get("uid"))!=(claim["namespace"],claim["pod"],claim["uid"]):
            return None
        matches=[s for s in pod.get("status",{}).get("containerStatuses",[]) if s.get("name")==claim["container"]]
        if len(matches)!=1 or not matches[0].get("containerID"):
            return None
        return (matches[0]["containerID"],matches[0].get("restartCount"))
    verdict="INSUFFICIENT_TELEMETRY"
    digest=None
    try:
        before=instance()
        if before is not None:
            raw=run(["logs",claim["pod"],"-c",claim["container"],"--since="+str(claim["since_seconds"])+"s","--limit-bytes="+str(LIMIT),"--timestamps=true"])
            after=instance()
            if before==after and len(raw)<LIMIT and time.time()-started<=60:
                digest=hashlib.sha256(raw).hexdigest()
                if re.search(PATTERNS[claim["indicator"]],raw.decode("utf-8",errors="replace"),re.IGNORECASE):
                    verdict="VERIFIED"
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError):
        raise RuntimeError("Log evidence unavailable") from None
    return {"scope":"bounded current-container log excerpt; lexical presence only; no completeness or causal inference","capture":{"started_unix":started,"finished_unix":time.time()},"results":[{"claim_index":0,"verdict":verdict,"evidence_input_sha256":digest}]}
