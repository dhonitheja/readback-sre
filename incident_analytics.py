"""Read-only, scope-bound analytics over monitor snapshots, independent of pinned cases."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time


def severity(available, desired):
    if type(desired) is not int or desired < 1 or type(available) is not int or available < 0:
        return "Unknown"
    if available == 0:
        return "Critical"
    return "Degraded" if available < desired else "Warning"


def summarize(db, scope, days, now):
    # Use UTC days so DST and workstation timezone changes never shift a bucket.
    start = (int(now // 86400) - days + 1) * 86400
    buckets = [0] * days
    totals = dict(opened=0, recovered=0, mttr=None, affected=0)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitor_events'").fetchone():
        where = "FROM monitor_events WHERE scope=? AND opened BETWEEN ? AND ?"
        params = (scope, start, now)
        row = db.execute("""SELECT count(*), count(recovered), avg(recovered-opened),
                            count(DISTINCT uid) """ + where, params).fetchone()
        totals = dict(zip(totals, row))
        for day, count in db.execute("SELECT CAST((opened-?)/86400 AS INTEGER), count(*) "
                                     + where + " GROUP BY 1", (start, *params)):
            buckets[day] = count
    return dict(**totals, start=start, through=now, counts=buckets)


def guidance(reason, level):
    if "ImagePull" in reason or "ErrImagePull" in reason:
        step = "Check image tag, registry access and pull events for the affected container."
    elif "OOMKilled" in reason:
        step = "Compare peak memory usage with the container limit before changing resources."
    elif "Restart spike" in reason or "CrashLoopBackOff" in reason or "Error" in reason:
        step = "Inspect the previous exit code, startup command and previous container logs."
    else:
        step = "Compare rollout status, scheduling events and readiness probes."
    if level == "Critical":
        step += " Check request failures and traffic routing to assess user impact."
    return step


def snapshot(raw, event):
    item = json.loads(raw)
    if item["uid"] != event["uid"] or item["name"] != event["name"]:
        raise ValueError("Snapshot identity mismatch")
    return {key: item.get(key) for key in
            ("state", "desired", "available", "generation", "pods", "counters")}


def setup_changes(db):
    db.execute("""CREATE TABLE IF NOT EXISTS monitor_changes(
        event INTEGER NOT NULL, ordinal INTEGER NOT NULL, stamp REAL NOT NULL,
        reading TEXT NOT NULL, PRIMARY KEY(event,ordinal))""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS prune_monitor_changes
        AFTER DELETE ON monitor_events BEGIN
        DELETE FROM monitor_changes WHERE event=OLD.id;
        END""")


def record_change(db, event, stamp, row):
    # Only compare counters within an identity. Drop transient deltas and streak labels.
    point = {k: row[k] for k in ("uid","name","state","desired","available","generation","pods","counters")}
    point["reason"] = "Stable readings pending" if row["state"] == "Recovering" else row["reason"]
    raw = json.dumps(point, sort_keys=True, separators=(",",":"))
    last = db.execute("""SELECT ordinal,stamp,reading FROM monitor_changes WHERE event=?
                         ORDER BY ordinal DESC LIMIT 1""", (event,)).fetchone()
    if last and (last[1] >= stamp or last[2] == raw):
        return
    ordinal = last[0]+1 if last else 1
    db.execute("INSERT INTO monitor_changes VALUES (?,?,?,?)", (event,ordinal,stamp,raw))
    if ordinal > 50:
        db.execute("DELETE FROM monitor_changes WHERE event=? AND ordinal<=?", (event,ordinal-50))


def timeline(db, event):
    points = []
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitor_changes'").fetchone()
    if exists:
        for ordinal, stamp, raw in db.execute("""SELECT ordinal,stamp,reading FROM monitor_changes
                WHERE event=? ORDER BY ordinal""",(event["id"],)):
            item = snapshot(raw,event)
            points.append(dict(**item,stamp=stamp,ordinal=ordinal,reason=json.loads(raw)["reason"]))
    return points


def detail(db, scope, key):
    row = db.execute("""SELECT id,uid,name,reason,opened,recovered,baseline,final
                        FROM monitor_events WHERE scope=? AND id=?""", (scope,key)).fetchone()
    if row is None:
        return None
    event = dict(row)
    before = snapshot(event.pop("baseline"), event)
    final = event.pop("final")
    after = snapshot(final,event) if final else None
    if (after is None) != (event["recovered"] is None):
        raise ValueError("Incomplete recovery record")
    level = severity(before["available"], before["desired"])
    return dict(**event, timeline=timeline(db,event), severity=level, before=before, after=after,
                guidance=guidance(event["reason"], level))


def read(observer, days=7, key=None):
    with closing(sqlite3.connect(Path(observer.path).as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if key is not None:
            return detail(db, observer.scope, key)
        return summarize(db, observer.scope, days, time.time())
