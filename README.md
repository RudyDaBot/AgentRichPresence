# Agent-Precense

Discord Rich Presence for AI coding agents:

```
ChatGPT Codex
OpenPhoneCam-main
GPT-6.3 Astra · persistent
```

- **Bold title (`name`)**: active agent (`ChatGPT Codex`, `Anthropic Claude Code`, `Google Antigravity`, `Google Gemini CLI`, ...)
- **Line 1 (`details`)**: project name
- **Line 2 (`state`)**: model & reasoning effort
- **Sticky focus**: keeps showing the last focused agent when you alt-tab to Discord or a browser

## Setup Guides

- **Linux (tested):** [SETUP_LINUX.md](SETUP_LINUX.md)
- **macOS (untested):** [SETUP_MACOS.md](SETUP_MACOS.md)
- **Windows (untested):** [SETUP_WINDOWS.md](SETUP_WINDOWS.md)

## Quick Start

1. Copy `config.example.json` to `config.json` (gitignored) and set your Discord `default_client_id`.
2. Inspect detected agents:
   ```bash
   python3 agent_presence.py --inspect
   ```
3. Run:
   - Linux / macOS: `./agent-presence.sh` (or `./agent-presence.sh --background`)
   - Windows (untested): `.\agent-presence.ps1` (or `.\agent-presence.ps1 -Background`)

Flags:
- `--client-id <ID>` — override `default_client_id` (also supports `DISCORD_CLIENT_ID`)
- `--no-project` — hide the folder/repo name
- `--use-asset-keys` — use uploaded Discord Developer Portal asset keys instead of URLs from `assets/manifest.json`

## Files

- `agent_presence.py` — main monitor (`--inspect`, `--watch`, or live Discord Rich Presence)
- `detector.py` — cross-platform agent discovery + focus tracking (Linux `/proc` + KWin/Konsole/tmux; macOS `ps`/`lsof`/`osascript` *(untested)*; Windows `psutil`/CIM + Win32 *(untested)*)
- `session_state.py` — extracts model & reasoning effort from local session logs and CLI flags
- `discord_ipc.py` — zero-dependency Discord local IPC client (Unix sockets + Windows Named Pipes *(untested)*)
- `agent-presence.sh` — Linux/macOS launcher (foreground, `--background` toggle, `--stop`)
- `agent-presence.ps1` — Windows PowerShell launcher *(untested)*
- `fetch_logos.py` & `assets/` — 11 downloaded PNG logos + `assets/manifest.json`
- `hello_rpc.py` — minimal standalone "Hello World" Discord Rich Presence sample
