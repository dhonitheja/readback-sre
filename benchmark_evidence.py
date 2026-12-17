"""Synthetic-only evidence projection. Never accepts a filesystem path or private capture."""
import csv
import io
import json
import hashlib
from synthetic_benchmark import run

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def packages():
    data=run(include_evidence=True)
    evidence=data["evidence"]
    states=json.loads(evidence["k8s_states.json"])
    resources=[]
    for command,value in states.items():
        if not command.endswith(" -o yaml"): continue
        for item in json.loads(value)["items"]:
            kind=item["kind"]
            if kind not in ("Pod","Service","ReplicaSet","Deployment"): continue
            m=item["metadata"]
            resources.append({"kind":kind,"name":m["name"],"namespace":m["namespace"],"uid":m["uid"],
                "labels":{k:v for k,v in m.get("labels",{}).items() if k=="app"},
                "owners":[{k:o[k] for k in ("kind","name","uid","controller")} for o in m.get("ownerReferences",[])],
                "selector":{k:v for k,v in item.get("spec",{}).get("selector",{}).items() if k=="app"}})
    metrics=[{k:r[k] for k in ("namespace","series","timestamp","value","unit")} for r in csv.DictReader(io.StringIO(evidence["metrics.csv"]))]
    logs=json.loads(evidence["logs.json"])
    statuses=[]
    for command,value in states.items():
        if command.endswith(" -o yaml"): continue
        for line in value.splitlines()[1:]:
            fields=line.split()
            if len(fields)>=5:
                statuses.append({"namespace":"demo","name":fields[0],"status":fields[2]})
    out=[]
    for row in data["rows"]:
        claim=row["claim"]
        predicate=claim["predicate"]
        captures={"log_contains":{"logs":logs},"sample_equals":{"metrics":metrics},
                  "display_status":{"statuses":statuses},"selects_pod":{"resources":resources},
                  "owns_pod":{"resources":resources},"root_cause":{"statuses":statuses,"metrics":metrics,"logs":logs,"resources":resources}}[predicate]
        payload={"schema":"synthetic-projection-v1","claim":claim,"evidence":captures}
        raw=canonical(payload)
        out.append({"id":row["id"],"payload":raw,"sha256":hashlib.sha256(raw).hexdigest()})
    return out

def verify_package(package):
    raw=package["payload"]
    if hashlib.sha256(raw).hexdigest()!=package["sha256"]: raise ValueError("Evidence hash mismatch")
    return json.loads(raw)
