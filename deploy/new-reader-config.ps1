param([Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference = "Stop"
$context = "kind-readback-sre"
if (Test-Path -LiteralPath $OutputPath) { throw "Output already exists" }
$raw = kubectl --context $context config view --minify --flatten --raw -o json
if ($LASTEXITCODE -ne 0) { throw "Cannot read cluster configuration" }
$config = $raw | ConvertFrom-Json
$cluster = $config.clusters[0].cluster
if ($cluster.'insecure-skip-tls-verify' -or -not $cluster.'certificate-authority-data' -or $cluster.server -notmatch '^https://') { throw "TLS verification required" }
$token = kubectl --context $context -n readback-test create token readback-reader --duration=1h
if ($LASTEXITCODE -ne 0 -or -not $token) { throw "Token issuance failed" }
$reader = @{
 apiVersion="v1"; kind="Config"; clusters=@(@{name="reader-cluster";cluster=@{server=$cluster.server;'certificate-authority-data'=$cluster.'certificate-authority-data'}})
 users=@(@{name="readback-reader";user=@{token="$token".Trim()}})
 contexts=@(@{name="readback-reader";context=@{cluster="reader-cluster";user="readback-reader";namespace="readback-test"}})
 'current-context'="readback-reader"
}
# Use an operator-private directory; never commit this credential.
$bytes = [System.Text.Encoding]::UTF8.GetBytes(($reader | ConvertTo-Json -Depth 10))
$stream = [System.IO.File]::Open([System.IO.Path]::GetFullPath($OutputPath),[System.IO.FileMode]::CreateNew)
try { $stream.Write($bytes,0,$bytes.Length) } finally { $stream.Dispose() }
Remove-Variable token,reader,bytes,raw,config
Write-Host "Reader configuration created. Keep private; delete after testing."
