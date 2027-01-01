# Windows Setup

> [!WARNING]
> **UNTESTED:** Windows support (Named Pipe IPC, Win32 focus detection, and `agent-presence.ps1`) was implemented without a live Windows machine to test it on. Expect possible tweaks.

## Requirements

- Python 3.10+
- Discord desktop client running
- **Strongly recommended:** `psutil` (enables reading process `cwd` for project names and model/effort matching):

```powershell
pip install psutil
```

Without `psutil`, it falls back to PowerShell `Get-CimInstance Win32_Process`, which detects running agents and CLI flags but **cannot** read another process's working directory (`cwd`).

## 1. Configure your Discord Application ID

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create an application.
2. Copy its **Application ID**.
3. Copy `config.example.json` to `config.json` (gitignored):

```powershell
Copy-Item config.example.json config.json
```

Edit `config.json`:

```json
{
  "default_client_id": "YOUR_DISCORD_APPLICATION_ID",
  "client_ids": {}
}
```

## 2. Test detection

```powershell
python agent_presence.py --inspect
```

Watch changes live:

```powershell
python agent_presence.py --watch
```

## 3. Run

Foreground:

```powershell
.\agent-presence.ps1
```

Silently in the background (uses `pythonw.exe` with hidden window; run again to stop):

```powershell
.\agent-presence.ps1 -Background
.\agent-presence.ps1 -Stop
```

Logs are written to `%LOCALAPPDATA%\AgentPresence\agent-presence.log`.

## 4. Optional: Start Menu / Desktop shortcut

Create a shortcut pointing to:

```text
powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "C:\path\to\AgentRichPresence\agent-presence.ps1" -Background
```

## Known limitations (untested)

- Active window detection uses Win32 `GetForegroundWindow` + `GetWindowThreadProcessId`. It cannot identify which **tab** is active inside multi-tab Windows Terminal.
- Named Pipe polling uses `PeekNamedPipe` via `ctypes` and `msvcrt` — untested live against Discord for Windows.
- `open_fds()` in `session_state.py` only inspects `/proc/<pid>/fd` on Linux; on Windows, session matching relies on `cwd` (requires `psutil`).
- `name` override in `SET_ACTIVITY` was verified on the Linux Discord desktop client; Windows Discord client behavior is untested.
