#!/usr/bin/env python3
"""Minimal zero-dependency Discord Rich Presence 'Hello World' using local IPC."""

import json
import os
import select
import socket
import struct
import sys
import time
import uuid

OP_HANDSHAKE = 0
OP_FRAME = 1
OP_CLOSE = 2
OP_PING = 3
OP_PONG = 4


def find_ipc_socket() -> str:
    """Locate the running Discord desktop client's local IPC socket."""
    candidates = []
    for var in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"):
        val = os.environ.get(var)
        if val:
            candidates.append(val)
    candidates.append("/tmp")

    subdirs = ("", "app/com.discordapp.Discord", "snap.discord", "app/dev.vencord.Vesktop")

    for base in dict.fromkeys(candidates):
        for sub in subdirs:
            for i in range(10):
                path = os.path.join(base, sub, f"discord-ipc-{i}")
                if os.path.exists(path):
                    return path

    raise FileNotFoundError(
        "Could not find a Discord IPC socket (discord-ipc-0..9). "
        "Make sure the Discord desktop app is running."
    )


def send_packet(sock: socket.socket, opcode: int, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    header = struct.pack("<II", opcode, len(data))
    sock.sendall(header + data)


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Discord closed the IPC connection.")
        buf.extend(chunk)
    return bytes(buf)


def recv_packet(sock: socket.socket) -> tuple[int, dict]:
    header = recv_exact(sock, 8)
    opcode, length = struct.unpack("<II", header)
    body = recv_exact(sock, length)
    return opcode, json.loads(body.decode("utf-8"))


def main() -> int:
    client_id = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DISCORD_CLIENT_ID", "")).strip()
    if not client_id:
        print(
            "Usage: python3 hello_rpc.py <DISCORD_CLIENT_ID>\n"
            "   or: DISCORD_CLIENT_ID=<id> python3 hello_rpc.py",
            file=sys.stderr,
        )
        return 1

    ipc_path = find_ipc_socket()
    print(f"Connecting to {ipc_path}...")

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.connect(ipc_path)

        # 1. Handshake
        send_packet(sock, OP_HANDSHAKE, {"v": 1, "client_id": client_id})
        opcode, resp = recv_packet(sock)
        if opcode == OP_CLOSE or resp.get("evt") == "ERROR":
            raise RuntimeError(f"Handshake failed: {resp}")
        user = resp.get("data", {}).get("user", {})
        print(f"Connected as {user.get('username', 'unknown')}")

        # 2. Set Rich Presence activity
        send_packet(
            sock,
            OP_FRAME,
            {
                "cmd": "SET_ACTIVITY",
                "args": {
                    "pid": os.getpid(),
                    "activity": {
                        "details": "Hello, World!",
                        "state": "Talking to Discord Rich Presence",
                        "timestamps": {"start": int(time.time())},
                    },
                },
                "nonce": str(uuid.uuid4()),
            },
        )
        opcode, resp = recv_packet(sock)
        if opcode == OP_CLOSE or resp.get("evt") == "ERROR":
            raise RuntimeError(f"SET_ACTIVITY failed: {resp}")

        print("Presence set! Check your Discord profile. Press Ctrl+C to clear and exit.")

        # 3. Keep the socket open so Discord keeps showing the presence
        try:
            while True:
                readable, _, _ = select.select([sock], [], [], 1.0)
                if not readable:
                    continue
                op, msg = recv_packet(sock)
                if op == OP_PING:
                    send_packet(sock, OP_PONG, msg)
                elif op == OP_CLOSE:
                    print(f"Discord closed connection: {msg}")
                    break
        except KeyboardInterrupt:
            print("\nClearing presence and exiting...")
            try:
                send_packet(
                    sock,
                    OP_FRAME,
                    {
                        "cmd": "SET_ACTIVITY",
                        "args": {"pid": os.getpid(), "activity": None},
                        "nonce": str(uuid.uuid4()),
                    },
                )
                send_packet(sock, OP_CLOSE, {})
            except OSError:
                pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
