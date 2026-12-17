"""Offline metric projection primitive; not yet connected to private captures."""
import csv
import io
import math

UNITS=frozenset({"percent","bytes","seconds","milliseconds","count","cores"})
FIELDS=("namespace","series","timestamp","value","unit")

def project_metrics(raw):
    """Return numeric observations and local-only identity mapping.
    Never transmit the mapping. Unknown schemas fail closed.
    """
    if not isinstance(raw,str) or len(raw)>2_000_000:
        raise ValueError("Invalid metric input size")
    reader=csv.DictReader(io.StringIO(raw))
    if reader.fieldnames!=list(FIELDS):
        raise ValueError("Unsupported metric schema")
    series={}
    times={}
    observations=[]
    for row in reader:
        if len(observations)>=10000:
            raise ValueError("Too many metric observations")
        if set(row)!=set(FIELDS) or any(not isinstance(v,str) or not v for v in row.values()):
            raise ValueError("Malformed metric row")
        if row["unit"] not in UNITS:
            raise ValueError("Unsupported metric unit")
        try:
            value=float(row["value"])
        except ValueError:
            raise ValueError("Invalid numeric metric") from None
        if not math.isfinite(value):
            raise ValueError("Nonfinite metric")
        key=(row["namespace"],row["series"])
        alias=series.setdefault(key,"series_"+str(len(series)+1))
        timestamp=times.setdefault(row["timestamp"],"time_"+str(len(times)+1))
        observations.append({"series":alias,"timestamp":timestamp,"value":value,"unit":row["unit"]})
    return observations,{"series":series,"timestamps":times}


def project_kubernetes(raw):
    """Project text captures only; mapping must stay local."""
    import json
    from secure_gateway import project_with_mapping
    if not isinstance(raw,str) or len(raw)>2_000_000:
        raise ValueError("Invalid Kubernetes input size")
    document=json.loads(raw)
    if not isinstance(document,dict) or len(document)>1000:
        raise ValueError("Unsupported Kubernetes capture")
    if any(not isinstance(k,str) or not isinstance(v,str) for k,v in document.items()):
        raise ValueError("Unsupported Kubernetes capture entries")
    # Only known text commands; exclude YAML, describe and arbitrary commands.
    import re
    allowed=re.compile(r"kubectl get pods(?: -n [a-z0-9][a-z0-9.-]{0,252})?(?: -o wide)?")
    selected={k:v for k,v in document.items() if allowed.fullmatch(k)}
    projection,mapping=project_with_mapping(selected)
    if len(projection["observations"])>10000:
        raise ValueError("Too many Kubernetes observations")
    return projection,mapping


def project_logs(raw):
    """Counts lexical matches, not confirmed incidents. Mapping stays local."""
    import json
    import re
    if not isinstance(raw,str) or len(raw)>2_000_000:
        raise ValueError("Invalid log input size")
    document=json.loads(raw)
    if not isinstance(document,dict) or len(document)>1000:
        raise ValueError("Unsupported log capture")
    patterns={"timeout":r"\btimeout\b","connection_refused":r"\bconnection refused\b",
              "oom":r"\b(?:oom|oomkilled|out of memory)\b","error":r"\berror\b"}
    rows=[]
    mapping={}
    for key,value in document.items():
        if not isinstance(value,str):
            raise ValueError("Unsupported log stream")
        alias="stream_"+str(len(mapping)+1)
        mapping[alias]=key
        rows.append({"stream":alias,"counts":{category:len(re.findall(pattern,value,re.I)) for category,pattern in patterns.items()}})
    return {"schema":"restricted-log-counts-v1","observations":rows},mapping


def project_ownership(items):
    """Project UID-backed ownership candidates, never raw resource fields.
    Input must be a locally parsed list; no YAML parsing or file access here.
    """
    if not isinstance(items,list) or len(items)>10000:
        raise ValueError("Invalid resource list")
    kinds={"Pod","ReplicaSet","Deployment"}
    aliases={}
    nodes=[]
    edges=[]
    def alias(key):
        return aliases.setdefault(key,"resource_"+str(len(aliases)+1))
    for item in items:
        if not isinstance(item,dict):
            raise ValueError("Invalid resource")
        kind=item.get("kind")
        if kind not in kinds: continue
        m=item.get("metadata",{})
        if not isinstance(m,dict): raise ValueError("Invalid metadata")
        key=(m.get("namespace"),kind,m.get("name"),m.get("uid"))
        if not all(isinstance(v,str) and v for v in key): continue
        child=alias(key)
        nodes.append({"entity":child,"kind":kind})
        refs=m.get("ownerReferences",[])
        if not isinstance(refs,list) or len(refs)>100:
            raise ValueError("Invalid owner references")
        for ref in refs:
            if not isinstance(ref,dict): raise ValueError("Invalid owner reference")
            if ref.get("controller") is not True: continue
            if (kind,ref.get("kind")) not in {("Pod","ReplicaSet"),("ReplicaSet","Deployment")}: continue
            parent=(key[0],ref.get("kind"),ref.get("name"),ref.get("uid"))
            if not all(isinstance(v,str) and v for v in parent): continue
            edges.append({"child":child,"parent":alias(parent)})
    return {"schema":"restricted-ownership-v1","nodes":nodes,"owner_references":edges},{v:k for k,v in aliases.items()}
