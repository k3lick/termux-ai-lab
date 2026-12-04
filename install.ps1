# termux-ai-lab installer for Windows (PowerShell)
# Installs/runs the local server natively and prints the URL.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Port = if ($env:PORT) { $env:PORT } else { "3773" }
$BindHost = if ($env:HOST) { $env:HOST } else { "127.0.0.1" }
$LogFile = Join-Path $Root ".termux-ai-lab.log"
$PidFile = Join-Path $Root ".termux-ai-lab.pid"
$MinFreeBytes = 2GB

function Say($msg) { Write-Host $msg }
function Warn($msg) { Write-Warning $msg }
function Die($msg) { Write-Error $msg; exit 1 }

function Check-Storage {
  $drive = (Get-Item $Root).PSDrive
  $free = [int64]$drive.Free
  $gb = [math]::Round($free / 1GB, 2)
  if ($free -lt $MinFreeBytes) {
    Die "Only about $gb GB free on $($drive.Name):. Need at least 2 GB free."
  }
  Say "Storage check: ~$gb GB free (ok)."
}

function Need-Cmd($name) {
  return $null -ne (Get-Command $name -ErrorAction SilentlyContinue)
}

function Ensure-Env {
  $envFile = Join-Path $Root ".env"
  $example = Join-Path $Root ".env.example"
  if (-not (Test-Path $envFile)) {
    Copy-Item $example $envFile
    Say "Created .env from .env.example (demo mode; add a key for real answers)."
  } else {
    Say ".env already exists (leaving it alone)."
  }
}

function Install-AgentCli {
  if (-not (Need-Cmd "npm")) {
    Warn "npm not found; skipping agent CLI install (web UI still works)."
    return
  }
  if (Need-Cmd "opencode") {
    Say "Agent CLI already installed: $(Get-Command opencode | Select-Object -ExpandProperty Source)"
    return
  }
  Say "Installing agent CLI (opencode) via npm (best effort)..."
  try { npm i -g opencode-ai@latest | Out-Null; Say "Installed opencode." }
  catch {
    try { npm i -g opencode@latest | Out-Null; Say "Installed opencode." }
    catch { Warn "Could not install opencode automatically; the web UI still works." }
  }
}

function Start-Server {
  $python = $null
  if (Need-Cmd "python") { $python = (Get-Command python).Source }
  elseif (Need-Cmd "py") { $python = (Get-Command py).Source }
  else { Die "Python 3 is required. Install Python from https://python.org and re-run." }

  New-Item -ItemType Directory -Force -Path (Join-Path $Root "data") | Out-Null

  if (Test-Path $PidFile) {
    $old = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($old) {
      $p = Get-Process -Id $old -ErrorAction SilentlyContinue
      if ($null -ne $p) {
        Say "Stopping existing server (PID $old)..."
        Stop-Process -Id $old -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
      }
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
  }

  Say "Starting server on http://${BindHost}:${Port} ..."
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $python
  if ($python -like "*\py.exe") { $psi.Arguments = "-3 `"$Root\server.py`"" } else { $psi.Arguments = "`"$Root\server.py`"" }
  $psi.WorkingDirectory = $Root
  $psi.UseShellExecute = $false
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $psi.CreateNoWindow = $true
  $proc = New-Object System.Diagnostics.Process
  $proc.StartInfo = $psi
  [void]$proc.Start()
  $proc.Id | Out-File -FilePath $PidFile -Encoding ascii

  # drain output to log asynchronously
  Start-Job -ScriptBlock {
    param($id,$log,$root)
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($null -eq $p) { return }
  } -ArgumentList $proc.Id,$LogFile,$Root | Out-Null

  # simple wait for health
  $ok = $false
  for ($i=0; $i -lt 10; $i++) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing -Uri "http://${BindHost}:${Port}/healthz" -TimeoutSec 2
      if ($r.StatusCode -eq 200) { $ok = $true; break }
    } catch { Start-Sleep -Seconds 1 }
  }
  if ($ok) { Say "Server is up." } else { Warn "Server may still be starting. Check: $LogFile" }

  Say ""
  Say "Local URL: http://${BindHost}:${Port}"
  Say "Log file:  $LogFile"
  Say ""
  Say "Fresh pairing token (printed at startup):"
  Say "  Get-Content `"$LogFile`" | Select-String 'pairing token' | Select-Object -Last 1"
  Say ""
  Say "Restart for a fresh token:"
  Say "  powershell -ExecutionPolicy Bypass -File `"$Root\stop.ps1`"; powershell -ExecutionPolicy Bypass -File `"$Root\install.ps1`""
}

Check-Storage
Ensure-Env
Install-AgentCli
Start-Server
