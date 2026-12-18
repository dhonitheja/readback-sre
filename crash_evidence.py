"""Local-only crash diagnostics. Never return arguments, probe payloads or log lines."""
import json
import re
import subprocess
from kubernetes_logs import PATTERNS, LIMIT


def exit_code(term):
    code = term.get("exitCode")
    return code if type(code) is int and 0 <= code <= 255 else None


def startup(spec):
    command = spec.get("command") or []
    args = spec.get("args") or []
    result = {"command_override": bool(command), "args_override": bool(args)}
    # Recognize only an exact, unconditional shell exit. Never evaluate a script.
    if isinstance(command, list) and isinstance(args, list) and command:
        argv = command + args
        if len(argv) == 3 and argv[0] in ("sh","/bin/sh","bash","/bin/bash") and argv[1] == "-c":
            match = re.fullmatch(r"exit[ \t]+([1-9][0-9]{0,2}|0)", str(argv[2]))
            if match and int(match[1]) <= 255:
                result["explicit_exit"] = int(match[1])
    return result


def probe_warning(event):
    if event.get("type") == "Warning" and event.get("reason") == "Unhealthy":
        match = re.match(r"^(Readiness|Liveness|Startup) probe failed:", str(event.get("message","")))
        if match:
            return {"probe_failed": match[1]}
    return {}


def instance(pod, ref, name):
    if not all(pod.get("metadata",{}).get(k) == ref[k] for k in ("namespace","name","uid")):
        return None
    rows = [s for s in pod.get("status",{}).get("containerStatuses",[]) if s.get("name")==name]
    if len(rows) != 1:
        return None
    row = rows[0]
    term = row.get("lastState",{}).get("terminated",{})
    count = row.get("restartCount")
    if type(count) is int and count > 0 and term.get("containerID"):
        return count, term["containerID"], row.get("containerID")


def previous_logs(config, ref, name, pod):
    exe, context, ns, path = config
    base = [exe,"--kubeconfig",path,"--context",context,"--namespace",ns,"--request-timeout=8s"]

    def read(*args):
        return subprocess.run(base+list(args), stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=10, check=True).stdout

    before = instance(pod, ref, name)
    if not before:
        return {"state":"No previous instance confirmed"}
    try:
        raw = read("logs",ref["name"],"-c",name,"--previous","--tail=200","--limit-bytes="+str(LIMIT))
        after = read("get","pod",ref["name"],"-o","json")
        if len(after)>1000000 or instance(json.loads(after),ref,name)!=before:
            return {"state":"Instance changed or unavailable"}
        if not raw or len(raw)>=LIMIT:
            return {"state":"Empty or truncated excerpt"}
        hits = [k for k,pattern in PATTERNS.items() if re.search(pattern,raw.decode(errors="replace"),re.I)]
        return {"state":"Excerpt checked","matches":hits}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError, KeyError):
        return {"state":"Previous logs unavailable"}
