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

## OpenAI and Claude in one Windows terminal

Stop the console with Ctrl+C and run `./deploy/start-console.ps1 -PythonPath $python -CheckProviders` in an interactive PowerShell terminal. Use `-AuditPath` to select your existing journal. The launcher runs the local checks before asking for the OpenAI and Anthropic API keys with hidden input. It uses OPENAI_API_KEY and ANTHROPIC_API_KEY if present. Prompted keys stay in the runner process. Never paste keys into chat or the dashboard.

To repeat just one provider, add `-Provider openai` or `-Provider claude` to `-CheckProviders`. This asks for only the selected key and limits external requests to six. A failed exchange stops that provider's remaining cases. Skipped cases are reported separately.

The defaults are gpt-4.1-mini and claude-haiku-5-5. Override them with OPENAI_MODEL and CLAUDE_MODEL if needed. Enter SEND to authorize up to twelve billable requests across both providers. Press Enter to cancel. A mistyped confirmation prompts again. Invalid key formats can be retried before any request is sent. Results include elapsed milliseconds and total tokens when both responses report usage. Each model must call the requested tool and return the exact verdict and random reference. Audit hashes stay local. This tests tool handling on three demo claims, without scoring general incident analysis.

## Paired MCP check

For a one-terminal Windows check, stop the existing console with Ctrl+C and run
`./deploy/start-console.ps1 -PythonPath $python -CheckMcp`. Add the same `-AuditPath` as your console to keep the receipts together. This mode starts a temporary loopback API, runs three local checks and shuts it down. It does not touch the clipboard or call providers. Restart the console normally for browser use.

For a separate client, keep the console API running with auditing enabled. Use a second terminal in this repository with the same Python environment and the MCP Python SDK 1.x installed. Run `python paired_mcp.py` for a local check. Supply the current console token privately at the hidden prompt or via `READBACK_API_TOKEN`. The runner discovers one demo-api pod in readback-test, pins its UID and expects Running, a contradiction for Pending, and insufficient telemetry for an invalid UID. Three successful checks create three audit records.

For the existing Claude and Gemini pair, set `CLAUDE_MODEL` and `GEMINI_MODEL` to supported tool-capable model IDs without a models/ prefix. Supply `ANTHROPIC_API_KEY` and `GEMINI_API_KEY` through your local secret manager. Run `python paired_mcp.py --send` only if you accept up to 12 billable HTTPS requests. After local checks pass, each model gets the same three phase claims through a restricted tool wrapper. Only aliases, expected phases, verdicts and random references are shared from the test, with provider-specific conversation history. The local MCP client supplies the actual pod details. Audit identifiers remain local.

A successful paired run prints nine JSON rows and exits zero. Check `demo_state_matches` separately from `model_echo_matches`. A pod can change between captures. The test forces a tool call and measures exact argument and answer handling. It does not measure spontaneous tool selection or incident diagnosis.

## Original offline pilot


## Day 1
Use ten pinned Cloud-OpsBench cases, three development and seven held-out. Keep labels and original paths outside model-facing containers. Preserve genuine telemetry even when it mentions a fault; manually review suspected label leakage. No paid calls until isolation and dataset audit pass.

Run local fixture tests: `python -m unittest discover -s tests` from this directory.
Container image: `docker build -t readback-sre-pilot .`
Offline sandbox check: `docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --mount type=bind,source=ABSOLUTE_SANDBOX_PATH,target=/sandbox,readonly readback-sre-pilot`

The staging helper copies raw telemetry only; tool caches and incident prompts are intentionally not yet admitted. Dataset acquisition, cache audit, coverage profiling, oracle annotation and actual verifier remain pending.
