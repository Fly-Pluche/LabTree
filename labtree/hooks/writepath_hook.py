#!/usr/bin/env python3
"""Ultra-lightweight lifecycle hook closing the LabTree Research Memory write path.

Compatible with Codex (`~/.codex/hooks.json`) and Claude Code (`~/.claude/settings.json`).

Invariants:
- Zero business repository pollution (ephemeral tracker lives under `<tempdir>/labtree-hook-<uid>/`, mode 0700).
- Zero external dependencies (Python 3 stdlib only, <30 ms typical runtime).
- Ask before initialization only after repeated experiment actions or a result write.
- Strictly read-only against repos and remote hosts (never writes repo files, never runs SSH).
- Memory Defense: scrubs API keys, tokens, and URL credentials from captured action snippets.
- Anti-loop protected on Stop: checks both `stop_hook_active` and per-(session, turn) reminder latch.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

# Patterns that signal a concrete experiment action (not passive reading or unrelated edits).
EXP_FILE_RE = re.compile(
    r"(?:^|/)(?:experiments|runs|evals?|benchmarks?|train(?:ing)?|rl|sweeps?|queues?)/"
    r"|(?:^|/)(?:run_|eval_|train_|sweep_|launch_|queue_|bench_)[^/\s]+\.(?:py|sh|ya?ml|json)"
    r"|summary\.json|metrics\.json|queue-status\.json|plan\.json",
    re.IGNORECASE,
)

EXP_CMD_RE = re.compile(
    r"\b(?:sbatch|scancel|ray\s+job|torchrun|accelerate\s+launch|vllm|sglang)\b"
    r"|\b(?:python3?|bash|sh)\s+[^\n]*(?:eval|train|sweep|bench|queue|experiment|rollout|grpo|rl)\b"
    r"|\bnohup\b[^\n]*(?:eval|train|run|queue|exp)"
    r"|\b(?:kill|pkill)\s+-(?:STOP|CONT|TERM|9|KILL)\b",
    re.IGNORECASE,
)

# A suffix such as "_model" prevents the keyword boundary in EXP_CMD_RE.
EXP_SCRIPT_RE = re.compile(
    r"\b(?:python3?|bash|sh)\s+(?:-\w+\s+)*['\"]?(?:[^\s;|&]*/)?"
    r"(?:train|eval|sweep|bench|queue|experiment|rollout)_[\w.-]+\.(?:py|sh)\b",
    re.IGNORECASE,
)

LABTREE_SYNC_CMD_RE = re.compile(
    r"^(?:init|log|import|pull|refresh|retain)\b|^branch (?:create|update|add-finding|delete)\b"
    r"|^node (?:create|update|invalidate|adopt)\b|^session handoff\b|^directive (?:add|resolve)\b"
    r"|^belief (?:upsert|delete)\b|^cockpit update\b",
    re.IGNORECASE,
)
MCP_SYNC_TOOL_RE = re.compile(
    r"(?:^|__)labtree_(?P<tool>branch|run|claim|event|sync|"
    r"retain|belief_upsert|belief_delete|cockpit_update|branch_create|branch_update|"
    r"branch_add_finding|node_adopt|session_handoff|pull)$",
    re.IGNORECASE,
)
MCP_WRITES = {
    "branch": {"create", "update", "add_finding", "delete"},
    "run": {"", "log", "update", "invalidate", "adopt", "adopt_all"},
    "claim": {"handoff"},
    "event": {"", "retain", "belief_upsert", "belief_delete", "update_cockpit", "directive_add", "directive_resolve"},
    "sync": {"", "pull"},
}
ARTIFACT_RESULT_RE = re.compile(r"(?:^|/)(?:summary|metrics|queue-status)\.json$", re.IGNORECASE)


def _same_project(directory, cwd, exp_dir):
    return not directory or (Path(cwd) / Path(directory).expanduser()).resolve() in (exp_dir, exp_dir.parent)


def _is_sync_command(cmd: str, *, cwd=None, exp_dir=None) -> bool:
    try:
        lexer = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return False
    for i, word in enumerate(words):
        if Path(word).name != "labtree":
            continue
        args = []
        directory = None
        tokens = iter(words[i + 1:])
        for token in tokens:
            if token in (";", "&", "&&", "|", "||"):
                break
            if token == "--dir":
                directory = next(tokens, None)
            elif token.startswith("--dir="):
                directory = token[6:]
            elif token != "--json":
                args.append(token)
        if exp_dir and not _same_project(directory, cwd, exp_dir):
            continue
        if "--dry-run" in args or "--help" in args or "-h" in args:
            continue
        if LABTREE_SYNC_CMD_RE.match(" ".join(args[:2])):
            return True
    return bool(re.search(r"/api/(?:branch|node|run|session/handoff|refresh|retain|belief|cockpit|north-star)\b", cmd))


def _events_file_size(exp_dir: Path) -> int:
    try:
        return (exp_dir / "session_events.jsonl").stat().st_size
    except FileNotFoundError:
        return 0


def _has_session_sync_event(exp_dir: Path, sid: str, start_offset: int) -> bool:
    limit = 512 * 1024
    try:
        with (exp_dir / "session_events.jsonl").open("rb") as f:
            size = f.seek(0, 2)
            f.seek(start_offset if start_offset <= size else 0)
            data = f.read(limit + 1)
    except FileNotFoundError:
        return False
    if len(data) > limit:
        return False
    actors = (sid, f"Agent:{sid}", f"Agent:{sid[:16]}")
    for line in data.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("session_id") not in actors:
            continue
        action = str(event.get("action"))
        if action == "session.handoff" or action.startswith(
            ("branch.", "node.", "run.", "belief.", "cockpit.", "directive.", "memory.")
        ):
            return True
    return False


def _failed(result: Any) -> bool:
    if isinstance(result, str) and result.lstrip().startswith("{"):
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if not isinstance(result, dict):
        return False
    return (
        bool(result.get("error") or result.get("isError") or result.get("is_error"))
        or result.get("success") is False or result.get("ok") is False
        or result.get("status") in ("failed", "error")
        or any(result.get(k) not in (None, 0, "0") for k in ("exit_code", "exitCode", "returncode"))
        or _failed(result.get("structuredContent"))
    )


READONLY_CMD_PREFIX_RE = re.compile(
    r"^\s*(?:ls|ll|cat|head|tail|grep|rg|find|git\s+(?:status|log|diff|show|branch)|wc|stat|file|pwd|echo|date|df|du)\b"
)
SHELL_CHAIN_OR_REDIRECT_RE = re.compile(r"(?:&&|\|\||;|>>?|\|)")

# Keep redaction self-contained. A global hook must never import a project's packages.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
            r"[\s\S]*?"
            r"-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
        ),
        "[REDACTED:PRIVATE_KEY]",
    ),
    (
        "openai_or_anthropic_key",
        re.compile(r"\bsk-(?:proj-|ant-api\d*-|live-|test-)?[A-Za-z0-9_-]{20,}\b"),
        "[REDACTED:API_KEY]",
    ),
    (
        "github_token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
        "[REDACTED:GITHUB_TOKEN]",
    ),
    (
        "google_api_key",
        re.compile(r"\bAIzaSy[A-Za-z0-9_-]{28,}\b"),
        "[REDACTED:GOOGLE_API_KEY]",
    ),
    (
        "aws_access_key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "[REDACTED:AWS_KEY]",
    ),
    (
        "slack_token",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{12,}\b"),
        "[REDACTED:SLACK_TOKEN]",
    ),
    (
        "huggingface_token",
        re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
        "[REDACTED:HF_TOKEN]",
    ),
    (
        "jwt_token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[REDACTED:JWT]",
    ),
    (
        "bearer_header",
        re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{16,}"),
        r"\1 [REDACTED:TOKEN]",
    ),
    (
        "url_credentials",
        re.compile(
            r"((?:https?|postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^/\s:@]+:)([^@\s/]+)(@)"
        ),
        r"\1[REDACTED:PASSWORD]\3",
    ),
    (
        "secret_assignment",
        re.compile(
            r"(?i)(\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|"
            r"refresh[_-]?token|client[_-]?secret|password|passwd|wandb[_-]?api[_-]?key|"
            r"openai[_-]?api[_-]?key|anthropic[_-]?api[_-]?key|hf[_-]?token)\b"
            r"\s*[:=]\s*['\"]?)"
            r"(?!\[REDACTED)(?!(?:null|none|true|false|redacted|changeme|example|xxx+|your[_-]|<[^>]+>|\$[A-Z_]+)\b)"
            r"([A-Za-z0-9._~+/=@-]{8,})(['\"]?)"
        ),
        r"\1[REDACTED:SECRET]\3",
    ),
]


MUTATING_TOOLS = frozenset({
    "apply_patch",
    "write",
    "edit",
    "multiedit",
    "create_file",
    "replace_file_content",
    "multi_replace_file_content",
})

SHELL_TOOLS = frozenset({
    "bash",
    "exec_command",
    "shell",
    "shell_command",
    "run_command",
})


def _redact_snippet(text: str) -> str:
    for _, pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _is_pure_readonly_cmd(cmd: str) -> bool:
    return bool(READONLY_CMD_PREFIX_RE.match(cmd)) and not bool(SHELL_CHAIN_OR_REDIRECT_RE.search(cmd))


def _split_shell_subcommands(cmd: str) -> list[str]:
    """Split chained shell commands on &&, ||, ;, standalone &, and newlines outside quotes."""
    parts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch in (";", "\n", "\r"):
                chunk = "".join(buf).strip()
                if chunk:
                    parts.append(chunk)
                buf = []
                i += 1
                continue
            if cmd[i:i + 2] in ("&&", "||"):
                chunk = "".join(buf).strip()
                if chunk:
                    parts.append(chunk)
                buf = []
                i += 2
                continue
            if ch == "&":
                prev_ch = cmd[i - 1] if i > 0 else ""
                next_ch = cmd[i + 1] if i + 1 < n else ""
                if prev_ch not in (">", "|") and next_ch != ">":
                    chunk = "".join(buf).strip()
                    if chunk:
                        parts.append(chunk)
                    buf = []
                    i += 1
                    continue
        buf.append(ch)
        i += 1
    chunk = "".join(buf).strip()
    if chunk:
        parts.append(chunk)
    return parts


def _writes_result_artifact(cmd: str) -> bool:
    """Check output destinations, not input files or arbitrary mentions in a command."""
    if ".json" not in cmd.lower():
        return False
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=";&|<>")
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return False

    separators = (";", "&&", "||", "|", "&", "|&")
    command = None
    redirect = None
    for i, word in enumerate(words):
        if word in separators:
            command = redirect = None
        elif word in (">", ">>", "&>", "&>>", ">|", "<", "<<", "<<<"):
            redirect = word
        elif redirect:
            if ">" in redirect and ARTIFACT_RESULT_RE.search(word):
                return True
            redirect = None
        elif command is None:
            command = Path(word).name
        elif ARTIFACT_RESULT_RE.search(word.split("=", 1)[-1]):
            if command in ("tee", "touch") or words[i - 1] in ("--output", "--output-file"):
                return True
            if word.startswith(("--output=", "--output-file=")):
                return True
            if command in ("cp", "mv") and (i + 1 == len(words) or words[i + 1] in separators):
                return True
    return False


def _find_experiments_dir(cwd_str: str) -> Path | None:
    if not cwd_str:
        return None
    try:
        cur = Path(cwd_str).expanduser().resolve()
    except OSError:
        return None
    if cur.is_file():
        cur = cur.parent
    for cand_root in (cur, *cur.parents):
        state_file = cand_root / ".experiments" / "state.json"
        if state_file.is_file():
            return state_file.parent
        if cand_root == Path.home() or cand_root == cand_root.parent:
            break
    return None


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _tracker_path(session_id: str, exp_dir: Path) -> Path:
    uid = os.getuid() if hasattr(os, "getuid") else 0
    tmp_root = Path(tempfile.gettempdir()) / f"labtree-hook-{uid}"
    tmp_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(tmp_root, 0o700)
    except OSError:
        pass
    key = hashlib.sha256(f"{session_id}::{exp_dir}".encode("utf-8")).hexdigest()[:16]
    return tmp_root / f"track_{key}.json"


@contextlib.contextmanager
def _tracker_lock(path: Path) -> Iterator[None]:
    lock_file = path.with_suffix(".lock")
    fh = None
    try:
        fh = open(lock_file, "a+b")
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except OSError:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
            fh = None
    try:
        yield
    finally:
        if fh is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                fh.close()
            except OSError:
                pass


def _load_tracker(path: Path) -> dict[str, Any]:
    data = _read_json_safe(path)
    if isinstance(data, dict):
        return data
    return {"turns": {}}


def _save_tracker(path: Path, data: dict[str, Any]) -> None:
    turns = data.get("turns")
    if isinstance(turns, dict) and len(turns) > 12:
        ordered = sorted(turns.items(), key=lambda kv: float((kv[1] or {}).get("updated_ts", 0)))
        data["turns"] = dict(ordered[-12:])
    tmp: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=f".{os.getpid()}.tmp",
            dir=str(path.parent),
        )
        tmp = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False))
            fh.flush()
        os.replace(tmp, path)
    except OSError:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def _build_compact_brief(exp_dir: Path, session_id: str) -> str:
    state = _read_json_safe(exp_dir / "state.json") or {}
    live = _read_json_safe(exp_dir / "live_cache.json") or {}
    rev = int(state.get("rev") or 1)
    proj = str(state.get("project") or exp_dir.parent.name)
    ns = state.get("north_star") if isinstance(state.get("north_star"), dict) else {}
    story = state.get("story") if isinstance(state.get("story"), dict) else {}
    p0 = str(ns.get("p0_question") or story.get("hero_question") or "-")
    branches = state.get("branches") if isinstance(state.get("branches"), list) else []
    beliefs = state.get("beliefs") if isinstance(state.get("beliefs"), list) else []
    queues = live.get("queues") if isinstance(live.get("queues"), list) else []
    discovered = live.get("discovered_nodes") if isinstance(live.get("discovered_nodes"), list) else []
    grave_nodes = [
        n for n in (state.get("nodes") or [])
        if isinstance(n, dict) and (n.get("is_graveyard") or n.get("status") == "invalidated")
    ]

    short_sid = f"Agent:{session_id[:16]}" if session_id else "Agent:session"
    lines = [
        f"[LabTree Research Memory · {proj}] rev={rev} live={live.get('fetched_at') or 'none'}"[:180],
        f"P0: {p0[:300]}",
    ]
    directives = [d for d in state.get("directives", []) if d.get("status") == "open"]
    if directives:
        lines.append(f"Human Directives ({len(directives)} open):")
        for d in reversed(directives[-3:]):
            lines.append(f"- [{d['kind']}] {d.get('target_id') or 'project'}: {' '.join(d['text'].split())}"[:90])
        if len(directives) > 3:
            lines.append(f"(+{len(directives)-3} more — labtree directive list)")
    if grave_nodes:
        g_ids = ", ".join(str(n.get("id"))[:64] for n in grave_nodes[:4])
        lines.append(f"Graveyard (DO NOT cite as valid): {g_ids}")
    if ns.get("latest_pivot"):
        lines.append(f"Latest Pivot: {str(ns['latest_pivot'])[:160]}")
    if beliefs:
        lines.append("Beliefs:")
        for bel in beliefs[:3]:
            if isinstance(bel, dict):
                lines.append(
                    f"- {bel.get('id')} [{bel.get('status')}|proof={bel.get('proof_count', 0)}] {str(bel.get('claim') or '')[:100]}"
                )
    lines.append("Branches:")
    for b in branches[:8]:
        if not isinstance(b, dict):
            continue
        owner = f" @{b['owner_session_id']}" if b.get("owner_session_id") else ""
        lines.append(
            f"- {b.get('id')} [{b.get('status')}/{b.get('priority', 'normal')}] {b.get('title')}{owner}"
        )
    if queues:
        q_parts = [
            f"{q.get('queue_id')}[{q.get('status')}]={q.get('current_task', '-')}"
            for q in queues[:4]
            if isinstance(q, dict)
        ]
        if q_parts:
            lines.append("Queues: " + " | ".join(q_parts))
    if discovered:
        d_ids = ", ".join(str(d.get("id")) for d in discovered[:5] if isinstance(d, dict))
        lines.append(f"Unadopted discovered runs: {d_ids}")
    lines.append(
        f"Write-path rule: when launching/editing/pivoting experiments, sync via "
        f"`labtree log` / `labtree retain` / `labtree branch add-finding --session-id {short_sid} --expected-rev {rev}` "
        f"(or LabTree MCP tools `labtree_run` / `labtree_event` / `labtree_branch`; zero new .md files; remote SSH strictly read-only)."
    )
    text = "\n".join(lines)
    return text[:1577] + "..." if len(text) > 1580 else text


def _extract_command_text(tool_input: Any) -> str:
    if isinstance(tool_input, str):
        return tool_input
    if isinstance(tool_input, dict):
        for k in ("command", "cmd", "CommandLine", "script", "input"):
            val = tool_input.get(k)
            if isinstance(val, str) and val.strip():
                return val
    return ""


def _extract_paths_from_tool_input(tool_input: Any, *, include_deletes: bool = True) -> list[str]:
    paths: list[str] = []
    operations = "Update|Add|Delete" if include_deletes else "Update|Add"
    header = re.compile(rf"\*\*\*\s+(?:{operations})\s+File:\s+([^\r\n]+)")
    if isinstance(tool_input, dict):
        for k in ("file_path", "path", "Path", "target_file", "TargetFile"):
            v = tool_input.get(k)
            if isinstance(v, str) and v.strip():
                paths.append(v.strip())
        for k in ("patch", "input", "raw_input", "diff"):
            txt = tool_input.get(k)
            if isinstance(txt, str):
                for m in header.finditer(txt):
                    paths.append(m.group(1).strip())
    elif isinstance(tool_input, str):
        for m in header.finditer(tool_input):
            paths.append(m.group(1).strip())
    return paths


def _emit(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def _handle_session_start(data: dict[str, Any], exp_dir: Path) -> int:
    sid = str(data.get("session_id") or "")
    tpath = _tracker_path(sid or "default", exp_dir)
    with _tracker_lock(tpath):
        tracker = _load_tracker(tpath)
        tracker["last_events_offset"] = _events_file_size(exp_dir)
        _save_tracker(tpath, tracker)
    brief = _build_compact_brief(exp_dir, sid)
    return _emit({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": brief,
        }
    })


def _handle_pre_tool_use(data: dict[str, Any], exp_dir: Path) -> int:
    sid = str(data.get("session_id") or "default")
    turn_id = str(data.get("turn_id") or "turn_0")
    tpath = _tracker_path(sid, exp_dir)
    with _tracker_lock(tpath):
        tracker = _load_tracker(tpath)
        turns = tracker.setdefault("turns", {})
        if turn_id not in turns:
            turns[turn_id] = dict(start_events_offset=_events_file_size(exp_dir), updated_ts=time.time(),
                                  synced=False, reminded=False, actions=[])
            _save_tracker(tpath, tracker)
    return _emit({})


def _handle_post_tool_use(data: dict[str, Any], exp_dir: Path) -> int:
    sid = str(data.get("session_id") or "default")
    turn_id = str(data.get("turn_id") or "turn_0")
    tool_name = str(data.get("tool_name") or "").strip()
    tool_low = tool_name.lower()
    tool_input = data.get("tool_input")
    cwd = data.get("cwd") or os.getcwd()

    if any(_failed(result) for result in (data, data.get("tool_response"), data.get("tool_result"))):
        return _emit({})

    tpath = _tracker_path(sid, exp_dir)
    with _tracker_lock(tpath):
        tracker = _load_tracker(tpath)
        turns = tracker.setdefault("turns", {})
        if turn_id not in turns:
            offset = tracker.get("last_events_offset")
            if not isinstance(offset, int):
                offset = _events_file_size(exp_dir)
            turns[turn_id] = dict(start_events_offset=offset, synced=False, reminded=False, actions=[])
        trec = turns[turn_id]
        trec["updated_ts"] = time.time()

        changed = False
        match = MCP_SYNC_TOOL_RE.search(tool_low)
        if match:
            action = str(tool_input.get("action") or "").strip().lower() if isinstance(tool_input, dict) else ""
            directory = tool_input.get("dir") if isinstance(tool_input, dict) else None
            if action in MCP_WRITES.get(match["tool"], {""}) and _same_project(directory, cwd, exp_dir):
                trec["synced"] = True
                changed = True
        elif tool_low in SHELL_TOOLS or "bash" in tool_low or "shell" in tool_low or "exec" in tool_low:
            cmd = _extract_command_text(tool_input)
            if cmd:
                if _is_sync_command(cmd, cwd=cwd, exp_dir=exp_dir):
                    trec["synced"] = True
                    changed = True
                elif not _is_pure_readonly_cmd(cmd):
                    if EXP_CMD_RE.search(cmd) or EXP_FILE_RE.search(cmd):
                        if not re.search(r"\b(?:labtree|triage_scan)\b", cmd):
                            snippet = _redact_snippet(" ".join(cmd.strip().split()))[:120]
                            trec["actions"].append(f"cmd: {snippet}")
                            changed = True
        elif tool_low in MUTATING_TOOLS or "patch" in tool_low or "write" in tool_low or "edit" in tool_low:
            paths = _extract_paths_from_tool_input(tool_input)
            for p in paths:
                norm_p = p.replace("\\", "/")
                if norm_p.endswith(".experiments/state.json") or "/.experiments/state.json" in norm_p:
                    trec["synced"] = True
                    changed = True
                elif EXP_FILE_RE.search(norm_p):
                    trec["actions"].append(f"edit: {norm_p}")
                    changed = True

        if changed:
            seen: list[str] = []
            for a in trec["actions"]:
                if a not in seen:
                    seen.append(a)
            trec["actions"] = seen[-6:]
            _save_tracker(tpath, tracker)

    return _emit({})


def _handle_stop(data: dict[str, Any], exp_dir: Path) -> int:
    sid = str(data.get("session_id") or "default")
    turn_id = str(data.get("turn_id") or "turn_0")
    tpath = _tracker_path(sid, exp_dir)
    with _tracker_lock(tpath):
        tracker = _load_tracker(tpath)
        turns = tracker.get("turns") if isinstance(tracker.get("turns"), dict) else {}
        trec = turns.get(turn_id, {})
        actions = trec.get("actions", [])
        # Remind only once, never on continuation after a Stop block.
        remind = actions and not (data.get("stop_hook_active") or trec.get("reminded") or trec.get("synced"))
        if remind:
            if _has_session_sync_event(exp_dir, sid, trec.get("start_events_offset", 0)):
                trec["synced"] = True
                remind = False
            else:
                trec["reminded"] = True
                trec["updated_ts"] = time.time()
        tracker["last_events_offset"] = _events_file_size(exp_dir)
        _save_tracker(tpath, tracker)

    if not remind:
        return _emit({})
    state_obj = _read_json_safe(exp_dir / "state.json") or {}
    cur_rev = int(state_obj.get("rev") or 1)
    short_sid = f"Agent:{sid[:16]}" if sid and sid != "default" else "Agent:session"
    actions_preview = "; ".join(actions[:3])
    reason = (
        f"[LabTree Write-Path Reminder] Detected experiment activity ({actions_preview}), "
        f"not yet synced to `{exp_dir.parent.name}/.experiments/state.json` (rev={cur_rev}).\n"
        f"If this turn produced a new run, branch, pivot, or finding, sync without creating .md files:\n"
        f"- Log run: `labtree log <run_id> --branch <bid> -m key=val --session-id {short_sid}`\n"
        f"- Retain action/observation: `labtree retain \"...\" --kind action --branch-id <bid> --session-id {short_sid}`\n"
        f"- Append finding: `labtree branch add-finding --id <bid> --finding \"...\" --session-id {short_sid} --expected-rev {cur_rev}`\n"
        f"- Or call LabTree MCP tools (`labtree_run` / `labtree_event` / `labtree_branch`).\n"
        '- Attach generated HTML/MD/PDF/CSV/JSON reports with `--report "Title=path"` or MCP `reports`.\n'
        f"If this was only a scratch check with nothing worth persisting, reply briefly to finish (will not block again)."
    )
    return _emit({
        "decision": "block",
        "reason": reason,
    })


def _handle_bootstrap_post_tool_use(data: dict[str, Any], repo_dir: Path) -> int:
    """Silently track concrete experiment runs in repos without .experiments/ yet (zero repo writes)."""
    if any(_failed(result) for result in (data, data.get("tool_response"), data.get("tool_result"))):
        return _emit({})
    sid = str(data.get("session_id") or "default")
    raw_turn_id = str(data.get("turn_id") or "").strip()
    turn_id = raw_turn_id or "turn_0"
    tool_low = str(data.get("tool_name") or "").strip().lower()
    tool_input = data.get("tool_input")

    action_notes: list[str] = []
    delta_count = 0
    has_result_artifact = False
    if tool_low in SHELL_TOOLS or "bash" in tool_low or "shell" in tool_low or "exec" in tool_low:
        cmd = _extract_command_text(tool_input)
        if cmd and not _is_pure_readonly_cmd(cmd) and not _is_sync_command(cmd):
            has_result_artifact = _writes_result_artifact(cmd)
            for sub in _split_shell_subcommands(cmd):
                if _is_pure_readonly_cmd(sub) or _is_sync_command(sub):
                    continue
                is_experiment = EXP_CMD_RE.search(sub) or EXP_SCRIPT_RE.search(sub)
                if is_experiment and not re.search(r"\b(?:labtree|triage_scan|pytest|unittest)\b", sub):
                    delta_count += 1
                    action_notes.append("cmd: " + _redact_snippet(" ".join(sub.split()))[:120])
            if has_result_artifact and not action_notes:
                delta_count = 1
                action_notes.append("cmd: " + _redact_snippet(" ".join(cmd.strip().split()))[:120])
    elif tool_low in MUTATING_TOOLS or "patch" in tool_low or "write" in tool_low or "edit" in tool_low:
        for p in _extract_paths_from_tool_input(tool_input, include_deletes=False):
            norm_p = p.replace("\\", "/")
            if ARTIFACT_RESULT_RE.search(norm_p):
                has_result_artifact = True
                delta_count = 1
                action_notes.append(f"result: {norm_p}")
                break

    if not action_notes:
        return _emit({})

    tpath = _tracker_path(sid, repo_dir / ".experiments")
    with _tracker_lock(tpath):
        tracker = _load_tracker(tpath)
        turns = tracker.setdefault("turns", {})
        trec = turns.setdefault(turn_id, {
            "bootstrap": True,
            "reminded": False,
            "actions": [],
            "updated_ts": time.time(),
        })
        trec["updated_ts"] = time.time()
        # Old trackers only stored the deduplicated preview.
        trec["action_count"] = trec.get("action_count", len(trec["actions"])) + delta_count
        trec["has_result_artifact"] = bool(trec.get("has_result_artifact") or has_result_artifact)
        for note in action_notes:
            if note not in trec["actions"]:
                trec["actions"].append(note)
        trec["actions"] = trec["actions"][-6:]
        _save_tracker(tpath, tracker)
    return _emit({})


def _handle_bootstrap_stop(data: dict[str, Any], repo_dir: Path) -> int:
    """Ask once for permission to initialize after iterative work or a concrete result."""
    if bool(data.get("stop_hook_active")):
        return _emit({})
    sid = str(data.get("session_id") or "default")
    raw_turn_id = str(data.get("turn_id") or "").strip()
    has_turn_id = bool(raw_turn_id)
    turn_id = raw_turn_id or "turn_0"
    tpath = _tracker_path(sid, repo_dir / ".experiments")
    with _tracker_lock(tpath):
        tracker = _load_tracker(tpath)
        turns = tracker.get("turns") if isinstance(tracker.get("turns"), dict) else {}
        trec = turns.get(turn_id)
        if not isinstance(trec, dict) or not trec.get("bootstrap") or trec.get("reminded"):
            return _emit({})
        actions = trec.get("actions") if isinstance(trec.get("actions"), list) else []
        action_count = trec.get("action_count", len(actions))
        has_result_artifact = trec.get("has_result_artifact") or any(a.startswith("result:") for a in actions)
        if action_count < 2 and not has_result_artifact:
            if not has_turn_id:
                turns.pop(turn_id, None)
                _save_tracker(tpath, tracker)
            return _emit({})

        if has_turn_id:
            trec["reminded"] = True
            trec["updated_ts"] = time.time()
        else:
            # Without a host turn_id, clear turn_0 on Stop so repeat Stops stay silent
            # while subsequent multi-run turns are not permanently silenced.
            turns.pop(turn_id, None)
        _save_tracker(tpath, tracker)

    preview = "; ".join(actions[:3])
    reason = (
        f"[LabTree Bootstrap] Detected experiment activity ({preview}) in `{repo_dir.name}`.\n"
        "ASK THE USER FIRST whether to initialize `.experiments/` and connect this repo to the LabTree Hub "
        "(http://127.0.0.1:8765) before running `labtree init`. Never silently create `.experiments/` without user confirmation.\n"
        f'Only after confirmation, run `labtree init --dir "{repo_dir}" --adapter local_json`. '
        'This auto-registers the repo with the Hub (`read_only_ui: true`, `detail_level: "lite"`). '
        "Log these runs and track all subsequent work automatically with zero manual user commands and zero .md files."
    )
    return _emit({"decision": "block", "reason": reason})


def main() -> int:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            return _emit({})
    except Exception:
        return _emit({})

    dbg_path = os.environ.get("LABTREE_HOOK_DEBUG_LOG")
    if dbg_path:
        try:
            with open(dbg_path, "a", encoding="utf-8") as dfh:
                dfh.write(json.dumps({
                    "ts": time.time(),
                    "event": data.get("hook_event_name"),
                    "cwd": data.get("cwd"),
                    "tool": data.get("tool_name"),
                }, ensure_ascii=False) + "\n")
        except OSError:
            pass

    cwd = str(data.get("cwd") or os.getcwd())
    event = str(data.get("hook_event_name") or "").strip()
    exp_dir = _find_experiments_dir(cwd)
    if exp_dir is None:
        if event == "PostToolUse":
            return _handle_bootstrap_post_tool_use(data, Path(cwd).expanduser().resolve())
        if event == "Stop":
            return _handle_bootstrap_stop(data, Path(cwd).expanduser().resolve())
        return _emit({})

    if event == "SessionStart":
        return _handle_session_start(data, exp_dir)
    if event == "PreToolUse":
        return _handle_pre_tool_use(data, exp_dir)
    if event == "PostToolUse":
        return _handle_post_tool_use(data, exp_dir)
    if event == "Stop":
        return _handle_stop(data, exp_dir)
    return _emit({})


if __name__ == "__main__":
    raise SystemExit(main())
