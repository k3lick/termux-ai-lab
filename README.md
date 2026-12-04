# termux-ai-lab

One-command local AI coding lab for **Android (Termux)** and desktop. It runs a small local server (binds `127.0.0.1` by default) with a phone-friendly web chat UI, plus a setup path for a coding-agent CLI.

**Live service:** <https://termux-ai-lab.100kelick.workers.dev> — try the AI chat right in your browser (powered by Cloudflare Workers AI, Llama 3.1 8B; free tier, so it can rate-limit), plus install commands for every platform. The browser chat is the try-it-now version; the full lab — your own models, keys, and the coding-agent CLI — runs on your own device via the install below.

> Proven context (Galaxy S20, 4 Dec 2026): official coding-agent binaries are often glibc-linked and won't run natively in Termux; they run inside a **Debian proot-distro** container. This repo's installer handles that. The web UI itself is pure Python stdlib + static HTML and runs on Termux without proot.

## What you get

- `server.py` — local backend (no third-party deps): `GET /healthz`, `GET/POST /sessions`, `POST /chat` (streams reply as SSE when requested), `GET /status` (proot/agent/storage/provider).
- `web/` — mobile-first dark chat UI (no build step). Open on your phone at `http://127.0.0.1:3773`.
- `install.sh` — Termux-first installer (Debian proot + Node + agent CLI) and desktop Linux/macOS native mode.
- `install.ps1` — Windows PowerShell native installer.
- `stop.sh` / `stop.ps1` — clean stop.
- Demo mode: works with **no key** using a built-in echo model clearly labelled `demo model — add a key for real answers`.

## Termux (Android) — one command

1. Install [Termux](https://termux.dev/) (F-Droid build recommended). Open Termux.
2. **Storage warning:** this needs room for packages/proot. Check free space and do not install if you're under ~2 GB free:
   ```bash
   df -h $HOME
   ```
   The installer also refuses politely under 2 GB free.
3. **Wake-lock warning:** Android may kill background apps. For long runs:
   ```bash
   pkg install termux-api   # optional, from F-Droid Termux:API
   termux-wake-lock
   ```
   (You can release it later with `termux-wake-unlock`.)
4. Install and start:

```bash
pkg update -y && pkg install -y git && git clone https://github.com/k3lick/termux-ai-lab.git && cd termux-ai-lab && bash install.sh
```

Then open **http://127.0.0.1:3773** in your phone browser.

The server prints a **fresh pairing token** to the log on each start (unless you pin one in `.env`). The web UI has a token field (stored only in your browser's localStorage).

## Linux (bash)

```bash
git clone https://github.com/k3lick/termux-ai-lab.git
cd termux-ai-lab
bash install.sh
```

Needs `python3`. Node.js is optional (used to install the `opencode` agent CLI; the web UI works without it).

## macOS

```bash
git clone https://github.com/k3lick/termux-ai-lab.git
cd termux-ai-lab
bash install.sh
```

Needs `python3` (if missing: `xcode-select --install` or `brew install python`). Node.js is optional (used to install the `opencode` agent CLI; the web UI works without it).

## Windows (PowerShell)

```powershell
git clone https://github.com/k3lick/termux-ai-lab.git
cd termux-ai-lab
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Needs Python 3 installed. Node/npm optional for the agent CLI.

## Add an API key (real answers)

Copy the example and edit:

```bash
cp .env.example .env
# edit .env: set OPENAI_API_KEY (or OLLAMA_HOST)
```

Supported modes (first match wins):

- **OpenAI-compatible** (any provider): `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`.
- **Ollama** (local or a PC on your Tailscale network): `OLLAMA_HOST` (e.g. `http://100.x.y.z:11434`), `OLLAMA_MODEL`.
- **Demo (no key):** built-in echo model, clearly labelled — proves the stack works.

Never commit `.env`. Keys are never printed; token/key-like values are redacted in logs.

## Ollama on a PC (phone -> PC over Tailscale)

1. Run Ollama on your PC and make it listen on your Tailscale IP.
2. On the phone, set in `.env`:
   ```env
   OLLAMA_HOST=http://100.x.y.z:11434
   OLLAMA_MODEL=llama3.2
   ```
3. Restart the server.

## Restart / fresh pairing token

Pairing tokens are random per start (unless `PAIR_TOKEN` is set in `.env`). To restart and get a fresh token:

```bash
bash stop.sh && bash install.sh --start-only
grep -i "pairing token" .termux-ai-lab.log | tail -n 1
```

(Windows: run `stop.ps1` then `install.ps1`.)

## Stop

```bash
bash stop.sh
# Windows: powershell -ExecutionPolicy Bypass -File .\stop.ps1
```

## Status & health

```bash
curl -s http://127.0.0.1:3773/healthz
# /status needs the pairing token:
curl -s -H "X-Pair-Token: $(grep -i 'pairing token' .termux-ai-lab.log | tail -n1 | awk '{print $NF}')" http://127.0.0.1:3773/status
```

`/status` reports: server time, proot/termux detection, agent CLI presence, storage free, provider mode.

## Honest limits

- **Phone CPU/RAM:** small models or remote APIs are realistic; big local models are not.
- **Android may kill Termux** in the background. Use `termux-wake-lock` and keep the session foregrounded for long work.
- **Storage:** proot + packages need space. The installer refuses under 2 GB free.
- **Agent binaries on Termux:** glibc-linked official binaries don't run natively; use the Debian proot (the installer sets this up) or a Node-based CLI.
- **Network:** the server binds `127.0.0.1` only. It is not exposed to your LAN by default.
- **Demo model:** not an AI — it only echoes so you can confirm the wiring.

## Security notes

- Binds `127.0.0.1` by default. Don't expose it publicly.
- Pairing token required for API routes (random per start unless pinned).
- Keys/tokens are redacted in logs; never committed (`.env` is gitignored).
- No telemetry.

## Tests

```bash
python3 -m unittest discover -s tests -v
bash -n install.sh && bash -n stop.sh
# PowerShell parse check (on Windows): pwsh -NoProfile -Command '$null = [System.Management.Automation.PSParser]::Tokenize((Get-Content ./install.ps1 -Raw), [ref]$null)'
```

## Layout

```
server.py        # stdlib backend
web/index.html   # mobile-first chat UI (no build step)
install.sh       # Termux + desktop installer
install.ps1      # Windows installer
stop.sh/.ps1     # stop scripts
.env.example     # config template
tests/           # unit tests
```
