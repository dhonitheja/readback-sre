"""Opt-in local incident archive. Only the collector supplies snapshot content."""
import json
import os
import re
import sqlite3
import time
from fastapi import HTTPException
from verification_audit import canonical, check, connect, digest


def enabled():
    return bool(os.getenv("READBACK_AUDIT_PATH") and os.getenv("READBACK_SAVE_INCIDENTS") == "1")


def scope():
    return digest([os.getenv("READBACK_LIVE_"+key) for key in ("CONTEXT","NAMESPACE")])


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS captures(
        id TEXT PRIMARY KEY, scope TEXT, seq INTEGER UNIQUE, data TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS investigations(
        id TEXT PRIMARY KEY, scope TEXT, name TEXT, modified REAL, approved REAL,
        samples TEXT, version INTEGER, state TEXT)""")


def retain(db, record, seq, result):
    schema(db)
    db.execute("INSERT INTO captures VALUES(?,?,?,?)",
               (record["id"],scope(),seq,canonical(result).decode()))
    # Unpinned captures are a short staging buffer. Pinned evidence survives restarts.
    db.execute("""DELETE FROM captures WHERE seq <= ?
        AND id NOT IN (SELECT id FROM investigations)
        AND id NOT IN (SELECT value FROM investigations,json_each(samples))""",(seq-100,))


def capture(db, key):
    row = db.execute("""SELECT c.data,a.record,a.hash FROM captures c
        JOIN audit a ON c.seq=a.seq WHERE c.id=? AND c.scope=?""",(key,scope())).fetchone()
    if not row:
        raise HTTPException(409,"Capture unavailable. Inspect again.")
    data, record = json.loads(row[0]), json.loads(row[1])
    if (record["id"]!=key or record["source"]!="/v1/inspect/live" or
        data["results"]!=record["results"] or
        digest({k:v for k,v in data.items() if k!="results"})!=record["results"][0]["evidence_input_sha256"]):
        raise RuntimeError("Invalid snapshot")
    data["audit"]={"id":key,"sha256":row[2]}
    return data


def archive(doc):
    if not enabled():
        if doc is None:
            return {"enabled":False,"cases":[]}
        raise HTTPException(409,"Restart with -SaveIncidents and an audit path.")
    db=connect(os.environ["READBACK_AUDIT_PATH"])
    db.row_factory=sqlite3.Row
    try:
        schema(db)
        db.execute("BEGIN IMMEDIATE" if doc else "BEGIN")
        check(db)
        result=operate(db,doc)
        db.commit()
        return result
    finally:
        db.close()


def operate(db,doc):
    if doc is None:
        rows=db.execute("""SELECT id,name,modified,approved,version,state FROM investigations
            WHERE scope=? ORDER BY modified DESC""",(scope(),))
        return {"enabled":True,"cases":[dict(r) for r in rows]}
    fields={"open":set(),"pin":set(),"approve":{"version"},"sample":{"version","sample","reset"}}
    if not isinstance(doc,dict) or doc.get("action") not in fields or set(doc)!={"action","id"}|fields[doc["action"]]:
        raise HTTPException(422,"Unknown investigation action")
    action,key=doc["action"],doc["id"]
    if not re.fullmatch("[0-9a-f]{32}",key):
        raise HTTPException(422,"Invalid incident ID")
    row=db.execute("SELECT * FROM investigations WHERE id=? AND scope=?",(key,scope())).fetchone()
    before=capture(db,key)
    owner=before["chain"][-1]
    now=time.time()
    if action=="pin" and not row and owner["kind"]=="Deployment":
        db.execute("INSERT INTO investigations VALUES(?,?,?,?,?,?,?,?)",
                   (key,scope(),owner["name"],now,None,"[]",1,"Pinned"))
        return {"version":1}
    if not row:
        raise HTTPException(409,"Investigation unavailable")
    samples=json.loads(row["samples"])
    if action=="open":
        return {"version":row["version"],"before":before,"approved":row["approved"],
                "samples":[capture(db,s) for s in samples]}
    if type(doc.get("version")) is not int or doc["version"]!=row["version"]:
        raise HTTPException(409,"Saved investigation changed. Reopen it before continuing.")
    approved=row["approved"]
    if action=="approve" and not approved:
        approved=now
    elif action=="sample" and approved:
        next_data=capture(db,doc["sample"])
        prior=capture(db,samples[-1]) if samples else before
        if (next_data["chain"][-1]!=owner or
            next_data["capture"]["started_unix"]<=max(prior["capture"]["finished_unix"],approved)):
            raise HTTPException(409,"Different deployment or stale sample")
        if type(doc["reset"]) is not bool:
            raise HTTPException(422,"Invalid series marker")
        samples=([doc["sample"]] if doc["reset"] else samples+[doc["sample"]])[-12:]
    else:
        raise HTTPException(409,"Review the saved investigation first")
    db.execute("""UPDATE investigations SET modified=?, approved=?, samples=?, version=version+1,
                state=? WHERE id=?""",(now,approved,json.dumps(samples),"Sampled" if samples else "Approved",key))
    return {"version":row["version"]+1,"approved":approved}
