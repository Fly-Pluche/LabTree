"""Safe, idempotent setup helpers for Codex hooks, Claude Code hooks, and MCP client configs."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
from pathlib import Path
from typing import Any

HOOK_INSTALL_NAME = "labtree_writepath_hook.py"


def _source_hook_path() -> Path:
    return Path(__file__).resolve().parent / "writepath_hook.py"


def _has_labtree_hook(entries: list[Any], command_str: str) -> bool:
    for group in entries:
        if not isinstance(group, dict):
            continue
        for item in group.get("hooks") or []:
            if not isinstance(item, dict):
                continue
            cmd = str(item.get("command") or "")
            if HOOK_INSTALL_NAME in cmd or "writepath_hook.py" in cmd or cmd == command_str:
                return True
    return False


def _install_hook_into_config(
    *,
    hooks_dir: Path,
    config_json_path: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    src_script = _source_hook_path()
    if not src_script.is_file():
        raise FileNotFoundError(f"Bundled hook script not found: {src_script}")

    dest_script = hooks_dir / HOOK_INSTALL_NAME
    command_str = f"python3 {shlex.quote(str(dest_script))}"

    existing: dict[str, Any] = {}
    if config_json_path.is_file():
        loaded = json.loads(config_json_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError(f"{config_json_path} must be a JSON object")
        existing = loaded

    hooks_map = existing.setdefault("hooks", {})
    if not isinstance(hooks_map, dict):
        raise ValueError(f"{config_json_path}['hooks'] must be a JSON object")

    desired = {
        "SessionStart": {
            "matcher": "startup|resume",
            "hooks": [{"type": "command", "command": command_str, "timeout": 5}],
        },
        "PreToolUse": {
            "matcher": ".*",
            "hooks": [{"type": "command", "command": command_str, "timeout": 5}],
        },
        "PostToolUse": {
            "matcher": ".*",
            "hooks": [{"type": "command", "command": command_str, "timeout": 5}],
        },
        "Stop": {
            "hooks": [{"type": "command", "command": command_str, "timeout": 5}],
        },
    }

    added_events: list[str] = []
    for ev_name, block in desired.items():
        cur_list = hooks_map.setdefault(ev_name, [])
        if not isinstance(cur_list, list):
            raise ValueError(f"{config_json_path}['hooks'][{ev_name!r}] must be a list")
        if not _has_labtree_hook(cur_list, command_str):
            cur_list.append(block)
            added_events.append(ev_name)

    if not dry_run:
        hooks_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_script, dest_script)
        mode = dest_script.stat().st_mode
        dest_script.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        config_json_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = config_json_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, config_json_path)

    return {
        "ok": True,
        "dry_run": dry_run,
        "hook_script": str(dest_script),
        "config_file": str(config_json_path),
        "added_events": added_events,
    }


def setup_codex(codex_home: Path | None = None, *, dry_run: bool = False) -> dict[str, Any]:
    """Install the LabTree write-path hook into ~/.codex/hooks/ and ~/.codex/hooks.json."""
    home = (codex_home or (Path.home() / ".codex")).expanduser().resolve()
    res = _install_hook_into_config(
        hooks_dir=home / "hooks",
        config_json_path=home / "hooks.json",
        dry_run=dry_run,
    )
    res["hooks_json"] = res["config_file"]
    res["target"] = "codex"
    res["next_step"] = "Open interactive Codex and run `/hooks` once to trust and enable the hooks."
    return res


def setup_claude_code(claude_home: Path | None = None, *, dry_run: bool = False) -> dict[str, Any]:
    """Install the LabTree write-path hook into ~/.claude/hooks/ and ~/.claude/settings.json."""
    home = (claude_home or (Path.home() / ".claude")).expanduser().resolve()
    res = _install_hook_into_config(
        hooks_dir=home / "hooks",
        config_json_path=home / "settings.json",
        dry_run=dry_run,
    )
    res["target"] = "claude-code"
    res["next_step"] = "Restart Claude Code or open `/hooks` to verify the SessionStart / PreToolUse / PostToolUse / Stop hooks."
    return res


def mcp_config_snippets(data_dir: Path | None = None) -> dict[str, Any]:
    """Return copy-paste MCP client configuration snippets for Codex, Claude Code, Cursor, and generic MCP hosts."""
    args = ["mcp"]
    if data_dir is not None:
        args.extend(["--dir", str(data_dir)])
    json_entry = {"mcpServers": {"labtree": {"command": "labtree", "args": args}}}
    toml_snippet = (
        "[mcp_servers.labtree]\n"
        'command = "labtree"\n'
        f"args = {json.dumps(args)}\n"
    )
    return {
        "ok": True,
        "command": "labtree",
        "args": args,
        "codex_toml": toml_snippet,
        "mcp_json": json_entry,
    }
