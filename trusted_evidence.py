"""Operator-managed restricted snapshots; never accept paths from agent requests."""
import hashlib
import os
import stat
import time
import math
from pathlib import Path
from benchmark_projection import checked_payload

def retrieve():
    location=os.environ.get("READBACK_TRUSTED_PROJECTION")
    expected=os.environ.get("READBACK_TRUSTED_SHA256")
    if not location or not expected:
        raise RuntimeError("Trusted evidence not configured")
    path=Path(location)
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("Invalid evidence location")
    with path.open("rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Evidence must be a regular file")
        payload=stream.read(200001)
    if len(payload)>200000:
        raise ValueError("Evidence too large")
    checked_payload(payload,expected)
    captured=os.environ.get("READBACK_TRUSTED_CAPTURED_AT")
    max_age=os.environ.get("READBACK_TRUSTED_MAX_AGE_SECONDS")
    if captured is not None or max_age is not None:
        if captured is None or max_age is None:
            raise ValueError("Incomplete freshness configuration")
        age=time.time()-float(captured)
        limit=float(max_age)
        if not math.isfinite(age) or not math.isfinite(limit) or not 0<=age<=limit or not 0<limit<=86400:
            raise ValueError("Stale or invalid capture")
    return payload,hashlib.sha256(payload).hexdigest()
