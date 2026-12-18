"""Incident transitions and delivery queue share the same SQLite transaction."""
import http.client
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from strict_json import loads


def endpoints():
    if "READBACK_WEBHOOKS_FILE" not in os.environ:
        return {}
    path = Path(os.environ["READBACK_WEBHOOKS_FILE"])
    if not path.is_absolute() or path.stat().st_size > 16384:
        raise ValueError()
    config = loads(path.read_bytes())
    if not isinstance(config, dict) or set(config) - {"teams", "slack"}:
        raise ValueError()
    for channel, raw in config.items():
        url = urlsplit(raw)
        if url.scheme != "https" or url.netloc != url.hostname or url.fragment:
            raise ValueError()
        if channel == "slack":
            if url.hostname != "hooks.slack.com" or not url.path.startswith("/services/"):
                raise ValueError()
        elif not (re.fullmatch(r"[a-z0-9.-]+\.(?:logic\.azure\.com|environment\.api\.powerplatform\.com)", url.hostname)
                  and "/workflows/" in url.path and "/triggers/" in url.path):
            raise ValueError()
    return config


def queue(db, event, transition, name):
    try:
        channels = endpoints()
    except (OSError, TypeError, ValueError, AttributeError):
        # A bad secret must not roll back detection. Never guess recipients.
        import logging
        logging.error("Notifications disabled for this transition. Invalid webhook configuration")
        return
    for channel in channels:
        db.execute("INSERT INTO delivery(event,transition,channel,name) VALUES(?,?,?,?)",
                   (event, transition, channel, name))


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS delivery(
        event INTEGER, transition TEXT, channel TEXT, name TEXT, attempts INTEGER DEFAULT 0,
        due REAL DEFAULT 0, delivered REAL, PRIMARY KEY(event,transition,channel))""")


def send(channel, url, message):
    address = urlsplit(url)
    body = {"text": message}
    if channel == "teams":
        body = {"type": "message", "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": {"type": "AdaptiveCard", "version": "1.2",
                        "body": [{"type": "TextBlock", "text": message, "wrap": True}]}}]}
    conn = http.client.HTTPSConnection(address.hostname, timeout=5)
    try:
        target = address.path + ("?" + address.query if address.query else "")
        conn.request("POST", target, json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if not 200 <= response.status < 300:
            raise RuntimeError("Webhook rejected")
    finally:
        conn.close()


def deliver(path):
    hooks = endpoints()
    if not hooks:
        return
    with closing(sqlite3.connect(path, timeout=3)) as db:
        setup(db)
        for channel, url in hooks.items():
            with db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("""SELECT rowid,event,transition,name,attempts FROM delivery d
                    WHERE channel=? AND delivered IS NULL AND due<=? AND attempts<6
                    AND NOT EXISTS(SELECT 1 FROM delivery p WHERE p.event=d.event
                      AND p.channel=d.channel AND p.rowid<d.rowid AND p.delivered IS NULL AND p.attempts<6)
                    ORDER BY rowid LIMIT 1""", (channel, time.time())).fetchone()
                if not row:
                    continue
                key, event, state, name, tries = row
                db.execute("UPDATE delivery SET attempts=attempts+1,due=? WHERE rowid=?",
                           (time.time()+30*2**tries, key))
            try:
                send(channel, url, f"Readback SRE · Incident {event} · {name} · {state}")
            except Exception:
                continue
            with db:
                db.execute("UPDATE delivery SET delivered=? WHERE rowid=?", (time.time(), key))
