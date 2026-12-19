# Readback SRE

Readback checks structured claims against read-only Kubernetes, Prometheus and log evidence. A matching observation alone cannot establish root cause.

## Ask Readback by voice or text

Try **Inspect failure demo** in Local commands. Pauses, “um” and repeated “try” are accepted. For “inspect failure demo or review”, the assistant waits for a choice. Click the desired action or tap **Talk** again and say “one”, “two” or “cancel”. Review on its own in this choice opens the latest incident.

Open **Ask Readback** in the bottom right of the signed-in console. Use the normal Windows launcher with `-OpenConsole -Monitor`. Local command matching needs no model key. Type and press Enter or tap **Talk** once per English command. Allow microphone access only if you want speech recognition. **Speak replies** is optional. Browser speech services can process audio or replies online. Use typed local commands for sensitive environments. Voice input depends on browser support and microphone permissions.

| Say or type | Result |
| --- | --- |
| Have any failures occurred? | Show current health and the three newest incidents among the 50 visible records, including recovered cases |
| What is failing? | Read the monitor's current deployment states and incident count |
| Show open incidents | Filter incident history and summarize the first five open cases |
| Review incident one | Open incident 1. Close the detail dialog to resume commands |
| Show thirty day metrics | Switch the analytics period and summarize recovery |
| Inspect failure demo | Select the uniquely matching pod and inspect fresh evidence |
| Verify the pod is ready | Check the selected pod against a fresh read and show the verdict |
| Check previous logs | Check previous log indicators on a single-container pod |
| Sample pod / Stop sampling | Start twelve checks or end that sampling run |
| Verify report / Verify claim | Run the current report or guided claim |
| Preview AI report | Prepare a local evidence preview. Sending requires a separate click |
| Open investigation / Show timeline / Refresh audit / Open connection | Navigate or refresh the relevant section |

Local speech commands run immediately after recognition. Check the selected pod before acting. An ambiguous pod name requires manual selection. No microphone is active until Talk is pressed. Minimize or clear the panel to stop listening. Clear or disconnect removes the tab's assistant conversation. Verification results still use the configured audit journal.

### One-request investigations

With `-Monitor` enabled, say **Investigate failures** or **Diagnose failure demo**. The local assistant reads the monitor, opens the incident filter, compares earlier triggers, discovers current pods and checks ownership, readiness, exits and events. For a restarted regular container with failure history it may check previous log indicators. Results stay in the panel and include audit IDs when available. No model key is required. Your report draft and pod selection stay intact.

The general scan prioritizes zero availability and covers at most three deployments, two pods each and six inspection reads including previous logs. Use **Stop investigation** to skip remaining reads. A pending request can still complete. Use **Find similar incidents** for the latest visible incident or **Find similar incidents to incident one** for a specific case. Comparisons use the monitor’s 50 visible records, prefer the same deployment UID and match recorded trigger types. Similar symptoms do not establish a shared cause or a successful fix.

### Conversational voice and text

Start the single-worker launcher with `-AIReports` for both providers, or add `-Provider openai` or `-Provider claude` for just one. In operator mode use the provider role. In Ask Readback choose **OpenAI chat** or **Claude chat**. Tap Talk once per turn or type. Try “Did anything break earlier?”, “How long did it take to recover?” and “Check that deployment again.” Enable Speak replies for audio. Shortcuts always run locally.

Each preview shows the exact outgoing JSON under **Review outgoing data**. Each approval permits one billable request. Previews expire after 60 seconds. By default the question includes up to three completed exchanges from this tab, across modes and providers. Results can contain workload names, incident IDs and log indicators. Each previous message is limited to 1,200 characters. Turn off history to erase working memory and exclude previous exchanges. Clear or disconnect to remove visible chat as well. Never enter credentials.

The model can ask for clarification, explain a previous observation, or propose up to four allowed dashboard steps. AI explanations are unverified. Dashboard readings are shown directly and become available for the next approved follow-up. Review steps manually or enable automatic execution of read-only steps after approval for this mode. Changing mode resets automatic execution. No shell commands or Kubernetes edits are available.

Run `node --test console-ui/*.test.mjs` and `python console-ui/check_assistant.py` for offline checks. The browser check needs Playwright and Chromium. It simulates speech input, provider replies and Kubernetes data.

## Incident analytics and postmortems

Start the console with `-Monitor` and an existing audit path. Go to **Overview → Deployment monitor → Incident analytics**. Choose 7 or 30 UTC calendar days including today. Hover or focus a bar to see the daily count. Counts include retained incidents first detected within the period for the configured context and namespace. The analytics use the whole retained period even when history displays only 50 records. Days without records can include gaps in monitoring.

Mean recovery time (MTTR) averages first detection through confirmed recovery for recovered incidents in that group. Open cases are excluded. A dash means there is no confirmed recovery to average. This measures observed deployment recovery, not customer downtime or time spent on remediation. Deployments are counted by UID.

In **Incident history**, use **Review** to compare the stored detection and recovery snapshots. The history filter operates independently of the analytics period. Severity describes replica availability at detection. Critical means zero available with a positive target, Degraded means a partial shortfall, Warning means the target was met despite a trigger, and Unknown means the counts were inconclusive. These labels do not measure customer impact.

**Observed changes** shows up to 50 recent changes per incident, including timestamps, generation, availability and restart counters by pod UID and container. Unchanged readings are grouped. The original detection and recovery snapshots remain available separately. Older records have no backfilled readings. A replacement pod has its own counter. Changes are saved locally with the monitor event, included in its text export and removed when the parent event is pruned.

Download a text summary while the incident is open or a postmortem after recovery. It includes workload identifiers, replica counts, restart counters by pod UID and container, and deterministic follow-up suggestions. Review identifiers before sharing. No provider request is made. A manual fix or root cause cannot be inferred from these snapshots.

All read roles can use `GET /v1/monitor/analytics?days=7`, `?days=30` or `?id=1` for a single retained incident. The monitor must be enabled. Run `python console-ui/check_analytics.py` with Playwright and Chromium installed to exercise the console against a synthetic recovery.

## Service deployment and operator access

See the [operations guide](OPERATIONS.md) for individual tokens, Windows credential renewal, Kubernetes deployment, alert configuration, retention, verified restore and the process failover exercise. These features are opt-in. The service needs staging validation before production rollout.

## Try a one-minute incident demo

Run `python demo_replay.py` in the project environment and open `Readback-Demo.html` in a browser. The generated file works offline. The generator runs the report verifier and deployment monitor against synthetic Kubernetes objects. No provider key, cluster or paid request is required.

Show the checkout pod in Running phase. Ask whether it can serve traffic. Compare the draft with the Ready condition and 22 restarts. Check the previous exit and command override, then show the replacement pod across three stable readings. The database explanation remains unproven. Recovery describes the observed workload, not customer traffic.

## Optional live deployment monitor

With the Windows reader setup below and the previous console stopped, run

```powershell
.\deploy\start-console.ps1 -PythonPath $python -OpenConsole -Monitor -SaveIncidents -AuditPath "D:\Ideas\Readback-SRE-Audit\verification.sqlite3"
```

Overview shows deployment health, inspection shortcuts and up to 50 incidents, open first. The active monitor checks one namespace five seconds after each read, including when the tab is closed. Monitoring is off by default. Each read accepts up to 500 objects. The authenticated endpoint is `GET /v1/monitor`. Container errors, two or more observed restart increments between adjacent checks, or two consecutive below-target readings open an incident. Rollouts can also trigger these signals.

Recovery needs three stable healthy readings over at least ten seconds with matching deployment UID, generation, pod identities and restart counts. Missing data, a failed read or gaps over 30 seconds break the streak. Deleted and scaled-down workloads can remain unresolved. Duration measures detection through observed recovery and may include gaps. Reads are separate and can miss short failures.

Use a separate protected database per cluster. The monitor stores identifiers, counters, trigger and recovery snapshots in monitor_events, separate from pinned investigations and the verification hash chain. The Windows launcher uses a single process. The Linux service uses two workers with an exclusive local leader lock.

## Local verification console on Windows

Use the existing Python environment with FastAPI and Uvicorn, kubectl context `kind-readback-sre`, namespace `readback-test`, and the reader role in `deploy/readback-reader.yaml`. Stop the previous API with Ctrl+C. The launcher creates a one-hour reader config and removes it on normal shutdown. Add `-OpenConsole` to open the default browser after the server binds. The new tab redeems a single-use code within 60 seconds, removes the fragment from the address bar and loads resources. The session stays in page memory for up to an hour. Disconnect revokes it. A refresh loses it. Restart the launcher for a new tab. This mode leaves the clipboard alone. Without that switch, the launcher copies a fresh API bearer token to the clipboard. Avoid clipboard history or sync for credentials. Restart to renew the reader.

```powershell
.\deploy\start-console.ps1 -PythonPath $python
```

To keep an existing journal, add `-AuditPath "D:\Ideas\Readback-SRE-Audit\verification.sqlite3"`. For metric checks add `-Prometheus` and keep this running in a separate terminal.

```powershell
kubectl --context kind-readback-sre -n readback-test port-forward svc/readback-prometheus 9090:9090 --address 127.0.0.1
```

Open [the console](http://127.0.0.1:8767/console), paste the token, clear your clipboard and select **Load resources**. Choose a pod, verify its expected phase, then try a conflicting phase and inspect the two receipts. Refresh resources after a rollout. The standalone metric form requires an original sample timestamp in Unix seconds. Its label match does not bind a Kubernetes UID. Log checks cover only a bounded excerpt.

## Dashboard and crash investigation

The React overview shows the latest 12, 24 or 48 audited requests in chronological order. Each bar counts individual outcomes. A report can contain multiple claims. The ring covers all journal records, including observations under Other outcomes. The console runs offline with the committed JS bundle and CSS. To rebuild after editing JSX, run `npm ci` then `npm run build` inside `console-ui` and restart the Python server.

Select **Investigation**, choose a pod and press **Inspect pod and events**. Review current and previous exits separately. A matching nonzero shell exit and previous Error can suggest an intentional exit. OOMKilled is taken from the termination reason. Retained Unhealthy warnings with recognized probe prefixes appear on the timeline. Missing events cannot rule out a probe failure.

Choose **Check previous logs** on a regular container to stop sampling and collect a fresh inspection. This checks at most 200 lines and 64 KiB for timeout, error, OOM and connection refused indicators. The collector compares the pod UID, restart count and instance identifiers across the read. It discards inconclusive excerpts on identity changes, empty output or the byte limit. Logs, probe messages and command strings stay out of the response. No external model request is made. Matches alone cannot establish a cause.

## Reopen saved investigations

Start the console with optional local persistence enabled.

```powershell
.\deploy\start-console.ps1 -PythonPath $python -OpenConsole -SaveIncidents -AuditPath "D:\Ideas\Readback-SRE-Audit\verification.sqlite3"
```

Use **Pin failure baseline** and wait for **Saved to the local incident journal**. Approval and subsequent same-deployment samples save automatically. After closing the tab, restart the launcher with the same options and select **Investigation → Saved investigations → Open investigation**. The dashboard recomputes the historical assessment from saved evidence. Choose **Download postmortem** to regenerate the text. Sampling only runs while the tab is open. A restored assessment does not establish current health.

This option stores inspection snapshots including workload names, UIDs, timestamps, event signals and log indicators in the local SQLite file. Keep the file private and use a separate audit path per cluster. The archive groups cases by configured context name and namespace. Unpinned captures are retained until a subsequent inspection prunes those more than 100 journal entries behind. Pinned baselines and up to 12 recent samples per case survive release and restart. Release only clears the current selection. Disabling the switch stops archive reads and writes and leaves stored data in place.

Inspection digests are checked against the audit journal. Case links and approval times are local annotations outside the hash chain. AI drafts and comparison summaries remain in the original tab. Earlier hash-only records cannot reconstruct lost snapshots. Authenticated clients use GET /v1/incidents for history and POST /v1/incidents for pin, approve, sample and open actions. Writes reference collector receipts and check case versions.

## Incident Investigation Center

1. Inspect a failing deployment pod. Select **Pin failure baseline** to retain the snapshot in this tab. The restart chart uses observed samples. Hover or focus on a bar for its timestamp. Filter the timeline to inspect retained warnings.
2. Review the suggested checks and choose **Approve plan for manual action** if appropriate. This records a local decision only. Readback performs no writes to Kubernetes. Use your own deployment process for any approved change.
3. Click **Load resources** in the same tab, select the new pod and choose **Start or stop recovery sampling**. Refreshing the browser, disconnecting or changing credentials clears the in-memory selection. Reopen saved cases from history.
4. **Recovery observed** requires the same deployment UID and namespace, a confirmed generation, all desired replicas updated, ready and available, and a non-terminating Ready pod with running regular containers. At least three consecutive healthy observations must span ten seconds. Changes in pod UID, generation or restart counters during sampling, failed reads and gaps over 30 seconds reset the sequence. A replacement pod starts its own sequence. This cannot prove service-level recovery or causation.
5. Choose **Download postmortem** for observations, suggested checks, review time and available audit references. AI draft summaries for the baseline pod are included when available. Each provider still needs separate approval. Downloads include workload identifiers. The browser comparison and approval are local annotations outside the signed-in API's inspection journal.

Run `node --test console-ui/recovery.test.mjs` to exercise recovery rules offline.

## Inspect Kubernetes incidents

Apply the updated reader role once with `kubectl --context kind-readback-sre apply -f deploy/readback-reader.yaml`. This grants the reader permission to list core Events in readback-test. Select a primary pod and click **Inspect pod and events**. No model keys or Prometheus connection are required. The authenticated POST endpoint `/v1/inspect/live` takes a resource object with namespace, kind Pod, name and UID from discovery. The optional top-level `previous_logs` field selects one regular container by name.

- Inspect regular and init containers for current waiting reasons including CrashLoopBackOff and ImagePullBackOff. Current and previous OOMKilled terminations are distinct. Ready comes from the Pod condition. Unknown readiness stays unknown.
- Follow controller references by UID from Pod through ReplicaSet to Deployment. Compare desired, actual, ready and available replicas only when the controller observed the current generation. A mismatch may reflect a rollout.
- Review timestamped status transitions and event summaries in UTC. Separate list reads are non-atomic. The reader requests one namespace page of up to 500 events and retains up to 100 latest timestamped records matching the selected identities. Events can expire. Missing permissions or oversized responses leave status available. Raw messages are omitted. The download includes identifiers, the observation hash and an audit receipt when enabled.
- **Verify report** also checks explicit sentences such as “The pod is Ready.”, “The pod container nginx is in CrashLoopBackOff.”, “The pod container nginx last terminated with OOMKilled.” and “The pod deployment has 1 available replica.” Use regular container names for manual reports. Missing status yields insufficient telemetry. These checks use a fresh resource list, independent of the timeline. Neither an event nor a termination alone establishes incident cause.

### Check a changing container state

Select a pod and click **Sample 12 times**. Each read starts five seconds after the preceding check finishes. Stop between reads or switch pods to cancel. Each sample uses the inspection endpoint and creates a receipt when auditing is enabled. The watch uses no AI provider. **Download incident JSON** includes the sampled states and timestamps.

The local process keeps up to 64 samples per container for five minutes across inspections and status report checks, with at most 256 container keys. History is shared across tabs on that server and isolated by collector configuration, namespace, pod name and UID, container group and name. Restarting the server loses history. It cannot reconstruct earlier kubectl output. A falling restart counter begins a new series. Rates require at least five seconds and complete counts.

Compare these two statements using **Verify report**. Replace nginx with the selected regular container name.

```text
The pod container nginx is in CrashLoopBackOff.
The pod container nginx was in CrashLoopBackOff in the last 5 minutes.
```

The first checks the new snapshot. The second includes the new snapshot and requires at least one matching state sample. Absent samples give insufficient telemetry. A recurring failure pattern requires a sampled CrashLoopBackOff and failure states at two different restart counts (CrashLoopBackOff, Error or OOMKilled). Related BackOff warnings require a matching pod identity and container field path. Warnings alone cannot prove the state or its cause.

## Generate and independently check an AI draft

Start the local console with the provider you want. The following example uses OpenAI.

```powershell
.\deploy\start-console.ps1 -PythonPath $python -OpenConsole -Prometheus -AIReports -Provider openai
```

Use `-Provider claude` for Claude or omit `-Provider` to enable both. Use the same `-AuditPath` as before to retain your journal. The server prompts privately for missing keys. Model and key environment variables are the same as the paired checks below. Without `-AIReports`, provider requests are disabled even if keys are set.

1. Select a primary pod. Expand **Generate and verify an AI report** and select an enabled provider and regular container.
2. **Preview provider request** reads pod phase and readiness, available replicas, regular restart total, selected container state, previous termination, sampled backoff, restart delta and rate, recent container warnings, latest UID-matched restart metric and a five-minute timeout indicator locally. The JSON preview includes the exact request body. The prompt calls the container `app`. It omits real identifiers, log lines and your manual report. Review the values for sensitivity.
3. **Approve one paid request and verify** sends one request to the selected provider. The preview expires in 60 seconds and is consumed before the network call. A timeout may still be billed. There are no automatic retries.
4. Compare the original draft with the corrected findings, claim verdicts and audit receipt. The verifier makes fresh reads for supported claims. A discrepancy can reflect changing state. Unknown wording and root-cause assertions require review. The operator controls the pod, container, metric and log window. Generated text cannot change them or execute actions.

The authenticated JSON endpoints are `POST /v1/ai/preview` with `provider`, a UID-bound pod `resource` and `container`, followed by `POST /v1/ai/generate` with the returned `preview_id` and boolean `approve: true`. Only the newest preview per bearer credential is usable. The audit journal records verdicts and hashes without storing draft text. The download contains the corrected report. This feature is limited to one selected pod and container per draft. Manual verification still supports multiple pods.

### Investigate a failure

Select the affected pod and use **Sample 12 times** before previewing to build a restart history. Review the outgoing observations. A zero delta describes only the observed interval. An incomplete event read can still establish a positive match. Only BackOff, Unhealthy and Failed warnings explicitly bound to the regular container and pod UID within five minutes are eligible. No event text or historical sample timestamps are sent.

After approval the verifier collects new status and warning evidence, checks the draft and adds read-only investigation suggestions locally. Each suggestion cites its observed field and evidence hash in the receipt. Suggestions can include signals the model omitted. An unsupported causal statement is flagged for review and never used to suggest an action. The parser covers bounded sentence forms. It cannot identify every causal paraphrase.

To test without a provider, use **Verify report** with these sentences and the selected regular container name.

```text
The pod container nginx is in CrashLoopBackOff.
The pod container nginx last terminated with Error.
The pod container nginx restarts increased in the last 5 minutes.
The pod container nginx had a BackOff warning in the last 5 minutes.
The pod deployment has 0 available replicas.
The database caused the outage.
```

### Compare two verified drafts

Enable both providers by omitting `-Provider`. Keep the same tab, pod UID and container. Preview and approve each provider separately. Each approval makes one billable request. Switching providers keeps the latest successful result per provider below the report. A failed attempt leaves the previous success visible with its original timestamp. Reloading resources, changing targets, disconnecting or refreshing the page clears the comparison.

**Download comparison JSON** saves the available runs locally, including original text, corrected reports, per-statement categories, evidence hashes and audit receipts when enabled. Check identifiers and text before sharing. The receipts cover individual checks. They do not sign the comparison file. Separate captures can differ, so these counts cannot rank the models.

The parser accepts bounded variants such as “The pod is in the Running phase” and “The pod has a restart count of five”. Explicit log caveats remain NOT_VERIFIABLE and appear separately from missing telemetry. Contradictions and unsupported causal wording are flagged for review. A flag alone cannot prove that a model invented a fact.

## Verify an incident report

In the console, load resources, select **Primary pod**, and paste text into **Verify an incident report**. Choose **Use example** for a local demo. An optional alias such as `API` explicitly maps “the API pod” to that selection. Readback never guesses a pod by substring. Check the displayed UID before submitting. The download contains the corrected findings, scope, capture time when available, and audit receipt when configured.

The authenticated endpoint `POST /v1/verify/live/report` accepts this JSON shape. Replace the example name and UID with a pod returned by `GET /v1/resources`.

```json
{
  "resource": {"namespace":"readback-test","kind":"Pod","name":"demo-api-123","uid":"current-uid"},
  "alias": "API",
  "report": "The API pod is running, restarted five times, and the database caused the outage."
}
```

The matching MCP tool is `verify_incident_report(namespace, name, uid, report, alias="", resources=None)`. It omits the original clause text from its response. The API returns that text for local review. The audit journal stores a request digest, verdicts and evidence references, without the report body. Raw text is processed locally by Readback. External MCP clients may already have access to the report you submit to them.

A report can use up to 50 clauses, 12,000 characters and 50 resource identities in the configured namespace. The primary pod is required. For other pods, ReplicaSets and Deployments, pass an optional `resources` array of additional identity objects with the same four fields. The console supplies these from discovery for names mentioned in your text. Use exact names. Refresh after rollouts. The parser recognizes a limited grammar, so review extracted statements before relying on the corrected report.

Open **Add a statement from discovered resources** to build a test with your own resource names. Append each statement, then verify the whole report. These examples illustrate the supported forms.

```text
The pod is running, restarted five times.
Pod worker-456 is Pending.
Pod demo-api-123 is controlled by ReplicaSet demo-api-rs.
ReplicaSet demo-api-rs is controlled by Deployment demo-api.
Pod demo-api-123 container nginx metric kube_pod_container_status_restarts_total is 0 count latest.
Pod demo-api-123 container nginx metric container_memory_working_set_bytes was 2048 bytes at 1797547502.556.
Pod worker-456 container web logs contain timeout in the last 300 seconds.
The database caused the outage.
```

Readback takes one fresh Kubernetes snapshot. It checks up to six distinct log or metric requests separately, reusing identical reads. Resources and containers must resolve in the snapshot. No client-supplied PromQL or log regex is accepted. The report verifier requires UID-labelled series, including for historical samples. The demo exporter provides restart counts. Memory and CPU need a compatible exporter. A latest sample older than 60 seconds is inconclusive. Historical timestamps must match exactly.

For recent restart metrics within 60 seconds of the Kubernetes capture, Readback compares the matching regular container count. Disagreement marks that latest metric and any pod restart total for review. Capture times differ and counters can change. Historical points are never used to contradict a current total. Logs establish lexical presence only. An unavailable log or metric source leaves other findings intact. Unresolved evidence yields `INSUFFICIENT_TELEMETRY`. Unsupported statements, including causal claims, get `NOT_VERIFIABLE`. Claim numbers in the report start at 1. API indices start at 0.

## MCP client setup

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
