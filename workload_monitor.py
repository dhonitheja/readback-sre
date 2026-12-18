"""Optional, single-process Deployment observer. No model calls or Kubernetes writes."""
import asyncio
import json
import os
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path

from incident_signals import observations, replicas
from kubernetes_evidence import collect
from resource_identity import identity
from verification_audit import digest


def summarize(items):
    if len(items)>500:
        raise ValueError("Demo namespace limit exceeded")
    deployments, groups = {}, {}
    for obj in items:
        kind, meta = obj["kind"], obj["metadata"]
        ref = identity(dict(kind=kind, **{k:meta[k] for k in ("namespace","uid","name")}))
        if kind=="Deployment":
            if ref["uid"] in deployments:
                raise ValueError("Duplicate deployment")
            deployments[ref["uid"]]=(ref, obj)
        if kind=="Pod":
            pod=observations(items,ref)
            if pod["chain"][-1]["kind"]=="Deployment":
                groups.setdefault(pod["chain"][-1]["uid"],[]).append(pod)
    rows=[]
    for uid,(ref,obj) in deployments.items():
        rep=replicas(obj)
        pods=groups.get(uid,[])
        desired=rep.get("desired")
        complete=(rep["state"]=="matched" and desired and rep["updated"]==desired and
                  len(pods)==desired and not obj["metadata"].get("deletionTimestamp"))
        failures, counters, names=[],{},[]
        for pod in pods:
            if pod["terminating"]:
                complete=False
                continue
            resource=pod["chain"][0]
            names.append(resource["name"])
            regular=[c for c in pod["containers"] if c["group"]=="containers"]
            if pod["ready"]!="True" or not regular:
                complete=False
            for c in pod["containers"]:
                if c["state"] in ("CrashLoopBackOff","ImagePullBackOff","ErrImagePull","Error","OOMKilled"):
                    failures.append(c["name"]+" · "+c["state"])
                if c["group"]=="containers":
                    if c["state"]!="running" or c["restarts"] is None:
                        complete=False
                    counters[resource["uid"]+"/"+c["name"]]=c["restarts"]
        state="Unknown"
        if not obj["metadata"].get("deletionTimestamp"):
            if desired==0:
                state="Scaled down"
            elif failures:
                state="Failing"
            elif complete:
                state="Healthy"
            elif desired and rep["available"]<desired:
                state="Below target"
        rows.append(dict(uid=uid,name=ref["name"],state=state,desired=desired,
                         available=rep.get("available"),pods=sorted(names),counters=counters,
                         generation=rep.get("generation"),reason=next(iter(failures),state)))
    return sorted(rows,key=lambda r:r["name"])


class Observer:
    def __init__(self,path,scope):
        self.path=path
        self.scope=scope
        self.previous={}
        self.streak={}
        self.last=None
        self.view={"enabled":True,"status":"Starting","workloads":[],"incidents":[]}

    def unavailable(self):
        self.previous.clear()
        self.streak.clear()
        self.last=None
        self.view={**self.view,"status":"Unavailable","workloads":[]}

    def sample(self,items,stamp):
        rows=summarize(items)
        if self.last is None or not 0<stamp-self.last<=30:
            self.streak.clear()
            self.previous.clear()
        with closing(sqlite3.connect(self.path,timeout=3)) as db, db:
            db.row_factory=sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS monitor_events(
                id INTEGER PRIMARY KEY, scope TEXT, uid TEXT, name TEXT, reason TEXT,
                opened REAL, recovered REAL, baseline TEXT, final TEXT)""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_open_event
                ON monitor_events(scope,uid) WHERE recovered IS NULL""")
            db.execute("BEGIN IMMEDIATE")
            active={r["uid"]:r for r in db.execute(
                "SELECT uid,opened FROM monitor_events WHERE scope=? AND recovered IS NULL",(self.scope,))}
            self.streak={k:v for k,v in self.streak.items() if k in {r["uid"] for r in rows}}
            for row in rows:
                uid=row["uid"]
                previous=self.previous.get(uid,{})
                delta=sum(max(0,n-previous[k]) for k,n in row["counters"].items()
                          if n is not None and previous.get(k) is not None)
                row["increase"]=delta if previous.keys() & row["counters"].keys() and all(
                    n is not None and previous.get(k) is not None and n>=previous[k]
                    for k,n in row["counters"].items()) and previous.keys()==row["counters"].keys() else None
                if delta>=2:
                    row.update(state="Failing",reason="Restart spike · at least "+str(delta)+" new restarts")
                signature=digest([row["state"],row["generation"],
                                  row["counters"] if row["state"]=="Healthy" else None])
                last,count,first=self.streak.get(uid,(None,0,stamp))
                if signature!=last:
                    count,first=0,stamp
                count+=1
                self.streak[uid]=(signature,count,first)
                if uid not in active and (row["state"]=="Failing" or
                        (row["state"]=="Below target" and count>=2)):
                    db.execute("""INSERT INTO monitor_events(scope,uid,name,reason,opened,baseline)
                                  VALUES (?,?,?,?,?,?)""",(self.scope,uid,row["name"],row["reason"],
                                                          stamp,json.dumps(row)))
                elif uid in active and row["state"]=="Healthy" and stamp>active[uid]["opened"]:
                    if count>=3 and stamp-first>=10:
                        db.execute("""UPDATE monitor_events SET recovered=?,final=?
                            WHERE scope=? AND uid=? AND recovered IS NULL""",
                            (stamp,json.dumps(row),self.scope,uid))
                    else:
                        row["state"]="Recovering"
                        row["reason"]=f"{count} stable samples"
            events=[dict(r) for r in db.execute("""SELECT id,name,uid,opened,recovered,reason
                FROM monitor_events WHERE scope=? ORDER BY recovered IS NULL DESC,id DESC LIMIT 50""",(self.scope,))]
            opened=db.execute("SELECT count(*) FROM monitor_events WHERE scope=? AND recovered IS NULL",
                              (self.scope,)).fetchone()[0]
        self.last=stamp
        self.previous={r["uid"]:r["counters"] for r in rows}
        self.view=dict(enabled=True,status="Live",captured=stamp,workloads=rows,incidents=events,active=opened)


def poll(observer,config):
    try:
        items,start,end=collect(*config,structured_only=True)
        if not 0<=end-start<=20:
            raise ValueError("Slow collection")
        observer.sample(items,start)
    except Exception:
        # Avoid exposing subprocess arguments, raw telemetry and local paths.
        observer.unavailable()


async def loop(observer,config):
    while True:
        await asyncio.to_thread(poll,observer,config)
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app):
    task=None
    if os.getenv("READBACK_MONITOR")=="1":
        config=[os.getenv("READBACK_LIVE_"+k) for k in ("KUBECTL","CONTEXT","NAMESPACE","KUBECONFIG")]
        path=os.getenv("READBACK_AUDIT_PATH","")
        if not all(config) or not Path(path).is_absolute():
            raise RuntimeError("Monitoring requires configured reader and absolute audit path")
        observer=Observer(path,digest(config[1:3]))
        app.state.observer=observer
        task=asyncio.create_task(loop(observer,config))
    try:
        yield
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            app.state.observer=None
