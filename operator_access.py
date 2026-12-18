"""File-backed, expiring operator tokens. Only digests go into the policy."""
import argparse
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path

from fastapi import HTTPException
from strict_json import loads
from verification_audit import actor

READ = {("GET", "/v1/" + name) for name in ("resources", "monitor", "monitor/analytics", "incidents", "audit/history")}
CHECK = {("POST", "/v1/" + name) for name in (
    "inspect/live", "verify", "verify/trusted", "verify/live", "verify/live/report",
    "verify/live/logs", "verify/live/metric", "verify/live/named")}
ROLES = {"viewer": READ, "analyst": READ | CHECK,
         "operator": READ | CHECK | {("POST", "/v1/incidents")},
         "provider": READ | CHECK | {("POST", "/v1/ai/preview"), ("POST", "/v1/ai/generate"),
             ("POST", "/v1/assistant/preview"), ("POST", "/v1/assistant/plan")}}


def policy():
    path = Path(os.environ["READBACK_USERS_FILE"])
    if not path.is_absolute() or path.stat().st_size > 131072:
        raise ValueError()
    users = loads(path.read_bytes())
    if not isinstance(users, dict) or not users:
        raise ValueError()
    seen = set()
    for user, item in users.items():
        if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", user) or not isinstance(item, dict)
                or set(item) != {"sha256", "role", "expires"} or item["role"] not in ROLES
                or type(item["expires"]) is not int or not re.fullmatch("[0-9a-f]{64}", item["sha256"])
                or item["sha256"] in seen):
            raise ValueError()
        seen.add(item["sha256"])
    return users


def require_role(request, header):
    try:
        users = policy()
    except (OSError, TypeError, ValueError, KeyError):
        raise HTTPException(503, "Operator policy unavailable") from None
    if header.startswith(b"Bearer ") and len(header) == 50:
        candidate = hashlib.sha256(header[7:]).hexdigest()
        for user, item in users.items():
            if secrets.compare_digest(candidate, item["sha256"]) and item["expires"] > time.time():
                role = item["role"]
                if (request.method, request.url.path) not in ROLES[role]:
                    raise HTTPException(403, "This operation requires a different Readback role")
                actor.set({"user": user, "role": role})
                return
    raise HTTPException(401, "Invalid or expired operator token")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("user", type=lambda s: s if re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", s) else "")
    parser.add_argument("role", choices=ROLES)
    parser.add_argument("--hours", type=int, default=8)
    parser.add_argument("--file", required=True, type=Path)
    args = parser.parse_args()
    if not args.user or not 1 <= args.hours <= 720:
        parser.error("Use a simple username and a lifetime of 1 to 720 hours")
    target = args.file.resolve()
    os.environ["READBACK_USERS_FILE"] = str(target)
    users = policy() if target.exists() else {}
    token = secrets.token_urlsafe(32)
    users[args.user] = dict(role=args.role, sha256=hashlib.sha256(token.encode()).hexdigest(),
                            expires=int(time.time()) + 3600 * args.hours)
    tmp = target.with_name(target.name + "." + secrets.token_hex(8))
    with os.fdopen(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
        json.dump(users, out)
    os.replace(tmp, target)
    print(token)
