"""Detect running AI coding agents and which one is focused in the terminal."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    ppid: int
    comm: str
    argv: tuple[str, ...]
    cwd: str | None
    tty_nr: int
    start_time: float


@dataclass(frozen=True)
class AgentInstance:
    pid: int
    agent_id: str
    display_name: str
    cwd: str | None
    project: str | None
    start_time: float
    command: str


@dataclass
class FocusInfo:
    window_pid: int | None = None
    window_class: str = ""
    window_title: str = ""
    terminal_fg_pid: int | None = None
    source: str = "none"
    notes: list[str] = field(default_factory=list)


# (agent_id, display_name, exact binary basenames, cmdline regexes for node/python wrappers)
AGENT_SIGNATURES: tuple[tuple[str, str, frozenset[str], tuple[re.Pattern[str], ...]], ...] = (
    (
        "claude",
        "Anthropic Claude Code",
        frozenset({"claude"}),
        (re.compile(r"@anthropic-ai/claude-code|[/\\]claude-code[/\\]|[/\\]bin/claude\b"),),
    ),
    (
        "codex",
        "ChatGPT Codex",
        frozenset({"codex"}),
        (re.compile(r"@openai/codex|[/\\]bin/codex\b"),),
    ),
    (
        "gemini",
        "Google Gemini CLI",
        frozenset({"gemini"}),
        (re.compile(r"@google/gemini-cli|[/\\]gemini-cli[/\\]|[/\\]bin/gemini\b"),),
    ),
    (
        "agy",
        "Google Antigravity",
        frozenset({"agy", "antigravity-cli"}),
        (re.compile(r"[/\\]antigravity-cli[/\\]|[/\\]bin/agy\b"),),
    ),
    (
        "aider",
        "Aider",
        frozenset({"aider"}),
        (re.compile(r"\baider_chat\b|[/\\]bin/aider\b"),),
    ),
    (
        "opencode",
        "OpenCode",
        frozenset({"opencode"}),
        (re.compile(r"[/\\]opencode-ai[/\\]|[/\\]bin/opencode\b"),),
    ),
    (
        "copilot",
        "GitHub Copilot CLI",
        frozenset({"copilot"}),
        (re.compile(r"@github/copilot|[/\\]bin/copilot\b|\bgh\s+copilot\b"),),
    ),
    (
        "cursor-agent",
        "Cursor Agent",
        frozenset({"cursor-agent"}),
        (re.compile(r"[/\\]cursor-agent\b"),),
    ),
    (
        "cline",
        "Cline",
        frozenset({"cline"}),
        (re.compile(r"[/\\]cline[/\\]dist|[/\\]bin/cline\b"),),
    ),
    (
        "goose",
        "Block Goose",
        frozenset({"goose"}),
        (re.compile(r"[/\\]goose-cli\b"),),
    ),
    (
        "amp",
        "Sourcegraph Amp",
        frozenset({"amp"}),
        (re.compile(r"@sourcegraph/amp|[/\\]bin/amp\b"),),
    ),
)

_INTERPRETERS = frozenset({"node", "nodejs", "bun", "deno", "python", "python3", "env", "npx", "pnpm", "uv", "uvx"})
_SHELLS = frozenset({"bash", "zsh", "fish", "sh", "dash", "nu", "tcsh", "csh", "ksh"})
_IGNORED_SCRIPTS = ("agent_presence.py", "hello_rpc.py", "detector.py")


def _boot_time() -> float:
    if not IS_LINUX:
        return time.time()
    try:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("btime "):
                    return float(line.split()[1])
    except OSError:
        pass
    return time.time()


_CLK_TCK = (
    os.sysconf(os.sysconf_names["SC_CLK_TCK"])
    if (IS_LINUX and hasattr(os, "sysconf") and "SC_CLK_TCK" in os.sysconf_names)
    else 100
)
_BOOT_TIME = _boot_time()


def _parse_etime(text: str) -> float:
    """Parse POSIX ps etime format ([[dd-]hh:]mm:ss) into elapsed seconds."""
    text = text.strip()
    days = 0
    if "-" in text:
        d_str, text = text.split("-", 1)
        days = int(d_str)
    parts = [int(p) for p in text.split(":")]
    if len(parts) == 3:
        hours, mins, secs = parts
    elif len(parts) == 2:
        hours, mins, secs = 0, parts[0], parts[1]
    else:
        hours, mins, secs = 0, 0, parts[0]
    return float(days * 86400 + hours * 3600 + mins * 60 + secs)


def _scan_processes_linux() -> dict[int, ProcessInfo]:
    """Read process metadata from /proc for the current PID namespace."""
    procs: dict[int, ProcessInfo] = {}
    my_uid = os.getuid()

    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            st = os.stat(entry.path)
            if st.st_uid != my_uid:
                continue
            with open(os.path.join(entry.path, "stat"), "r", encoding="utf-8") as f:
                stat_text = f.read()
            lp = stat_text.index("(")
            rp = stat_text.rindex(")")
            comm = stat_text[lp + 1 : rp]
            rest = stat_text[rp + 2 :].split()
            ppid = int(rest[1])
            tty_nr = int(rest[4])
            start_ticks = int(rest[19])
            start_time = _BOOT_TIME + (start_ticks / _CLK_TCK)

            with open(os.path.join(entry.path, "cmdline"), "rb") as f:
                raw_cmd = f.read()
            argv = tuple(p.decode("utf-8", errors="replace") for p in raw_cmd.split(b"\x00") if p)

            try:
                cwd = os.readlink(os.path.join(entry.path, "cwd"))
            except OSError:
                cwd = None

            procs[pid] = ProcessInfo(
                pid=pid,
                ppid=ppid,
                comm=comm,
                argv=argv,
                cwd=cwd,
                tty_nr=tty_nr,
                start_time=start_time,
            )
        except (OSError, ValueError, IndexError):
            continue

    return procs


def _scan_processes_macos() -> dict[int, ProcessInfo]:
    """Scan current user's processes on macOS via `ps` (CWDs filled lazily via `lsof`)."""
    now = time.time()
    out = _run_cmd(["ps", "-u", str(os.getuid()), "-o", "pid=,ppid=,etime=,comm=,args="], timeout=3.0)
    if not out:
        return {}
    procs: dict[int, ProcessInfo] = {}
    for line in out.splitlines():
        parts = line.strip().split(None, 4)
        if len(parts) < 4:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
            elapsed = _parse_etime(parts[2])
        except ValueError:
            continue
        comm = os.path.basename(parts[3])
        args_str = parts[4] if len(parts) >= 5 else parts[3]
        try:
            argv = tuple(shlex.split(args_str))
        except ValueError:
            argv = tuple(args_str.split())
        procs[pid] = ProcessInfo(
            pid=pid,
            ppid=ppid,
            comm=comm,
            argv=argv,
            cwd=None,
            tty_nr=0,
            start_time=now - elapsed,
        )
    return procs


def _lookup_macos_cwds(pids: list[int]) -> dict[int, str]:
    """Batch-fetch CWDs for a small list of macOS PIDs using `lsof`."""
    if not pids or not shutil.which("lsof"):
        return {}
    pid_arg = ",".join(str(p) for p in pids)
    out = _run_cmd(["lsof", "-a", "-d", "cwd", "-Fn", "-p", pid_arg], timeout=3.0)
    if not out:
        return {}
    cwds: dict[int, str] = {}
    cur_pid: int | None = None
    for line in out.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            cur_pid = int(line[1:])
        elif line.startswith("n") and cur_pid is not None:
            cwds[cur_pid] = line[1:]
    return cwds


def _scan_processes_windows() -> dict[int, ProcessInfo]:
    """Scan processes on Windows via psutil (preferred) or PowerShell CIM fallback."""
    procs: dict[int, ProcessInfo] = {}
    try:
        import psutil  # type: ignore

        for p in psutil.process_iter(["pid", "ppid", "name", "cmdline", "cwd", "create_time"]):
            try:
                info = p.info
                pid = int(info["pid"])
                ppid = int(info.get("ppid") or 0)
                comm = str(info.get("name") or "")
                cmdline = info.get("cmdline") or ([comm] if comm else [])
                argv = tuple(str(x) for x in cmdline if x)
                cwd = info.get("cwd") or None
                ctime = float(info.get("create_time") or time.time())
                procs[pid] = ProcessInfo(
                    pid=pid, ppid=ppid, comm=comm, argv=argv, cwd=cwd, tty_nr=0, start_time=ctime
                )
            except (psutil.Error, OSError, ValueError, TypeError):
                continue
        return procs
    except ImportError:
        pass

    ps_script = (
        "Get-CimInstance Win32_Process | "
        "Select-Object ProcessId,ParentProcessId,Name,CommandLine | "
        "ConvertTo-Json -Compress"
    )
    out = _run_cmd(["powershell", "-NoProfile", "-Command", ps_script], timeout=5.0)
    if not out:
        return {}
    try:
        rows = json.loads(out)
        if isinstance(rows, dict):
            rows = [rows]
    except ValueError:
        return {}
    now = time.time()
    for row in rows:
        try:
            pid = int(row.get("ProcessId") or 0)
            ppid = int(row.get("ParentProcessId") or 0)
            comm = str(row.get("Name") or "")
            cmd = str(row.get("CommandLine") or comm)
            argv = tuple(shlex.split(cmd, posix=False)) if cmd else ()
            procs[pid] = ProcessInfo(
                pid=pid, ppid=ppid, comm=comm, argv=argv, cwd=None, tty_nr=0, start_time=now
            )
        except (ValueError, TypeError):
            continue
    return procs


def scan_processes() -> dict[int, ProcessInfo]:
    """Read running process metadata on Linux, macOS, or Windows."""
    if IS_WINDOWS:
        return _scan_processes_windows()
    if IS_MACOS:
        return _scan_processes_macos()
    return _scan_processes_linux()


def _strip_win_ext(name: str) -> str:
    low = name.lower()
    for ext in (".exe", ".cmd", ".bat", ".ps1"):
        if low.endswith(ext):
            return name[: -len(ext)]
    return name


def _match_agent(proc: ProcessInfo) -> tuple[str, str] | None:
    if not proc.argv:
        return None

    # Ignore shells and our own scripts
    exe_base = _strip_win_ext(os.path.basename(proc.argv[0].strip('"')))
    if exe_base.lower() in _SHELLS or exe_base.lower() in ("cmd", "powershell", "pwsh"):
        return None
    joined = " ".join(proc.argv)
    if any(s in joined for s in _IGNORED_SCRIPTS):
        return None
    # Skip transient search/inspect tools referencing agent names
    if exe_base in ("grep", "rg", "ag", "ps", "pgrep", "pkill", "ls", "cat", "head", "tail", "lsof"):
        return None

    # Match direct binary basename or first non-interpreter script arg
    candidate_bases = {exe_base.lower(), _strip_win_ext(proc.comm).lower()}
    if exe_base.lower() in _INTERPRETERS:
        for arg in proc.argv[1:4]:
            if arg.startswith("-"):
                continue
            candidate_bases.add(_strip_win_ext(os.path.basename(arg.strip('"'))).lower())
            break

    for agent_id, display_name, names, patterns in AGENT_SIGNATURES:
        if candidate_bases & names:
            return agent_id, display_name
        if any(pat.search(joined) for pat in patterns):
            if exe_base.lower() in ("npm", "yarn", "pnpm") and any(
                sub in proc.argv[1:3] for sub in ("install", "i", "add", "update", "uninstall")
            ):
                continue
            return agent_id, display_name

    return None


def _ancestors(pid: int, procs: dict[int, ProcessInfo]) -> list[int]:
    chain: list[int] = []
    seen: set[int] = set()
    cur = pid
    while cur in procs and cur not in seen:
        seen.add(cur)
        chain.append(cur)
        cur = procs[cur].ppid
    return chain


def _project_name(cwd: str | None) -> str | None:
    if not cwd:
        return None
    cwd = cwd.rstrip("/")
    if not cwd or cwd == os.path.expanduser("~"):
        return None
    return os.path.basename(cwd) or None


def find_running_agents(procs: dict[int, ProcessInfo]) -> list[AgentInstance]:
    """Return deduplicated running coding agents from the process table."""
    raw_matches: dict[int, tuple[str, str]] = {}
    for pid, proc in procs.items():
        m = _match_agent(proc)
        if m is not None:
            raw_matches[pid] = m

    # Deduplicate wrapper/child processes that share an ancestor of the same agent.
    top_pids: list[int] = []
    for pid, (agent_id, _) in raw_matches.items():
        ancestor_pids = _ancestors(procs[pid].ppid, procs)
        if any(raw_matches.get(apid, (None, None))[0] == agent_id for apid in ancestor_pids):
            continue
        top_pids.append(pid)

    macos_cwds: dict[int, str] = {}
    if IS_MACOS and top_pids:
        macos_cwds = _lookup_macos_cwds(top_pids)

    agents: list[AgentInstance] = []
    for pid in top_pids:
        agent_id, display_name = raw_matches[pid]
        proc = procs[pid]
        cwd = proc.cwd or macos_cwds.get(pid)
        agents.append(
            AgentInstance(
                pid=pid,
                agent_id=agent_id,
                display_name=display_name,
                cwd=cwd,
                project=_project_name(cwd),
                start_time=proc.start_time,
                command=" ".join(proc.argv),
            )
        )

    agents.sort(key=lambda a: a.start_time)
    return agents


def _run_cmd(args: list[str], timeout: float = 1.5) -> str | None:
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        if res.returncode == 0:
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _resolve_konsole_fg_pid(konsole_pid: int, window_title: str) -> tuple[int | None, str | None]:
    """Query Konsole over D-Bus to get the foreground PID of the active tab."""
    service = f"org.kde.konsole-{konsole_pid}"
    try:
        import dbus  # type: ignore

        bus = dbus.SessionBus()
        if not bus.name_has_owner(service):
            return None, f"D-Bus service {service} not found"

        # Konsole can host multiple /Windows/N objects under a single PID.
        win_idx = 1
        matched_session: int | None = None
        first_session: int | None = None
        while win_idx <= 16:
            path = f"/Windows/{win_idx}"
            try:
                win_obj = bus.get_object(service, path)
                win_iface = dbus.Interface(win_obj, "org.kde.konsole.Window")
                sess_id = int(win_iface.currentSession())
                if first_session is None:
                    first_session = sess_id
                if window_title:
                    sess_obj = bus.get_object(service, f"/Sessions/{sess_id}")
                    sess_iface = dbus.Interface(sess_obj, "org.kde.konsole.Session")
                    title = str(sess_iface.title(1))
                    if title and (title in window_title or window_title.startswith(title)):
                        matched_session = sess_id
                        break
                win_idx += 1
            except dbus.DBusException:
                break

        target = matched_session if matched_session is not None else first_session
        if target is None:
            return None, "No Konsole session found"

        sess_obj = bus.get_object(service, f"/Sessions/{target}")
        sess_iface = dbus.Interface(sess_obj, "org.kde.konsole.Session")
        fg_pid = int(sess_iface.foregroundProcessId())
        if fg_pid > 0:
            return fg_pid, None
        shell_pid = int(sess_iface.processId())
        return (shell_pid if shell_pid > 0 else None), None
    except Exception as exc:
        return None, f"Konsole D-Bus error: {exc}"


def _resolve_tmux_active_pid(pid: int) -> int | None:
    """If pid is a tmux client, return the active pane's root PID."""
    if not shutil.which("tmux"):
        return None
    try:
        tty = os.readlink(f"/proc/{pid}/fd/0")
    except OSError:
        return None
    out = _run_cmd(["tmux", "list-clients", "-F", "#{client_tty} #{pane_pid}"])
    if not out:
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == tty and parts[1].isdigit():
            return int(parts[1])
    return None


class KWinFocusListener:
    """Tracks the active window on KDE Plasma (Wayland/X11) via a tiny KWin script."""

    DBUS_SERVICE = "dev.agentpresence.FocusMonitor"
    DBUS_PATH = "/Focus"
    SCRIPT_NAME = "agent_presence_focus_monitor"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._window_pid: int | None = None
        self._window_class = ""
        self._window_title = ""
        self._started = False
        self._available = False
        self._error: str | None = None
        self._loop = None
        self._thread: threading.Thread | None = None
        self._script_path: str | None = None
        self._bus = None

    @property
    def available(self) -> bool:
        return self._available

    @property
    def error(self) -> str | None:
        return self._error

    def start(self) -> bool:
        if self._started:
            return self._available
        self._started = True

        try:
            import dbus  # type: ignore
            import dbus.mainloop.glib  # type: ignore
            import dbus.service  # type: ignore
            from gi.repository import GLib  # type: ignore
        except Exception as exc:
            self._error = f"D-Bus/GLib bindings unavailable: {exc}"
            return False

        ready = threading.Event()

        def run() -> None:
            try:
                dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
                bus = dbus.SessionBus()
                self._bus = bus

                if not bus.name_has_owner("org.kde.KWin"):
                    self._error = "org.kde.KWin D-Bus service not reachable"
                    ready.set()
                    return

                listener = self

                class FocusObj(dbus.service.Object):
                    @dbus.service.method(
                        listener.DBUS_SERVICE,
                        in_signature="sss",
                        out_signature="",
                    )
                    def OnActiveWindow(self, pid_str: str, res_class: str, caption: str) -> None:
                        try:
                            pid = int(float(pid_str))
                        except (ValueError, TypeError):
                            pid = 0
                        with listener._lock:
                            listener._window_pid = pid if pid > 0 else None
                            listener._window_class = str(res_class)
                            listener._window_title = str(caption)

                bus_name = dbus.service.BusName(self.DBUS_SERVICE, bus)
                _obj = FocusObj(bus_name, self.DBUS_PATH)

                js = f"""
function send(w) {{
    if (!w) {{
        callDBus("{self.DBUS_SERVICE}", "{self.DBUS_PATH}", "{self.DBUS_SERVICE}", "OnActiveWindow", "0", "", "");
        return;
    }}
    callDBus(
        "{self.DBUS_SERVICE}",
        "{self.DBUS_PATH}",
        "{self.DBUS_SERVICE}",
        "OnActiveWindow",
        String(w.pid || 0),
        String(w.resourceClass || ""),
        String(w.caption || "")
    );
}}
var sig = workspace.windowActivated || workspace.clientActivated;
if (sig) {{
    sig.connect(send);
}}
send(workspace.activeWindow || workspace.activeClient);
"""
                fd, js_path = tempfile.mkstemp(prefix="agent_presence_kwin_", suffix=".js")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(js)
                self._script_path = js_path

                scripting = bus.get_object("org.kde.KWin", "/Scripting")
                iface = dbus.Interface(scripting, "org.kde.kwin.Scripting")
                try:
                    iface.unloadScript(self.SCRIPT_NAME, signature="s")
                except dbus.DBusException:
                    pass
                try:
                    script_id = int(iface.loadScript(js_path, self.SCRIPT_NAME, signature="ss"))
                except (dbus.DBusException, TypeError):
                    script_id = int(iface.loadScript(js_path, signature="s"))
                if script_id < 0:
                    self._error = "KWin rejected the focus script"
                    ready.set()
                    return

                started = False
                for path in (f"/Scripting/Script{script_id}", f"/{script_id}"):
                    try:
                        s_obj = bus.get_object("org.kde.KWin", path)
                        dbus.Interface(s_obj, "org.kde.kwin.Script").run()
                        started = True
                        break
                    except dbus.DBusException:
                        continue
                if not started:
                    iface.start()

                self._available = True
                self._loop = GLib.MainLoop()
                ready.set()
                self._loop.run()
            except Exception as exc:
                self._error = f"KWin focus setup failed: {exc}"
                ready.set()

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        ready.wait(timeout=2.0)
        return self._available

    def get_active_window(self) -> tuple[int | None, str, str]:
        with self._lock:
            return self._window_pid, self._window_class, self._window_title

    def stop(self) -> None:
        if self._loop is not None:
            try:
                self._loop.quit()
            except Exception:
                pass
        if self._bus is not None:
            try:
                import dbus  # type: ignore

                scripting = self._bus.get_object("org.kde.KWin", "/Scripting")
                dbus.Interface(scripting, "org.kde.kwin.Scripting").unloadScript(
                    self.SCRIPT_NAME, signature="s"
                )
            except Exception:
                pass
        if self._script_path and os.path.exists(self._script_path):
            try:
                os.remove(self._script_path)
            except OSError:
                pass
            self._script_path = None


def _get_windows_focus() -> FocusInfo:
    """Return the active foreground window PID and title on Windows via ctypes."""
    info = FocusInfo()
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return info
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        info.window_pid = int(pid.value) or None
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            info.window_title = buf.value
        info.source = "win32"
    except Exception as exc:
        info.notes.append(f"Win32 focus error: {exc}")
    return info


def _macos_tty_fg_pid(tty_path: str) -> int | None:
    """Return the foreground-ish leaf PID attached to a macOS tty device."""
    tty_short = os.path.basename(tty_path)
    out = _run_cmd(["ps", "-t", tty_short, "-o", "pid=,stat=,comm="], timeout=2.0)
    if not out:
        return None
    fg_pids: list[int] = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        stat = parts[1]
        if "+" in stat:  # foreground process group on this tty
            fg_pids.append(int(parts[0]))
    return fg_pids[-1] if fg_pids else None


def _get_macos_focus() -> FocusInfo:
    """Return the frontmost app PID and active Terminal/iTerm2 tab foreground PID on macOS."""
    info = FocusInfo()
    if not shutil.which("osascript"):
        info.notes.append("osascript not available")
        return info

    script = (
        'tell application "System Events"\n'
        '  set fp to first application process whose frontmost is true\n'
        '  return (unix id of fp as text) & "\t" & (name of fp)\n'
        'end tell'
    )
    out = _run_cmd(["osascript", "-e", script], timeout=2.0)
    if not out:
        return info
    parts = out.split("\t", 1)
    if parts[0].isdigit():
        info.window_pid = int(parts[0])
    info.window_class = parts[1].strip() if len(parts) > 1 else ""
    info.source = "osascript"

    tty_path: str | None = None
    low = info.window_class.lower()
    if low == "terminal":
        tty_path = _run_cmd(
            ["osascript", "-e", 'tell application "Terminal" to get tty of selected tab of front window'],
            timeout=2.0,
        )
        if tty_path:
            info.source = "osascript+terminal"
    elif "iterm" in low:
        tty_path = _run_cmd(
            ["osascript", "-e", 'tell application "iTerm2" to get tty of current session of current window'],
            timeout=2.0,
        )
        if tty_path:
            info.source = "osascript+iterm2"

    if tty_path and tty_path.startswith("/dev/"):
        fg = _macos_tty_fg_pid(tty_path)
        if fg is not None:
            info.terminal_fg_pid = fg

    return info


class FocusTracker:
    """Best-effort focused window & terminal process resolver."""

    def __init__(self) -> None:
        self._kwin: KWinFocusListener | None = None
        if IS_LINUX and (
            os.environ.get("XDG_CURRENT_DESKTOP", "").upper().find("KDE") != -1
            or shutil.which("kwin_wayland")
        ):
            self._kwin = KWinFocusListener()

    def start(self) -> None:
        if self._kwin is not None:
            self._kwin.start()

    def stop(self) -> None:
        if self._kwin is not None:
            self._kwin.stop()

    def get_focus(self, procs: dict[int, ProcessInfo]) -> FocusInfo:
        if IS_WINDOWS:
            return _get_windows_focus()
        if IS_MACOS:
            info = _get_macos_focus()
            candidate = info.terminal_fg_pid or info.window_pid
            if candidate is not None and candidate in procs and procs[candidate].comm.startswith("tmux"):
                pane_pid = _resolve_tmux_active_pid(candidate)
                if pane_pid is not None:
                    info.terminal_fg_pid = pane_pid
                    info.source = f"{info.source}+tmux"
            return info

        info = FocusInfo()

        # 1. KDE KWin (Wayland or X11)
        if self._kwin is not None and self._kwin.available:
            pid, res_class, title = self._kwin.get_active_window()
            info.window_pid = pid
            info.window_class = res_class
            info.window_title = title
            info.source = "kwin"
        elif self._kwin is not None and self._kwin.error:
            info.notes.append(self._kwin.error)

        # 2. Other Linux compositors / X11 fallbacks
        if info.window_pid is None and info.source == "none":
            if shutil.which("hyprctl"):
                raw = _run_cmd(["hyprctl", "activewindow", "-j"])
                if raw:
                    try:
                        data = json.loads(raw)
                        info.window_pid = int(data.get("pid") or 0) or None
                        info.window_class = str(data.get("class") or "")
                        info.window_title = str(data.get("title") or "")
                        info.source = "hyprctl"
                    except (ValueError, TypeError):
                        pass
            elif shutil.which("niri"):
                raw = _run_cmd(["niri", "msg", "-j", "focused-window"])
                if raw:
                    try:
                        data = json.loads(raw)
                        info.window_pid = int(data.get("pid") or 0) or None
                        info.window_class = str(data.get("app_id") or "")
                        info.window_title = str(data.get("title") or "")
                        info.source = "niri"
                    except (ValueError, TypeError):
                        pass
            elif shutil.which("swaymsg"):
                raw = _run_cmd(["swaymsg", "-t", "get_tree"])
                if raw:
                    try:
                        focused = _find_sway_focused(json.loads(raw))
                        if focused:
                            info.window_pid = int(focused.get("pid") or 0) or None
                            info.window_class = str(focused.get("app_id") or "")
                            info.window_title = str(focused.get("name") or "")
                            info.source = "swaymsg"
                    except (ValueError, TypeError):
                        pass
            elif shutil.which("xdotool") and os.environ.get("DISPLAY"):
                pid_str = _run_cmd(["xdotool", "getactivewindow", "getwindowpid"])
                if pid_str and pid_str.isdigit():
                    info.window_pid = int(pid_str)
                    info.window_title = _run_cmd(["xdotool", "getactivewindow", "getwindowname"]) or ""
                    info.source = "xdotool"

        # 3. Drill down into Konsole active tab if focused window is Konsole
        if info.window_pid is not None:
            win_proc = procs.get(info.window_pid)
            is_konsole = (
                "konsole" in info.window_class.lower()
                or (win_proc is not None and "konsole" in win_proc.comm.lower())
            )
            if is_konsole:
                fg_pid, err = _resolve_konsole_fg_pid(info.window_pid, info.window_title)
                if err:
                    info.notes.append(err)
                elif fg_pid is not None:
                    info.terminal_fg_pid = fg_pid
                    info.source = f"{info.source}+konsole"

        # 4. Drill down into active tmux pane if the focused process is a tmux client
        candidate = info.terminal_fg_pid or info.window_pid
        if candidate is not None and candidate in procs and procs[candidate].comm.startswith("tmux"):
            pane_pid = _resolve_tmux_active_pid(candidate)
            if pane_pid is not None:
                info.terminal_fg_pid = pane_pid
                info.source = f"{info.source}+tmux"

        return info


def _find_sway_focused(node: dict) -> dict | None:
    if node.get("focused"):
        return node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        res = _find_sway_focused(child)
        if res is not None:
            return res
    return None


def pick_focused_agent(
    agents: list[AgentInstance],
    procs: dict[int, ProcessInfo],
    focus: FocusInfo,
) -> tuple[AgentInstance | None, str]:
    """Return (focused_agent, reason)."""
    if not agents:
        return None, "no agents running"

    agent_by_pid = {a.pid: a for a in agents}

    # Priority 1: Walk up from terminal foreground PID (Konsole active tab / tmux active pane)
    if focus.terminal_fg_pid is not None:
        for pid in _ancestors(focus.terminal_fg_pid, procs):
            if pid in agent_by_pid:
                return agent_by_pid[pid], f"focused terminal foreground ({focus.source})"
        # Also check descendants in case fg_pid is a shell/wrapper hosting the agent
        for agent in agents:
            if focus.terminal_fg_pid in _ancestors(agent.pid, procs):
                return agent, f"child of focused terminal ({focus.source})"

    # Priority 2: Match focused OS window PID (direct GUI/terminal window without tab API)
    if focus.window_pid is not None:
        for agent in agents:
            if focus.window_pid in _ancestors(agent.pid, procs):
                return agent, f"inside focused window ({focus.source})"
        return None, f"focused window is not an agent ({focus.window_class or focus.window_pid})"

    return None, f"window focus unavailable ({focus.source})"
