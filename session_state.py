"""Extract model name and reasoning effort from local agent logs and CLI flags."""

from __future__ import annotations

import json
import os
import re
import shlex
from dataclasses import dataclass

from detector import AgentInstance

_EFFORT_SUFFIX_RE = re.compile(r"[-_](persistent|xhigh|high|medium|low|max|minimal)$", re.IGNORECASE)
_DATE_SUFFIX_RE = re.compile(r"-\d{8}$")
_TAIL_BYTES = 128 * 1024
_HEAD_BYTES = 32 * 1024
_REVERSE_CHUNK = 256 * 1024
_MAX_REVERSE_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class ModelInfo:
    model: str | None = None
    effort: str | None = None


def prettify_model(raw: str | None, effort: str | None = None) -> ModelInfo:
    """Turn raw model slugs into clean display names and pull out trailing effort."""
    if not raw or not isinstance(raw, str):
        return ModelInfo(model=None, effort=effort.lower() if isinstance(effort, str) and effort else None)

    s = raw.strip()
    if not s:
        return ModelInfo(model=None, effort=effort.lower() if isinstance(effort, str) and effort else None)

    # Pull effort from "(High)" or trailing "-high"/"-xhigh" if not explicitly provided
    m_paren = re.search(r"\((persistent|xhigh|high|medium|low|max|minimal)\)\s*$", s, re.IGNORECASE)
    if m_paren:
        if not effort:
            effort = m_paren.group(1).lower()
        s = s[: m_paren.start()].strip()

    m_suf = _EFFORT_SUFFIX_RE.search(s)
    if m_suf and not s.lower().startswith("o"):
        if not effort:
            effort = m_suf.group(1).lower()
        s = s[: m_suf.start()].strip()

    # Drop vendor prefix like "anthropic/" or "openai/"
    if "/" in s:
        s = s.rsplit("/", 1)[-1]

    # Drop Anthropic date stamps like -20250929
    s = _DATE_SUFFIX_RE.sub("", s)

    low = s.lower()
    # Claude friendly names: claude-opus-4-6 -> Opus 4.6, claude-3-7-sonnet -> Sonnet 3.7
    m_claude_new = re.fullmatch(r"claude-(opus|sonnet|haiku)-(\d+)(?:-(\d+))?", low)
    if m_claude_new:
        fam, maj, minor = m_claude_new.groups()
        ver = f"{maj}.{minor}" if minor else maj
        return ModelInfo(model=f"{fam.title()} {ver}", effort=effort.lower() if effort else None)

    m_claude_old = re.fullmatch(r"claude-(\d+)(?:-(\d+))?-(opus|sonnet|haiku)", low)
    if m_claude_old:
        maj, minor, fam = m_claude_old.groups()
        ver = f"{maj}.{minor}" if minor else maj
        return ModelInfo(model=f"{fam.title()} {ver}", effort=effort.lower() if effort else None)

    # GPT / Astra friendly names
    m_gpt = re.fullmatch(r"gpt-(\d+(?:\.\d+)?)(.*)", low)
    if m_gpt:
        ver, rest = m_gpt.groups()
        suffix = rest.replace("-", " ").replace("_", " ").strip().title()
        name = f"GPT-{ver} {suffix}".strip()
        return ModelInfo(model=name, effort=effort.lower() if effort else None)

    m_astra = re.fullmatch(r"astra[-_ ](\d+(?:\.\d+)?)(.*)", low)
    if m_astra:
        ver, rest = m_astra.groups()
        suffix = rest.replace("-", " ").replace("_", " ").strip()
        return ModelInfo(model=f"Astra {ver} {suffix}".strip(), effort=effort.lower() if effort else None)

    # Gemini / general slug formatting
    if low.startswith("gemini-"):
        parts = s.split("-")
        out = [p.upper() if p.lower() in ("pro", "cli", "ai") else p.title() for p in parts]
        return ModelInfo(model=" ".join(out), effort=effort.lower() if effort else None)

    # Preserve o1/o3/o4-mini style names cleanly
    if re.fullmatch(r"o\d+(?:[-_a-z0-9]*)?", low):
        return ModelInfo(model=low, effort=effort.lower() if effort else None)

    pretty = re.sub(r"[-_]+", " ", s).strip()
    if pretty.islower():
        pretty = pretty.title()
    return ModelInfo(model=pretty, effort=effort.lower() if effort else None)


def _read_lines(path: str, from_tail: bool = False) -> list[str]:
    try:
        size = os.path.getsize(path)
        limit = _TAIL_BYTES if from_tail else _HEAD_BYTES
        with open(path, "rb") as f:
            if from_tail and size > limit:
                f.seek(size - limit)
                data = f.read()
                nl = data.find(b"\n")
                if nl != -1:
                    data = data[nl + 1 :]
            else:
                data = f.read(limit)
        return data.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _parse_jsonl(lines: list[str]) -> list[dict]:
    out: list[dict] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except ValueError:
            continue
    return out


def _open_fds(pid: int) -> set[str]:
    targets: set[str] = set()
    fd_dir = f"/proc/{pid}/fd"
    try:
        for name in os.listdir(fd_dir):
            try:
                targets.add(os.readlink(os.path.join(fd_dir, name)))
            except OSError:
                continue
    except OSError:
        pass
    return targets


def _from_cli_args(command: str) -> ModelInfo:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()

    model: str | None = None
    effort: str | None = None
    for i, tok in enumerate(tokens):
        if tok in ("--model", "-m") and i + 1 < len(tokens):
            model = tokens[i + 1]
        elif tok.startswith("--model="):
            model = tok.split("=", 1)[1]
        elif tok == "--effort" and i + 1 < len(tokens):
            effort = tokens[i + 1]
        elif tok.startswith("--effort="):
            effort = tok.split("=", 1)[1]
        elif tok.startswith("model_reasoning_effort="):
            effort = tok.split("=", 1)[1].strip("'\"")
        elif tok == "-c" and i + 1 < len(tokens):
            kv = tokens[i + 1]
            if kv.startswith("model="):
                model = kv.split("=", 1)[1].strip("'\"")
            elif kv.startswith("model_reasoning_effort="):
                effort = kv.split("=", 1)[1].strip("'\"")
    return prettify_model(model, effort)


def _read_claude_settings() -> ModelInfo:
    path = os.path.expanduser("~/.claude/settings.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return ModelInfo()
        model = data.get("model") if isinstance(data.get("model"), str) else None
        effort = data.get("effortLevel") if isinstance(data.get("effortLevel"), str) else None
        return prettify_model(model, effort)
    except (OSError, ValueError):
        return ModelInfo()


def _claude_session_files(agent: AgentInstance) -> list[tuple[float, str]]:
    base = os.path.expanduser("~/.claude/projects")
    if not os.path.isdir(base):
        return []
    dirs: list[str] = []
    if agent.cwd:
        enc = re.sub(r"[^a-zA-Z0-9]", "-", agent.cwd)
        exact = os.path.join(base, enc)
        if os.path.isdir(exact):
            dirs.append(exact)
        else:
            slug = os.path.basename(agent.cwd.rstrip("/"))
            if slug:
                try:
                    for name in os.listdir(base):
                        if name.endswith(slug):
                            p = os.path.join(base, name)
                            if os.path.isdir(p):
                                dirs.append(p)
                except OSError:
                    pass
    files: list[tuple[float, str]] = []
    for d in dirs:
        try:
            for name in os.listdir(d):
                if name.endswith(".jsonl"):
                    p = os.path.join(d, name)
                    try:
                        files.append((os.path.getmtime(p), p))
                    except OSError:
                        continue
        except OSError:
            continue
    files.sort(reverse=True)
    return files


def _parse_claude_model(path: str) -> ModelInfo:
    model: str | None = None
    effort: str | None = None
    for obj in reversed(_parse_jsonl(_read_lines(path, from_tail=True))):
        if effort is None and isinstance(obj.get("effort"), str):
            effort = obj["effort"]
        msg = obj.get("message")
        if model is None and isinstance(msg, dict) and isinstance(msg.get("model"), str):
            model = msg["model"]
        if model and effort:
            break
    return prettify_model(model, effort)


def _list_codex_files(limit: int = 30) -> list[tuple[float, str]]:
    base = os.path.expanduser("~/.codex/sessions")
    if not os.path.isdir(base):
        return []
    found: list[tuple[float, str]] = []
    try:
        years = sorted((d for d in os.listdir(base) if d.isdigit()), reverse=True)[:2]
        for y in years:
            yp = os.path.join(base, y)
            months = sorted((d for d in os.listdir(yp) if d.isdigit()), reverse=True)[:2]
            for m in months:
                mp = os.path.join(yp, m)
                days = sorted((d for d in os.listdir(mp) if d.isdigit()), reverse=True)[:5]
                for d in days:
                    dp = os.path.join(mp, d)
                    if not os.path.isdir(dp):
                        continue
                    for name in os.listdir(dp):
                        if name.endswith(".jsonl"):
                            fp = os.path.join(dp, name)
                            try:
                                found.append((os.path.getmtime(fp), fp))
                            except OSError:
                                continue
    except OSError:
        pass
    found.sort(reverse=True)
    return found[:limit]


def _iter_jsonl_reverse(path: str, max_bytes: int = _MAX_REVERSE_BYTES):
    """Yield decoded JSON objects from the end of a JSONL file backwards."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            pos = size
            scanned = 0
            carry = b""
            while pos > 0 and scanned < max_bytes:
                read_size = min(_REVERSE_CHUNK, pos)
                pos -= read_size
                scanned += read_size
                f.seek(pos)
                data = f.read(read_size) + carry
                lines = data.split(b"\n")
                if pos > 0:
                    carry = lines[0]
                    lines = lines[1:]
                else:
                    carry = b""
                for raw in reversed(lines):
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        obj = json.loads(raw.decode("utf-8", errors="replace"))
                        if isinstance(obj, dict):
                            yield obj
                    except ValueError:
                        continue
    except OSError:
        return


def _parse_codex_model(path: str) -> tuple[str | None, bool, ModelInfo]:
    """Return (cwd, is_subagent, ModelInfo) for a Codex rollout file."""
    cwd: str | None = None
    is_subagent = False
    model: str | None = None
    effort: str | None = None

    for obj in _parse_jsonl(_read_lines(path, from_tail=False)):
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        if obj.get("type") == "session_meta":
            if isinstance(payload.get("cwd"), str):
                cwd = payload["cwd"]
            if payload.get("parent_thread_id"):
                is_subagent = True
            break

    for obj in _iter_jsonl_reverse(path):
        otype = obj.get("type")
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        if otype == "turn_context":
            if model is None and isinstance(payload.get("model"), str):
                model = payload["model"]
            if effort is None:
                eff = payload.get("effort") or payload.get("reasoning_effort")
                if isinstance(eff, str):
                    effort = eff
            if model and effort:
                break
        elif otype == "token_usage_record":
            if model is None and isinstance(payload.get("model"), str):
                model = payload["model"]
        elif otype == "session_meta":
            if model is None and isinstance(payload.get("model"), str):
                model = payload["model"]
            if effort is None:
                eff = payload.get("effort") or payload.get("reasoning_effort")
                if isinstance(eff, str):
                    effort = eff

    return cwd, is_subagent, prettify_model(model, effort)


def _list_agy_files(limit: int = 20) -> list[tuple[float, str]]:
    base = os.path.expanduser("~/.gemini/antigravity-cli/brain")
    if not os.path.isdir(base):
        return []
    found: list[tuple[float, str]] = []
    try:
        for conv_id in os.listdir(base):
            p = os.path.join(base, conv_id, ".system_generated", "logs", "transcript.jsonl")
            if os.path.isfile(p):
                try:
                    found.append((os.path.getmtime(p), p))
                except OSError:
                    continue
    except OSError:
        pass
    found.sort(reverse=True)
    return found[:limit]


def _parse_agy_model(path: str) -> ModelInfo:
    for obj in reversed(_parse_jsonl(_read_lines(path, from_tail=True))):
        if obj.get("type") == "PLANNER_RESPONSE" and isinstance(obj.get("model"), str):
            return prettify_model(obj["model"])
    return ModelInfo()


def _merge(primary: ModelInfo, fallback: ModelInfo) -> ModelInfo:
    return ModelInfo(
        model=primary.model or fallback.model,
        effort=primary.effort or fallback.effort,
    )


def collect_model_info(agents: list[AgentInstance]) -> dict[int, ModelInfo]:
    """Map each running AgentInstance PID to its best-known (model, effort)."""
    result: dict[int, ModelInfo] = {}
    claude_defaults: ModelInfo | None = None

    codex_files: list[tuple[str | None, str, ModelInfo]] | None = None
    agy_files: list[tuple[float, str]] | None = None
    used_codex: set[str] = set()
    used_claude: set[str] = set()
    used_agy: set[str] = set()

    for agent in sorted(agents, key=lambda a: a.start_time, reverse=True):
        cli = _from_cli_args(agent.command)
        info = ModelInfo()

        if agent.agent_id == "claude":
            if claude_defaults is None:
                claude_defaults = _read_claude_settings()
            cands = _claude_session_files(agent)
            fds = _open_fds(agent.pid)
            chosen = next((p for _, p in cands if p in fds and p not in used_claude), None)
            if chosen is None:
                chosen = next((p for _, p in cands if p not in used_claude), None)
            if chosen is None and cands:
                chosen = cands[0][1]
            if chosen:
                used_claude.add(chosen)
                info = _parse_claude_model(chosen)
            info = _merge(_merge(info, cli), claude_defaults)

        elif agent.agent_id == "codex":
            if codex_files is None:
                codex_files = []
                for _, p in _list_codex_files():
                    cwd, is_sub, mi = _parse_codex_model(p)
                    if is_sub:
                        continue
                    codex_files.append((cwd, p, mi))
            fds = _open_fds(agent.pid)
            chosen_mi = None
            for _, p, mi in codex_files:
                if p in fds and p not in used_codex:
                    used_codex.add(p)
                    chosen_mi = mi
                    break
            if chosen_mi is None and agent.cwd:
                norm_cwd = os.path.normpath(agent.cwd)
                for cwd, p, mi in codex_files:
                    if p in used_codex:
                        continue
                    if cwd and os.path.normpath(cwd) == norm_cwd:
                        used_codex.add(p)
                        chosen_mi = mi
                        break
                if chosen_mi is None:
                    for cwd, _, mi in codex_files:
                        if cwd and os.path.normpath(cwd) == norm_cwd:
                            chosen_mi = mi
                            break
            info = _merge(chosen_mi or ModelInfo(), cli)

        elif agent.agent_id == "agy":
            if agy_files is None:
                agy_files = _list_agy_files()
            fds = _open_fds(agent.pid)
            chosen = next((p for _, p in agy_files if p in fds and p not in used_agy), None)
            if chosen is None and agent.cwd:
                proj = os.path.basename(agent.cwd.rstrip("/"))
                for _, p in agy_files:
                    if p in used_agy:
                        continue
                    head_text = "\n".join(_read_lines(p, from_tail=False)[:10])
                    if agent.cwd in head_text or (proj and proj in head_text):
                        chosen = p
                        break
            if chosen is None:
                chosen = next((p for _, p in agy_files if p not in used_agy), None)
            if chosen:
                used_agy.add(chosen)
                info = _parse_agy_model(chosen)
            info = _merge(info, cli)

        else:
            info = cli

        result[agent.pid] = info

    return result
