"""Standalone browser console served by the existing verification API."""
import os
import sqlite3
import json
from pathlib import Path
from collections import Counter
from verification_audit import check

def history():
    path=os.environ.get("READBACK_AUDIT_PATH")
    if not path:
        return {"state":"disabled","records":[]}
    p=Path(path)
    if not p.is_absolute():
        raise ValueError("Invalid audit path")
    if not p.is_file():
        return {"state":"empty","records":[]}
    db=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=5)
    try:
        db.execute("BEGIN")
        count,head=check(db)
        rows=[]
        counts=Counter()
        elapsed=0
        for raw, in db.execute("SELECT record FROM audit"):
            record=json.loads(raw)
            counts.update(r["verdict"] for r in record["results"])
            elapsed+=record["elapsed_seconds"]
        for raw,h in db.execute("SELECT record,hash FROM audit ORDER BY seq DESC LIMIT 100"):
            rows.append({**json.loads(raw),"sha256":h})
        return {"state":"valid","count":count,"head_sha256":head,"verdicts":dict(counts),"mean_seconds":elapsed/count if count else None,"records":rows}
    finally:
        db.close()

HTML = Path(__file__).with_name("verification_console.html").read_text(encoding="utf-8")

# Serve the production build under the console's existing restrictive CSP.
_ui = Path(__file__).with_name("console-ui")
HTML = HTML.replace("/* dashboard styles */", (_ui/"dashboard.css").read_text(encoding="utf-8"))
HTML = HTML.replace("/* dashboard bundle */", (_ui/"dashboard.js").read_text(encoding="utf-8"))
