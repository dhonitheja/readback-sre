# Readback SRE

Readback checks structured claims against read-only Kubernetes, Prometheus and log evidence. A matching observation alone cannot establish root cause.

## Local verification console on Windows

Use the existing Python environment with FastAPI and Uvicorn, kubectl context `kind-readback-sre`, namespace `readback-test`, and the reader role in `deploy/readback-reader.yaml`. Stop the previous API with Ctrl+C. The launcher creates a one-hour reader config, replaces the clipboard with a fresh bearer token and removes the temporary config on normal shutdown. Avoid clipboard history or sync for credentials. Restart to renew the reader.

```powershell
.\deploy\start-console.ps1 -PythonPath $python
```

To keep an existing journal, add `-AuditPath "D:\Ideas\Readback-SRE-Audit\verification.sqlite3"`. For metric checks add `-Prometheus` and keep this running in a separate terminal.

```powershell
kubectl --context kind-readback-sre -n readback-test port-forward svc/readback-prometheus 9090:9090 --address 127.0.0.1
```

Open [the console](http://127.0.0.1:8767/console), paste the token, clear your clipboard and select **Load resources**. Choose a pod, verify its expected phase, then try a conflicting phase and inspect the two receipts. Refresh resources after a rollout. Prometheus requires an original sample timestamp in Unix seconds. Its label match does not bind a Kubernetes UID. Log checks cover only a bounded excerpt.

## Claude and Gemini via MCP

For a client that supports local stdio, launch `readback_mcp.py` with an absolute Python path and the MCP Python package installed. Supply the same `READBACK_API_TOKEN` privately to the adapter process. Keep credentials out of chat, repository files and command arguments. The client must run on the same machine as the verification API.

Choose **Preview MCP prompt** in the guided form. Review resource names and UIDs before sharing with a provider. Use synthetic workloads for external testing. Compare the returned verdict and evidence hash to the tool response for that call. Independent captures may change. A preview alone does not run a model.

## Original offline pilot


## Day 1
Use ten pinned Cloud-OpsBench cases, three development and seven held-out. Keep labels and original paths outside model-facing containers. Preserve genuine telemetry even when it mentions a fault; manually review suspected label leakage. No paid calls until isolation and dataset audit pass.

Run local fixture tests: `python -m unittest discover -s tests` from this directory.
Container image: `docker build -t readback-sre-pilot .`
Offline sandbox check: `docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --mount type=bind,source=ABSOLUTE_SANDBOX_PATH,target=/sandbox,readonly readback-sre-pilot`

The staging helper copies raw telemetry only; tool caches and incident prompts are intentionally not yet admitted. Dataset acquisition, cache audit, coverage profiling, oracle annotation and actual verifier remain pending.
