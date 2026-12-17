"""Operator-managed restricted snapshots; never accept paths from agent requests."""
import hashlib
import os
import stat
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
    return payload,hashlib.sha256(payload).hexdigest()
