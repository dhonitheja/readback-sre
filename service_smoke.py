"""Linux process-level smoke test. Only uses isolated fake telemetry and loopback."""
import concurrent.futures
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time

from demo_replay import scenario


def run(folder):
    key = secrets.token_urlsafe(32)
    users = folder/"users.json"
    users.write_text(json.dumps({"test": dict(role="viewer", expires=int(time.time())+300,
                                               sha256=hashlib.sha256(key.encode()).hexdigest())}))
    stub = folder/"kubectl"
    stub.write_text("#!/bin/sh\necho $PPID > \"$2.pid\"\ncat \"$2\"\n")
    stub.chmod(0o700)
    data = folder/"fixture"
    data.write_text(json.dumps({"items": scenario(True)}))
    db = folder/"test.db"
    env = dict(PATH=os.environ["PATH"], HOME=str(folder), READBACK_MONITOR="1",
               READBACK_USERS_FILE=str(users), READBACK_STANDBY="1", READBACK_AUDIT_PATH=str(db),
               READBACK_LIVE_KUBECTL=str(stub), READBACK_LIVE_NAMESPACE="demo",
               READBACK_LIVE_CONTEXT="demo", READBACK_LIVE_KUBECONFIG=str(data))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen([sys.executable,"-m","uvicorn","verification_api:app","--workers","2",
                             "--port",str(port),"--host","127.0.0.1","--no-access-log"],
                            env=env, start_new_session=True)

    def request(path="/v1/monitor"):
        c = http.client.HTTPConnection("127.0.0.1",port,timeout=3)
        try:
            c.request("GET",path,headers={"Host":"127.0.0.1:8767","Authorization":"Bearer "+key})
            r = c.getresponse()
            return r.status,json.loads(r.read())
        finally:
            c.close()

    def wait_for(predicate):
        deadline = time.monotonic()+30
        while time.monotonic()<deadline:
            try:
                status, view = request()
                if status==200 and predicate(view):
                    return view
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(.25)
        raise RuntimeError("Expected monitor state did not arrive")

    try:
        initial = wait_for(lambda v:v.get("active")==1)
        start = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(request, ["/v1/monitor"]*200))
        if any(code!=200 or v.get("active")!=1 for code,v in results):
            raise RuntimeError("Inconsistent monitor response")
        print("200 authenticated reads, 8 concurrent clients, seconds",round(time.monotonic()-start,2))
        # Stub records the worker that called it in our private temp directory.
        leader = int((folder/"fixture.pid").read_text())
        if leader <= 1 or leader == proc.pid or os.getpgid(leader) != proc.pid:
            raise RuntimeError("Unexpected worker identity")
        data.unlink()
        os.kill(leader,signal.SIGKILL)
        missing = wait_for(lambda v:v.get("status")=="Unavailable")
        if missing["workloads"] or request("/health/ready")[0]!=503 or request("/health/live")[0]!=200:
            raise RuntimeError("Incorrect degradation")
        data.write_text(json.dumps({"items":scenario(False)}))
        end = wait_for(lambda v:v.get("active")==0 and v["incidents"])
        if (len(end["incidents"])!=1 or end["incidents"][0]["id"]!=initial["incidents"][0]["id"]
                or not end["incidents"][0]["recovered"] or request("/health/ready")[0]!=200):
            raise RuntimeError("Incorrect recovery")
        print("Worker failover, reader outage and stable recovery passed")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL)
            proc.wait()


if __name__=="__main__":
    if sys.platform!="linux":
        raise SystemExit("Run on Linux")
    with tempfile.TemporaryDirectory() as temp:
        run(Path(temp))
