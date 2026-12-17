"""Offline projection assembly. Caller supplies approved development inputs.
No file access, model calls, or automatic export of identity mappings.
"""
import hashlib
import json
from benchmark_sanitizer import project_metrics, project_kubernetes, project_logs, project_ownership

def assemble(*,kubernetes=None,metrics=None,logs=None,resources=None):
    sources={}
    mappings={}
    for name,raw,project in (
        ("kubernetes",kubernetes,project_kubernetes),
        ("metrics",metrics,project_metrics),
        ("logs",logs,project_logs),
        ("ownership",resources,project_ownership)):
        if raw is None:
            sources[name]={"coverage":"missing","data":None}
            continue
        data,mapping=project(raw)
        sources[name]={"coverage":"provided","data":data}
        mappings[name]=mapping
    payload=json.dumps({"schema":"restricted-multisource-v1","sources":sources},
                       sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    return payload,hashlib.sha256(payload).hexdigest(),mappings

def checked_payload(payload,digest):
    if not isinstance(payload,bytes) or hashlib.sha256(payload).hexdigest()!=digest:
        raise ValueError("Projection integrity mismatch")
    document=json.loads(payload)
    if document.get("schema")!="restricted-multisource-v1":
        raise ValueError("Unsupported projection schema")
    return document
