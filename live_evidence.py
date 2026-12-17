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
