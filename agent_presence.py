#!/usr/bin/env python3
"""Show your active AI coding agent in Discord Rich Presence:
active agent title/logo, funny rotating thinking word, project, model & effort."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from detector import AgentInstance, FocusInfo, FocusTracker, find_running_agents, pick_focused_agent, scan_processes
from discord_ipc import DiscordRPC
from session_state import ModelInfo, collect_model_info

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_MANIFEST_PATH = os.path.join(_BASE_DIR, "assets", "manifest.json")
_CONFIG_PATH = os.path.join(_BASE_DIR, "config.json")


def load_config() -> tuple[str, dict[str, str]]:
    """Load default_client_id and optional per-agent client_ids from gitignored config.json."""
    if not os.path.isfile(_CONFIG_PATH):
        return "", {}
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return "", {}
        default_id = str(data.get("default_client_id") or "").strip()
        raw_map = data.get("client_ids")
        id_map = (
            {str(k): str(v).strip() for k, v in raw_map.items() if str(v).strip()}
            if isinstance(raw_map, dict)
            else {}
        )
        return default_id, id_map
    except (OSError, ValueError):
        return "", {}


def load_logo_manifest() -> dict[str, dict[str, str]]:
    if not os.path.isfile(_MANIFEST_PATH):
        return {}
    try:
        with open(_MANIFEST_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _clip(text: str, limit: int = 128) -> str:
    text = text.strip()
    if len(text) < 2:
        text = text.ljust(2)
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def _build_assets(
    agent: AgentInstance,
    mi: ModelInfo,
    manifest: dict[str, dict[str, str]],
    use_asset_keys: bool = False,
) -> dict | None:
    meta = " · ".join(p for p in (mi.model, mi.effort) if p)
    tooltip = f"{agent.display_name} — {meta}" if meta else agent.display_name
    if use_asset_keys:
        return {"large_image": agent.agent_id, "large_text": _clip(tooltip)}
    entry = manifest.get(agent.agent_id)
    if entry and isinstance(entry.get("url"), str):
        return {"large_image": entry["url"], "large_text": _clip(tooltip)}
    return None


def resolve_active_agent(
    agents: list[AgentInstance],
    focused: AgentInstance | None,
    last_focused_pid: int | None,
) -> tuple[AgentInstance | None, int | None, str]:
    """Keep the last focused agent sticky when alt-tabbing to Discord/browser."""
    if not agents:
        return None, None, "no agents running"
    if focused is not None:
        return focused, focused.pid, "focused"
    if last_focused_pid is not None:
        for a in agents:
            if a.pid == last_focused_pid:
                return a, last_focused_pid, "last focused"
    newest = max(agents, key=lambda a: a.start_time)
    return newest, newest.pid, "most recent"


def build_activity(
    active: AgentInstance | None,
    models: dict[int, ModelInfo] | None = None,
    manifest: dict[str, dict[str, str]] | None = None,
    show_project: bool = True,
    use_asset_keys: bool = False,
) -> dict | None:
    """Build a clean 3-line Discord Rich Presence card for the active agent:

        <Agent Name>          (name)
        <Project>             (details)
        <Model · effort>      (state)
    """
    if active is None:
        return None

    mi = (models or {}).get(active.pid, ModelInfo())
    manifest = manifest or {}

    meta = " · ".join(p for p in (mi.model, mi.effort) if p)
    if show_project and active.project:
        details = active.project
        state = meta or "Terminal"
    else:
        details = meta or "Terminal"
        state = "Active"

    activity: dict = {
        "type": 0,
        "name": _clip(active.display_name),
        "details": _clip(details),
        "state": _clip(state),
        "status_display_type": 0,
        "timestamps": {"start": int(active.start_time)},
    }
    assets = _build_assets(active, mi, manifest, use_asset_keys=use_asset_keys)
    if assets:
        activity["assets"] = assets
    return activity


def _activity_key(client_id: str, activity: dict | None) -> tuple | None:
    if activity is None:
        return None
    assets = activity.get("assets") or {}
    return (
        client_id,
        activity.get("name"),
        activity.get("details"),
        activity.get("state"),
        assets.get("large_image"),
    )


def print_snapshot(
    agents: list[AgentInstance],
    focus: FocusInfo,
    active: AgentInstance | None,
    reason: str,
    models: dict[int, ModelInfo],
    client_id: str,
    activity: dict | None,
) -> None:
    print(f"Focus source: {focus.source}")
    if focus.window_pid is not None:
        print(f"Active window: pid={focus.window_pid} class={focus.window_class!r} title={focus.window_title!r}")
    if focus.terminal_fg_pid is not None:
        print(f"Focused terminal PID: {focus.terminal_fg_pid}")
    for note in focus.notes:
        print(f"Note: {note}")

    print(f"\nRunning agents ({len(agents)}):")
    if not agents:
        print("  (none)")
    for a in agents:
        marker = "*" if active and a.pid == active.pid else " "
        proj = a.project or a.cwd or "unknown"
        mi = models.get(a.pid, ModelInfo())
        meta = " · ".join(p for p in (mi.model, mi.effort) if p)
        meta_str = f"  [{meta}]" if meta else ""
        print(f"  {marker} [{a.pid}] {a.display_name} — {proj}{meta_str}")

    print(f"\nActive: {active.display_name if active else 'none'} ({reason}, app_id={client_id})")
    if activity:
        logo = (activity.get("assets") or {}).get("large_image", "(none)")
        print(f"Discord title (name):     {activity['name']}")
        print(f"Discord line 1 (details): {activity['details']}")
        print(f"Discord line 2 (state):   {activity['state']}")
        print(f"Discord logo: {logo}")
    else:
        print("Discord presence: (cleared)")


def main() -> int:
    cfg_default_id, agent_client_ids = load_config()

    parser = argparse.ArgumentParser(description="Discord Rich Presence for AI coding agents.")
    parser.add_argument(
        "--client-id",
        default=os.environ.get("DISCORD_CLIENT_ID", cfg_default_id),
        help="Discord Application ID (reads DISCORD_CLIENT_ID or config.json).",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Detect running agents, focus, model & effort once, then exit.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Continuously print changes without connecting to Discord.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.5,
        help="Poll interval in seconds (default: 1.5).",
    )
    parser.add_argument(
        "--no-project",
        action="store_true",
        help="Hide project/folder names from Discord Rich Presence.",
    )
    parser.add_argument(
        "--use-asset-keys",
        action="store_true",
        help="Use agent_id as Discord Art Asset keys instead of URLs from assets/manifest.json.",
    )
    args = parser.parse_args()

    default_client_id = args.client_id.strip()
    if not args.inspect and not args.watch and not default_client_id:
        print(
            "No Discord Application ID configured. Pass --client-id <ID> or set DISCORD_CLIENT_ID.",
            file=sys.stderr,
        )
        return 1

    manifest = load_logo_manifest()
    tracker = FocusTracker()
    tracker.start()
    time.sleep(0.25)

    last_focused_pid: int | None = None

    def snapshot():
        nonlocal last_focused_pid
        procs = scan_processes()
        agents = find_running_agents(procs)
        models = collect_model_info(agents)
        focus = tracker.get_focus(procs)
        focused, focus_reason = pick_focused_agent(agents, procs, focus)
        active, last_focused_pid, sticky_reason = resolve_active_agent(agents, focused, last_focused_pid)
        reason = focus_reason if focused is not None else sticky_reason

        dedicated_id = agent_client_ids.get(active.agent_id) if active else None
        target_client_id = dedicated_id or default_client_id

        activity = build_activity(
            active,
            models=models,
            manifest=manifest,
            show_project=not args.no_project,
            use_asset_keys=args.use_asset_keys,
        )
        return agents, focus, active, reason, models, target_client_id, activity

    try:
        if args.inspect:
            agents, focus, active, reason, models, cid, activity = snapshot()
            print_snapshot(agents, focus, active, reason, models, cid, activity)
            return 0

        if args.watch:
            last_key: tuple | None = None
            last_sent = False
            while True:
                agents, focus, active, reason, models, cid, activity = snapshot()
                key = _activity_key(cid, activity)
                if not last_sent or key != last_key:
                    print("-" * 50)
                    print_snapshot(agents, focus, active, reason, models, cid, activity)
                    last_key = key
                    last_sent = True
                time.sleep(max(0.5, args.interval))

        rpc = DiscordRPC(default_client_id)
        current_client_id: str | None = None
        last_key = None
        last_sent_time = 0.0
        min_update_gap = 2.0

        try:
            while True:
                try:
                    agents, focus, active, reason, models, target_client_id, activity = snapshot()

                    # Switch Discord IPC app connection if the active agent has its own App ID.
                    if not rpc.connected or current_client_id != target_client_id:
                        rpc.close()
                        rpc = DiscordRPC(target_client_id)
                        resp = rpc.connect()
                        user = resp.get("data", {}).get("user", {}).get("username", "unknown")
                        print(f"Connected to Discord as {user} (app_id={target_client_id})")
                        current_client_id = target_client_id
                        last_key = None

                    rpc.poll(0.0)
                    key = _activity_key(target_client_id, activity)
                    now = time.monotonic()

                    if key != last_key and (now - last_sent_time >= min_update_gap or last_sent_time == 0.0):
                        rpc.set_activity(activity)
                        last_key = key
                        last_sent_time = now
                        if activity:
                            print(
                                f"[presence] {activity['name']} | {activity['details']} | "
                                f"{activity['state']} ({reason})"
                            )
                        else:
                            print("[presence] cleared (no agents running)")
                except (FileNotFoundError, ConnectionError, OSError, RuntimeError) as exc:
                    print(f"[discord] {exc} — retrying in 5s", file=sys.stderr)
                    rpc.close()
                    current_client_id = None
                    time.sleep(5.0)
                    continue

                time.sleep(max(0.5, args.interval))
        finally:
            if rpc.connected:
                try:
                    rpc.clear()
                except Exception:
                    pass
                rpc.close()
    except KeyboardInterrupt:
        print("\nExiting...")
        return 0
    finally:
        tracker.stop()


if __name__ == "__main__":
    raise SystemExit(main())
