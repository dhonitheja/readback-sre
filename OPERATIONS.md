# Readback service operations

Use a dedicated test namespace first. Both modes stay bound to loopback. This release supports one trusted operations team within one namespace. All users can see that namespace's shared evidence history. Do not use it for unrelated tenants. There is no public ingress or SSO.

## Windows staging

Stop the old console with Ctrl+C. Use the Python environment from the README. Run this in a private, non-recorded terminal. The command issues a random eight-hour credential, writing only the digest and policy to the file. Reissuing a username replaces its credential. Protect the directory against writes by other users.

```powershell
$users = "$env:LOCALAPPDATA\readback-users.json"
$token = & $python operator_access.py sai operator --file $users --hours 8
if ($LASTEXITCODE -ne 0) { throw "Token issuance failed" }
$token | Set-Clipboard
Remove-Variable token
.\deploy\start-console.ps1 -PythonPath $python -UsersFile $users -Monitor -SaveIncidents -RenewReader -AuditPath "D:\Ideas\Readback-SRE-Audit\verification.sqlite3"
```

Visit http://127.0.0.1:8767/console and paste the token into Connection. Load resources, then clear the clipboard and any clipboard history. For sensitive hosts use a private credential manager instead of the clipboard. Individual tokens cannot use the one-click login link. The launcher rejects combining user files with provider test mode. The optional PowerShell renewal job requests a new one-hour reader credential every 40 minutes using the launching operator's kind context. It retries after 60 seconds on failure. Keep that terminal open. Check readiness after one hour. The local launcher is intended for development.

| Role | Access |
| --- | --- |
| viewer | Resource list, deployment monitor, investigation and audit history |
| analyst | Viewer access plus inspections and verification |
| operator | Analyst access plus shared investigation actions |
| provider | Analyst access plus paid provider preview and generation when separately enabled |

No role writes Kubernetes resources. The server checks the policy on every protected request. Missing or malformed policy fails closed. To revoke access remove the user from the policy and replace it atomically, or rotate that username. Disconnect clears the local tab. It does not revoke individual tokens. Serialize changes to the policy. Verification journal records include the verified username and role. This is not a complete access log. Paid provider previews are process-local, so use a single worker for that optional feature.

## Cluster staging

Use a Linux cluster with a compatible CSI storage class supporting ReadWriteOncePod, POSIX locking and hard links. The default kind provisioner may lack this capability. Do not use an NFS share or create additional pods with copies of the same SQLite journal. Use a separate protected volume per cluster and encrypt both volumes at rest.

1. Build from the repo root with an approved kubectl image containing /bin/kubectl compatible with the target cluster. Publish to your private registry through your normal release process. Set both image references in deploy/service.yaml to the resulting immutable digest.
2. Provision the namespace, reader role and user policy. The example uses the current kubectl context. Confirm this is the intended staging cluster.
3. Apply the manifest and wait for readiness. Kubernetes rotates the projected service account token. Each kubectl invocation reads the mounted token file. Only the API container mounts the reader. The backup container can read and prune the journal.
4. Forward the local port on a trusted workstation. No external Service is created. Use an approved administrative tunnel for remote operators. Avoid granting port-forward privileges broadly in the workload namespace.

```powershell
docker build -f Dockerfile.service --build-arg "KUBECTL_IMAGE=$env:KUBECTL_IMAGE" -t readback-service:local .
kubectl config current-context
kubectl apply -f deploy/readback-reader.yaml
kubectl -n readback-test create secret generic readback-access --from-file="users.json=$users" --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f deploy/service.yaml
kubectl -n readback-test rollout status deployment/readback-service
kubectl -n readback-test port-forward deployment/readback-service 8767:8767 --address 127.0.0.1
```

Repeat the secret update when rotating operators. Allow time for secret projection and confirm the old token is rejected. Monitor /health/live for worker task failure and /health/ready for a fresh reading within 30 seconds. These unauthenticated endpoints return a boolean only. Two Uvicorn workers share an exclusive Linux file lock and SQLite view. Worker death releases the lock. On takeover the healthy sample streak starts again. Pod rescheduling and storage reattachment cause downtime. This is process failover with a single failure domain. Multi-zone availability requires a replicated datastore and cluster-wide leadership, plus a failover drill. Keep the API limit of 32 concurrent tasks per worker until the target load is measured.

## Optional notifications

Set up a Slack incoming webhook and/or a Teams Workflow accepting Adaptive Cards. Store a JSON object with keys slack and/or teams and their HTTPS webhook URLs in a private file outside the repository. Use hooks.slack.com/services/ or a Workflow URL under logic.azure.com or environment.api.powerplatform.com. Do not paste real URLs into issues, logs or examples. On Windows pass -WebhooksFile with the private path and -Monitor. In Kubernetes mount a dedicated read-only Secret file in the api container only and set READBACK_WEBHOOKS_FILE to its absolute path. Restrict network egress to DNS, the Kubernetes API and approved destinations.

Enabling these hooks authorizes automatic transmission of incident number, deployment name and Opened or Recovered. No logs, evidence bodies or tokens are included. Delivery is at least once with possible duplicates after ambiguous failures. A successful HTTP response acknowledges endpoint acceptance only. Six attempts use exponential delays starting at 30 seconds. The monitor shows queued and exhausted counts. Missing destinations pause queued deliveries. Invalid configuration skips new notifications and displays a warning. Check the intended recipient before re-enabling a destination because pending messages use its current URL. After repairing a failed destination, stop dispatch and reset attempts and due to zero only for reviewed undelivered rows in delivery. Do not edit audit.

## Backup and restore

The sidecar takes a verified online SQLite backup at startup and then every 24 hours, keeping seven snapshots. Monitor sidecar restarts and free space. Copy snapshots to separately controlled off-site storage. A backup is not encrypted by this tool. The Windows equivalent is below. Use a dedicated backup directory for one database only. Rotation removes older files matching the generated timestamp pattern.

```powershell
$db = "D:\Ideas\Readback-SRE-Audit\verification.sqlite3"
$copies = "D:\Ideas\Readback-SRE-Backups"
& $python journal_backup.py backup $db $copies --days 30 --keep 7
$copy = Get-ChildItem $copies -Filter 'readback-*.sqlite3' | Sort-Object Name -Descending | Select-Object -First 1
& $python journal_backup.py restore $copy.FullName "$db.restored"
& $python verification_audit.py "$db.restored"
```

Restore refuses existing destinations. Stop writers before switching to a verified restored file. Keep the old database and its journal files together for rollback. Compare the restored head with a separately protected checkpoint. Database checks alone cannot detect a privileged rewrite or truncation. Restoring can replay queued alerts, so review the queue before enabling delivery.

After backup, maintenance prunes delivered notifications and recovered monitor events older than 30 days except the highest event ID and events with pending or failed deliveries. Active cases, pinned evidence and the verification chain remain intact. Define an archival policy for those records before use with regulated data. Journal verification scans the whole chain, so benchmark with realistic history sizes.

## Acceptance tests

```sh
python -m unittest discover -s tests -q
node --test console-ui/recovery.test.mjs
python service_smoke.py
```

The last command needs Linux. It starts two temporary local workers using fake Kubernetes responses, performs 200 monitor reads at concurrency eight, stops its active worker, simulates missing telemetry, then checks recovery against the same incident. This exercise does not measure live cluster capacity.

Before production, test token rollover for over one hour, staged webhook delivery and failure, a backup restore on separate storage, node loss and storage reattachment, stale data handling, maximum expected verification traffic, role revocation and provider isolation. Set site-specific recovery and latency targets and record results. Do not enable external alerts until recipients approve the payload.
