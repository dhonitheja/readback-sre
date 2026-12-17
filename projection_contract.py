"""Validate restricted evidence; hashes alone do not establish authenticity."""
import math
import re
from benchmark_sanitizer import UNITS
from secure_gateway import ENUMS, NUMERIC

def require(ok):
    if not ok:
        raise ValueError("Invalid restricted evidence")

def fields(obj,keys):
    require(isinstance(obj,dict) and set(obj)==set(keys.split()))

def alias(v,prefix):
    require(isinstance(v,str) and re.fullmatch(prefix+r"_[1-9][0-9]{0,5}",v))

def rows(v):
    require(isinstance(v,list) and len(v)<=10000)
    return v

def validate(doc):
    fields(doc,"schema sources")
    require(doc["schema"]=="restricted-multisource-v1")
    fields(doc["sources"],"kubernetes metrics logs ownership")
    for name,source in doc["sources"].items():
        fields(source,"coverage data")
        d=source["data"]
        if source["coverage"]=="missing":
            require(d is None)
            continue
        require(source["coverage"]=="provided")
        if name=="metrics":
            for r in rows(d):
                fields(r,"series timestamp value unit")
                alias(r["series"],"series")
                alias(r["timestamp"],"time")
                require(isinstance(r["unit"],str) and r["unit"] in UNITS)
                v=r["value"]
                require(type(v) in (int,float) and abs(v)<=1e100 and math.isfinite(v))
        elif name=="ownership":
            fields(d,"schema nodes owner_references")
            require(d["schema"]=="restricted-ownership-v1")
            kinds={}
            for r in rows(d["nodes"]):
                fields(r,"entity kind")
                alias(r["entity"],"resource")
                require(r["kind"] in ("Pod","ReplicaSet","Deployment"))
                require(r["entity"] not in kinds or kinds[r["entity"]]==r["kind"])
                kinds[r["entity"]]=r["kind"]
            for r in rows(d["owner_references"]):
                fields(r,"child parent")
                alias(r["child"],"resource")
                alias(r["parent"],"resource")
                require(r["child"] in kinds and r["child"]!=r["parent"])
        else:
            fields(d,"schema observations")
            require(d["schema"]==("restricted-observations-v1" if name=="kubernetes" else "restricted-log-counts-v1"))
            for r in rows(d["observations"]):
                if name=="logs":
                    fields(r,"stream counts")
                    alias(r["stream"],"stream")
                    fields(r["counts"],"timeout connection_refused oom error")
                    require(all(type(v) is int and 0<=v<=2000000 for v in r["counts"].values()))
                else:
                    fields(r,"entity predicate value")
                    alias(r["entity"],"entity")
                    p,v=r["predicate"],r["value"]
                    require(isinstance(p,str) and ((p in NUMERIC and type(v) is int and 0<=v<=1000000) or (p in ENUMS and isinstance(v,str) and v in ENUMS[p])))
    return doc
