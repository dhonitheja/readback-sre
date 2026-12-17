"""Public synthetic controls, not an independent accuracy benchmark."""
import argparse
import json
import tempfile
from pathlib import Path
from claims import Claim
from sandbox import stage
from report import evaluate

def run(include_evidence=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw = root / "source" / "raw_data"
        raw.mkdir(parents=True)
        def resource(kind, name, uid, **metadata):
            return {"kind": kind, "metadata": {"namespace": "demo", "name": name, "uid": uid, **metadata}}
        def owner(kind, name, uid):
            return [{"kind": kind, "name": name, "uid": uid, "controller": True}]
        svc = resource("Service", "svc", "s1")
        svc["spec"] = {"selector": {"app": "api"}}
        items = [svc, resource("Deployment", "deploy", "d1"),
                 resource("ReplicaSet", "rs", "r1", ownerReferences=owner("Deployment", "deploy", "d1")),
                 resource("Pod", "api", "p1", labels={"app": "api"}, ownerReferences=owner("ReplicaSet", "rs", "r1")),
                 resource("Pod", "other", "p2", labels={"app": "other"}, ownerReferences=owner("ReplicaSet", "rs", "wrong"))]
        (raw / "k8s_states.json").write_text(json.dumps({
            "kubectl get pods -n demo": "NAME READY STATUS RESTARTS AGE\napi 1/1 Running 0 5m",
            "kubectl get pods -n demo -o wide": "NAME READY STATUS RESTARTS AGE\napi 1/1 Pending 0 5m",
            "kubectl get services,deployments,replicasets,pods -n demo -o yaml": json.dumps({"kind": "List", "items": items})
        }), encoding="utf-8")
        (raw / "logs.json").write_text(json.dumps({"demo/api": "no request timeout observed"}), encoding="utf-8")
        (raw / "alert.json").write_text("{}", encoding="utf-8")
        (raw / "metrics.csv").write_text(
            "namespace,series,timestamp,value,unit\ndemo,cpu,t1,80,percent\ndemo,cpu,t2,90,percent\ndemo,cpu,t2,95,percent\n", encoding="utf-8")
        case = stage(root / "source", root / "sandbox", "synthetic", b"public-synthetic-only")
        controls = [
            (Claim("demo","LogStream","api","log_contains","request timeout"), "LITERAL_PRESENT"),
            (Claim("demo","LogStream","other","log_contains","request timeout"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","MetricSeries","cpu","sample_equals","80 percent",time_scope="t1"), "VERIFIED"),
            (Claim("demo","MetricSeries","cpu","sample_equals","81 percent",time_scope="t1"), "CONTRADICTED"),
            (Claim("demo","MetricSeries","cpu","sample_equals","90 percent",time_scope="t2"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","MetricSeries","cpu","sample_equals","80 percent",time_scope="t3"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","MetricSeries","cpu","sample_equals","80 bytes",time_scope="t1"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","Pod","api","display_status","Running",time_scope="before_capture"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","Service","svc","selects_pod","api"), "VERIFIED"),
            (Claim("demo","Service","svc","selects_pod","other"), "CONTRADICTED"),
            (Claim("demo","Service","svc","selects_pod","missing"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","Deployment","deploy","owns_pod","api"), "VERIFIED"),
            (Claim("demo","Deployment","deploy","owns_pod","other"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","Deployment","deploy","owns_pod","missing"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","Pod","api","display_status","Running"), "INSUFFICIENT_TELEMETRY"),
            (Claim("demo","Pod","api","root_cause","network failure"), "UNSUPPORTED"),
        ]
        import time
        results = []
        timings = []
        for c, _ in controls:
            start = time.perf_counter()
            results.extend(evaluate(case, [c]))
            timings.append(time.perf_counter() - start)
        rows = []
        for i, (result, (_, expected)) in enumerate(zip(results, controls, strict=True), 1):
            actual = result["result"]["verdict"]
            rows.append({"id": f"synthetic-{i:03d}", "claim": result["claim"],
                         "expected": expected, "actual": actual, "passed": actual == expected})
        report = {"scope": "synthetic regression controls; author-defined expectations",
                "total": len(rows), "passed": sum(r["passed"] for r in rows), "rows": rows}

        if include_evidence:
            report["evidence"] = {name: (case / name).read_text(encoding="utf-8") for name in ("k8s_states.json", "logs.json", "metrics.csv", "alert.json")}
            report["timings"] = timings
        return report

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    result = run()
    payload = json.dumps(result, indent=2)
    if a.output:
        with a.output.open("x", encoding="utf-8") as f:
            f.write(payload + "\n")
    print(payload)
    return 0 if result["passed"] == result["total"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
