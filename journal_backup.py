"""Online backup and verified restore to a new file only."""
import argparse
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from verification_audit import check


def snapshot(source, target):
    source, target = Path(source).absolute(), Path(target).absolute()
    if not source.is_file() or target.exists():
        raise ValueError("Source must exist and destination must be new")
    fd, temp = tempfile.mkstemp(dir=target.parent)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as src, \
                closing(sqlite3.connect(temp)) as dst:
            src.backup(dst, pages=256)
            if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("Invalid database")
            check(dst)
        os.link(temp, target)
    finally:
        os.unlink(temp)


def maintain(source, folder, days=30, keep=7):
    folder = Path(folder)
    if not folder.is_absolute() or days < 1 or keep < 1:
        raise ValueError("Absolute archive directory and positive retention required")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = time.time()
    target = folder / ("readback-"+time.strftime("%Y%m%d-%H%M%S",time.gmtime(now))+".sqlite3")
    snapshot(source, target)
    with closing(sqlite3.connect(source)) as db, db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {"monitor_events", "delivery"} <= tables:
            db.execute("DELETE FROM delivery WHERE delivered < ?", (now-days*86400,))
            db.execute("""DELETE FROM monitor_events WHERE recovered < ?
                          AND id < (SELECT max(id) FROM monitor_events) AND id NOT IN (SELECT event FROM delivery)""", (now-days*86400,))
    files = sorted(p for p in folder.iterdir()
                   if re.fullmatch(r"readback-\d{8}-\d{6}\.sqlite3",p.name) and p.is_file())
    for old in files[:-keep]:
        if old != target and old.resolve() != Path(source).resolve():
            old.unlink()
    return target


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["backup", "restore"])
    p.add_argument("source", type=Path)
    p.add_argument("destination", type=Path)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--keep", type=int, default=7)
    args = p.parse_args()
    if args.action == "backup":
        print(maintain(args.source, args.destination, args.days, args.keep))
    else:
        snapshot(args.source, args.destination)
