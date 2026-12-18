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

def _container_state(items, refs):
    """Only return declared regular containers on unique, UID-matched pods."""
    state = {}
    for ref in refs:
        matches = [obj for obj in items if obj["kind"] == "Pod" and
                   obj["metadata"]["namespace"] == ref["namespace"] and
                   obj["metadata"]["name"] == ref["name"]]
        if len(matches) != 1 or matches[0]["metadata"].get("uid") != ref["uid"]:
            continue
        pod = matches[0]
        declared = [c.get("name") for c in pod.get("spec", {}).get("containers", [])]
        statuses = pod.get("status", {}).get("containerStatuses", [])
        counts = {}
        for name in declared:
            if not name or declared.count(name) != 1:
                continue
            found = [s.get("restartCount") for s in statuses if s.get("name") == name]
            counts[name] = found[0] if len(found) == 1 and type(found[0]) is int and found[0] >= 0 else None
        state[ref["name"]] = counts
    return state


def verify_live_named(claims, *, include_observed=False, container_refs=None, status_rows=None):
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
        digest,results=verify_named(items,claims,values[2],include_observed=include_observed)
        if not 0<=time.time()-started<=60:
            raise RuntimeError("Live capture expired")
        if status_rows:
            from incident_signals import check_status_rows
            check_status_rows(items, status_rows, values, started)
        extra = {} if container_refs is None else {"container_state": _container_state(items, container_refs)}
        return {**extra,"scope":"structured Kubernetes capture; resource lists not atomic; restart counts cover regular containers only","capture":{"started_unix":started,"finished_unix":finished},"projection_sha256":digest,"results":results}
    finally:
        _lock.release()


def discover_resources():
    """List selection metadata only. Verification always collects independently."""
    from resource_identity import identity
    import re

    keys = ("KUBECTL", "CONTEXT", "NAMESPACE", "KUBECONFIG")
    values = [os.environ.get("READBACK_LIVE_" + key) for key in keys]
    if not all(values) or not _lock.acquire(blocking=False):
        raise RuntimeError("Discovery unavailable")
    try:
        items, started, finished = collect(*values, structured_only=True)
        if not 0 <= time.time() - started <= 60:
            raise ValueError("Expired discovery")
        resources = []
        for item in items:
            meta = item["metadata"]
            ref = identity({"kind": item["kind"], "name": meta["name"],
                            "namespace": meta["namespace"], "uid": meta["uid"]})
            if ref["namespace"] != values[2]:
                raise ValueError("Unexpected namespace")
            containers = []
            if ref["kind"] == "Pod":
                containers = [c["name"] for c in item["spec"]["containers"]]
                if any(not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", c) for c in containers):
                    raise ValueError("Invalid container")
            resources.append({"resource": ref, "containers": containers})
        return {"namespace": values[2], "resources": resources, "finished_unix": finished}
    finally:
        _lock.release()
