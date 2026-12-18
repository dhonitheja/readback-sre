"""Local SQLite journal; detects edits, not privileged full-chain rewrite or truncation."""
from contextvars import ContextVar
import os
import json
import hashlib
import sqlite3
import time
import uuid
from pathlib import Path

actor = ContextVar("operator", default=None)

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

def connect(path):
    if not Path(path).is_absolute():
        raise ValueError("Audit path must be absolute")
    db=sqlite3.connect(path,timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS audit (seq INTEGER PRIMARY KEY, record TEXT NOT NULL, hash TEXT NOT NULL)")
    return db

def check(db):
    previous="0"*64
    count=0
    for seq,raw,stored in db.execute("SELECT seq,record,hash FROM audit ORDER BY seq"):
        record=json.loads(raw)
        count+=1
        if seq!=count or record["previous"]!=previous or digest(record)!=stored:
            raise RuntimeError("Audit integrity failure")
        previous=stored
    return count,previous

def append(path,source,claims,result,elapsed):
    db=connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        count,previous=check(db)
        record={"schema":"readback-audit-v1","id":uuid.uuid4().hex,"timestamp":time.time(),
                "source":source,"claim_sha256":digest(claims),"elapsed_seconds":elapsed,
                "results":[{"claim_index":r["claim_index"],"verdict":r["verdict"],
                            "evidence_input_sha256":r.get("evidence_input_sha256")} for r in result["results"]],
                "previous":previous}
        if actor.get():
            record["actor"]=actor.get()
        fingerprint=digest(record)
        db.execute("INSERT INTO audit VALUES (?,?,?)",(count+1,canonical(record).decode(),fingerprint))
        if source=="/v1/inspect/live":
            from incident_store import enabled, retain
            if enabled():
                retain(db,record,count+1,result)
        db.commit()
        return {"id":record["id"],"sha256":fingerprint}
    finally:
        db.close()

def record_result(source,claims,result,elapsed):
    path=os.environ.get("READBACK_AUDIT_PATH")
    if not path:
        return result
    try:
        receipt=append(path,source,claims,result,elapsed)
    except (OSError,sqlite3.Error,ValueError,RuntimeError,KeyError):
        raise RuntimeError("Audit unavailable") from None
    return {**result,"audit":receipt}

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("path")
    args=parser.parse_args()
    if not Path(args.path).is_file():
        raise SystemExit("Audit journal not found")
    db=connect(args.path)
    try:
        count,head=check(db)
        print(json.dumps({"records":count,"head_sha256":head,"chain_valid":True}))
    finally:
        db.close()
