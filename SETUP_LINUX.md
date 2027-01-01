# Linux Setup

**Status:** Tested on KDE Plasma (Wayland) + Konsole.

## Requirements

- Python 3.10+ (zero third-party pip packages required)
- Discord desktop client running
- For exact focus tracking on KDE Plasma (Wayland/X11): system `python3-dbus` and `python3-gi` (GLib bindings)
- Optional fallbacks for other WMs: `hyprctl` (Hyprland), `niri`, `swaymsg` (Sway), or `xdotool` (X11)
- Optional: `tmux` (active pane detection) and `notify-send` (background toggle notifications)

## 1. Configure your Discord Application ID

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create an application.
2. Copy its **Application ID** (public ID — no Bot Token or Client Secret needed).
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

Alternatively, pass `--client-id <ID>` or put `DISCORD_CLIENT_ID=<ID>` in a gitignored `.env` file.

## 2. Test detection

```bash
python3 agent_presence.py --inspect
```

Watch updates live in your terminal:

```bash
python3 agent_presence.py --watch
```

## 3. Run

Foreground in a terminal:

```bash
./agent-presence.sh
```

Silently in the background (toggles on/off when run again):

```bash
./agent-presence.sh --background
./agent-presence.sh --stop
```

Logs are written to `~/.local/state/agent-presence.log`.

## 4. Optional: Add to app drawer (no terminal window)

Create `~/.local/share/applications/agent-presence.desktop` (replace `/path/to/AgentRichPresence` with your clone path):

```ini
[Desktop Entry]
Type=Application
Name=Agent Presence
Comment=Discord Rich Presence for AI coding agents
Exec=/path/to/AgentRichPresence/agent-presence.sh --background
Icon=/path/to/AgentRichPresence/assets/agy.png
Terminal=false
Categories=Development;
StartupNotify=false
```

Refresh the menu cache:

```bash
chmod +x /path/to/AgentRichPresence/agent-presence.sh
update-desktop-database ~/.local/share/applications
```

Clicking **Agent Presence** in your app drawer starts it silently in the background; clicking it again stops it.
