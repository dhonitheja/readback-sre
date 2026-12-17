"""Bounded, local report parsing. Only full, positive assertions become claims."""
import re

from resource_identity import identity
from live_evidence import verify_live_named

PHASES = {x.lower(): x for x in ("Running", "Pending", "Succeeded", "Failed", "Unknown")}
NUMBERS = dict(zip("zero one two three four five six seven eight nine ten".split(), range(11)))
COUNT = r"(0|[1-9][0-9]{0,5}|" + "|".join(NUMBERS) + r")"
CAUSE = re.compile(r"\b(?:cause[ds]?|caused by|because|due to|root cause|triggered|led to)\b", re.I)
SCOPE = ("Current Kubernetes pod phase and total regular-container restarts. "
         "One capture per report. Running does not establish readiness. "
         "Historical state and root cause are not established.")


def assertion(text):
    phase = re.fullmatch(r"(?:(?:is|is currently|currently is|phase is|phase:|is in phase) )?([a-z]+)", text)
    if phase and phase[1] in PHASES:
        return "phase", PHASES[phase[1]]
    for pattern in (r"(?:has )?restarted " + COUNT + r" times?",
                    r"(?:has |shows )?" + COUNT + r" restarts?",
                    r"(?:restart count|restarts)(?: is|:)? " + COUNT):
        match = re.fullmatch(pattern, text)
        if match:
            value = match[1]
            return "pod_restart_count", NUMBERS[value] if value in NUMBERS else int(value)
    if text in ("restarted once", "has restarted once", "restarted twice", "has restarted twice"):
        return "pod_restart_count", 1 if text.endswith("once") else 2
    return None


def extract(report, resource, alias):
    if not isinstance(report, str) or not 1 <= len(report) <= 12000:
        raise ValueError("Report length")
    report.encode("utf-8")
    if not isinstance(alias, str) or not re.fullmatch(r"(?:[A-Za-z0-9][A-Za-z0-9-]{0,62})?", alias):
        raise ValueError("Invalid alias")
    name = resource["name"]
    subjects = {"pod", "the pod", "this pod", "the selected pod", name,
                "pod " + name, name + " pod", "the " + name + " pod"}
    if alias:
        subjects.update({alias.lower() + " pod", "the " + alias.lower() + " pod"})
    prefixes = sorted(subjects, key=len, reverse=True)
    rows = []
    for sentence in re.split(r"(?<=\.)\s+|[;\r\n]+", report):
        sentence = sentence.strip()
        if not sentence:
            continue
        # Never promote fragments from a question, conditional or quoted block.
        guarded = bool(re.search(r"[?\u201c\u201d\u0022]|\b(?:if|unless|assuming|either|or|yesterday|previously|earlier|formerly|ago|historically|reportedly|hypothetically|maybe|possibly)\b", sentence, re.I))
        clauses = [sentence] if guarded else re.split(r",\s+(?:and\s+)?|\s+and\s+", sentence, flags=re.I)
        active = False
        for fragment in clauses:
            original = fragment.strip()
            if not original:
                continue
            if len(rows) >= 50:
                raise ValueError("Too many clauses")
            text = " ".join(original.lower().removesuffix(".").split())
            text = re.sub(r"^(?:[-*•]|[0-9]+[)]) ", "", text)
            text = re.sub(r"`([a-z0-9.-]+)`", r"\1", text)
            subject = next((s for s in prefixes if text.startswith((s+" ", s+": "))), None)
            if subject:
                text = text[len(subject):].removeprefix(":").strip()
            elif active:
                text = text.removeprefix("it ")
            parsed = assertion(text) if not guarded and (active or subject) else None
            active = parsed is not None
            row = {"claim_index": len(rows), "text": original}
            if parsed:
                row.update(predicate=parsed[0], expected=parsed[1])
            else:
                reason = "cause_not_established" if CAUSE.search(original) else "outside_supported_language"
                row.update(verdict="NOT_VERIFIABLE", reason=reason)
            rows.append(row)
    if not rows:
        raise ValueError("Empty report")
    return rows


def verify_report(doc):
    if not isinstance(doc, dict) or set(doc) not in ({"report", "resource"}, {"report", "resource", "alias"}):
        raise ValueError("Invalid report fields")
    resource = identity(doc["resource"])
    if resource["kind"] != "Pod" or "uid" not in resource:
        raise ValueError("A pod UID is required")
    rows = extract(doc["report"], resource, doc.get("alias", ""))
    supported = [row for row in rows if "predicate" in row]
    result = {"scope": SCOPE, "resource": resource, "results": rows}
    if supported:
        claims = [dict(source="kubernetes", resource=resource, predicate=row["predicate"],
                       expected=row["expected"]) for row in supported]
        evidence = verify_live_named(claims, include_observed=True)
        result.update(capture=evidence["capture"], projection_sha256=evidence["projection_sha256"])
        for row, checked in zip(supported, evidence["results"], strict=True):
            row.update({k: v for k, v in checked.items() if k != "claim_index"})
    findings = {}
    for row in supported:
        if row["verdict"] in ("VERIFIED", "CONTRADICTED") and "observed" in row:
            findings.setdefault(row["predicate"], (row["observed"], []))[1].append(row["claim_index"]+1)
    lines = [f"Pod {resource['namespace']}/{resource['name']} (UID {resource['uid']})"]
    labels = {"phase": "Observed phase", "pod_restart_count": "Regular-container restart count"}
    for field, (value, refs) in findings.items():
        lines.append(f"{labels[field]}: {value} [claims {', '.join(map(str, refs))}]")
    if not findings:
        lines.append("No supported observation could be established.")
    lines.append("Root cause is not established.")
    unresolved = [str(r["claim_index"]+1) for r in rows if r["verdict"] not in ("VERIFIED", "CONTRADICTED")]
    if unresolved:
        lines.append("Needs review: " + ", ".join(unresolved))
    result["corrected_report"] = "\n".join(lines)
    return result
