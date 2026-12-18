"""Generate a standalone demonstration from synthetic objects using Readback's verifier."""
import json
import os
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
from live_report_verifier import verify_report
from workload_monitor import Observer


def scenario(failed, count=22):
    def obj(kind,name,uid,owner=None):
        meta=dict(namespace="demo",name=name,uid=uid)
        if owner:
            meta["ownerReferences"]=[dict(kind=owner["kind"],name=owner["metadata"]["name"],
                                          uid=owner["metadata"]["uid"],controller=True)]
        return dict(kind=kind,metadata=meta)
    gen=1 if failed else 2
    dep=obj("Deployment","checkout","checkout-dep")
    dep["metadata"]["generation"]=gen
    dep.update(spec=dict(replicas=1),status=dict(observedGeneration=gen,replicas=1,updatedReplicas=1,
        readyReplicas=int(not failed),availableReplicas=int(not failed)))
    rs=obj("ReplicaSet",f"checkout-v{gen}",f"rs-{gen}",dep)
    pod=obj("Pod",f"checkout-v{gen}-api",f"pod-{gen}",rs)
    container=dict(name="web")
    status=dict(name="web",restartCount=count if failed else 0,state={"running":{}})
    if failed:
        container["command"]=["/bin/sh","-c","exit 1"]
        status.update(state=dict(waiting=dict(reason="CrashLoopBackOff")),
                      lastState=dict(terminated=dict(reason="Error",exitCode=1)))
    pod.update(spec=dict(containers=[container]),status=dict(phase="Running",
               conditions=[dict(type="Ready",status=str(not failed))],containerStatuses=[status]))
    return [pod,rs,dep]


def replay():
    items=scenario(True)
    ref=dict(kind="Pod",namespace="demo",name="checkout-v1-api",uid="pod-1")
    report="The pod is Running. The pod is Ready. The pod has 0 restarts. The database caused the outage."
    env={"READBACK_LIVE_"+k:"demo" for k in ("KUBECTL","CONTEXT","NAMESPACE","KUBECONFIG")}
    with patch.dict(os.environ,env),patch("live_evidence.collect",return_value=(items,time.time(),time.time())):
        checked=verify_report(dict(resource=ref,resources=[],report=report))
    with tempfile.TemporaryDirectory() as folder:
        monitor=Observer(Path(folder)/"demo.db","synthetic")
        frames=[]
        for t in (0,5,10,15):
            monitor.sample(scenario(t==0),t)
            frames.append(monitor.view["workloads"][0])
    return dict(frames=frames,claims=[dict(text=r["text"],verdict=r["verdict"]) for r in checked["results"]])


if __name__=="__main__":
    template=Path(__file__).with_name("demo_replay.html").read_text(encoding="utf-8")
    Path("Readback-Demo.html").write_text(template.replace("/*REPLAY*/",json.dumps(replay()).replace("<",r"\u003c")),encoding="utf-8")
