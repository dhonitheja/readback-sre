param(
    [string]$PythonPath = "python",
    [string]$AuditPath = "$env:LOCALAPPDATA\Readback-SRE\verification.sqlite3",
    [switch]$Prometheus,
    [switch]$SaveIncidents,
    [switch]$Monitor,
    [switch]$RenewReader,
    [string]$UsersFile,
    [string]$WebhooksFile,
    [switch]$OpenConsole,
    [switch]$AIReports,
    [switch]$CheckMcp,
    [switch]$CheckProviders,
    [ValidateSet("openai", "claude")][string]$Provider
)
$ErrorActionPreference = "Stop"
if ($AIReports -and ($CheckProviders -or $CheckMcp)) { throw "Start AI reports separately from test checks." }
if ($Provider -and -not ($CheckProviders -or $AIReports)) { throw "Use -Provider with -CheckProviders or -AIReports." }
$consoleArgs = @()
if ($AIReports) {
    $selection = if ($Provider) { $Provider.ToLowerInvariant() } else { "both" }
    $consoleArgs = @("--ai-reports", $selection)
}
if ($CheckMcp -and $CheckProviders) { throw "Choose either -CheckMcp or -CheckProviders." }
$pythonExe = (Get-Command $PythonPath -CommandType Application).Source
$kubectlExe = (Get-Command kubectl -CommandType Application).Source
if (Get-NetTCPConnection -LocalPort 8767 -State Listen -ErrorAction SilentlyContinue) {
    throw "Port 8767 is occupied. Stop your previous Readback server with Ctrl+C first."
}
$reader = Join-Path $env:LOCALAPPDATA ("readback-reader-" + [guid]::NewGuid().ToString("N") + ".json")
$settings = @{
    READBACK_LIVE_KUBECTL = $kubectlExe
    READBACK_LIVE_CONTEXT = "readback-reader"
    READBACK_LIVE_NAMESPACE = "readback-test"
    READBACK_LIVE_KUBECONFIG = $reader
    READBACK_PROMETHEUS_ENABLED = $(if ($Prometheus) { "1" } else { "0" })
    READBACK_MONITOR = $(if ($Monitor) { "1" } else { "0" })
    READBACK_SAVE_INCIDENTS = $(if ($SaveIncidents) { "1" } else { "0" })
    READBACK_AUDIT_PATH = [IO.Path]::GetFullPath($AuditPath)
    READBACK_API_TOKEN = (& $pythonExe -c "import secrets; print(secrets.token_urlsafe(32))")
}
if ($LASTEXITCODE -ne 0 -or !$settings.READBACK_API_TOKEN) { throw "Token generation failed" }
if ($UsersFile) {
    if ($OpenConsole -or $CheckProviders -or $CheckMcp) { throw "Use individual tokens in manual console mode." }
    $settings.READBACK_USERS_FILE = (Resolve-Path -LiteralPath $UsersFile).Path
} elseif (Test-Path Env:READBACK_USERS_FILE) { throw "Pass -UsersFile explicitly for operator mode." }
if ($WebhooksFile) {
    if (!$Monitor) { throw "Webhooks require -Monitor." }
    $settings.READBACK_WEBHOOKS_FILE = (Resolve-Path -LiteralPath $WebhooksFile).Path
}
$previous = @{}
$renewal = $null
try {
    New-Item -ItemType Directory -Path (Split-Path $settings.READBACK_AUDIT_PATH) -Force | Out-Null
    & (Join-Path $PSScriptRoot 'new-reader-config.ps1') -OutputPath $reader
    if ($RenewReader) {
        $renewal = Start-Job -ArgumentList $reader, (Join-Path $PSScriptRoot 'new-reader-config.ps1') -ScriptBlock {
            param($destination, $scriptPath)
            $ErrorActionPreference = "Stop"
            $delay = 2400
            while ($true) {
                Start-Sleep -Seconds $delay
                $next = $destination + "." + [guid]::NewGuid().ToString('N')
                try {
                    & $scriptPath -OutputPath $next | Out-Null
                    [IO.File]::Replace($next, $destination, ($next + ".old"))
                    $delay = 2400
                } catch {
                    $delay = 60
                } finally {
                    if (Test-Path -LiteralPath ($next + ".old")) { Remove-Item -LiteralPath ($next + ".old") -Force }
                    if (Test-Path -LiteralPath $next) { Remove-Item -LiteralPath $next -Force }
                }
            }
        }
    }
    foreach ($key in $settings.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key, "Process")
        [Environment]::SetEnvironmentVariable($key, $settings[$key], "Process")
    }
    if ($CheckProviders) {
        $providerArgs = @("--providers")
        if ($Provider) { $providerArgs += @("--provider", $Provider.ToLowerInvariant()) }
        & $pythonExe (Join-Path $PSScriptRoot '..\check_local_mcp.py') @providerArgs
        if ($LASTEXITCODE -eq 2) { return }
        if ($LASTEXITCODE -ne 0) { throw "Provider check failed. See the diagnostic above." }
        return
    }
    if ($CheckMcp) {
        & $pythonExe (Join-Path $PSScriptRoot '..\check_local_mcp.py')
        if ($LASTEXITCODE -ne 0) { throw "Local MCP check failed. See the diagnostic above." }
        return
    }
    if ($OpenConsole) {
        Write-Host "Opening a new signed-in browser tab. Keep this terminal running."
        & $pythonExe (Join-Path $PSScriptRoot '..\verification_api.py') --open-console @consoleArgs
        if ($LASTEXITCODE -ne 0) { throw "Console startup failed." }
        return
    }
    if ($UsersFile) {
        Write-Host "Open http://127.0.0.1:8767/console and use your individual token."
    } else {
        Set-Clipboard -Value $settings.READBACK_API_TOKEN
        Write-Host "Open http://127.0.0.1:8767/console and paste the temporary token from your clipboard. Clear the clipboard after pasting."
    }
    & $pythonExe (Join-Path $PSScriptRoot '..\verification_api.py') @consoleArgs
    if ($LASTEXITCODE -ne 0) { throw "Readback server stopped with exit code $LASTEXITCODE" }
} finally {
    if ($renewal) {
        Stop-Job -Job $renewal -ErrorAction SilentlyContinue
        Remove-Job -Job $renewal -Force -ErrorAction SilentlyContinue
    }
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], "Process")
    }
    if (Test-Path -LiteralPath $reader) { Remove-Item -LiteralPath $reader -Force }
}
