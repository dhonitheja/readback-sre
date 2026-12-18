"""Local-only identity resolution from structured Kubernetes resources."""
import re
import json
import hashlib
from benchmark_projection import assemble, checked_payload
from benchmark_multisource import validate_claim, compare, rule

def identity(value):
    if not isinstance(value,dict) or set(value) not in ({"namespace","kind","name"},{"namespace","kind","name","uid"}):
        raise ValueError("Invalid identity")
    for key in ("namespace","name"):
        if not isinstance(value[key],str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}",value[key]):
            raise ValueError("Invalid resource name")
    if value["kind"] not in ("Pod","ReplicaSet","Deployment"):
        raise ValueError("Invalid kind")
    if "uid" in value and (not isinstance(value["uid"],str) or not re.fullmatch(r"[A-Za-z0-9-]{1,128}",value["uid"])):
        raise ValueError("Invalid UID")
    return value

def validate_named(claim):
    if not isinstance(claim,dict) or set(claim)!={"source","resource","predicate","expected"}:
        raise ValueError("Invalid named claim")
    resource=identity(claim["resource"])
    source=claim["source"]
    predicate=claim["predicate"]
    expected=claim["expected"]
    if source=="ownership":
        parent=identity(expected)
        if (resource["kind"],parent["kind"]) not in (("Pod","ReplicaSet"),("ReplicaSet","Deployment")):
            raise ValueError("Invalid controller kind")
        validate_claim({"source":source,"entity":"resource_1","predicate":predicate,"expected":"resource_2"})
    elif source=="kubernetes" and resource["kind"]=="Pod" and predicate in ("phase","pod_restart_count"):
        validate_claim({"source":source,"entity":"entity_1","predicate":predicate,"expected":expected})
    else:
        raise ValueError("Unsupported named predicate")

def verify_named(items,claims,namespace,*,include_observed=False):
    for claim in claims:
        validate_named(claim)
        if claim["resource"]["namespace"]!=namespace or (claim["source"]=="ownership" and claim["expected"]["namespace"]!=namespace):
            raise ValueError("Outside configured namespace")
    payload,digest,mappings=assemble(resources=items)
    document=checked_payload(payload,digest)
    ownership=document["sources"]["ownership"]["data"]
    captured={n["entity"] for n in ownership["nodes"]}
    mapping=mappings["ownership"]
    pods={}
    observations=[]
    for alias,key in mapping.items():
        if alias not in captured or key[1]!="Pod":
            continue
        matches=[r for r in items if r.get("kind")=="Pod" and tuple(r.get("metadata",{}).get(k) for k in ("namespace","name","uid"))==(key[0],key[2],key[3])]
        if len(matches)!=1:
            continue
        entity="entity_"+alias.split("_")[1]
        pods[alias]=entity
        status=matches[0].get("status",{})
        phase=status.get("phase")
        if phase in ("Pending","Running","Succeeded","Failed","Unknown"):
            observations.append({"entity":entity,"predicate":"phase","value":phase})
        # Sum only when all declared regular containers have a status.
        spec=matches[0].get("spec",{})
        containers=spec.get("containers",[])
        statuses=status.get("containerStatuses",[])
        names=[c.get("name") for c in containers]
        seen=[c.get("name") for c in statuses]
        counts=[c.get("restartCount") for c in statuses]
        if names and len(set(names))==len(names)==len(seen) and set(names)==set(seen) and all(type(n) is int and 0<=n<=1000000 for n in counts) and sum(counts)<=1000000:
            observations.append({"entity":entity,"predicate":"pod_restart_count","value":sum(counts)})
    document["sources"]["kubernetes"]={"coverage":"provided","data":{"schema":"restricted-observations-v1","observations":observations}}
    payload=json.dumps(document,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    digest=hashlib.sha256(payload).hexdigest()
    checked_payload(payload,digest)
    def resolve(resource):
        matches=[a for a,k in mapping.items() if a in captured and k[:3]==(resource["namespace"],resource["kind"],resource["name"])]
        if len(matches)!=1:
            return None
        a=matches[0]
        return a if "uid" not in resource or mapping[a][3]==resource["uid"] else None
    results=[]
    for index,c in enumerate(claims):
        alias=resolve(c["resource"])
        expected=resolve(c["expected"]) if c["source"]=="ownership" else c["expected"]
        entity=pods.get(alias) if c["source"]=="kubernetes" else alias
        if entity is None or expected is None:
            results.append({"claim_index":index,"verdict":"INSUFFICIENT_TELEMETRY","reason":"identity_unresolved"})
            continue
        result=compare(payload,digest,{"source":c["source"],"entity":entity,"predicate":c["predicate"],"expected":expected},rule)
        results.append({"claim_index":index,"verdict":result["deterministic"],"evidence_input_sha256":result["input_sha256"],"comparator_seconds":result["deterministic_seconds"]})
        if include_observed and c["source"] == "kubernetes" and result["deterministic"] in ("VERIFIED", "CONTRADICTED"):
            values = {o["value"] for o in observations if o["entity"] == entity and o["predicate"] == c["predicate"]}
            if len(values) == 1:
                results[-1]["observed"] = values.pop()
        if include_observed and c["source"] == "ownership" and result["deterministic"] in ("VERIFIED", "CONTRADICTED"):
            parents = {r["parent"] for r in ownership["owner_references"] if r["child"] == alias}
            if len(parents) == 1:
                _, kind, name, _ = mapping[next(iter(parents))]
                results[-1]["observed"] = f"{kind} {name}"
    return digest,results
