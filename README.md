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

## Setup

Copy `config.example.json` to `config.json` (gitignored) and add your Discord Application ID:

```json
{
  "default_client_id": "YOUR_DISCORD_APPLICATION_ID",
  "client_ids": {}
}
```

Or pass `--client-id <ID>` / set `DISCORD_CLIENT_ID` (also supports a gitignored `.env` file when launched via `agent-presence.sh`).

## Run

Run in the terminal:
```bash
./agent-presence.sh
```

Toggle running silently in the background (used by the app drawer launcher):
```bash
./agent-presence.sh --background
./agent-presence.sh --stop
```

Inspect once (no Discord connection):
```bash
python3 agent_presence.py --inspect
```

Watch live in your terminal:
```bash
python3 agent_presence.py --watch
```

Flags:
- `--client-id <ID>` — override `default_client_id`
- `--no-project` — hide the folder/repo name
- `--use-asset-keys` — use uploaded Discord Developer Portal asset keys instead of URLs from `assets/manifest.json`

## Files

- `agent-presence.sh` — shell launcher (loads optional `.env` and runs `agent_presence.py`)
- `agent_presence.py` — main monitor (`--inspect`, `--watch`, or live Discord Rich Presence)
- `detector.py` — `/proc` agent discovery + focus tracking (KDE KWin Wayland, Konsole tabs via D-Bus, tmux active pane, Hyprland/Sway/Niri/X11 fallbacks)
- `session_state.py` — extracts model & reasoning effort from local session logs and CLI flags
- `discord_ipc.py` — zero-dependency Discord local IPC client
- `fetch_logos.py` & `assets/` — 11 downloaded PNG logos + `assets/manifest.json`
- `hello_rpc.py` — minimal standalone "Hello World" Discord Rich Presence sample
