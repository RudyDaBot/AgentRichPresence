#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp}"
PID_FILE="$RUNTIME_DIR/agent-presence.pid"
LOG_FILE="${XDG_STATE_HOME:-$HOME/.local/state}/agent-presence.log"

if [[ -f "$SCRIPT_DIR/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$SCRIPT_DIR/.env"
    set +a
fi

notify() {
    if command -v notify-send >/dev/null 2>&1; then
        notify-send -a "Agent Presence" "$1" "${2:-}" >/dev/null 2>&1 || true
    elif command -v osascript >/dev/null 2>&1; then
        osascript -e "display notification \"${2:-}\" with title \"$1\"" >/dev/null 2>&1 || true
    fi
}

is_running() {
    [[ -f "$PID_FILE" ]] || return 1
    local pid
    pid="$(<"$PID_FILE")"
    [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null
}

stop_daemon() {
    if is_running; then
        local pid
        pid="$(<"$PID_FILE")"
        kill "$pid" 2>/dev/null || true
        rm -f "$PID_FILE"
        notify "Agent Presence stopped"
        echo "Stopped Agent Presence (pid $pid)"
    else
        rm -f "$PID_FILE"
        echo "Agent Presence is not running"
    fi
}

case "${1:-}" in
    --stop)
        stop_daemon
        exit 0
        ;;
    --background)
        shift
        if is_running; then
            stop_daemon
            exit 0
        fi
        mkdir -p "$(dirname -- "$LOG_FILE")"
        nohup python3 "$SCRIPT_DIR/agent_presence.py" "$@" >>"$LOG_FILE" 2>&1 </dev/null &
        pid=$!
        echo "$pid" >"$PID_FILE"
        notify "Agent Presence started" "Running in background (click again to stop)"
        exit 0
        ;;
esac

exec python3 "$SCRIPT_DIR/agent_presence.py" "$@"
