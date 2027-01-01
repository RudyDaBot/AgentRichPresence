"""Minimal zero-dependency Discord Rich Presence client over local IPC."""

from __future__ import annotations

import json
import os
import select
import socket
import struct
import uuid

OP_HANDSHAKE = 0
OP_FRAME = 1
OP_CLOSE = 2
OP_PING = 3
OP_PONG = 4


def find_ipc_socket() -> str:
    """Locate the running Discord desktop client's local IPC socket."""
    candidates: list[str] = []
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


class DiscordRPC:
    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self._sock: socket.socket | None = None

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def connect(self) -> dict:
        self.close()
        ipc_path = find_ipc_socket()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(ipc_path)
            self._sock = sock
            self._send(OP_HANDSHAKE, {"v": 1, "client_id": self.client_id})
            opcode, resp = self._recv()
            if opcode == OP_CLOSE or resp.get("evt") == "ERROR":
                raise RuntimeError(f"Handshake failed: {resp}")
            return resp
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._send(OP_CLOSE, {})
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def set_activity(self, activity: dict | None) -> dict:
        self._send(
            OP_FRAME,
            {
                "cmd": "SET_ACTIVITY",
                "args": {"pid": os.getpid(), "activity": activity},
                "nonce": str(uuid.uuid4()),
            },
        )
        return self._read_frame_response()

    def clear(self) -> dict:
        return self.set_activity(None)

    def poll(self, timeout: float = 0.0) -> None:
        """Respond to any pending PING frames and detect disconnects."""
        if self._sock is None:
            return
        while True:
            readable, _, _ = select.select([self._sock], [], [], timeout)
            timeout = 0.0
            if not readable:
                return
            op, msg = self._recv()
            if op == OP_PING:
                self._send(OP_PONG, msg)
            elif op == OP_CLOSE:
                self.close()
                raise ConnectionError(f"Discord closed connection: {msg}")

    def _read_frame_response(self) -> dict:
        while True:
            op, msg = self._recv()
            if op == OP_PING:
                self._send(OP_PONG, msg)
                continue
            if op == OP_CLOSE or msg.get("evt") == "ERROR":
                raise RuntimeError(f"Discord RPC error: {msg}")
            return msg

    def _send(self, opcode: int, payload: dict) -> None:
        if self._sock is None:
            raise ConnectionError("Not connected to Discord IPC.")
        data = json.dumps(payload).encode("utf-8")
        self._sock.sendall(struct.pack("<II", opcode, len(data)) + data)

    def _recv_exact(self, n: int) -> bytes:
        if self._sock is None:
            raise ConnectionError("Not connected to Discord IPC.")
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                self.close()
                raise ConnectionError("Discord closed the IPC connection.")
            buf.extend(chunk)
        return bytes(buf)

    def _recv(self) -> tuple[int, dict]:
        header = self._recv_exact(8)
        opcode, length = struct.unpack("<II", header)
        body = self._recv_exact(length)
        return opcode, json.loads(body.decode("utf-8"))
