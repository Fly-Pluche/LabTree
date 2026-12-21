#!/usr/bin/env python3
"""Safe, idempotent installer for the LabTree Research Memory Codex Hook.

Copies `labtree_writepath_hook.py` into `<codex_home>/hooks/` and merges the
SessionStart / PreToolUse / PostToolUse / Stop entries into `<codex_home>/hooks.json` without
clobbering any existing user hooks. Never touches `.hook-trust` — approve hooks
cleanly inside interactive Codex via `/hooks`.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import stat
from pathlib import Path
from typing import Any

HOOK_FILENAME = "labtree_writepath_hook.py"


def _has_labtree_hook(entries: list[Any], command_str: str) -> bool:
    for group in entries:
        if not isinstance(group, dict):
            continue
        for item in group.get("hooks") or []:
            if not isinstance(item, dict):
                continue
            cmd = str(item.get("command") or "")
            if HOOK_FILENAME in cmd or "writepath_hook.py" in cmd or cmd == command_str:
                return True
    return False


def install_codex_hook(codex_home: Path, *, dry_run: bool = False) -> dict[str, Any]:
    src_script = Path(__file__).resolve().parent / HOOK_FILENAME
    if not src_script.is_file():
        raise FileNotFoundError(f"Hook script not found next to installer: {src_script}")

    codex_home = codex_home.expanduser().resolve()
    hooks_dir = codex_home / "hooks"
    dest_script = hooks_dir / HOOK_FILENAME
    hooks_json_path = codex_home / "hooks.json"
    command_str = f"python3 {shlex.quote(str(dest_script))}"

    existing: dict[str, Any] = {}
    if hooks_json_path.is_file():
        loaded = json.loads(hooks_json_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError(f"{hooks_json_path} must be a JSON object")
        existing = loaded

    hooks_map = existing.setdefault("hooks", {})
    if not isinstance(hooks_map, dict):
        raise ValueError(f"{hooks_json_path}['hooks'] must be a JSON object")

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
            raise ValueError(f"{hooks_json_path}['hooks'][{ev_name!r}] must be a list")
        if not _has_labtree_hook(cur_list, command_str):
            cur_list.append(block)
            added_events.append(ev_name)

    if not dry_run:
        hooks_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_script, dest_script)
        mode = dest_script.stat().st_mode
        dest_script.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        tmp_path = hooks_json_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, hooks_json_path)

    return {
        "ok": True,
        "dry_run": dry_run,
        "hook_script": str(dest_script),
        "hooks_json": str(hooks_json_path),
        "config_file": str(hooks_json_path),
        "added_events": added_events,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install the LabTree Research Memory Codex lifecycle hook.")
    parser.add_argument(
        "--codex-home",
        type=Path,
        default=Path.home() / ".codex",
        help="Codex config directory (default: ~/.codex)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing files")
    args = parser.parse_args(argv)

    res = install_codex_hook(args.codex_home, dry_run=args.dry_run)
    prefix = "[dry-run]" if args.dry_run else "[ok]"
    print(f"{prefix} Hook script : {res['hook_script']}")
    print(f"{prefix} hooks.json  : {res['hooks_json']}")
    if res["added_events"]:
        print(f"{prefix} Registered  : {', '.join(res['added_events'])}")
    else:
        print(f"{prefix} Registered  : already present (updated script in place)")
    print("Next step: open interactive Codex and run `/hooks` once to trust and enable the hooks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
