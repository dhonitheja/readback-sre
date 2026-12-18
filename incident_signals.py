"""Read-only, UID-scoped incident observations. Event messages never leave the collector."""
import os
import re
import subprocess
import time
from datetime import datetime, timezone

from fastapi import HTTPException
from crash_evidence import exit_code, previous_logs, probe_warning, startup
from incident_history import history, WINDOW
from kubernetes_evidence import collect, event_page
from live_evidence import _lock
from resource_identity import identity
from verification_audit import digest

WARNINGS = ("BackOff", "Unhealthy", "Failed")
WAIT = ("CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull")
REASONS = {"BackOff", "Unhealthy", "Failed", "FailedScheduling", "FailedMount",
           "FailedCreate", "FailedCreatePodSandBox", "FailedAttachVolume", "Killing",
           "Scheduled", "Created", "Started", "Pulling", "Pulled", "ScalingReplicaSet",
           "SuccessfulCreate", "SuccessfulDelete", "Evicted", "FailedDelete", "OOMKilling"}
SCOPE = ("Separate Kubernetes reads. Waiting states are current. Last termination is historical. "
         "Events are retained summaries and can be incomplete. Correlation does not establish cause.")


def number(value):
    return value if type(value) is int and value >= 0 else None


def resolve(items, ref):
    found = [obj for obj in items if obj.get("kind") == ref["kind"] and
             obj["metadata"].get("namespace") == ref["namespace"] and
             obj["metadata"].get("name") == ref["name"]]
    return found[0] if len(found) == 1 and found[0]["metadata"].get("uid") == ref["uid"] else None


def controllers(items, pod, ref):
    chain = [ref]
    current = pod
    for kind in ("ReplicaSet", "Deployment"):
        owners = [o for o in current["metadata"].get("ownerReferences", []) if o.get("controller") is True]
        if len(owners) != 1 or owners[0].get("kind") != kind:
            break
        owner = owners[0]
        try:
            parent = identity(dict(kind=kind, namespace=ref["namespace"], name=owner.get("name"), uid=owner.get("uid")))
        except ValueError:
            break
        current = resolve(items, parent)
        if not current:
            break
        chain.append(parent)
    return chain, current if len(chain) == 3 else None


def utc(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)", value):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError):
        return None


def timeline_entry(timeline, stamp, target, signal):
    timestamp = utc(stamp)
    if timestamp:
        timeline.append(dict(utc=timestamp, target=target, signal=signal, source="status"))


def container_signals(pod, timeline):
    rows = []
    for group, field in (("containers","containerStatuses"), ("initContainers","initContainerStatuses")):
        names = [c["name"] for c in pod["spec"].get(group, [])]
        for spec in pod["spec"].get(group, []):
            name = spec["name"]
            if not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", name) or names.count(name) != 1:
                raise ValueError("Invalid container identity")
            matches = [c for c in pod.get("status", {}).get(field, []) if c.get("name") == name]
            status = matches[0] if len(matches) == 1 else {}
            state = status.get("state", {})
            mode = next(iter(state)) if len(state) == 1 else None
            label = "unknown"
            if mode in ("waiting","terminated","running") and isinstance(state[mode], dict):
                detail = state[mode]
                label = mode
                reason = detail.get("reason")
                if mode == "waiting" and reason in WAIT:
                    label = reason
                if mode == "terminated" and reason in ("OOMKilled","Completed","Error"):
                    label = reason
                if mode == "running":
                    timeline_entry(timeline, detail.get("startedAt"), name, "Started")
                if mode == "terminated":
                    timeline_entry(timeline, detail.get("finishedAt"), name, label)
            last = status.get("lastState", {})
            previous = None
            if set(last) == {"terminated"}:
                term = last["terminated"]
                if term.get("reason") in ("OOMKilled","Completed","Error"):
                    previous = term["reason"]
                    timeline_entry(timeline, term.get("finishedAt"), name, "Previous termination · "+previous)
            rows.append(dict(name=name, group=group, state=label, previous=previous,
                             exit_code=exit_code(state["terminated"]) if mode=="terminated" and label!="unknown" else None,
                             previous_exit=exit_code(term) if set(last)=={"terminated"} else None,
                             startup=startup(spec), restarts=number(status.get("restartCount"))))
    return rows


def replicas(deployment):
    if not deployment:
        return {"state":"unresolved"}
    status = deployment.get("status", {})
    generation = number(deployment["metadata"].get("generation"))
    if generation is None or number(status.get("observedGeneration")) != generation:
        return {"state":"generation unconfirmed"}
    desired = number(deployment.get("spec", {}).get("replicas"))
    ready = number(status.get("readyReplicas", 0))
    available = number(status.get("availableReplicas", 0))
    actual = number(status.get("replicas", 0))
    if None in (desired, ready, available, actual):
        return {"state":"incomplete"}
    return dict(state="mismatch" if len({desired,ready,available,actual}) > 1 else "matched",
                desired=desired, actual=actual, ready=ready, available=available,
                generation=generation, updated=number(status.get("updatedReplicas")))


def observations(items, ref):
    pod = resolve(items, ref)
    if not pod:
        raise HTTPException(409, "Pod identity changed or unavailable. Reload resources.")
    chain, deployment = controllers(items, pod, ref)
    timeline = []
    conditions = [c for c in pod.get("status", {}).get("conditions", []) if c.get("type") == "Ready"]
    condition = conditions[0] if len(conditions) == 1 else {}
    ready = condition.get("status")
    if ready not in ("True","False"):
        ready = "Unknown"
    timeline_entry(timeline, condition.get("lastTransitionTime"), ref["name"], "Ready · "+ready)
    terminating = any(item["metadata"].get("deletionTimestamp") for item in
                      (resolve(items, owner) for owner in chain) if item)
    return dict(chain=chain, ready=ready, terminating=terminating, containers=container_signals(pod, timeline),
                replicas=replicas(deployment), timeline=timeline)


def correlate(data, page):
    events = []
    for event in page["items"]:
        obj = event.get("involvedObject", {})
        if event.get("metadata", {}).get("namespace") != data["chain"][0]["namespace"]:
            continue
        if not any(all(obj.get(k) == v for k,v in ref.items()) for ref in data["chain"]):
            continue
        series = event.get("series") or {}
        stamp = utc(series.get("lastObservedTime") or event.get("lastTimestamp") or event.get("eventTime")
                    or event.get("firstTimestamp"))
        if not stamp:
            continue
        reason = event.get("reason")
        binding = {}
        if obj.get("kind") == "Pod":
            for c in data["containers"]:
                if obj.get("fieldPath") == "spec."+c["group"]+"{"+c["name"]+"}":
                    binding = dict(container=c["name"], group=c["group"])
                    break
        events.append(dict(**binding, **probe_warning(event), utc=stamp, target=obj["kind"]+"/"+obj["name"], source="event",
                           signal=reason if reason in REASONS else "Other",
                           warning=event.get("type") == "Warning",
                           count=number(series.get("count", event.get("count"))) or 1))
    events.sort(key=lambda row: row["utc"])
    partial = page.get("metadata", {}).get("continue") or len(events) > 100
    data["events"] = "partial" if partial else "available"
    data["timeline"].extend(events[-100:])


def inspect_incident(doc):
    config = [os.getenv("READBACK_LIVE_"+key) for key in ("KUBECTL","CONTEXT","NAMESPACE","KUBECONFIG")]
    if not isinstance(doc, dict) or set(doc) not in ({"resource"},{"resource","previous_logs"}):
        raise ValueError()
    ref = identity(doc["resource"])
    if ref["kind"] != "Pod" or "uid" not in ref or ref["namespace"] != config[2]:
        raise ValueError()
    if "previous_logs" in doc and (not isinstance(doc["previous_logs"],str) or
            not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}",doc["previous_logs"])):
        raise ValueError()
    if not all(config) or not _lock.acquire(blocking=False):
        raise RuntimeError("Collector unavailable")
    try:
        items, started, resource_end = collect(*config, structured_only=True)
        data = observations(items, ref)
        try:
            correlate(data, event_page(*config))
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError, KeyError):
            data["events"] = "unavailable"
        if "previous_logs" in doc:
            name = doc["previous_logs"]
            row = next((c for c in data["containers"] if c["group"]=="containers" and c["name"]==name),None)
            if not row:
                raise ValueError()
            row["log_check"] = previous_logs(config, ref, name, resolve(items,ref))
        finished = time.time()
        if not 0 <= resource_end-started <= finished-started <= 60:
            raise RuntimeError("Capture expired")
        data["timeline"].sort(key=lambda row: row["utc"])
        data["capture"] = dict(started_unix=started, resources_finished_unix=resource_end, finished_unix=finished)
        history.record(data, config, started, finished)
        data["scope"] = SCOPE + " History covers observed samples only, up to five minutes. Rates are interval averages."
        data["results"] = [dict(claim_index=0, verdict="OBSERVED", evidence_input_sha256=digest(data))]
        return data
    finally:
        _lock.release()


def warning_time(evidence, name, reason, now):
    times = []
    for event in evidence["timeline"]:
        if (event.get("warning") and event["signal"] == reason and
                event.get("group") == "containers" and event.get("container") == name):
            stamp = datetime.fromisoformat(event["utc"].replace("Z", "+00:00")).timestamp()
            if 0 <= now - stamp <= WINDOW:
                times.append(event["utc"])
    return max(times, default=None)


def incident_probes(resource, container):
    fields = [("ready", "True"), ("available_replicas", 1), ("state", "running"),
              ("previous", "Error"), ("recent_backoff", "CrashLoopBackOff"),
              ("restart_increase", "increased"), *(("warning", reason) for reason in WARNINGS)]
    return [dict(resource=resource, source="status", predicate=field, expected=value,
                 **({} if field in ("ready", "available_replicas") else {"container":container}))
            for field, value in fields]


def check_status_rows(items, rows, config, started):
    """Evaluate bounded report clauses from the same pod list as phase checks."""
    cache = {}
    page = None
    if any(row["predicate"] == "warning" for row in rows):
        try:
            page = event_page(*config)
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError, KeyError):
            pass
    now = time.time()
    for row in rows:
        ref = row["resource"]
        row["verdict"] = "INSUFFICIENT_TELEMETRY"
        key = (ref["namespace"],ref["name"],ref["uid"])
        if key not in cache:
            cache[key] = observations(items, ref) if resolve(items, ref) else None
            if cache[key] is not None:
                cache[key]["events"] = "unavailable"
                if page is not None:
                    try:
                        correlate(cache[key], page)
                    except (ValueError, TypeError, AttributeError, KeyError):
                        cache[key]["events"] = "unavailable"
                history.record(cache[key], config, started, now)
        evidence = cache[key]
        if evidence is None:
            row["reason"] = "identity_unresolved"
            continue
        field = row["predicate"]
        if field == "ready":
            value = evidence["ready"]
        elif field == "available_replicas":
            value = evidence["replicas"].get("available")
            if value is not None:
                row["deployment"] = evidence["chain"][-1]
        else:
            matches = [c for c in evidence["containers"] if c["group"] == "containers"
                       and c["name"] == row["container"]]
            if field in ("state", "recent_backoff", "restart_increase") and len(matches) == 1:
                trend = matches[0]["history"]
                row["backoff_unix"] = trend["backoff_unix"]
                row["current_state"] = matches[0]["state"]
                row["sample_count"] = len(trend["samples"])
                row["recurring_failure"] = trend["recurring_failure"]
            if field == "warning":
                row["event_coverage"] = evidence["events"]
                row["event_utc"] = warning_time(evidence, row["container"], row["expected"], now) if len(matches) == 1 else None
                value = row["expected"] if row["event_utc"] else None
            elif field == "restart_increase":
                value = None
                if len(matches) == 1:
                    for k in ("interval_seconds", "restart_delta", "restarts_per_minute"):
                        row[k] = trend[k]
                    if (trend["restart_delta"] or 0) > 0:
                        value = "increased"
            elif field == "recent_backoff":
                value = "CrashLoopBackOff" if row.get("backoff_unix") is not None else None
            else:
                value = matches[0][field] if len(matches) == 1 else None
            if field == "previous" and len(matches) == 1 and matches[0]["state"] in (
                    "terminated", "OOMKilled", "Completed", "Error", "unknown"):
                # A current termination can be newer than lastState.
                value = None
        row["evidence_input_sha256"] = digest([evidence, field, row.get("container"), row["expected"]])
        if value in (None, "Unknown", "unknown", "waiting", "terminated"):
            row["reason"] = {"recent_backoff":"no_backoff_sample", "restart_increase":"no_sampled_increase",
                             "warning":"no_matching_warning"}.get(field, "status_unresolved")
            continue
        row.update(observed=value, verdict="VERIFIED" if value == row["expected"] else "CONTRADICTED")
