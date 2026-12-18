"""Operator-only collection from an explicitly selected Kubernetes context.
No agent-controlled commands, credentials, paths or namespace.
"""
import argparse
import json
import re
import subprocess
import time
from pathlib import Path
from benchmark_projection import assemble, checked_payload

def _reader(executable,context,namespace,kubeconfig):
    executable=Path(executable)
    kubeconfig=Path(kubeconfig)
    if not executable.is_absolute() or not kubeconfig.is_absolute():
        raise ValueError("Absolute executable and kubeconfig paths required")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",namespace):
        raise ValueError("Invalid namespace")
    if not context or context.startswith("-") or len(context)>253:
        raise ValueError("Invalid context")
    base=[str(executable),"--kubeconfig",str(kubeconfig),"--context",context,"--namespace",namespace,"--request-timeout=15s"]
    def get(args):
        result=subprocess.run(base+args,stdin=subprocess.DEVNULL,capture_output=True,timeout=20,check=True)
        if len(result.stdout)>2000000:
            raise ValueError("Capture too large")
        return result.stdout.decode("utf-8")
    return get


def event_page(executable, context, namespace, kubeconfig):
    from strict_json import loads
    get = _reader(executable, context, namespace, kubeconfig)
    page = loads(get(["get", "--raw", f"/api/v1/namespaces/{namespace}/events?limit=500"]))
    if (not isinstance(page, dict) or page.get("kind") != "EventList"
            or not isinstance(page.get("items"), list) or len(page["items"]) > 500):
        raise ValueError("Invalid event page")
    return page


def collect(executable,context,namespace,kubeconfig,*,structured_only=False):
    get = _reader(executable, context, namespace, kubeconfig)
    started=time.time()
    pods=None if structured_only else get(["get","pods"])
    raw=json.loads(get(["get","pods,replicasets,deployments","-o","json"]))
    if not isinstance(raw,dict) or not isinstance(raw.get("items"),list):
        raise ValueError("Invalid Kubernetes response")
    if any(not isinstance(r,dict) or r.get("metadata",{}).get("namespace")!=namespace for r in raw["items"]):
        raise ValueError("Unexpected resource namespace")
    if structured_only:
        return raw["items"],started,time.time()
    payload,digest,mappings=assemble(kubernetes=json.dumps({"kubectl get pods -n "+namespace:pods}),resources=raw["items"])
    checked_payload(payload,digest)
    if len(payload)>200000 or time.time()-started>40:
        raise ValueError("Capture exceeds limits")
    return payload,digest,mappings,started,time.time()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("kubectl","context","namespace","kubeconfig","output"):
        parser.add_argument("--"+name,required=True)
    args=parser.parse_args()
    payload,digest,_,started,finished=collect(args.kubectl,args.context,args.namespace,args.kubeconfig)
    path=Path(args.output).resolve()
    with path.open("xb") as f:
        f.write(payload)
    print(json.dumps({"sha256":digest,"capture_started_unix":started,"capture_finished_unix":finished,
                      "scope":"read-only Kubernetes snapshot; separate list calls are not atomic"}))
    print("$env:READBACK_TRUSTED_PROJECTION = '"+str(path).replace("'","''")+"'")
    print("$env:READBACK_TRUSTED_SHA256 = '"+digest+"'")
    print("$env:READBACK_TRUSTED_CAPTURED_AT = '"+str(started)+"'")
    print("$env:READBACK_TRUSTED_MAX_AGE_SECONDS = '300'")

if __name__=="__main__":
    main()
