"""50 authored synthetic controls; no private data or network access."""
import argparse
import hashlib
import json
from benchmark_multisource import compare, rule
from benchmark_projection import assemble

V,C,I="VERIFIED","CONTRADICTED","INSUFFICIENT_TELEMETRY"

def fixtures():
    def resource(kind,name,uid,refs=()):
        return {"kind":kind,"metadata":{"namespace":"demo","name":name,"uid":uid,"ownerReferences":list(refs)}}
    def ref(name,uid):
        return {"kind":"ReplicaSet","name":name,"uid":uid,"controller":True}
    resources=[resource("Pod","a","p1",[ref("rs","r1")]),resource("ReplicaSet","rs","r1"),
               resource("ReplicaSet","other","r2"),resource("Pod","b","p2",[ref("rs","wrong")]),
               resource("Pod","c","p3",[ref("rs","r1"),ref("other","r2")])]
    return assemble(metrics="namespace,series,timestamp,value,unit\ndemo,cpu,t1,80,percent\ndemo,cpu,t2,90,percent\ndemo,cpu,t2,95,percent\ndemo,cpu,t3,0,percent\n",
        kubernetes=json.dumps({"kubectl get pods -n demo":"NAME READY STATUS RESTARTS AGE\na 1/1 Running 0 1m\n"}),
        logs=json.dumps({"demo/a":"timeout timeout error connection refused oom"}),resources=resources)[:2]

def cases():
    rows=[]
    def add(group,source,entity,expected,gold,**fields):
        rows.append((group,dict(source=source,entity=entity,expected=expected,**fields),gold))
    for value,gold in [("Running",V),("Pending",C),("Error",C),("Completed",C),("Unknown",C),("OOMKilled",C),("Terminating",C),("CrashLoopBackOff",C)]:
        add("status","kubernetes","entity_1",value,gold,predicate="display_status")
    for value in range(6):
        add("restart","kubernetes","entity_1",value,V if value==0 else C,predicate="pod_restart_count")
    for t,v,gold in [(1,80,V),(1,81,C),(1,0,C),(1,79,C),(3,0,V),(3,1,C),(2,90,I),(4,80,I)]:
        add("metrics","metrics","series_1",v,gold,timestamp="time_"+str(t),unit="percent")
    for p,v,gold in [("timeout",2,V),("timeout",1,C),("error",1,V),("error",0,C),("oom",1,V),("oom",2,C),("connection_refused",1,V),("connection_refused",0,C)]:
        add("logs","logs","stream_1",v,gold,predicate=p)
    for child,parent,gold in [(1,2,V),(1,3,C),(4,2,I),(4,3,I),(6,2,I),(6,3,I),(9,2,I),(1,9,I)]:
        add("ownership","ownership","resource_"+str(child),"resource_"+str(parent),gold,predicate="controller_parent")
    for t in (4,5,6):
        add("missing","metrics","series_1",80,I,timestamp="time_"+str(t),unit="percent")
    for entity in ("stream_2","stream_3","stream_4"):
        add("missing","logs",entity,0,I,predicate="error")
    return rows

def run():
    payload,digest=fixtures()
    rows=[]
    for group,claim,gold in cases():
        result=compare(payload,digest,claim,rule)
        rows.append(dict(id=len(rows)+1,group=group,expected=gold,claim=claim,**result))
    base=dict(source="metrics",entity="series_1",expected=80,timestamp="time_1",unit="percent")
    invalid=[dict(base,secret="synthetic-secret"),dict(base,entity="raw-name"),dict(base,expected=True),
             dict(base,expected=float("inf")),dict(base,unit="unknown"),base]
    security=[]
    for n,claim in enumerate(invalid):
        called=[]
        try:
            compare(payload,"0"*64 if n==5 else digest,claim,lambda raw:called.append(raw) or V)
            rejected=False
        except ValueError:
            rejected=True
        security.append(dict(id=45+n,passed=rejected and not called))
    correct=sum(r["deterministic"]==r["expected"] for r in rows)
    f1=[]
    for label in (V,C,I):
        tp=sum(r["expected"]==r["deterministic"]==label for r in rows)
        fp=sum(r["expected"]!=label and r["deterministic"]==label for r in rows)
        fn=sum(r["expected"]==label and r["deterministic"]!=label for r in rows)
        f1.append(2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0)
    passed=correct+sum(r["passed"] for r in security)
    return {"scope":"authored synthetic controls; rule callback is not an independent model",
            "total":len(rows)+len(security),"passed":passed,"accuracy":correct/len(rows),
            "macro_f1":sum(f1)/3,"false_verified":sum(r["expected"]!=V and r["deterministic"]==V for r in rows),
            "mean_latency_ms":1000*sum(r["deterministic_seconds"] for r in rows)/len(rows),
            "paid_api_calls":0,"rows":rows,"security":security}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output")
    args=parser.parse_args()
    report=run()
    if args.output:
        with open(args.output,"x",encoding="utf-8") as f:
            json.dump(report,f,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k not in ("rows","security")},indent=2))
    for row in report["rows"]:
        if row["expected"]!=row["deterministic"]: print("FAIL",row)
    for row in report["security"]:
        if not row["passed"]: print("FAIL",row)
    return int(report["passed"]!=report["total"])

if __name__=="__main__":
    raise SystemExit(main())
