$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root ".termux-ai-lab.pid"

if (-not (Test-Path $PidFile)) {
  Write-Host "No PID file found ($PidFile). Server may not be running."
  exit 0
}

$pidValue = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
if (-not $pidValue) {
  Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
  Write-Host "PID file was empty."
  exit 0
}

$proc = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
if ($null -ne $proc) {
  Write-Host "Stopping termux-ai-lab (PID $pidValue)..."
  Stop-Process -Id $pidValue -Force -ErrorAction SilentlyContinue
  Write-Host "Stopped."
} else {
  Write-Host "Process $pidValue is not running."
}
Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
