<#
.SYNOPSIS
    Herald Orchestrator CLI.
    Manages the background Python daemon that bridges Sentinel events to Telegram.

.EXAMPLE
    .\orchestrator.ps1 --start     # Start daemon
    .\orchestrator.ps1 --stop      # Stop daemon
    .\orchestrator.ps1 --status    # Show state
    .\orchestrator.ps1 --leaving   # Away mode ON
    .\orchestrator.ps1 --home      # Away mode OFF
    .\orchestrator.ps1 --install   # Install Python dependencies
#>

param(
    [switch]$Start,
    [switch]$Stop,
    [switch]$Status,
    [switch]$Leaving,
    [switch]$Home,
    [switch]$Install,
    [switch]$Help
)

$root    = $PSScriptRoot
$pidFile = Join-Path $root ".orch-pid"
$awayF   = Join-Path $root ".orch-away"
$python  = "C:\Python313\python.exe"
$daemon  = Join-Path $root "daemon.py"
$log     = Join-Path $root "orchestrator.log"

function Get-DaemonProcess {
    if (-not (Test-Path $pidFile)) { return $null }
    $p = (Get-Content $pidFile -Raw -ErrorAction SilentlyContinue).Trim()
    if ($p) { return Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue }
    return $null
}

function Start-Daemon {
    $proc = Get-DaemonProcess
    if ($proc) { Write-Host "  Orchestrator already running (PID $($proc.Id))"; return }
    if (-not (Test-Path $python)) {
        Write-Host "  Python not found: $python"
        Write-Host "  Install Python 3.10+ to $python"
        return
    }
    if (-not (Test-Path $daemon)) {
        Write-Host "  daemon.py not found: $daemon"
        return
    }
    Start-Process $python -ArgumentList "`"$daemon`"" -WindowStyle Hidden -WorkingDirectory $root
    Write-Host "  Starting orchestrator..." -NoNewline
    Start-Sleep -Seconds 3
    $proc = Get-DaemonProcess
    if ($proc) {
        Write-Host " OK (PID $($proc.Id))"
    } else {
        Write-Host " FAILED"
        Write-Host "  Check log: $log"
    }
}

function Stop-Daemon {
    $proc = Get-DaemonProcess
    if ($proc) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        Remove-Item $pidFile -ErrorAction SilentlyContinue
        Write-Host "  Orchestrator stopped."
    } else {
        Write-Host "  Orchestrator not running."
        Remove-Item $pidFile -ErrorAction SilentlyContinue
    }
}

function Show-Status {
    $proc    = Get-DaemonProcess
    $running = if ($proc) { "Running (PID $($proc.Id))" } else { "Stopped" }
    $mode    = if (Test-Path $awayF) { "AWAY  (events push to Telegram)" } else { "HOME  (events play locally)" }
    Write-Host ""
    Write-Host "  Herald: Orchestrator"
    Write-Host "  ─────────────────────────────────────"
    Write-Host "  Daemon  : $running"
    Write-Host "  Mode    : $mode"
    if ($proc) {
        $lastLog = Get-Content $log -Tail 1 -ErrorAction SilentlyContinue
        if ($lastLog) { Write-Host "  Last log: $lastLog" }
    }
    Write-Host ""
}

function Install-Deps {
    Write-Host "  Installing Python dependencies..."
    & $python -m pip install claude-agent-sdk httpx anthropic --quiet
    Write-Host "  Done."
}

if     ($Start)   { Start-Daemon }
elseif ($Stop)    { Stop-Daemon }
elseif ($Status)  { Show-Status }
elseif ($Leaving) {
    New-Item $awayF -ItemType File -Force | Out-Null
    Write-Host "  Away mode ON."
    # Relay to running daemon (it will send Telegram confirmation)
    $proc = Get-DaemonProcess
    if (-not $proc) { Write-Host "  Note: daemon not running. Start it to receive events." }
}
elseif ($Home) {
    Remove-Item $awayF -ErrorAction SilentlyContinue
    Write-Host "  Home mode ON."
}
elseif ($Install) { Install-Deps }
else {
    Write-Host ""
    Write-Host "  Usage: orchestrator.ps1 [-Start] [-Stop] [-Status] [-Leaving] [-Home] [-Install]"
    Write-Host ""
    Write-Host "  --start    Start background daemon"
    Write-Host "  --stop     Stop daemon"
    Write-Host "  --status   Show daemon state and mode"
    Write-Host "  --leaving  Away mode ON (push all events to Telegram)"
    Write-Host "  --home     Away mode OFF (events play locally in Sentinel)"
    Write-Host "  --install  Install Python dependencies"
    Write-Host ""
}
