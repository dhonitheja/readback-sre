"""Fresh evidence per request; operator configuration only."""
import os
import threading
import time
from kubernetes_evidence import collect

_lock = threading.Lock()

def retrieve_live():
    keys = ("KUBECTL", "CONTEXT", "NAMESPACE", "KUBECONFIG")
    values = [os.environ.get("READBACK_LIVE_" + key) for key in keys]
    if not all(values):
        raise RuntimeError("Live evidence not configured")
    if not _lock.acquire(blocking=False):
        raise RuntimeError("Live collector busy")
    try:
        payload, digest, _, started, finished = collect(*values)
        if not 0 <= time.time() - started <= 60:
            raise ValueError("Live capture expired")
        return payload, digest, started, finished
    finally:
        _lock.release()

def verify_live_named(claims):
    from resource_identity import validate_named, verify_named
    keys=("KUBECTL","CONTEXT","NAMESPACE","KUBECONFIG")
    values=[os.environ.get("READBACK_LIVE_"+key) for key in keys]
    if not all(values):
        raise RuntimeError("Live evidence not configured")
    for claim in claims:
        validate_named(claim)
        if claim["resource"]["namespace"]!=values[2] or (claim["source"]=="ownership" and claim["expected"]["namespace"]!=values[2]):
            raise ValueError("Outside configured namespace")
    if not _lock.acquire(blocking=False):
        raise RuntimeError("Live collector busy")
    try:
        items,started,finished=collect(*values,structured_only=True)
        digest,results=verify_named(items,claims,values[2])
        if not 0<=time.time()-started<=60:
            raise RuntimeError("Live capture expired")
        return {"scope":"structured Kubernetes capture; resource lists not atomic; restart counts cover regular containers only","capture":{"started_unix":started,"finished_unix":finished},"projection_sha256":digest,"results":results}
    finally:
        _lock.release()
