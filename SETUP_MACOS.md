# macOS Setup

> [!WARNING]
> **UNTESTED:** macOS support was implemented without a live macOS machine to test it on. Expect possible tweaks (especially around `osascript` permissions and Terminal/iTerm2 tab detection).

## Requirements

- Python 3.10+ (zero third-party pip packages required)
- Discord desktop client running
- Built-in tools: `ps`, `lsof`, `osascript`
- Optional: `tmux` (active pane detection)

## 1. Configure your Discord Application ID

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create an application.
2. Copy its **Application ID**.
3. Copy `config.example.json` to `config.json` (gitignored):

```bash
cp config.example.json config.json
```

Edit `config.json`:

```json
{
  "default_client_id": "YOUR_DISCORD_APPLICATION_ID",
  "client_ids": {}
}
```

## 2. Grant Automation permission (for focus tracking)

The first time `agent_presence.py` runs `osascript`, macOS will prompt for **Automation** access to:
- **System Events** (frontmost app PID/name)
- **Terminal** or **iTerm2** (active tab TTY)

If you miss the prompt, enable it under **System Settings → Privacy & Security → Automation**.

## 3. Test detection

```bash
chmod +x agent-presence.sh
python3 agent_presence.py --inspect
```

Watch changes live:

```bash
python3 agent_presence.py --watch
```

## 4. Run

Foreground:

```bash
./agent-presence.sh
```

Background toggle (logs to `~/.local/state/agent-presence.log`, uses `osascript` notifications):

```bash
./agent-presence.sh --background
./agent-presence.sh --stop
```

## Known limitations (untested)

- Focus tab drill-down currently supports **Terminal.app**, **iTerm2**, and **tmux**. Other terminals (Warp, Ghostty, Kitty, Alacritty) fall back to matching the frontmost app window PID.
- `open_fds()` in `session_state.py` only inspects `/proc/<pid>/fd` on Linux; on macOS, session matching relies on `cwd` (retrieved via `lsof`).
- `name` override in `SET_ACTIVITY` was verified on the Linux Discord desktop client; macOS Discord client behavior is untested.
