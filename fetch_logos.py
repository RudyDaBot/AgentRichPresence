#!/usr/bin/env python3
"""Download AI coding agent logos into assets/ and write assets/manifest.json."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Candidate URLs per agent_id, tried in order (prefer full-color PNGs for Discord dark UI).
LOGO_CANDIDATES: dict[str, list[str]] = {
    "claude": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/claude-color.png",
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/anthropic.png",
    ],
    "codex": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/codex-color.png",
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/openai.png",
    ],
    "gemini": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/gemini-color.png",
    ],
    "agy": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/antigravity-color.png",
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/antigravity.png",
        "https://unpkg.com/@lobehub/icons-static-png@latest/light/antigravity-color.png",
    ],
    "opencode": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/opencode.png",
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/opencode-color.png",
    ],
    "copilot": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/githubcopilot.png",
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/github.png",
    ],
    "cursor-agent": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/cursor.png",
    ],
    "cline": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/cline.png",
    ],
    "goose": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/goose.png",
    ],
    "aider": [
        "https://aider.chat/assets/icons/android-chrome-384x384.png",
        "https://avatars.githubusercontent.com/u/172139148?s=256&v=4",
    ],
    "amp": [
        "https://unpkg.com/@lobehub/icons-static-png@latest/dark/amp.png",
    ],
}


def fetch_png(url: str, timeout: float = 15.0) -> tuple[bytes, str] | None:
    req = urllib.request.Request(url, headers={"User-Agent": "agent-presence/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = resp.read()
            if data[:8] != PNG_MAGIC:
                return None
            return data, resp.geturl()
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return None


def main() -> int:
    os.makedirs(ASSETS_DIR, exist_ok=True)
    manifest: dict[str, dict[str, str]] = {}

    for agent_id, urls in LOGO_CANDIDATES.items():
        saved = False
        for url in urls:
            res = fetch_png(url)
            if res is None:
                continue
            data, final_url = res
            out_path = os.path.join(ASSETS_DIR, f"{agent_id}.png")
            with open(out_path, "wb") as f:
                f.write(data)
            manifest[agent_id] = {
                "file": f"assets/{agent_id}.png",
                "url": url,
                "resolved_url": final_url,
            }
            print(f"[ok]   {agent_id:13s} {len(data):7d} bytes <- {url}")
            saved = True
            break
        if not saved:
            print(f"[miss] {agent_id:13s} (no candidate returned a PNG)")

    manifest_path = os.path.join(ASSETS_DIR, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    print(f"\nWrote {manifest_path} ({len(manifest)}/{len(LOGO_CANDIDATES)} logos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
