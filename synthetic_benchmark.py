"""Public synthetic controls, not an independent accuracy benchmark."""
import argparse
import json
import tempfile
from pathlib import Path
from claims import Claim
from sandbox import stage
from report import evaluate

def run():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw = root / "source" / "raw_data"
        raw.mkdir(parents=True)
        (raw / "k8s_states.json").write_text(json.dumps({
            "kubectl get pods -n demo": "NAME READY STATUS RESTARTS AGE\napi 1/1 Running 0 5m"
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
        ]
        results = evaluate(case, [c for c, _ in controls])
        rows = []
        for i, (result, (_, expected)) in enumerate(zip(results, controls, strict=True), 1):
            actual = result["result"]["verdict"]
            rows.append({"id": f"synthetic-{i:03d}", "claim": result["claim"],
                         "expected": expected, "actual": actual, "passed": actual == expected})
        return {"scope": "synthetic regression controls; author-defined expectations",
                "total": len(rows), "passed": sum(r["passed"] for r in rows), "rows": rows}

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
