#!/usr/bin/env bash
set -euo pipefail

# termux-ai-lab installer
# - Termux (Android): installs Debian proot + Node + agent CLI inside proot, runs server
# - Desktop Linux/macOS: installs/runs natively (no proot)

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-3773}"
HOST="${HOST:-127.0.0.1}"
LOG_FILE="$ROOT/.termux-ai-lab.log"
PID_FILE="$ROOT/.termux-ai-lab.pid"
MIN_FREE_KB=$((2 * 1024 * 1024)) # 2 GB

say() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

need_cmd() { command -v "$1" >/dev/null 2>&1; }

free_kb() {
  if need_cmd df; then
    # POSIX-ish: available KB
    df -Pk "$ROOT" 2>/dev/null | awk 'NR==2 {print $4}' | tr -dc '0-9'
  else
    echo ""
  fi
}

check_storage() {
  local avail
  avail="$(free_kb || true)"
  if [ -n "$avail" ]; then
    local gb
    gb=$((avail / 1024 / 1024))
    if [ "$avail" -lt "$MIN_FREE_KB" ]; then
      die "Only about ${gb} GB free where $ROOT lives. Need at least 2 GB free. Free up space and try again."
    fi
    say "Storage check: ~${gb} GB free (ok)."
  else
    warn "Could not determine free disk space; continuing."
  fi
}

is_termux() {
  case "${PREFIX:-}" in
    *com.termux*) return 0 ;;
  esac
  [ -d "/data/data/com.termux/files/usr" ]
}

is_macos() { [ "$(uname -s 2>/dev/null || echo unknown)" = "Darwin" ]; }
is_linux() { [ "$(uname -s 2>/dev/null || echo unknown)" = "Linux" ]; }

write_env_if_missing() {
  if [ ! -f "$ROOT/.env" ]; then
    cp "$ROOT/.env.example" "$ROOT/.env"
    say "Created .env from .env.example (demo mode; add a key for real answers)."
  else
    say ".env already exists (leaving it alone)."
  fi
}

install_agent_npm() {
  # Install a coding-agent CLI. opencode is Node-based and works in this stack.
  # If npm is missing or install fails, we continue: the web UI still works.
  if ! need_cmd npm; then
    warn "npm not found; skipping agent CLI install (web UI still works)."
    return 0
  fi
  if need_cmd opencode; then
    say "Agent CLI already installed: $(command -v opencode)"
    return 0
  fi
  say "Installing agent CLI (opencode) via npm..."
  if npm i -g opencode-ai@latest >/dev/null 2>&1; then
    say "Installed opencode."
  elif npm i -g opencode@latest >/dev/null 2>&1; then
    say "Installed opencode."
  else
    warn "Could not install opencode automatically. You can install a coding-agent CLI manually later; the web UI still works."
  fi
}

start_server_detached() {
  local python_cmd="$1"
  mkdir -p "$ROOT/data"
  # fresh token on each start unless PAIR_TOKEN is pinned in .env
  if grep -qE '^\s*PAIR_TOKEN=\S+' "$ROOT/.env" 2>/dev/null; then
    say "Using PAIR_TOKEN from .env."
  else
    say "A fresh pairing token will be generated on start (printed in the log)."
  fi

  # stop existing instance if pid file is stale/running
  if [ -f "$PID_FILE" ]; then
    local oldpid
    oldpid="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$oldpid" ] && kill -0 "$oldpid" 2>/dev/null; then
      say "Stopping existing server (PID $oldpid)..."
      kill "$oldpid" 2>/dev/null || true
      sleep 1
    fi
    rm -f "$PID_FILE"
  fi

  say "Starting server detached on http://${HOST}:${PORT} ..."
  (
    cd "$ROOT"
    if need_cmd setsid; then
      setsid nohup "$python_cmd" "$ROOT/server.py" >>"$LOG_FILE" 2>&1 < /dev/null &
      echo $! > "$PID_FILE"
    else
      nohup "$python_cmd" "$ROOT/server.py" >>"$LOG_FILE" 2>&1 < /dev/null &
      echo $! > "$PID_FILE"
    fi
  )

  # wait for /healthz
  local i
  for i in 1 2 3 4 5 6 7 8 9 10; do
    if need_cmd curl; then
      if curl -fsS "http://${HOST}:${PORT}/healthz" >/dev/null 2>&1; then
        break
      fi
    elif need_cmd python3; then
      if "$python_cmd" -c "import urllib.request; urllib.request.urlopen('http://${HOST}:${PORT}/healthz', timeout=1)" >/dev/null 2>&1; then
        break
      fi
    fi
    sleep 1
  done

  if need_cmd curl && curl -fsS "http://${HOST}:${PORT}/healthz" >/dev/null 2>&1; then
    say "Server is up."
  else
    warn "Server may still be starting. Check the log: $LOG_FILE"
  fi
}

print_pairing_token_hint() {
  say ""
  say "Local URL: http://${HOST}:${PORT}"
  say "Log file:  $LOG_FILE"
  say ""
  say "Fresh pairing token (printed at startup):"
  say "  grep -i 'pairing token' \"$LOG_FILE\" | tail -n 1"
  say ""
  say "If the token expired or you want a new one, restart the server:"
  say "  bash \"$ROOT/stop.sh\" && bash \"$ROOT/install.sh\" --start-only"
  say "  (or: bash \"$ROOT/stop.sh\" && python3 \"$ROOT/server.py\"  # foreground)"
  say ""
}

install_termux() {
  say "==> Termux / Android detected"
  check_storage

  say "Installing Termux packages (python, nodejs, git, curl, proot-distro)..."
  pkg update -y >/dev/null 2>&1 || pkg update -y || true
  pkg install -y python nodejs-lts git curl proot-distro openssl-tool >/dev/null 2>&1 || pkg install -y python nodejs git curl proot-distro openssl-tool

  if ! need_cmd proot-distro; then
    die "proot-distro is required on Termux but was not installed."
  fi

  # Install Debian if missing
  if proot-distro list 2>/dev/null | grep -q "debian"; then
    if [ -d "${PREFIX:-/data/data/com.termux/files/usr}/var/lib/proot-distro/installed-rootfs/debian" ]; then
      say "Debian proot already installed."
    else
      say "Installing Debian proot (this can take a few minutes)..."
      proot-distro install debian
    fi
  else
    say "Installing Debian proot (this can take a few minutes)..."
    proot-distro install debian
  fi

  say "Setting up tools inside Debian proot (nodejs, npm, curl, git, python3)..."
  proot-distro login debian -- bash -lc "apt-get update -y >/dev/null 2>&1 && apt-get install -y python3 nodejs npm curl git ca-certificates >/dev/null 2>&1" \
    || warn "Could not fully provision Debian packages; continuing."

  # install agent CLI inside proot (where glibc-linked binaries work) and also try native
  say "Installing coding-agent CLI inside Debian proot (best effort)..."
  proot-distro login debian -- bash -lc "command -v opencode >/dev/null 2>&1 || npm i -g opencode-ai@latest >/dev/null 2>&1 || npm i -g opencode@latest >/dev/null 2>&1 || true" \
    || warn "Agent CLI install inside proot did not complete; web UI still works."

  write_env_if_missing
  start_server_detached "python3"
  print_pairing_token_hint

  say "Termux notes:"
  say " - Keep the session awake for long runs: run 'termux-wake-lock' (install termux-api if needed)."
  say " - Android may kill Termux in the background; reopen Termux and run the start command above."
  say " - The web UI is local only (127.0.0.1). Open it in your phone browser."
}

install_desktop() {
  say "==> Desktop $(uname -s)/$(uname -m) detected"
  check_storage

  if is_macos; then
    if ! need_cmd python3; then
      warn "python3 not found. Install it with: xcode-select --install  (or brew install python)"
      die "python3 is required."
    fi
    if ! need_cmd node && need_cmd brew; then
      say "Installing node via Homebrew..."
      brew install node >/dev/null 2>&1 || warn "brew install node failed; install Node manually if you want the agent CLI."
    fi
  elif is_linux; then
    if ! need_cmd python3; then
      if need_cmd apt-get; then
        say "Installing python3 via apt..."
        sudo apt-get update -y >/dev/null 2>&1 && sudo apt-get install -y python3 python3-venv curl git >/dev/null 2>&1 || true
      fi
    fi
    if ! need_cmd node; then
      warn "Node.js not found. Install Node.js (LTS) for the agent CLI, or skip if you only want the web UI."
    fi
  fi

  need_cmd python3 || die "python3 is required."
  install_agent_npm
  write_env_if_missing
  start_server_detached "python3"
  print_pairing_token_hint
}

main() {
  case "${1:-}" in
    --start-only)
      check_storage
      write_env_if_missing
      start_server_detached "python3"
      print_pairing_token_hint
      exit 0
      ;;
    --help|-h)
      say "Usage: bash install.sh [--start-only]"
      exit 0
      ;;
    "") ;;
    *) die "Unknown argument: $1 (use --help)" ;;
  esac

  if is_termux; then
    install_termux
  elif is_linux || is_macos; then
    install_desktop
  else
    die "Unsupported platform: $(uname -s 2>/dev/null || echo unknown). Use install.ps1 on Windows."
  fi
}

main "$@"
