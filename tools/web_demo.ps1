# Starts the Kai web demo (Waitress) and a Cloudflare Tunnel, then cleans up the
# local server when the tunnel stops. ASCII-only for Windows PowerShell 5.1.
#
# Usage (normally via start_demo.cmd / stop_demo.cmd):
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\web_demo.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\web_demo.ps1 -Mode quick
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\web_demo.ps1 -Mode tunnel -Fresh
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\web_demo.ps1 -Stop
param(
    [ValidateSet("auto", "quick", "tunnel")]
    [string]$Mode = "auto",
    [int]$Port = 8766,
    [string]$Db = "",
    [int]$Threads = 8,
    [switch]$Fresh,
    [switch]$Stop
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$ServerScript = Join-Path $Root "serve_web.py"
$DataDir = Join-Path $Root "data"
$CfDir = Join-Path $DataDir "cloudflared"
$CfExe = if ($env:CLOUDFLARED) { $env:CLOUDFLARED } else { Join-Path $CfDir "cloudflared.exe" }
$CfConfig = Join-Path $CfDir "config.yml"
$RunDir = Join-Path $DataDir "web-demo"
$PidFile = Join-Path $RunDir "server.pid"
$ServerOut = Join-Path $RunDir "server.log"
$ServerErr = Join-Path $RunDir "server.err.log"

function Stop-ProcessTree([int]$ProcessId) {
    if ($ProcessId -le 0) { return }
    $ErrorActionPreference = "SilentlyContinue"
    if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { return }
    & taskkill.exe /PID $ProcessId /T /F 2>$null | Out-Null
    Start-Sleep -Milliseconds 300
    if (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) {
        Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
    }
}

function Get-ListeningPids([int]$TestPort) {
    try {
        return @(Get-NetTCPConnection -State Listen -LocalPort $TestPort -ErrorAction Stop |
            Select-Object -ExpandProperty OwningProcess -Unique)
    } catch {
        return @()
    }
}

function Stop-KaiServerOnPort([int]$TestPort) {
    foreach ($ownerPid in Get-ListeningPids $TestPort) {
        if ($ownerPid -le 4) { continue }
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$ownerPid" -ErrorAction SilentlyContinue
        if ($proc -and $proc.Name -like "python*" -and $proc.CommandLine -match "serve_web\.py") {
            Stop-ProcessTree $ownerPid
        }
    }
}

function Stop-StaleServer {
    if (Test-Path $PidFile) {
        $old = Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($old -match '^\d+$') {
            $oldProc = Get-Process -Id ([int]$old) -ErrorAction SilentlyContinue
            if ($oldProc -and $oldProc.ProcessName -like "python*") {
                $oldCmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$($oldProc.Id)" -ErrorAction SilentlyContinue).CommandLine
                if ($oldCmd -and $oldCmd -match "serve_web\.py") {
                    Stop-ProcessTree $oldProc.Id
                    Start-Sleep -Milliseconds 400
                }
            }
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
    Stop-KaiServerOnPort $Port
}

function Stop-DemoTunnel {
    if (Test-Path $CfExe) {
        Get-CimInstance Win32_Process -Filter "Name='cloudflared.exe'" -ErrorAction SilentlyContinue | ForEach-Object {
            if ($_.ExecutablePath -and ($_.ExecutablePath -ieq $CfExe) -and ($_.CommandLine -match "\btunnel\b")) {
                Stop-ProcessTree ([int]$_.ProcessId)
            }
        }
    }
}

function Test-PortBusy([int]$TestPort) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect("127.0.0.1", $TestPort, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(300) -and $client.Connected) { return $true }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Quote-Arg([string]$value) {
    if ($value -match '[\s"]') {
        return '"' + ($value -replace '"', '\"') + '"'
    }
    return $value
}

if ($Stop) {
    Stop-StaleServer
    Stop-DemoTunnel
    Write-Host "Kai demo stopped."
    exit 0
}

if (-not (Test-Path $Python)) {
    throw "Python venv not found: $Python. Create .venv and install requirements.txt + requirements-web.txt."
}
if (-not (Test-Path $ServerScript)) {
    throw "Server script not found: $ServerScript"
}
if (-not (Test-Path $CfExe)) {
    throw "cloudflared.exe not found: $CfExe. Download cloudflared-windows-amd64.exe into data\cloudflared\ or set CLOUDFLARED."
}

$ResolvedMode = $Mode
if ($ResolvedMode -eq "auto") {
    if (Test-Path $CfConfig) { $ResolvedMode = "tunnel" } else { $ResolvedMode = "quick" }
}
if ($ResolvedMode -eq "tunnel" -and -not (Test-Path $CfConfig)) {
    throw "Named tunnel config not found: $CfConfig. Run the Cloudflare setup first or use -Mode quick."
}

if ($Db -ne "") {
    if ([IO.Path]::IsPathRooted($Db)) { $DbPath = $Db } else { $DbPath = Join-Path $Root $Db }
} else {
    $DbPath = Join-Path $DataDir "web-demo\app.db"
}

New-Item -ItemType Directory -Force -Path $RunDir | Out-Null
Stop-StaleServer
if (Test-PortBusy $Port) {
    throw "Port $Port on 127.0.0.1 is already in use. Close Kai.exe or another server, or pass -Port <port>."
}

$argList = @(
    "-B", "-X", "utf8", $ServerScript,
    "--host", "127.0.0.1",
    "--port", "$Port",
    "--db", $DbPath,
    "--threads", "$Threads"
)
if ($Fresh) { $argList += "--fresh" }
$argLine = ($argList | ForEach-Object { Quote-Arg $_ }) -join " "

Write-Host "Starting Kai web server on http://127.0.0.1:$Port/ ..."
$serverProc = Start-Process -FilePath $Python -ArgumentList $argLine -WorkingDirectory $Root `
    -WindowStyle Hidden -PassThru -RedirectStandardOutput $ServerOut -RedirectStandardError $ServerErr
Set-Content -Path $PidFile -Value $serverProc.Id -Encoding ASCII

$ready = $false
for ($i = 0; $i -lt 90; $i++) {
    if ($serverProc.HasExited) { break }
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/api/overview" -TimeoutSec 3
        if ($resp.StatusCode -eq 200) { $ready = $true; break }
    } catch {
    }
    Start-Sleep -Milliseconds 500
}

if (-not $ready) {
    Stop-ProcessTree $serverProc.Id
    Stop-KaiServerOnPort $Port
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host "--- server stdout ---" -ForegroundColor Yellow
    if (Test-Path $ServerOut) { Get-Content $ServerOut -Tail 30 }
    Write-Host "--- server stderr ---" -ForegroundColor Yellow
    if (Test-Path $ServerErr) { Get-Content $ServerErr -Tail 30 }
    throw "Kai web server did not become ready on port $Port."
}

Write-Host "Server ready. Database: $DbPath" -ForegroundColor Green
$tunnelExit = 0
try {
    if ($ResolvedMode -eq "quick") {
        Write-Host "Starting QUICK Cloudflare tunnel (temporary https://*.trycloudflare.com URL)..." -ForegroundColor Cyan
        Write-Host "Copy the URL from the cloudflared banner below. Keep this window open; Ctrl+C stops the demo." -ForegroundColor Cyan
        $tunnelArgs = @("tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:$Port")
    } else {
        Write-Host "Starting NAMED Cloudflare tunnel (config: $CfConfig)..." -ForegroundColor Cyan
        Write-Host "Keep this window open while friends are testing. Ctrl+C stops the demo." -ForegroundColor Cyan
        $tunnelArgs = @("tunnel", "--no-autoupdate", "--config", $CfConfig, "run")
    }
    # cloudflared logs to stderr; keep its exit code without turning log lines
    # into terminating PowerShell errors when output is redirected.
    $ErrorActionPreference = "Continue"
    & $CfExe @tunnelArgs
    $tunnelExit = $LASTEXITCODE
} finally {
    $ErrorActionPreference = "Continue"
    if ($serverProc -and -not $serverProc.HasExited) {
        Stop-ProcessTree $serverProc.Id
    }
    Stop-KaiServerOnPort $Port
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    if ($tunnelExit -ne 0) {
        Write-Warning "cloudflared exited with code $tunnelExit"
    }
    Write-Host "Kai demo stopped."
}
