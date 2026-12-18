"""Optional, single-writer Deployment observer. No model calls or Kubernetes writes."""
import asyncio
import monitor_delivery as delivery
import json
import os
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path

from incident_analytics import severity, setup_changes, record_change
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
            db.execute("CREATE INDEX IF NOT EXISTS monitor_dates ON monitor_events(scope,opened)")
            setup_changes(db)
            delivery.setup(db)
            db.execute("BEGIN IMMEDIATE")
            active={r["uid"]:r for r in db.execute(
                "SELECT id,uid,opened FROM monitor_events WHERE scope=? AND recovered IS NULL",(self.scope,))}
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
                    event = db.execute("""INSERT INTO monitor_events(scope,uid,name,reason,opened,baseline)
                                  VALUES (?,?,?,?,?,?)""",(self.scope,uid,row["name"],row["reason"],
                                                          stamp,json.dumps(row)))
                    record_change(db,event.lastrowid,stamp,row)
                    delivery.queue(db, event.lastrowid, "Opened", row["name"])
                elif uid in active and row["state"]=="Healthy" and stamp>active[uid]["opened"]:
                    if count>=3 and stamp-first>=10:
                        db.execute("""UPDATE monitor_events SET recovered=?,final=?
                            WHERE scope=? AND uid=? AND recovered IS NULL""",
                            (stamp,json.dumps(row),self.scope,uid))
                        delivery.queue(db, active[uid]["id"], "Recovered", row["name"])
                    else:
                        row["state"]="Recovering"
                        row["reason"]=f"{count} stable samples"
                if uid in active and stamp > active[uid]["opened"]:
                    record_change(db,active[uid]["id"],stamp,row)
            events=[dict(r) for r in db.execute("""SELECT id,name,uid,opened,recovered,reason,
                json_extract(baseline,'$.available') AS available, json_extract(baseline,'$.desired') AS desired
                FROM monitor_events WHERE scope=? ORDER BY recovered IS NULL DESC,id DESC LIMIT 50""",(self.scope,))]
            for e in events:
                e["severity"] = severity(e.pop("available"), e.pop("desired"))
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


def publish(observer):
    with closing(sqlite3.connect(observer.path, timeout=3)) as db, db:
        delivery.setup(db)
        db.execute("CREATE TABLE IF NOT EXISTS monitor_state(scope TEXT PRIMARY KEY, data TEXT)")
        waiting, failed = db.execute("""SELECT count(*),coalesce(sum(attempts>=6),0)
            FROM delivery WHERE delivered IS NULL""").fetchone()
        try:
            delivery.endpoints()
            invalid = False
        except (OSError, TypeError, ValueError, AttributeError):
            invalid = True
        observer.view = dict(observer.view, pending=waiting-failed, failed=failed, invalidHooks=invalid)
        db.execute("INSERT OR REPLACE INTO monitor_state VALUES (?,?)",
                   (observer.scope, json.dumps(observer.view)))


def current(observer):
    if os.getenv("READBACK_STANDBY") != "1":
        return observer.view
    try:
        with closing(sqlite3.connect(observer.path, timeout=1)) as db:
            record = db.execute("SELECT data FROM monitor_state WHERE scope=?", (observer.scope,)).fetchone()
            if record:
                return json.loads(record[0])
    except (sqlite3.Error, ValueError):
        pass
    return {"enabled": True, "status": "Unavailable", "incidents": [], "workloads": []}


def acquire(path):
    # Local Linux filesystem only. Kernel releases the lock on worker exit.
    import fcntl
    handle = open(str(path)+".leader", "a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


async def loop(observer, config):
    lock = None
    standby = os.getenv("READBACK_STANDBY") == "1"
    try:
        while True:
            if standby and lock is None:
                lock = acquire(observer.path)
                if lock is None:
                    await asyncio.sleep(2)
                    continue
            if standby:
                prior = await asyncio.to_thread(current, observer)
                observer.view.update(incidents=prior.get("incidents", []), active=prior.get("active", 0))
            await asyncio.to_thread(poll, observer, config)
            try:
                await asyncio.to_thread(publish, observer)
            except sqlite3.Error:
                observer.unavailable()
            await asyncio.sleep(5)
    finally:
        if lock:
            lock.close()


async def dispatch(path):
    while True:
        try:
            await asyncio.to_thread(delivery.deliver, path)
        except Exception:
            import logging
            logging.error("Readback delivery queue unavailable")
        await asyncio.sleep(3)


@asynccontextmanager
async def lifespan(app):
    tasks = []
    if "READBACK_USERS_FILE" in os.environ:
        from operator_access import policy
        policy()
    if os.getenv("READBACK_MONITOR") == "1":
        from verification_audit import connect, check
        config = [os.getenv("READBACK_LIVE_"+k) for k in ("KUBECTL","CONTEXT","NAMESPACE","KUBECONFIG")]
        path = os.getenv("READBACK_AUDIT_PATH","")
        if not all(config) or not Path(path).is_absolute():
            raise RuntimeError("Monitoring requires configured reader and absolute audit path")
        with closing(connect(path)) as db:
            check(db)
        observer = Observer(path,digest(config[1:3]))
        app.state.observer = observer
        tasks.append(asyncio.create_task(loop(observer,config)))
        if "READBACK_WEBHOOKS_FILE" in os.environ:
            tasks.append(asyncio.create_task(dispatch(path)))
    app.state.tasks = tasks
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        app.state.observer = None
