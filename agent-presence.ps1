# Windows launcher for Agent Presence (untested).
# Foreground:  .\agent-presence.ps1
# Background:  .\agent-presence.ps1 -Background   (run again to stop)
# Stop:        .\agent-presence.ps1 -Stop

param(
    [switch]$Background,
    [switch]$Stop,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $env:TEMP "agent-presence.pid"
$LogFile = Join-Path $env:LOCALAPPDATA "AgentPresence\agent-presence.log"

# Load optional .env file
$EnvFile = Join-Path $ScriptDir ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        if ($_ -match '^\s*([^#=]+)=(.*)$') {
            [Environment]::SetEnvironmentVariable($Matches[1].Trim(), $Matches[2].Trim(), "Process")
        }
    }
}

function Get-RunningPid {
    if (-not (Test-Path $PidFile)) { return $null }
    $raw = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($raw -match '^\d+$') {
        $proc = Get-Process -Id ([int]$raw) -ErrorAction SilentlyContinue
        if ($proc) { return [int]$raw }
    }
    return $null
}

function Stop-AgentPresence {
    $pidVal = Get-RunningPid
    if ($pidVal) {
        Stop-Process -Id $pidVal -Force -ErrorAction SilentlyContinue
        Remove-Item $PidFile -ErrorAction SilentlyContinue
        Write-Host "Stopped Agent Presence (pid $pidVal)"
    } else {
        Remove-Item $PidFile -ErrorAction SilentlyContinue
        Write-Host "Agent Presence is not running"
    }
}

if ($Stop) {
    Stop-AgentPresence
    exit 0
}

$Entry = Join-Path $ScriptDir "agent_presence.py"

if ($Background) {
    if (Get-RunningPid) {
        Stop-AgentPresence
        exit 0
    }
    $LogDir = Split-Path -Parent $LogFile
    if (-not (Test-Path $LogDir)) {
        New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
    }
    $PythonExe = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
    if (-not $PythonExe) {
        $PythonExe = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
    }
    if (-not $PythonExe) {
        $PythonExe = (Get-Command python -ErrorAction SilentlyContinue).Source
    }
    $ArgList = @("`"$Entry`"") + $ExtraArgs
    $Proc = Start-Process -FilePath $PythonExe -ArgumentList $ArgList -WindowStyle Hidden -PassThru -RedirectStandardOutput $LogFile -RedirectStandardError "$LogFile.err"
    Set-Content -Path $PidFile -Value $Proc.Id
    Write-Host "Started Agent Presence in background (pid $($Proc.Id)). Log: $LogFile"
    exit 0
}

& python $Entry @ExtraArgs
