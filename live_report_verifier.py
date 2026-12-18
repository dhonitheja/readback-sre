"""Bounded, local report parsing. Only full, positive assertions become claims."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from kubernetes_logs import verify_log_claim, PATTERNS
from prometheus_evidence import report_sample, METRICS
from verification_audit import digest

from resource_identity import identity
from incident_signals import WARNINGS, WAIT, incident_probes
from live_evidence import verify_live_named

PHASES = {x.lower(): x for x in ("Running", "Pending", "Succeeded", "Failed", "Unknown")}
NUMBERS = dict(zip("zero one two three four five six seven eight nine ten".split(), range(11)))
COUNT = r"(0|[1-9][0-9]{0,5}|" + "|".join(NUMBERS) + r")"
CAUSE = re.compile(r"\b(?:cause[ds]?|caused by|because|due to|root cause|triggered|led to|responsible for|resulted in|resulted from|attributed to|stems from|was behind)\b", re.I)
SCOPE = ("One Kubernetes snapshot plus separate, non-atomic source reads. "
         "Regular containers only. Latest metrics must be UID-matched and at most 60 seconds old. "
         "Log matches show literal presence only. Running does not establish readiness or cause.")
MISSING = "INSUFFICIENT_TELEMETRY"
RESTARTS = "kube_pod_container_status_restarts_total"


def assertion(text):
    phase_form = re.fullmatch(r"is (?:currently )?in (?:the )?([a-z]+) phase", text)
    if phase_form and phase_form[1] in PHASES:
        return "phase", PHASES[phase_form[1]]
    if text == "has no restarts":
        return "pod_restart_count", 0
    phase = re.fullmatch(r"(?:(?:is|is currently|currently is|phase is|phase:|is in phase|current phase is) )?([a-z]+)", text)
    if phase and phase[1] in PHASES:
        return "phase", PHASES[phase[1]]
    for pattern in (r"(?:has )?restarted " + COUNT + r" times?",
                    r"has a restart count of " + COUNT,
                    r"(?:has |shows |has recorded |reports )?" + COUNT + r" restarts?",
                    r"(?:restart count|restarts)(?: is|:)? " + COUNT):
        match = re.fullmatch(pattern, text)
        if match:
            value = match[1]
            return "pod_restart_count", NUMBERS[value] if value in NUMBERS else int(value)
    if text in ("restarted once", "has restarted once", "restarted twice", "has restarted twice"):
        return "pod_restart_count", 1 if text.endswith("once") else 2
    return None




def bindings(doc):
    if not isinstance(doc, dict) or not {"report", "resource"} <= set(doc) <= {"report", "resource", "resources", "alias"}:
        raise ValueError("Invalid report fields")
    primary = identity(doc["resource"])
    extras = doc.get("resources", [])
    if primary["kind"] != "Pod" or not isinstance(extras, list) or len(extras) > 49:
        raise ValueError("Invalid report selection")
    refs = {}
    for item in [primary, *extras]:
        ref = identity(item)
        key = (ref["kind"], ref["name"])
        if "uid" not in ref or ref["namespace"] != primary["namespace"] or key in refs:
            raise ValueError("Expected unique UID-bound identities in one namespace")
        refs[key] = ref
    alias = doc.get("alias", "")
    if not isinstance(alias, str) or not re.fullmatch(r"(?:[A-Za-z0-9][A-Za-z0-9-]{0,62})?", alias):
        raise ValueError("Invalid alias")
    subjects = dict.fromkeys(("pod", "the pod", "this pod", "the selected pod"), primary)
    for (kind, name), ref in refs.items():
        labels = ["replicaset "+name] if kind == "ReplicaSet" else []
        if kind == "Pod":
            labels = [name, "pod "+name, name+" pod", "the "+name+" pod"]
        for label in labels:
            subjects[label] = ref
    if alias:
        for label in (alias.lower()+" pod", "the "+alias.lower()+" pod"):
            if subjects.get(label, primary) != primary:
                raise ValueError("Ambiguous alias")
            subjects[label] = primary
    return refs, subjects


def parse_predicate(text, ref, refs):
    parent_kind = "ReplicaSet" if ref["kind"] == "Pod" else "Deployment"
    owner = re.fullmatch(r"(?:is )?(?:owned|controlled) by (replicaset|deployment) ([a-z0-9.-]+)", text)
    if owner and owner[1] == parent_kind.lower():
        parent = refs.get((parent_kind, owner[2]))
        if not parent:
            return dict(source="ownership", verdict=MISSING, reason="parent_not_bound")
        return dict(source="ownership", predicate="controller_parent", expected=parent)
    if ref["kind"] != "Pod":
        return None
    if text in ("is ready", "is not ready"):
        return dict(source="status", predicate="ready", expected="True" if text == "is ready" else "False")
    available = re.fullmatch(r"deployment has " + COUNT + r" available replicas?", text)
    if available:
        count = NUMBERS[available[1]] if available[1] in NUMBERS else int(available[1])
        return dict(source="status", predicate="available_replicas", expected=count)
    parsed = assertion(text)
    if parsed:
        return dict(source="kubernetes", predicate=parsed[0], expected=parsed[1])
    container = re.fullmatch(r"container ([a-z0-9][a-z0-9-]{0,62}) (.+)", text)
    if not container:
        return None
    name, tail = container.groups()
    if tail == "was in crashloopbackoff in the last 5 minutes":
        return dict(source="status", predicate="recent_backoff", expected="CrashLoopBackOff", container=name)
    if tail == "restarts increased in the last 5 minutes":
        return dict(source="status", predicate="restart_increase", expected="increased", container=name)
    for warning in WARNINGS:
        if tail in (f"had a {warning.lower()} warning in the last 5 minutes",
                    f"had an {warning.lower()} warning in the last 5 minutes"):
            return dict(source="status", predicate="warning", expected=warning, container=name)
    if tail == "is running":
        return dict(source="status", predicate="state", expected="running", container=name)
    for reason in (*WAIT, "running", "Error", "OOMKilled", "Completed"):
        if tail == "is in " + reason.lower():
            return dict(source="status", predicate="state", expected=reason, container=name)
    for reason in ("OOMKilled", "Error", "Completed"):
        if tail == "last terminated with " + reason.lower():
            return dict(source="status", predicate="previous", expected=reason, container=name)
    log = re.fullmatch(r"logs? (?:contain|contains|show|shows) (error|timeout|oom|connection refused|connection_refused) in (?:the )?last ([1-9][0-9]{0,3}) (seconds?|minutes?)", tail)
    if log:
        window = int(log[2]) * (60 if log[3].startswith("minute") else 1)
        indicator = log[1].replace(" ", "_")
        if window <= 3600 and indicator in PATTERNS:
            return dict(source="logs", predicate=indicator, container=name, since_seconds=window)
    metric = re.fullmatch(r"(?:prometheus |metric )?([a-z_]+) (?:is|was|=) ([0-9]{1,15}(?:\.[0-9]{1,15})?) (count|seconds|bytes) (latest|at [0-9]{1,11}(?:\.[0-9]{1,6})?)", tail)
    if metric and METRICS.get(metric[1]) == metric[3]:
        stamp = None if metric[4] == "latest" else float(metric[4][3:])
        return dict(source="metrics", predicate=metric[1], container=name,
                    expected=float(metric[2]), unit=metric[3], timestamp=stamp)
    return None


# These are caveats in the draft, never independent evidence of missing logs.
COPULA = r"(?:is|are|was|were)"
TIMEOUT_DATA = r"timeout (?:log data|information|status|evidence|check results?)"
CAVEAT = re.compile(
    rf"(?:no timeout information {COPULA} available in the (?:pod container app|app container) logs"
    rf"|(?:the |this )?report {COPULA} limited (?:by|due to) (?:unavailable|missing|inconclusive) {TIMEOUT_DATA}"
    rf"|(?:the )?log check for timeout results? {COPULA} (?:unavailable|inconclusive)"
    rf"(?:,? so log evidence (?:{COPULA} not assessed|cannot be assessed|could not be assessed))?"
    rf"|(?:{TIMEOUT_DATA}|(?:timeout )?log (?:data|evidence)|the timeout log check) {COPULA} (?:unavailable|inconclusive)"
    r"|(?:the )?root cause (?:is not established|is unknown|cannot be determined))\.?", re.I)


def extract(report, refs, subjects):
    if not isinstance(report, str) or not 1 <= len(report) <= 12000:
        raise ValueError("Report length")
    report.encode("utf-8")
    prefixes = sorted(subjects, key=len, reverse=True)
    rows = []
    for sentence in re.split(r"(?<=\.)\s+|[;\r\n]+", report):
        sentence = sentence.strip()
        if not sentence:
            continue
        caveat = CAVEAT.fullmatch(" ".join(sentence.split()))
        # Never promote fragments from a question, conditional or quoted block.
        guarded = bool(re.search(r"[?\u201c\u201d\u0022]|\b(?:if|unless|assuming|either|or|yesterday|previously|earlier|formerly|ago|historically|reportedly|hypothetically|maybe|possibly)\b", sentence, re.I))
        clauses = [sentence] if guarded or caveat else re.split(r",\s+(?:and\s+)?|\s+and\s+", sentence, flags=re.I)
        active = None
        for fragment in clauses:
            original = fragment.strip()
            if not original:
                continue
            if len(rows) >= 50:
                raise ValueError("Too many clauses")
            text = " ".join(original.lower().removesuffix(".").split())
            text = re.sub(r"^(?:[-*•]|[0-9]+[)]) ", "", text)
            text = re.sub(r"`([a-z0-9.-]+)`", r"\1", text)
            text = re.sub(r"^(the pod|this pod|the selected pod)'s (phase|restart count) ", r"\1 \2 ", text)
            subject = next((s for s in prefixes if text.startswith((s+" ", s+": "))), None)
            if subject:
                active = subjects[subject]
                text = text[len(subject):].removeprefix(":").strip()
            elif active:
                text = text.removeprefix("it ")
            parsed = parse_predicate(text, active, refs) if not guarded and active else None
            row = {"claim_index": len(rows), "text": original}
            if parsed:
                row.update(resource=active, **parsed)
            else:
                active = None
                if CAVEAT.fullmatch(text):
                    reason = "reported_limitation"
                else:
                    reason = "cause_not_established" if CAUSE.search(original) else "outside_supported_language"
                row.update(verdict="NOT_VERIFIABLE", reason=reason)
            rows.append(row)
    if not rows:
        raise ValueError("Empty report")
    return rows


def read_external(row):
    ref = row["resource"]
    started = time.time()
    try:
        if row["source"] == "metrics":
            data = report_sample(ref, row["container"], row["predicate"], row["timestamp"])
            return {**data, "capture": {"started_unix": started, "finished_unix": time.time()}}
        claim = dict(namespace=ref["namespace"], pod=ref["name"], uid=ref["uid"],
                     container=row["container"], indicator=row["predicate"], since_seconds=row["since_seconds"])
        evidence = verify_log_claim(claim)
        check = evidence["results"][0]
        data = {"capture": evidence["capture"], "evidence_input_sha256": check["evidence_input_sha256"]}
        if check["verdict"] == "VERIFIED":
            data["observed"] = "literal "+row["predicate"]
        else:
            data["reason"] = "inconclusive_excerpt"
        return data
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return {"reason": row["source"]+"_unavailable"}


def enrich(rows, state, capture):
    jobs = {}
    for row in rows:
        if "predicate" not in row or row.get("source") not in ("metrics", "logs"):
            continue
        pod = row["resource"]["name"]
        row["verdict"] = MISSING
        if pod not in state or row["container"] not in state[pod]:
            row["reason"] = "identity_unresolved" if pod not in state else "container_unresolved"
            continue
        key = (pod, row["container"], row["predicate"], row.get("timestamp"), row.get("since_seconds"))
        jobs.setdefault(key, []).append(row)
    if not jobs:
        return
    if len(jobs) > 6:
        raise ValueError("At most six distinct external reads per report")
    conflicts = set()
    with ThreadPoolExecutor(max_workers=3) as pool:
        observations = list(pool.map(read_external, [g[0] for g in jobs.values()]))
    for group, data in zip(jobs.values(), observations, strict=True):
        for row in group:
            row.update(data)
            if "observed" not in row:
                continue
            if row["source"] == "logs":
                row["verdict"] = "VERIFIED"
                continue
            current = row["timestamp"] is None
            if current and not 0 <= time.time() - row["sample_unix"] <= 60:
                row.update(reason="stale_sample")
                continue
            row["verdict"] = "VERIFIED" if row["observed"] == row["expected"] else "CONTRADICTED"
            pod = row["resource"]["name"]
            if current and row["predicate"] == RESTARTS:
                count = state[pod][row["container"]]
                if count is not None and abs(row["sample_unix"] - capture["started_unix"]) <= 60:
                    row["kubernetes_container_restarts"] = count
                    if count != row["observed"]:
                        conflicts.add(pod)
                        row.update(verdict=MISSING, reason="source_disagreement")
            row["evidence_input_sha256"] = digest({k: v for k, v in row.items()
                                                   if k not in ("text", "claim_index", "capture")})
    for row in rows:
        if row.get("predicate") == "pod_restart_count" and row["resource"]["name"] in conflicts:
            row.update(verdict=MISSING, reason="source_disagreement")


def corrected(rows, primary):
    lines = [f"Namespace {primary['namespace']}"]
    findings = {}
    for row in rows:
        if row["verdict"] not in ("VERIFIED", "CONTRADICTED") or "observed" not in row:
            continue
        ref = row["resource"]
        label = f"{ref['kind']} {ref['name']} (UID {ref['uid']})"
        if "container" in row:
            label += " / "+row["container"]
        if row["source"] == "logs":
            fact = f"Log excerpt contains {row['predicate']} (last {row['since_seconds']}s at capture)"
        elif row["predicate"] == "warning":
            fact = f"Warning {row['observed']} at {row['event_utc']}"
        elif row["predicate"] == "restart_increase":
            fact = f"Container restarts increased by {row['restart_delta']} over {row['interval_seconds']} sampled seconds"
        elif row["predicate"] == "recent_backoff":
            fact = "CrashLoopBackOff sampled at " + time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(row["backoff_unix"]))
        elif row["source"] == "metrics":
            fact = f"Prometheus {row['predicate']} at {row['sample_unix']}: {row['observed']} {row['unit']}"
        else:
            if "deployment" in row:
                dep = row["deployment"]
                label += f" / Deployment {dep['name']} (UID {dep['uid']})"
            field = {"ready":"Ready condition", "available_replicas":"Available replicas",
                     "state":"Current container state", "previous":"Previous termination",
                     "phase":"Observed phase", "pod_restart_count":"Regular-container restart count",
                     "controller_parent":"Direct controller"}[row["predicate"]]
            fact = f"{field}: {row['observed']}"
            if row.get("backoff_unix") is not None and row["observed"] != "CrashLoopBackOff":
                fact += ". CrashLoopBackOff sampled at " + time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(row["backoff_unix"]))
        findings.setdefault((label, fact), []).append(str(row["claim_index"]+1))
    for (label, fact), numbers in findings.items():
        lines.append(f"{label} — {fact} [claims {', '.join(numbers)}]")
    if not findings:
        lines.append("No supported observation could be established.")
    for row in rows:
        if row.get("reason") == "source_disagreement" and row.get("source") == "metrics":
            lines.append(f"Review claim {row['claim_index']+1} for {row['resource']['name']}/{row['container']}. "
                         f"Kubernetes reported {row['kubernetes_container_restarts']} restarts and Prometheus "
                         f"reported {row['observed']} at {row['sample_unix']}. Capture times differ.")
    lines.append("Root cause is not established.")
    for reason, label in (("reported_limitation", "Reported caveats, unconfirmed"),
                          ("cause_not_established", "Unsupported causal wording")):
        indices = [str(r["claim_index"]+1) for r in rows if r.get("reason") == reason]
        if indices:
            lines.append(label + " [claims " + ", ".join(indices) + "]")
    unresolved = [str(r["claim_index"]+1) for r in rows
                  if r["verdict"] not in ("VERIFIED", "CONTRADICTED") and r.get("reason") != "reported_limitation"]
    if unresolved:
        lines.append("Needs review: " + ", ".join(unresolved))
    return "\n".join(lines)


def investigation_checks(rows):
    """Derive review steps only from resolved observations, never the proposed cause."""
    checks = {}
    for row in rows:
        if row.get("verdict") not in ("VERIFIED", "CONTRADICTED") or "observed" not in row:
            continue
        field, value = row["predicate"], row["observed"]
        step = None
        if field in ("state", "previous", "recent_backoff"):
            if value == "OOMKilled":
                step = "Compare memory limits with usage around the recorded termination."
            elif value in ("ImagePullBackOff", "ErrImagePull"):
                step = "Check the image reference and registry access against image pull events."
            elif value in ("CrashLoopBackOff", "Error"):
                step = "Review the previous container logs, exit code and startup command."
        elif field == "ready" and value == "False":
            step = "Inspect readiness probe results and the latest Ready transition."
        elif field == "available_replicas" and value == 0:
            step = "Compare desired replicas with rollout status and unavailable pods."
        elif field == "restart_increase":
            step = "Compare the sampled restart increase with recent rollout and termination times."
        elif field == "warning":
            step = "Compare the warning time with container state changes in the event timeline."
        if step:
            key = (row["resource"]["uid"], row.get("container"), step)
            checks.setdefault(key, dict(check=step, predicate=field, observed=value,
                target=row["resource"]["name"], container=row.get("container"),
                evidence_input_sha256=row["evidence_input_sha256"]))
    return list(checks.values())[:8]


def verify_report(doc, *, agent_container=None):
    refs, subjects = bindings(doc)
    rows = extract(doc["report"], refs, subjects)
    if agent_container is not None:
        # Model text cannot expand the operator's selection or choose a query/window.
        for row in rows:
            if "container" not in row:
                continue
            allowed = (row["container"] == "app" and (
                row["source"] == "status" or
                (row["source"] == "logs" and row["predicate"] == "timeout" and row["since_seconds"] == 300)
                or (row["source"] == "metrics" and row["predicate"] == RESTARTS and row["timestamp"] is None)))
            if allowed:
                row["container"] = agent_container
            else:
                row.pop("predicate")
                row.update(verdict="NOT_VERIFIABLE", reason="outside_approved_scope")
    supported = [row for row in rows if "predicate" in row]
    result = {"scope": SCOPE, "resource": doc["resource"], "results": rows}
    probes = incident_probes(doc["resource"], agent_container) if agent_container else []
    if supported or probes:
        named = [row for row in supported if row["source"] in ("kubernetes", "ownership")]
        claims = [{k: row[k] for k in ("source", "resource", "predicate", "expected")} for row in named]
        pods = [ref for ref in refs.values() if ref["kind"] == "Pod"]
        status_rows = [row for row in supported if row["source"] == "status"]
        evidence = verify_live_named(claims, include_observed=True, container_refs=pods, status_rows=status_rows + probes)
        result.update(capture=evidence["capture"], projection_sha256=evidence["projection_sha256"])
        for row, checked in zip(named, evidence["results"], strict=True):
            row.update({k: v for k, v in checked.items() if k != "claim_index"})
        enrich(rows, evidence["container_state"], evidence["capture"])
        if time.time() - evidence["capture"]["started_unix"] > 60:
            for row in named + status_rows + probes:
                row.update(verdict=MISSING, reason="stale_capture")
    for row in rows:
        row["category"] = {
            "VERIFIED": "supported", "CONTRADICTED": "contradiction", MISSING: "evidence_gap"
        }.get(row["verdict"], {
            "cause_not_established": "unsupported_cause",
            "reported_limitation": "caveat"
        }.get(row.get("reason"), "unclassified"))
    result["corrected_report"] = corrected(rows, doc["resource"])
    result["investigation_checks"] = investigation_checks(rows + probes)
    if any(r.get("predicate") in ("warning","restart_increase","recent_backoff") for r in rows + probes):
        result["scope"] += (" Five-minute checks use retained observations. Warning reads are separate "
                            "and require matching pod UID and container. Missing samples cannot prove absence.")
    if result["investigation_checks"]:
        lines = ["", "Suggested investigation checks based on local observations"]
        for index, check in enumerate(result["investigation_checks"], 1):
            target = check["target"] + ("/"+check["container"] if check["container"] else "")
            lines.append(f"{index}. {check['check']} [{target} · {check['predicate']} = {check['observed']}]")
        result["corrected_report"] += "\n" + "\n".join(lines)
    return result
