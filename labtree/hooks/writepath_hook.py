#!/usr/bin/env python3
"""Ultra-lightweight lifecycle hook closing the LabTree Research Memory write path.

Compatible with Codex (`~/.codex/hooks.json`) and Claude Code (`~/.claude/settings.json`).

Invariants:
- Zero business repository pollution (ephemeral tracker lives under `<tempdir>/labtree-hook-<uid>/`, mode 0700).
- Zero external dependencies (Python 3 stdlib only, <30 ms typical runtime).
- Zero-noise on non-LabTree repos (exits 0 with `{}` immediately when no `.experiments/state.json` exists).
- Strictly read-only against repos and remote hosts (never writes repo files, never runs SSH).
- Memory Defense: scrubs API keys, tokens, and URL credentials from captured action snippets.
- Anti-loop protected on Stop: checks both `stop_hook_active` and per-(session, turn) reminder latch.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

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

LABTREE_SYNC_CMD_RE = re.compile(
    r"\blabtree\s+(?:branch|node|log|import|session|pull|refresh|retain|belief)\b"
    r"|/api/(?:branch|node|run|session|refresh|retain|belief)\b",
    re.IGNORECASE,
)

MCP_SYNC_TOOL_RE = re.compile(
    r"(?:^|__)labtree_(?:branch|run|claim|event|sync|"
    r"retain|belief_upsert|belief_delete|branch_create|branch_update|"
    r"branch_add_finding|node_adopt|session_claim|session_handoff|pull)$",
    re.IGNORECASE,
)

READONLY_CMD_PREFIX_RE = re.compile(
    r"^\s*(?:ls|ll|cat|head|tail|grep|rg|find|git\s+(?:status|log|diff|show|branch)|wc|stat|file|pwd|echo|date|df|du)\b"
)
SHELL_CHAIN_OR_REDIRECT_RE = re.compile(r"(?:&&|\|\||;|>>?|\|)")

# Fallback inline secret redaction when run outside an installed labtree environment.
_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-(?:proj-|ant-api\d*-|live-|test-)?[A-Za-z0-9_-]{20,}\b"), "[REDACTED:API_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED:GITHUB_TOKEN]"),
    (re.compile(r"\b(?:AIzaSy[A-Za-z0-9_-]{28,}|hf_[A-Za-z0-9]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16})\b"), "[REDACTED:TOKEN]"),
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{16,}"), r"\1 [REDACTED:TOKEN]"),
    (
        re.compile(r"((?:https?|postgres(?:ql)?|mysql|redis)://[^/\s:@]+:)([^@\s/]+)(@)"),
        r"\1[REDACTED:PASSWORD]\3",
    ),
    (
        re.compile(
            r"(?i)(\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|password|passwd|wandb[_-]?api[_-]?key)\b\s*[:=]\s*['\"]?)"
            r"(?!\[REDACTED)([A-Za-z0-9._~+/=@-]{8,})(['\"]?)"
        ),
        r"\1[REDACTED:SECRET]\3",
    ),
)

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
    try:
        from labtree.redact import redact_text  # type: ignore[import-not-found]
        redacted, _ = redact_text(text)
        return redacted
    except Exception:
        out = text
        for pat, repl in _REDACT_PATTERNS:
            out = pat.sub(repl, out)
        return out


def _is_pure_readonly_cmd(cmd: str) -> bool:
    return bool(READONLY_CMD_PREFIX_RE.match(cmd)) and not bool(SHELL_CHAIN_OR_REDIRECT_RE.search(cmd))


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
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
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

    short_sid = f"Agent:{session_id[:8]}" if session_id else "Agent:session"
    lines = [
        f"[LabTree Research Memory · {proj}] rev={rev} live={live.get('fetched_at') or 'none'}",
        f"P0: {p0}",
    ]
    if ns.get("latest_pivot"):
        lines.append(f"Latest Pivot: {str(ns['latest_pivot'])[:160]}")
    if beliefs:
        lines.append("Beliefs:")
        for bel in beliefs[:3]:
            if isinstance(bel, dict):
                lines.append(
                    f"- {bel.get('id')} [{bel.get('status')}|proof={bel.get('proof_count', 0)}] {str(bel.get('claim') or '')[:100]}"
                )
    if grave_nodes:
        g_ids = ", ".join(str(n.get("id")) for n in grave_nodes[:4])
        lines.append(f"Graveyard (DO NOT cite as valid): {g_ids}")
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
    return text[:1580] + ("..." if len(text) > 1580 else "")


def _extract_command_text(tool_input: Any) -> str:
    if isinstance(tool_input, str):
        return tool_input
    if isinstance(tool_input, dict):
        for k in ("command", "cmd", "CommandLine", "script", "input"):
            val = tool_input.get(k)
            if isinstance(val, str) and val.strip():
                return val
    return ""


def _extract_paths_from_tool_input(tool_input: Any) -> list[str]:
    paths: list[str] = []
    if isinstance(tool_input, dict):
        for k in ("file_path", "path", "Path", "target_file", "TargetFile"):
            v = tool_input.get(k)
            if isinstance(v, str) and v.strip():
                paths.append(v.strip())
        for k in ("patch", "input", "raw_input", "diff"):
            txt = tool_input.get(k)
            if isinstance(txt, str):
                for m in re.finditer(r"\*\*\*\s+(?:Update|Add|Delete)\s+File:\s+([^\r\n]+)", txt):
                    paths.append(m.group(1).strip())
    elif isinstance(tool_input, str):
        for m in re.finditer(r"\*\*\*\s+(?:Update|Add|Delete)\s+File:\s+([^\r\n]+)", tool_input):
            paths.append(m.group(1).strip())
    return paths


def _emit(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def _handle_session_start(data: dict[str, Any], exp_dir: Path) -> int:
    sid = str(data.get("session_id") or "")
    brief = _build_compact_brief(exp_dir, sid)
    return _emit({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": brief,
        }
    })


def _handle_post_tool_use(data: dict[str, Any], exp_dir: Path) -> int:
    sid = str(data.get("session_id") or "default")
    turn_id = str(data.get("turn_id") or "turn_0")
    tool_name = str(data.get("tool_name") or "").strip()
    tool_low = tool_name.lower()
    tool_input = data.get("tool_input")

    tpath = _tracker_path(sid, exp_dir)
    tracker = _load_tracker(tpath)
    turns = tracker.setdefault("turns", {})
    state_obj = _read_json_safe(exp_dir / "state.json") or {}
    cur_rev = int(state_obj.get("rev") or 1)

    trec = turns.setdefault(turn_id, {
        "start_rev": cur_rev,
        "synced": False,
        "reminded": False,
        "actions": [],
        "updated_ts": time.time(),
    })
    trec["updated_ts"] = time.time()

    if cur_rev > int(trec.get("start_rev") or cur_rev):
        trec["synced"] = True

    changed = False
    if MCP_SYNC_TOOL_RE.search(tool_low):
        trec["synced"] = True
        changed = True
    elif tool_low in SHELL_TOOLS or "bash" in tool_low or "shell" in tool_low or "exec" in tool_low:
        cmd = _extract_command_text(tool_input)
        if cmd:
            if LABTREE_SYNC_CMD_RE.search(cmd):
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
    # Hard anti-loop guard #1: host sets stop_hook_active=True on continuation after a Stop block.
    if bool(data.get("stop_hook_active")):
        return _emit({})

    sid = str(data.get("session_id") or "default")
    turn_id = str(data.get("turn_id") or "turn_0")
    tpath = _tracker_path(sid, exp_dir)
    tracker = _load_tracker(tpath)
    turns = tracker.get("turns") if isinstance(tracker.get("turns"), dict) else {}
    trec = turns.get(turn_id)
    if not isinstance(trec, dict):
        return _emit({})

    # Hard anti-loop guard #2: remind at most once per (session_id, turn_id).
    if trec.get("reminded") or trec.get("synced"):
        return _emit({})

    actions = trec.get("actions") if isinstance(trec.get("actions"), list) else []
    if not actions:
        return _emit({})

    # Check if state.json rev advanced out-of-band (e.g., via UI or another command).
    state_obj = _read_json_safe(exp_dir / "state.json") or {}
    cur_rev = int(state_obj.get("rev") or 1)
    if cur_rev > int(trec.get("start_rev") or cur_rev):
        trec["synced"] = True
        _save_tracker(tpath, tracker)
        return _emit({})

    last_msg = str(data.get("last_assistant_message") or "")
    if re.search(r"labtree\s+(?:branch|node|log|import|session|pull|retain|belief)\b", last_msg):
        return _emit({})

    trec["reminded"] = True
    trec["updated_ts"] = time.time()
    _save_tracker(tpath, tracker)

    short_sid = f"Agent:{sid[:8]}" if sid and sid != "default" else "Agent:session"
    actions_preview = "; ".join(actions[:3])
    reason = (
        f"[LabTree Write-Path Reminder] Detected experiment activity ({actions_preview}), "
        f"not yet synced to `{exp_dir.parent.name}/.experiments/state.json` (rev={cur_rev}).\n"
        f"If this turn produced a new run, branch, pivot, or finding, sync without creating .md files:\n"
        f"- Log run: `labtree log <run_id> --branch <bid> -m key=val --session-id {short_sid}`\n"
        f"- Retain action/observation: `labtree retain \"...\" --kind action --branch-id <bid> --session-id {short_sid}`\n"
        f"- Append finding: `labtree branch add-finding --id <bid> --finding \"...\" --session-id {short_sid} --expected-rev {cur_rev}`\n"
        f"- Or call LabTree MCP tools (`labtree_run` / `labtree_event` / `labtree_branch`). "
        f"If this was only a scratch check with nothing worth persisting, reply briefly to finish (will not block again)."
    )
    return _emit({
        "decision": "block",
        "reason": reason,
    })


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
    exp_dir = _find_experiments_dir(cwd)
    if exp_dir is None:
        return _emit({})

    event = str(data.get("hook_event_name") or "").strip()
    if event == "SessionStart":
        return _handle_session_start(data, exp_dir)
    if event == "PostToolUse":
        return _handle_post_tool_use(data, exp_dir)
    if event == "Stop":
        return _handle_stop(data, exp_dir)
    return _emit({})


if __name__ == "__main__":
    raise SystemExit(main())
