#!/usr/bin/env python3
"""Read-only workspace triage scanner for onboarding chaotic experiment repos into LabTree.

Strictly read-only: never writes files, never executes repo code, never touches remote SSH hosts.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SKIP_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
})

SSH_HINT_RE = re.compile(r"\bssh\s+(?:-[a-zA-Z0-9]+\s+\S+\s+)*([A-Za-z0-9._@-]{1,40})\b")
RESULT_FILENAMES = frozenset({"summary.json", "metrics.json", "results.json", "eval_summary.json", "score.json"})
SCRIPT_EXTS = frozenset({".sh", ".py", ".yaml", ".yml", ".toml"})
REPORT_EXTS = frozenset({".md", ".rst", ".txt"})


def _read_json_preview(path: Path) -> tuple[list[str], dict[str, Any]]:
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return [], {}
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError):
        return [], {}
    if not isinstance(obj, dict):
        return [], {}
    metrics_dict = obj.get("metrics") if isinstance(obj.get("metrics"), dict) else obj
    num_keys = [
        k for k, v in metrics_dict.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    ][:12]
    preview = {
        k: obj[k]
        for k in ("id", "title", "status", "model", "passed", "total", "completed")
        if k in obj
    }
    return num_keys, preview


def _scan_external_ledger(repo: Path) -> dict[str, Any]:
    ledger_file = repo / ".experiment-ledger" / "events.jsonl"
    if not ledger_file.is_file():
        return {"exists": False, "path": None, "event_count": 0, "recent_summaries": []}
    lines: list[str] = []
    try:
        lines = [ln.strip() for ln in ledger_file.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    except OSError:
        pass
    recent: list[dict[str, str]] = []
    for raw in lines[-8:]:
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict):
            recent.append({
                "id": str(ev.get("id") or ""),
                "kind": str(ev.get("kind") or ""),
                "summary": str(ev.get("summary") or "")[:140],
                "at": str(ev.get("at") or ev.get("recorded_at") or ""),
            })
    return {
        "exists": True,
        "path": str(ledger_file),
        "event_count": len(lines),
        "recent_summaries": recent,
    }


def scan_repo(repo_path: Path, *, max_depth: int = 4, max_items: int = 25) -> dict[str, Any]:
    repo = repo_path.resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo}")

    exp_dir = repo / ".experiments"
    existing_labtree = {
        "has_dir": exp_dir.is_dir(),
        "has_project_json": (exp_dir / "project.json").is_file(),
        "has_state_json": (exp_dir / "state.json").is_file(),
        "data_dir": str(exp_dir),
    }

    result_files: list[dict[str, Any]] = []
    runs_dirs: dict[str, int] = {}
    detected_metric_keys: dict[str, int] = {}
    exp_scripts: list[str] = []
    reports: list[str] = []
    ssh_hosts: set[str] = set()

    root_depth = len(repo.parts)
    for cur_root, dirs, files in os.walk(repo):
        cur_path = Path(cur_root)
        rel_depth = len(cur_path.parts) - root_depth
        dirs[:] = sorted(
            d for d in dirs
            if d not in SKIP_DIRS and not (d == ".experiments") and not d.startswith(".git")
        )
        if rel_depth >= max_depth:
            dirs[:] = []

        rel_dir = "." if cur_path == repo else str(cur_path.relative_to(repo))
        low_dir = rel_dir.lower()

        for fname in sorted(files):
            fpath = cur_path / fname
            rel_file = str(fpath.relative_to(repo))
            low_name = fname.lower()

            if low_name in RESULT_FILENAMES or (low_name.endswith(".json") and any(tok in low_name for tok in ("summary", "result", "metric", "score", "eval"))):
                if len(result_files) < max_items:
                    num_keys, preview = _read_json_preview(fpath)
                    for k in num_keys:
                        detected_metric_keys[k] = detected_metric_keys.get(k, 0) + 1
                    parent_bucket = str(cur_path.parent.relative_to(repo)) if cur_path != repo and cur_path.parent != repo else rel_dir
                    runs_dirs[parent_bucket] = runs_dirs.get(parent_bucket, 0) + 1
                    result_files.append({
                        "path": rel_file,
                        "numeric_keys": num_keys,
                        "preview": preview,
                    })

            elif fpath.suffix.lower() in REPORT_EXTS and (
                any(tok in low_dir for tok in ("report", "exp", "doc", "eval", "bench", "note"))
                or any(tok in low_name for tok in ("report", "exp", "eval", "result", "plan", "summary"))
            ):
                if len(reports) < max_items:
                    reports.append(rel_file)

            elif fpath.suffix.lower() in SCRIPT_EXTS and (
                any(tok in low_dir for tok in ("exp", "script", "eval", "bench", "train", "rl", "run"))
                or any(tok in low_name for tok in ("exp", "eval", "train", "run", "bench", "queue", "launch", "sweep"))
            ):
                if len(exp_scripts) < max_items:
                    exp_scripts.append(rel_file)
                if fpath.suffix.lower() == ".sh" and fpath.stat().st_size < 65536:
                    try:
                        txt = fpath.read_text(encoding="utf-8", errors="ignore")
                        for m in SSH_HINT_RE.finditer(txt):
                            host = m.group(1)
                            if not host.startswith("-") and host not in ("python", "python3", "bash", "sh"):
                                ssh_hosts.add(host)
                    except OSError:
                        pass

    sorted_runs_dirs = sorted(runs_dirs.items(), key=lambda kv: (-kv[1], kv[0]))
    sorted_metrics = sorted(detected_metric_keys.items(), key=lambda kv: (-kv[1], kv[0]))

    suggested_adapter = "local_json" if sorted_runs_dirs else ("ssh_readonly" if ssh_hosts else "generic")
    suggested_cmd = f"labtree init --dir {repo} --project {repo.name} --adapter {suggested_adapter}"
    if suggested_adapter == "local_json" and sorted_runs_dirs:
        top_runs = sorted_runs_dirs[0][0]
        if top_runs != ".":
            suggested_cmd += f" --runs-dir ../{top_runs}"
    elif suggested_adapter == "ssh_readonly" and ssh_hosts:
        suggested_cmd += f" --ssh-host {sorted(ssh_hosts)[0]}"

    return {
        "repo": str(repo),
        "project_guess": repo.name,
        "existing_labtree": existing_labtree,
        "external_ledger": _scan_external_ledger(repo),
        "candidate_runs_dirs": [{"dir": d, "result_file_count": c} for d, c in sorted_runs_dirs[:8]],
        "detected_numeric_metric_keys": [{"key": k, "occurrences": c} for k, c in sorted_metrics[:12]],
        "sample_result_files": result_files[:12],
        "candidate_scripts": exp_scripts[:15],
        "candidate_reports": reports[:15],
        "detected_ssh_hosts": sorted(ssh_hosts)[:8],
        "suggested_adapter": suggested_adapter,
        "suggested_init_cmd": suggested_cmd,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only triage scanner to help onboard any messy experiment repo into LabTree."
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target repository root (default: cwd)")
    parser.add_argument("--max-depth", type=int, default=4, help="Directory traversal depth limit (default: 4)")
    parser.add_argument("--max-items", type=int, default=25, help="Max items per category (default: 25)")
    args = parser.parse_args(argv)

    try:
        report = scan_repo(args.repo, max_depth=args.max_depth, max_items=args.max_items)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
