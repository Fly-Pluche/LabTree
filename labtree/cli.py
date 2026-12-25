"""LabTree CLI — Zero-dependency visual experiment branch tree & multi-agent research cockpit."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .adapter import BUILTIN_ADAPTERS
from .handoff_audit import paired_diff_from_payload
from .hooks.setup import mcp_config_snippets, setup_claude_code, setup_codex
from .importers import import_runs
from .init import _init_project, _run_demo, _serve_and_optionally_open
from .mcp_server import run_mcp_stdio
from .memory_renderers import render_brief_from_state
from .paths import resolve_data_dir
from .registry import list_projects, register_project, unregister_project
from .scan import scan_repo
from .schema import (
    BELIEF_EVIDENCE_KINDS,
    BELIEF_STATUSES,
    BRANCH_PRIORITY_VALUES,
    BRANCH_STATUSES,
    DIRECTIVE_KINDS,
    DIRECTIVE_STATUSES,
    DIRECTIVE_TARGET_KINDS,
    MEMORY_EVENT_KINDS,
    NODE_STATUSES,
    PRIORITY_VALUES,
    SESSION_HARNESSES,
    VIEW_KINDS,
)
from .sdk import detect_git_fingerprint
from .server import DEFAULT_HOST, DEFAULT_PORT
from .store import (
    CockpitStore,
    ConflictError,
    NotFoundError,
    RefreshBusyError,
    ValidationError,
)


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _parse_bool(val: str) -> bool:
    low = val.strip().lower()
    if low in ("1", "true", "yes", "y", "on"):
        return True
    if low in ("0", "false", "no", "n", "off"):
        return False
    raise argparse.ArgumentTypeError(f"Cannot parse boolean value: {val!r}")


def _coerce_cli_value(raw: str) -> Any:
    s = raw.strip()
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if s.lower() in ("null", "none"):
        return None
    if re.fullmatch(r"[+-]?\d+", s):
        return int(s)
    try:
        return float(s)
    except ValueError:
        return s


def _parse_kv_pairs(pairs: list[str] | None, *, flag_name: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in pairs or []:
        if "=" not in item:
            raise ValidationError(f"{flag_name} expects key=value, got: {item!r}")
        k, v = item.split("=", 1)
        k = k.strip()
        if not k:
            raise ValidationError(f"{flag_name} key cannot be empty: {item!r}")
        out[k] = _coerce_cli_value(v)
    return out


def _load_json_file_or_stdin(path_str: str, *, flag_name: str = "--from-file") -> dict[str, Any]:
    if path_str == "-":
        raw = sys.stdin.read()
    else:
        p = Path(path_str).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"{flag_name} file not found: {path_str}")
        raw = p.read_text(encoding="utf-8")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid JSON in {flag_name}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValidationError(f"{flag_name} must contain a JSON object")
    return parsed


def _parse_json_flag(raw: str, *, flag_name: str) -> Any:
    text = raw
    if raw == "-":
        text = sys.stdin.read()
    elif raw.startswith("@") and len(raw) > 1:
        p = Path(raw[1:]).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"{flag_name} file not found: {raw[1:]}")
        text = p.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid JSON for {flag_name}: {exc}") from exc


def _add_report_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--report", dest="reports", action="append", default=None,
                        help="Repo-relative report path or Title=path (repeatable)")
    parser.add_argument("--reports-json", default=None, help="Report list, object or string (JSON or @file)")


def _collect_reports_arg(args: argparse.Namespace, existing: Any = None) -> list[Any] | None:
    raw = getattr(args, "reports_json", None)
    flags = getattr(args, "reports", None)
    if raw is None and flags is None:
        return None
    reports = []
    if raw is not None:
        parsed = _parse_json_flag(raw, flag_name="--reports-json")
        if not isinstance(parsed, (list, dict, str)):
            raise ValidationError("--reports-json must be a JSON array, object or string")
        reports.extend(parsed if isinstance(parsed, list) else [parsed])
    elif existing is not None:
        reports.extend(existing if isinstance(existing, list) else [existing])
    reports.extend(flags or [])
    return reports


def _apply_report_args(args: argparse.Namespace, body: dict[str, Any]) -> None:
    reports = _collect_reports_arg(args, body.get("reports"))
    if reports is not None:
        body["reports"] = reports


def _emit_warnings(res: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        return
    for w in res.get("warnings") or []:
        if isinstance(w, str) and w.strip():
            print(f"[warn] {w}", file=sys.stderr)


def _handle_setup(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    did_any = False
    outputs: dict[str, Any] = {"ok": True}

    if args.codex:
        did_any = True
        res = setup_codex(args.codex_home, dry_run=args.dry_run)
        outputs["codex"] = res
        if not as_json:
            prefix = "[dry-run]" if args.dry_run else "[ok]"
            print(f"{prefix} Codex hook script : {res['hook_script']}")
            print(f"{prefix} Codex hooks.json  : {res['config_file']}")
            ev = ", ".join(res["added_events"]) if res["added_events"] else "already present (script updated)"
            print(f"{prefix} Events            : {ev}")
            print(f"     {res['next_step']}")

    if args.claude_code:
        did_any = True
        res = setup_claude_code(args.claude_home, dry_run=args.dry_run)
        outputs["claude_code"] = res
        if not as_json:
            prefix = "[dry-run]" if args.dry_run else "[ok]"
            print(f"{prefix} Claude Code hook  : {res['hook_script']}")
            print(f"{prefix} settings.json     : {res['config_file']}")
            ev = ", ".join(res["added_events"]) if res["added_events"] else "already present (script updated)"
            print(f"{prefix} Events            : {ev}")
            print(f"     {res['next_step']}")

    if args.mcp or not did_any:
        snip = mcp_config_snippets(args.dir)
        outputs["mcp"] = snip
        if not as_json:
            print("# Codex (~/.codex/config.toml):")
            print(snip["codex_toml"].rstrip())
            print("\n# Claude Code / Cursor / Antigravity MCP JSON:")
            print(json.dumps(snip["mcp_json"], indent=2))
            if not did_any:
                print("\nTip: pass --codex or --claude-code to install lifecycle hooks automatically.")

    if as_json:
        _print_json(outputs)
    return 0


def build_parser() -> argparse.ArgumentParser:
    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument(
        "--dir",
        dest="sub_dir",
        type=Path,
        default=argparse.SUPPRESS,
        help="Cockpit data dir or repo root (auto-detects .experiments/ if omitted)",
    )
    sub_common.add_argument(
        "--json",
        dest="sub_json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit machine-readable JSON",
    )

    dir_only_common = argparse.ArgumentParser(add_help=False)
    dir_only_common.add_argument(
        "--dir",
        dest="sub_dir",
        type=Path,
        default=argparse.SUPPRESS,
        help="Cockpit data dir or repo root (auto-detects .experiments/ if omitted)",
    )

    json_only_common = argparse.ArgumentParser(add_help=False)
    json_only_common.add_argument(
        "--json",
        dest="sub_json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit machine-readable JSON",
    )

    parser = argparse.ArgumentParser(
        prog="labtree",
        description="LabTree — Zero-dependency visual experiment branch tree & multi-agent research cockpit",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"labtree {__version__}",
    )
    parser.add_argument(
        "--dir",
        dest="root_dir",
        type=Path,
        default=None,
        help="Cockpit data dir or repo root (auto-detects .experiments/ if omitted)",
    )
    parser.add_argument(
        "--json",
        dest="root_json",
        action="store_true",
        default=False,
        help="Emit machine-readable JSON",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    projects = sub.add_parser("projects", parents=[sub_common], help="Manage the local Hub project registry")
    project_sub = projects.add_subparsers(dest="projects_cmd", required=True)
    project_list = project_sub.add_parser("list", parents=[json_only_common], help="List registered projects")
    project_list.add_argument("--include-missing", "--all", action="store_true", help="Include missing directories")
    register = project_sub.add_parser("register", parents=[sub_common], help="Register a repo or data directory")
    register.add_argument("path", nargs="?", type=Path)
    register.add_argument("--slug", help="Preferred Hub URL slug")
    register.add_argument("--project", help="Project name")
    register.add_argument("--title", help="Cockpit title")
    unregister = project_sub.add_parser("unregister", parents=[json_only_common], help="Remove a registry entry")
    unregister.add_argument("target", help="Slug, repo root or data directory")

    # init
    p_init = sub.add_parser("init", parents=[sub_common], help="Initialize a new .experiments/ cockpit (zero .md files)")
    p_init.add_argument("--project", default=None, help="Short project name")
    p_init.add_argument("--title", default=None, help="Cockpit title shown in UI topbar")
    p_init.add_argument("--detail-level", default="lite", choices=("full", "lite"),
                        help="Doctor completeness checks (lite checks run links only)")
    p_init.add_argument(
        "--adapter",
        default="local_json",
        choices=sorted(BUILTIN_ADAPTERS.keys()),
        help="Built-in adapter (default: local_json)",
    )
    p_init.add_argument("--metric-kind", default=None, choices=("ratio", "scalar"), help="Primary metric kind (ratio or scalar; auto-scalar if --metric-key is set)")
    p_init.add_argument("--metric-key", default=None, help="Primary scalar metric key (e.g. val_loss, accuracy, f1)")
    p_init.add_argument("--metric-label", default=None, help="Primary metric display label")
    p_init.add_argument("--unit", default="", help="Optional display unit suffix (e.g. 'ms', '%%')")
    p_init.add_argument("--lower-is-better", action="store_true", help="Mark lower metric values as better (e.g. loss, latency)")
    p_init.add_argument("--ui-lang", default="en", choices=("en", "zh"), help="Default UI language (en or zh, default: en)")
    p_init.add_argument("--numerator-key", default="passed", help="[ratio] Primary metric numerator key")
    p_init.add_argument("--denominator-key", default="total", help="[ratio] Primary metric denominator key")
    p_init.add_argument("--small-sample-threshold", type=int, default=20, help="Small-sample warning threshold")
    p_init.add_argument("--question", default=None, help="Initial P0 research question")
    p_init.add_argument("--runs-dir", default=None, help="[local_json] Directory of run summaries (default: ../runs)")
    p_init.add_argument("--summary-glob", default=None, help="[local_json] Glob for run summaries (default: */summary.json)")
    p_init.add_argument("--ssh-host", default=None, help="[ssh_readonly] SSH host or ~/.ssh/config alias")
    p_init.add_argument("--remote-runs-dir", default=None, help="[ssh_readonly] Remote directory with run summaries")
    p_init.add_argument("--remote-queues-dir", default=None, help="[ssh_readonly] Remote directory with queue-status.json")
    p_init.add_argument("--in-place", action="store_true", help="Write directly into --dir without appending .experiments/")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing project.json/state.json")

    # open (no --json)
    p_open = sub.add_parser("open", parents=[dir_only_common], help="Start the local visual cockpit server")
    p_open.add_argument("--hub", action=argparse.BooleanOptionalAction, default=True,
                        help="Enable the multi-project Hub (default: enabled)")
    p_open.add_argument("--host", default=DEFAULT_HOST, help="Loopback bind host (127.0.0.1 or localhost)")
    p_open.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port to bind (default: {DEFAULT_PORT})")
    p_open.add_argument("--no-browser", action="store_true", help="Do not auto-open browser tab")
    p_open.add_argument("--no-port-fallback", action="store_true", help="Fail if port is busy instead of incrementing")
    p_open.add_argument("--watch", action="store_true", help="Enable background auto-ingest watcher for local run summaries & import paths")
    p_open.add_argument("--auto-adopt", action="store_true", help="Automatically adopt newly discovered runs into state.json (implies --watch)")
    p_open.add_argument("--watch-interval", type=float, default=None, help="Auto-ingest check interval in seconds (default: 15s local, >=60s remote)")
    p_open.add_argument("--watch-branch", default=None, help="Target branch ID for auto-adopted / auto-imported runs")
    p_open.add_argument("--watch-import", dest="watch_imports", action="append", default=None, help="Watch CSV/JSONL/summary/Hydra path and auto-import on change (repeatable)")

    # demo (no --dir, no --json)
    p_demo = sub.add_parser("demo", help="Launch interactive zero-config demo cockpit")
    p_demo.add_argument("--host", default=DEFAULT_HOST, help="Loopback bind host (127.0.0.1 or localhost)")
    p_demo.add_argument("--port", type=int, default=8787, help="Demo server port (default: 8787)")
    p_demo.add_argument("--no-browser", action="store_true", help="Do not auto-open browser tab")
    p_demo.add_argument("--no-port-fallback", action="store_true", help="Fail if port is busy")

    # log (Day-1 fast run logger)
    run_log_common = argparse.ArgumentParser(add_help=False)
    _add_report_args(run_log_common)
    run_log_common.add_argument("-b", "--branch", "--branch-id", dest="branch_id", default=None, help="Attach run to branch ID")
    run_log_common.add_argument("-m", "--metric", dest="metrics", action="append", default=None, help="Metric key=value (repeatable, e.g. -m val_loss=0.42)")
    run_log_common.add_argument("-p", "--param", dest="params", action="append", default=None, help="Hyperparam key=value (repeatable, e.g. -p lr=3e-4)")
    run_log_common.add_argument("--status", default="completed", choices=sorted(NODE_STATUSES), help="Run status (default: completed)")
    run_log_common.add_argument("--title", default=None, help="Run title")
    run_log_common.add_argument("--plain-name", default=None, help="Short human-readable name")
    run_log_common.add_argument("--notes", default=None, help="Run notes / observations")
    run_log_common.add_argument("--seed", default=None, help="Random seed (e.g. 42)")
    run_log_common.add_argument("--group", default=None, help="Multi-seed group identifier")
    run_log_common.add_argument("--url", "--external-url", dest="external_url", default=None, help="External tracker URL (W&B / MLflow / TensorBoard)")
    run_log_common.add_argument("--command", dest="run_command", default=None, help="Launch command string")
    run_log_common.add_argument("--git-commit", default=None, help="Git commit SHA (auto-detected if omitted)")
    run_log_common.add_argument("--no-auto-git", action="store_true", help="Disable automatic git SHA detection")
    run_log_common.add_argument("--parent", dest="parents", action="append", default=None, help="Parent run ID (repeatable)")
    run_log_common.add_argument("--stage", default=None, help="Stage ID")
    run_log_common.add_argument("--stage-label", default=None, help="Optional label to auto-register stage if new")
    run_log_common.add_argument("--short-label", default=None, help="Short pill label (<=28 chars)")
    run_log_common.add_argument("--cohort", default=None, help="Comparison cohort slice for Compare tab & Pareto scatter")
    run_log_common.add_argument("--control-id", default=None, help="Paired baseline/control node ID")
    run_log_common.add_argument("--eval-method", help="Evaluation protocol used for this run")
    run_log_common.add_argument("--eval-mode", help="Evaluation environment, e.g. real or simulated")
    run_log_common.add_argument("--eval-scope", help="Evaluation scope, e.g. full or local")
    run_log_common.add_argument("--budget", help="Fixed evaluation budget, excluding actual spend")
    run_log_common.add_argument("--sample-size", type=int, help="Number of evaluation samples")
    run_log_common.add_argument("--pivot-badge", default=None, help="Causality / highlight badge")
    run_log_common.add_argument("--hypothesis", default=None, help="Experiment hypothesis")
    run_log_common.add_argument("--config-diff", default=None, help="Key config diff vs baseline")
    run_log_common.add_argument("--stats-json", default=None, help="JSON object (or @file) for drawer key-value stats")
    run_log_common.add_argument("--signal-json", default=None, help="JSON object (or @file) for signal tier & verdict")
    run_log_common.add_argument("--breakdowns-json", default=None, help="JSON array (or @file) for breakdown sections")
    run_log_common.add_argument("--remote-json", default=None, help="JSON object (or @file) for remote host/path metadata")
    run_log_common.add_argument("--artifact", dest="artifacts", action="append", default=None, help="Artifact path (repeatable)")
    run_log_common.add_argument("--from-file", default=None, help="Load JSON body from file or '-' (stdin; safe against shell $ expansion)")
    run_log_common.add_argument("--baseline", action="store_true", default=None, help="Mark this run as baseline")
    run_log_common.add_argument("--caveat", dest="caveats", action="append", default=None, help="Caveat string (repeatable)")
    run_log_common.add_argument("--session-id", default=None, help="Operator session ID")
    run_log_common.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    run_log_common.add_argument("--tier", choices=("milestone", "raw"))
    run_log_common.add_argument("--dataset-path")
    run_log_common.add_argument("--item-results-path")
    run_log_common.add_argument("--expected-branch-rev", type=int)
    run_log_common.add_argument("--parent-ids", nargs="*")

    p_log = sub.add_parser("log", parents=[sub_common, run_log_common], help="Log or update an experiment run directly from the CLI")
    p_log.add_argument("run_id", nargs="?", default=None, help="Run ID (auto-generated if omitted)")

    # import (CSV / JSONL / summary.json glob / Hydra multirun)
    p_imp = sub.add_parser("import", parents=[sub_common], help="Batch-import runs from CSV, JSONL, summary.json globs, or Hydra multirun/")
    p_imp.add_argument("source", help="Path to CSV/TSV/JSONL file, directory, Hydra multirun/, or glob pattern")
    p_imp.add_argument("-b", "--branch", "--branch-id", dest="branch_id", default=None, help="Attach imported runs to branch ID")
    p_imp.add_argument("--tier", choices=("milestone", "raw"))
    p_imp.add_argument("--id-col", default=None, help="Column/field name for run ID")
    p_imp.add_argument("--metric-cols", default=None, help="Comma-separated metric column names")
    p_imp.add_argument("--param-cols", default=None, help="Comma-separated param column names")
    p_imp.add_argument("--seed-col", default=None, help="Column/field name for seed")
    p_imp.add_argument("--group-col", default=None, help="Column/field name for multi-seed group")
    p_imp.add_argument("--url-col", default=None, help="Column/field name for external URL")
    p_imp.add_argument("--status-col", default=None, help="Column/field name for status")
    p_imp.add_argument("--glob", dest="glob_pattern", default=None, help="Glob pattern when importing from a directory")
    p_imp.add_argument("--dry-run", action="store_true", help="Preview parsed runs without writing state.json")
    p_imp.add_argument("--session-id", default=None, help="Operator session ID")

    # scan (read-only repo triage)
    p_scan = sub.add_parser("scan", parents=[json_only_common], help="Read-only triage scan of an experiment repo")
    p_scan.add_argument("--repo", type=Path, default=Path.cwd(), help="Target repository root (default: cwd)")
    p_scan.add_argument("--max-depth", type=int, default=4, help="Directory traversal depth limit")
    p_scan.add_argument("--max-items", type=int, default=25, help="Max items per category")

    # setup (Codex / Claude Code hooks + MCP snippets)
    p_setup = sub.add_parser("setup", parents=[sub_common], help="Configure agent hooks (Codex / Claude Code) or print MCP config")
    p_setup.add_argument("--codex", action="store_true", help="Install write-path hook into ~/.codex/hooks.json")
    p_setup.add_argument("--claude-code", action="store_true", help="Install write-path hook into ~/.claude/settings.json")
    p_setup.add_argument("--mcp", action="store_true", help="Print copy-paste MCP server configuration snippets")
    p_setup.add_argument("--codex-home", type=Path, default=None, help="Override Codex config dir (default: ~/.codex)")
    p_setup.add_argument("--claude-home", type=Path, default=None, help="Override Claude Code config dir (default: ~/.claude)")
    p_setup.add_argument("--dry-run", action="store_true", help="Preview hook setup changes without writing files")

    # brief
    p_brief = sub.add_parser("brief", parents=[sub_common], help="Print <=500-token alignment brief for agents/humans")
    p_brief.add_argument("--max-chars", type=int, default=1600, help="Max character budget")

    # retain
    p_retain = sub.add_parser("retain", parents=[sub_common], help="Retain a research action, observation, decision, caveat, or pivot")
    p_retain.add_argument("summary", help="Concise description of the action, observation, or pivot")
    p_retain.add_argument("--kind", default="action", choices=sorted(MEMORY_EVENT_KINDS), help="Memory event kind (default: action)")
    p_retain.add_argument("-b", "--branch", "--branch-id", dest="branch_id", default=None, help="Associated branch ID")
    p_retain.add_argument("--node-id", default=None, help="Associated run/node ID")
    p_retain.add_argument("--belief-id", default=None, help="Attach to / create belief with this ID")
    p_retain.add_argument("--as-belief", action="store_true", help="Also promote/record this memory as a structured belief")
    p_retain.add_argument("--evidence", dest="evidence_kind", default=None, choices=sorted(BELIEF_EVIDENCE_KINDS), help="Evidence relation when attaching to a belief")
    p_retain.add_argument("--append-finding", action="store_true", help="Also append summary to branch findings")
    p_retain.add_argument("--update-north-star", action="store_true", help="Also update north_star.latest_pivot")
    p_retain.add_argument("--tag", dest="tags", action="append", default=None, help="Tag (repeatable)")
    p_retain.add_argument("--session-id", default=None, help="Operator session ID")
    p_retain.add_argument("--harness", default="cli", choices=sorted(SESSION_HARNESSES), help="Agent/human harness")
    p_retain.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    # recall
    p_recall = sub.add_parser("recall", parents=[sub_common], help="Recall relevant beliefs, branches, runs & graveyard warnings")
    p_recall.add_argument("query", nargs="?", default="", help="Search query (EN or Chinese)")
    p_recall.add_argument("-b", "--branch", "--branch-id", dest="branch_id", default=None, help="Anchor graph expansion on a specific branch ID")
    p_recall.add_argument("--no-graveyard", action="store_true", help="Omit graveyard safety warnings")
    p_recall.add_argument("--top-k", type=int, default=8, help="Max ranked hits to inspect (1..25)")
    p_recall.add_argument("--max-chars", type=int, default=2400, help="Max rendered character budget")

    # reflect
    p_reflect = sub.add_parser("reflect", parents=[sub_common], help="Surface contradictions, graveyard leaks, pre-flight traps, hygiene & coverage")
    p_reflect.add_argument("--max-chars", type=int, default=3200, help="Max rendered character budget")

    # belief ...
    p_bel = sub.add_parser("belief", parents=[sub_common], help="Evidence-backed Research Beliefs CRUD")
    bel_sub = p_bel.add_subparsers(dest="belief_cmd", required=True)

    p_bel_list = bel_sub.add_parser("list", parents=[sub_common], help="List research beliefs")
    p_bel_list.add_argument("--status", default=None, choices=sorted(BELIEF_STATUSES), help="Filter by belief status")
    p_bel_list.add_argument("-b", "--branch", "--branch-id", dest="branch_id", default=None, help="Filter by linked branch ID")

    p_bel_up = bel_sub.add_parser("upsert", parents=[sub_common], help="Create or update an evidence-backed belief")
    p_bel_up.add_argument("--id", default=None, help="Existing belief ID to update, or custom ID for new belief")
    p_bel_up.add_argument("--claim", default=None, help="Belief statement (required when creating)")
    p_bel_up.add_argument("--status", default=None, choices=sorted(BELIEF_STATUSES), help="Explicit belief status")
    p_bel_up.add_argument("--confidence", type=float, default=None, help="Confidence score in [0.0, 1.0]")
    p_bel_up.add_argument("-b", "--branch", "--branch-id", dest="branch_ids", action="append", default=None, help="Linked branch ID (repeatable)")
    p_bel_up.add_argument("--supporting-node", dest="supporting_nodes", action="append", default=None, help="Supporting node ID (repeatable)")
    p_bel_up.add_argument("--contradicting-node", dest="contradicting_nodes", action="append", default=None, help="Contradicting node ID (repeatable)")
    p_bel_up.add_argument("--evidence-kind", default=None, choices=sorted(BELIEF_EVIDENCE_KINDS), help="Log new evidence (support|contradict|note)")
    p_bel_up.add_argument("--evidence-node", default=None, help="Node ID for logged evidence")
    p_bel_up.add_argument("--evidence-note", default=None, help="Explanation for logged evidence")
    p_bel_up.add_argument("--superseded-by", default=None, help="Replacement belief ID when superseding")
    p_bel_up.add_argument("--tag", dest="tags", action="append", default=None, help="Tag (repeatable)")
    p_bel_up.add_argument("--session-id", default=None, help="Operator session ID")
    p_bel_up.add_argument("--harness", default="cli", choices=sorted(SESSION_HARNESSES), help="Agent/human harness")
    p_bel_up.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_bel_del = bel_sub.add_parser("delete", parents=[sub_common], help="Delete a belief")
    p_bel_del.add_argument("--id", required=True, help="Belief ID")
    p_bel_del.add_argument("--session-id", default=None, help="Operator session ID")
    p_bel_del.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    # pull (alias: refresh)
    sub.add_parser("pull", aliases=["refresh"], parents=[sub_common], help="Run read-only adapter sync (locked)")

    # export
    p_export = sub.add_parser("export", parents=[sub_common], help="Export self-contained offline interactive HTML snapshot")
    p_export.add_argument("--out", "-o", type=Path, default=None, help="Output HTML path (defaults to generated filename in cwd)")

    # doctor
    sub.add_parser("doctor", parents=[sub_common], help="Validate project.json, state.json DAG integrity, adapter & hygiene")

    # mcp (no --json)
    sub.add_parser("mcp", parents=[dir_only_common], help="Start zero-dependency stdio MCP server for Codex / Claude Code / Cursor / Antigravity")

    # session ...
    p_sess = sub.add_parser("session", parents=[sub_common], help="Multi-session claim / handoff / release / list")
    sess_sub = p_sess.add_subparsers(dest="session_cmd", required=True)

    p_s_list = sess_sub.add_parser("list", parents=[sub_common], help="List sessions & recent events")
    p_s_list.add_argument("--limit", type=int, default=50, help="Max recent events (1..500)")

    p_s_claim = sess_sub.add_parser("claim", parents=[sub_common], help="Claim or renew an agent/human session")
    p_s_claim.add_argument("--session-id", required=True, help="Session ID (e.g. Codex:01a26a62)")
    p_s_claim.add_argument("--harness", default="cli", choices=sorted(SESSION_HARNESSES), help="Agent/human harness")
    p_s_claim.add_argument("--label", default=None, help="Human-readable label")
    p_s_claim.add_argument("--intent", default="", help="What this session is doing")
    p_s_claim.add_argument("-b", "--branch", "--branch-id", dest="branch_ids", action="append", default=None, help="Branch ID to claim (repeatable)")
    p_s_claim.add_argument("--node", dest="node_ids", action="append", default=None, help="Node ID to link (repeatable)")
    p_s_claim.add_argument("--ttl", dest="ttl_sec", type=int, default=3600, help="Heartbeat TTL in seconds")
    p_s_claim.add_argument("--no-branch-owner", action="store_true", help="Do not overwrite branch owner_session_id")
    p_s_claim.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_s_handoff = sess_sub.add_parser("handoff", parents=[sub_common], help="Structured session handoff")
    p_s_handoff.add_argument("--session-id", required=True, help="Current session ID")
    p_s_handoff.add_argument("--to-session-id", default=None, help="Next session ID (optional)")
    p_s_handoff.add_argument("-b", "--branch", "--branch-id", dest="branch_id", default=None, help="Target branch ID (optional)")
    p_s_handoff.add_argument("--summary", default="", help="Handoff summary")
    p_s_handoff.add_argument("--next-step", default="", help="Recommended next step")
    p_s_handoff.add_argument("--close", action="store_true", help="Mark session closed instead of handed_off")
    p_s_handoff.add_argument("--append-finding", default=None, help="Also append key finding to branch")
    p_s_handoff.add_argument("--decision-gate", default=None, help="Update branch decision gate")
    p_s_handoff.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_s_release = sess_sub.add_parser("release", parents=[sub_common], help="Release & close a session")
    p_s_release.add_argument("--session-id", required=True, help="Session ID")
    p_s_release.add_argument("--reason", default="", help="Release note")
    p_s_release.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    diff = sub.add_parser("diff", parents=[sub_common], help="Compare paired item results")
    diff.add_argument("node_a")
    diff.add_argument("node_b")
    directives = sub.add_parser("directive", parents=[sub_common], help="Manage human directives")
    actions = directives.add_subparsers(dest="directive_cmd", required=True)
    add = actions.add_parser("add", parents=[sub_common])
    listing = actions.add_parser("list", parents=[sub_common])
    resolve = actions.add_parser("resolve", parents=[sub_common])
    for cmd in (add, listing):
        cmd.add_argument("--target-kind", choices=sorted(DIRECTIVE_TARGET_KINDS))
        cmd.add_argument("--target-id")
    for cmd in (add, resolve):
        cmd.add_argument("--id", required=cmd is resolve)
        cmd.add_argument("--expected-rev", type=int)
        cmd.add_argument("--expected-branch-rev", type=int)
        cmd.add_argument("--session-id")
    add.add_argument("--text", required=True)
    add.add_argument("--author")
    add.add_argument("--kind", choices=sorted(DIRECTIVE_KINDS))
    listing.add_argument("--status", choices=sorted(DIRECTIVE_STATUSES))
    resolve.add_argument("--resolution-note")

    # branch ...
    p_br = sub.add_parser("branch", parents=[sub_common], help="Experiment branch tree CRUD")
    br_sub = p_br.add_subparsers(dest="branch_cmd", required=True)

    br_sub.add_parser("list", parents=[sub_common], help="List all branches")

    p_b_create = br_sub.add_parser("create", parents=[sub_common], help="Create a branch")
    _add_report_args(p_b_create)
    p_b_create.add_argument("--from-file", default=None, help="Load JSON body from file or '-' (stdin; safe against shell $ expansion)")
    p_b_create.add_argument("--id", default=None, help="Custom branch ID (optional)")
    p_b_create.add_argument("--title", default=None, help="Branch title (required unless set in --from-file)")
    p_b_create.add_argument("--subtitle", default=None, help="Short subtitle")
    p_b_create.add_argument("--parent-id", default=None, help="Parent branch ID")
    p_b_create.add_argument("--status", default=None, choices=sorted(BRANCH_STATUSES | {"done"}), help="Status")
    p_b_create.add_argument("--priority", default=None, choices=sorted(BRANCH_PRIORITY_VALUES), help="Priority")
    p_b_create.add_argument("--view-kind", default=None, choices=sorted(VIEW_KINDS), help="Card view style")
    p_b_create.add_argument("--purpose", default=None, help="One-line plain-language purpose")
    p_b_create.add_argument("--takeaway", default=None, help="One-line decisive takeaway")
    p_b_create.add_argument("--rationale", default=None, help="Why this branch exists (pivot trigger)")
    p_b_create.add_argument("--changes", default=None, help="Key variable / code / hyperparam change")
    p_b_create.add_argument("--finding", dest="findings", action="append", default=None, help="Key finding (repeatable)")
    p_b_create.add_argument("--decision-gate", default=None, help="Go/No-Go decision threshold")
    p_b_create.add_argument("--node-id", dest="node_ids", action="append", default=None, help="Linked node ID (repeatable)")
    p_b_create.add_argument("--highlight-node-id", default=None, help="Highlighted node ID")
    p_b_create.add_argument("--highlight-note", default=None, help="Highlight note")
    p_b_create.add_argument("--period", default=None, help="Date period label (e.g. 12-14 ~ 12-15)")
    p_b_create.add_argument("--axis", dest="axes", action="append", default=None, help="Exploration axis tag (repeatable)")
    p_b_create.add_argument("--execution-note", dest="execution_notes", action="append", default=None, help="Collapsible execution note (repeatable)")
    p_b_create.add_argument("--comparison-table-json", default=None, help="JSON object (or @file) for branch comparison_table")
    p_b_create.add_argument("--extra-tables-json", default=None, help="JSON array (or @file) for branch extra_tables")
    p_b_create.add_argument("--protocol-json", default=None, help="JSON object (or @file) for branch protocol metadata")
    p_b_create.add_argument("--step-plan-json", default=None, help="JSON object (or @file) for branch step_plan")
    p_b_create.add_argument("--preflight-json", default=None, help="JSON object (or @file) for branch preflight")
    p_b_create.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_create.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_b_update = br_sub.add_parser("update", parents=[sub_common], help="Update an existing branch")
    _add_report_args(p_b_update)
    p_b_update.add_argument("--from-file", default=None, help="Load JSON body from file or '-' (stdin; safe against shell $ expansion)")
    p_b_update.add_argument("--id", default=None, help="Branch ID (required unless set in --from-file)")
    p_b_update.add_argument("--title", default=None, help="Branch title")
    p_b_update.add_argument("--subtitle", default=None, help="Subtitle")
    p_b_update.add_argument("--parent-id", default=None, help="Parent branch ID ('' to make root)")
    p_b_update.add_argument("--status", default=None, choices=sorted(BRANCH_STATUSES | {"done"}), help="Status")
    p_b_update.add_argument("--priority", default=None, choices=sorted(BRANCH_PRIORITY_VALUES), help="Priority")
    p_b_update.add_argument("--view-kind", default=None, choices=sorted(VIEW_KINDS), help="Card view style")
    p_b_update.add_argument("--purpose", default=None, help="One-line purpose")
    p_b_update.add_argument("--takeaway", default=None, help="One-line takeaway")
    p_b_update.add_argument("--rationale", default=None, help="Rationale / trigger")
    p_b_update.add_argument("--changes", default=None, help="Key changes")
    p_b_update.add_argument("--decision-gate", default=None, help="Decision gate")
    p_b_update.add_argument("--append-finding", default=None, help="Append one key finding")
    p_b_update.add_argument("--node-id", dest="node_ids", action="append", default=None, help="Overwrite linked node IDs")
    p_b_update.add_argument("--highlight-node-id", default=None, help="Highlighted node ID")
    p_b_update.add_argument("--highlight-note", default=None, help="Highlight note")
    p_b_update.add_argument("--period", default=None, help="Date period label")
    p_b_update.add_argument("--axis", dest="axes", action="append", default=None, help="Overwrite exploration axes (repeatable)")
    p_b_update.add_argument("--execution-note", dest="execution_notes", action="append", default=None, help="Overwrite execution notes (repeatable)")
    p_b_update.add_argument("--comparison-table-json", default=None, help="JSON object (or @file) for branch comparison_table")
    p_b_update.add_argument("--extra-tables-json", default=None, help="JSON array (or @file) for branch extra_tables")
    p_b_update.add_argument("--protocol-json", default=None, help="JSON object (or @file) for branch protocol metadata")
    p_b_update.add_argument("--step-plan-json", default=None, help="JSON object (or @file) for branch step_plan")
    p_b_update.add_argument("--preflight-json", default=None, help="JSON object (or @file) for branch preflight")
    p_b_update.add_argument("--owner-session-id", default=None, help="Owner session ID")
    p_b_update.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_update.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_b_find = br_sub.add_parser("add-finding", parents=[sub_common], help="Append a key finding (plain or structured) to a branch")
    p_b_find.add_argument("--id", required=True, help="Branch ID")
    p_b_find.add_argument("--finding", default=None, help="Finding text (or omit when using --headline/--from-file)")
    p_b_find.add_argument("--tag", default=None, help="Structured finding tag (e.g. 结论/根因/证伪/决策/边界/机制/风险)")
    p_b_find.add_argument("--headline", default=None, help="Structured finding one-line headline")
    p_b_find.add_argument("--detail", default=None, help="Structured finding supporting detail")
    p_b_find.add_argument("--from-file", default=None, help="Load finding JSON object from file or '-' (stdin; safe against shell $ expansion)")
    p_b_find.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_find.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    for cmd in (p_b_create, p_b_update, p_b_find):
        cmd.add_argument("--parent-ids", nargs="*")
        cmd.add_argument("--expected-branch-rev", type=int)

    p_b_del = br_sub.add_parser("delete", parents=[sub_common], help="Delete a branch")
    p_b_del.add_argument("--id", required=True, help="Branch ID")
    p_b_del.add_argument("--mode", default="reparent", choices=("reparent", "cascade"), help="Child handling mode")
    p_b_del.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_del.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    # node ...
    p_node = sub.add_parser("node", parents=[sub_common], help="Experiment run/node creation, adoption, invalidation & updates")
    node_sub = p_node.add_subparsers(dest="node_cmd", required=True)

    p_n_create = node_sub.add_parser("create", parents=[sub_common, run_log_common], help="Create or update a run node (alias of `labtree log`)")
    p_n_create.add_argument("--id", dest="run_id", default=None, help="Run/node ID")

    p_n_adopt = node_sub.add_parser("adopt", parents=[sub_common], help="Adopt one or all (--all) discovered unadopted runs")
    p_n_adopt.add_argument("--id", default=None, help="Discovered node ID (required unless --all is passed)")
    p_n_adopt.add_argument("--all", dest="adopt_all", action="store_true", help="Batch-adopt all unadopted discovered runs")
    p_n_adopt.add_argument("-b", "--branch", "--branch-id", dest="branch_id", default=None, help="Attach to branch ID")
    p_n_adopt.add_argument("--stage", default=None, help="Target stage ID")
    p_n_adopt.add_argument("--parent", dest="parents", action="append", default=None, help="Parent node ID (repeatable)")
    p_n_adopt.add_argument("--pivot-badge", default=None, help="Causality badge")
    p_n_adopt.add_argument("--plain-name", default=None, help="Human-readable short name")
    p_n_adopt.add_argument("--title", default=None, help="Full title")
    p_n_adopt.add_argument("--status", default=None, choices=sorted(NODE_STATUSES), help="Explicit status override")
    p_n_adopt.add_argument("--priority", default=None, choices=sorted(PRIORITY_VALUES), help="Priority")
    p_n_adopt.add_argument("--session-id", default=None, help="Operator session ID")
    p_n_adopt.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_n_inv = node_sub.add_parser("invalidate", parents=[sub_common], help="Move a run to Graveyard with Myth vs Truth and check affected beliefs")
    p_n_inv.add_argument("--id", required=True, help="Node ID to invalidate")
    p_n_inv.add_argument("--reason", required=True, help="Why this run is invalidated")
    p_n_inv.add_argument("--myth", default="", help="Old misleading assumption/score")
    p_n_inv.add_argument("--truth", default="", help="Verified ground truth")
    p_n_inv.add_argument("--session-id", default=None, help="Operator session ID")
    p_n_inv.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_n_upd = node_sub.add_parser("update", parents=[sub_common], help="Update an existing node")
    _add_report_args(p_n_upd)
    p_n_upd.add_argument("--id", required=True, help="Node ID")
    p_n_upd.add_argument("--status", default=None, choices=sorted(NODE_STATUSES), help="Node status")
    p_n_upd.add_argument("--priority", default=None, choices=sorted(PRIORITY_VALUES), help="Priority")
    p_n_upd.add_argument("--stage", default=None, help="Stage ID")
    p_n_upd.add_argument("--plain-name", default=None, help="Short name")
    p_n_upd.add_argument("--title", default=None, help="Title")
    p_n_upd.add_argument("--pivot-badge", default=None, help="Causality badge")
    p_n_upd.add_argument("--hypothesis", default=None, help="Hypothesis")
    p_n_upd.add_argument("--notes", default=None, help="Notes")
    p_n_upd.add_argument("--parent", dest="parents", action="append", default=None, help="Overwrite parent node IDs")
    p_n_upd.add_argument("--is-graveyard", type=_parse_bool, default=None, help="Move into/out of graveyard (true/false)")
    p_n_upd.add_argument("--graveyard-reason", default=None, help="Invalidation reason")
    p_n_upd.add_argument("--session-id", default=None, help="Operator session ID")
    p_n_upd.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    # cockpit ... (top-level north_star / overview / stages / comparison_matrices / glossary)
    p_cockpit = sub.add_parser("cockpit", parents=[sub_common], help="Update top-level cockpit metadata (north_star, overview, stages, matrices, glossary)")
    ck_sub = p_cockpit.add_subparsers(dest="cockpit_cmd", required=True)
    p_ck_upd = ck_sub.add_parser("update", parents=[sub_common], help="Atomically update north_star, overview, stages, comparison_matrices, glossary, warnings, or guide")
    _add_report_args(p_ck_upd)
    p_ck_upd.add_argument("--from-file", default=None, help="Load JSON body from file or '-' (stdin; safe against shell $ expansion)")
    p_ck_upd.add_argument("--p0-question", default=None, help="Update north_star.p0_question")
    p_ck_upd.add_argument("--latest-pivot", default=None, help="Update north_star.latest_pivot")
    p_ck_upd.add_argument("--hero-sub", default=None, help="Update north_star.hero_sub")
    p_ck_upd.add_argument("--falsification", default=None, help="Update north_star.falsification")
    p_ck_upd.add_argument("--active-node", default=None, help="Update north_star.active_node_id")
    p_ck_upd.add_argument("--queued-hint", default=None, help="Update north_star.queued_hint")
    p_ck_upd.add_argument("--metric-label", default=None, help="Update north_star.metric_label")
    p_ck_upd.add_argument("--headline", default=None, help="Update overview.headline")
    p_ck_upd.add_argument("--summary", default=None, help="Update overview.summary")
    p_ck_upd.add_argument("--north-star-json", default=None, help="JSON object (or @file) merged into north_star")
    p_ck_upd.add_argument("--overview-json", default=None, help="JSON object (or @file) merged into overview")
    p_ck_upd.add_argument("--stages-json", default=None, help="JSON array (or @file) of stage objects to upsert")
    p_ck_upd.add_argument("--matrices-json", default=None, help="JSON array (or @file) of comparison_matrices to upsert")
    p_ck_upd.add_argument("--glossary-json", default=None, help="JSON array (or @file) of glossary items to upsert")
    p_ck_upd.add_argument("--warnings-json", default=None, help="JSON array (or @file) of methodology_warnings to upsert")
    p_ck_upd.add_argument("--guide-json", default=None, help="JSON object (or @file) merged into comparison_guide")
    p_ck_upd.add_argument("--session-id", default=None, help="Operator session ID")
    p_ck_upd.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    return parser


def _execute_log_run(args: argparse.Namespace, store: CockpitStore, as_json: bool) -> int:
    metrics = _parse_kv_pairs(getattr(args, "metrics", None), flag_name="-m/--metric")
    params = _parse_kv_pairs(getattr(args, "params", None), flag_name="-p/--param")
    body: dict[str, Any] = {}
    if getattr(args, "from_file", None):
        body.update(_load_json_file_or_stdin(args.from_file))
    body.setdefault("harness", "cli")
    if args.status is not None and ("status" not in body or args.status != "completed"):
        body["status"] = args.status
    body.setdefault("status", "completed")
    if args.expected_rev is not None:
        body["expected_rev"] = args.expected_rev
    if args.run_id:
        body["id"] = args.run_id
    if args.branch_id:
        body["branch_id"] = args.branch_id
    if metrics:
        merged_m = dict(body.get("metrics") or {}) if isinstance(body.get("metrics"), dict) else {}
        merged_m.update(metrics)
        body["metrics"] = merged_m
    if params:
        merged_p = dict(body.get("params") or {}) if isinstance(body.get("params"), dict) else {}
        merged_p.update(params)
        body["params"] = merged_p
    for field in (
        "title", "plain_name", "short_label", "notes", "seed", "group", "external_url",
        "parents", "stage", "stage_label", "cohort", "control_id", "pivot_badge",
        "eval_method", "eval_mode", "eval_scope", "budget", "sample_size",
        "hypothesis", "config_diff", "caveats", "artifacts", "session_id",
        "tier", "dataset_path", "item_results_path", "parent_ids", "expected_branch_rev",
    ):
        val = getattr(args, field, None)
        if val is not None:
            body[field] = _coerce_cli_value(val) if field == "seed" and isinstance(val, str) else val
    for jflag, jkey in (
        ("stats_json", "stats"),
        ("signal_json", "signal"),
        ("breakdowns_json", "breakdowns"),
        ("remote_json", "remote"),
    ):
        raw_j = getattr(args, jflag, None)
        if raw_j is not None:
            body[jkey] = _parse_json_flag(raw_j, flag_name=f"--{jflag.replace('_', '-')}")
    command = getattr(args, "run_command", None)
    if command is not None:
        body["command"] = command
    if getattr(args, "baseline", None):
        body["is_baseline"] = True
    if args.git_commit:
        body.setdefault("git_commit", args.git_commit)
    if not args.no_auto_git and not body.get("git_commit"):
        body = {**detect_git_fingerprint(store._repo_root()), **body}

    _apply_report_args(args, body)
    res = store.log_run(body, include_data=False)
    if as_json:
        _print_json(res)
    else:
        verb = "Logged" if res.get("created") else "Updated"
        nid = res["node"]["id"]
        br = f" -> {body.get('branch_id')}" if body.get("branch_id") else ""
        print(f"[ok] {verb} run {nid}{br} (rev={res['rev']})")
        _emit_warnings(res, as_json=False)
    return 0


def _handle_store_command(args: argparse.Namespace, store: CockpitStore) -> int:
    handlers = {
        "branch": _cmd_branch, "node": _cmd_node, "session": _cmd_session, "belief": _cmd_belief,
        "cockpit": _cmd_cockpit,
        "brief": _cmd_memory, "retain": _cmd_memory, "recall": _cmd_memory, "reflect": _cmd_memory,
    }
    return handlers.get(args.command, _cmd_ops)(args, store)


def _cmd_cockpit(args: argparse.Namespace, store: CockpitStore) -> int:
    as_json = bool(args.json)
    if args.cockpit_cmd == "update":
        body: dict[str, Any] = {}
        if getattr(args, "from_file", None):
            body.update(_load_json_file_or_stdin(args.from_file))
        body.setdefault("harness", "cli")
        if args.session_id is not None:
            body["session_id"] = args.session_id
        if args.expected_rev is not None:
            body["expected_rev"] = args.expected_rev

        ns_map = {
            "p0_question": "p0_question",
            "latest_pivot": "latest_pivot",
            "hero_sub": "hero_sub",
            "falsification": "falsification",
            "active_node": "active_node_id",
            "queued_hint": "queued_hint",
            "metric_label": "metric_label",
        }
        ns_patch = dict(body.get("north_star") or {}) if isinstance(body.get("north_star"), dict) else {}
        if args.north_star_json is not None:
            parsed_ns = _parse_json_flag(args.north_star_json, flag_name="--north-star-json")
            if not isinstance(parsed_ns, dict):
                raise ValidationError("--north-star-json must be a JSON object")
            ns_patch.update(parsed_ns)
        for arg_k, ns_k in ns_map.items():
            val = getattr(args, arg_k, None)
            if val is not None:
                ns_patch[ns_k] = val
        if ns_patch:
            body["north_star"] = ns_patch

        ov_patch = dict(body.get("overview") or {}) if isinstance(body.get("overview"), dict) else {}
        if args.overview_json is not None:
            parsed_ov = _parse_json_flag(args.overview_json, flag_name="--overview-json")
            if not isinstance(parsed_ov, dict):
                raise ValidationError("--overview-json must be a JSON object")
            ov_patch.update(parsed_ov)
        for ov_k in ("headline", "summary"):
            val = getattr(args, ov_k, None)
            if val is not None:
                ov_patch[ov_k] = val
        _apply_report_args(args, ov_patch)
        if ov_patch:
            body["overview"] = ov_patch

        for jflag, jkey in (
            ("stages_json", "stages"),
            ("matrices_json", "comparison_matrices"),
            ("glossary_json", "glossary"),
            ("warnings_json", "methodology_warnings"),
            ("guide_json", "comparison_guide"),
        ):
            raw_j = getattr(args, jflag, None)
            if raw_j is not None:
                body[jkey] = _parse_json_flag(raw_j, flag_name=f"--{jflag.replace('_', '-')}")

        res = store.update_cockpit(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            secs = ", ".join(res.get("updated_sections") or [])
            print(f"[ok] Updated cockpit ({secs}) (rev={res['rev']})")
            _emit_warnings(res, as_json=False)
        return 0
    raise ValidationError(f"Unknown command: {args.command}")


def _cmd_branch(args: argparse.Namespace, store: CockpitStore) -> int:
    as_json = bool(args.json)
    if args.branch_cmd == "list":
        payload = store.get_merged_payload()
        branches = payload["state"].get("branches", [])
        if as_json:
            _print_json({"ok": True, "rev": payload["rev"], "branches": branches})
        else:
            print(f"rev={payload['rev']} | branches={len(branches)}")
            for b in branches:
                parent = b.get("parent_id") or "ROOT"
                print(f"- {b.get('id')} (parent={parent}) [{b.get('status')}/{b.get('priority')}] {b.get('title')}")
        return 0

    if args.branch_cmd == "create":
        body: dict[str, Any] = {}
        if getattr(args, "from_file", None):
            body.update(_load_json_file_or_stdin(args.from_file))
        for field in (
            "id", "title", "subtitle", "parent_id", "status", "priority", "view_kind",
            "purpose", "takeaway", "rationale", "changes", "findings", "decision_gate",
            "node_ids", "highlight_node_id", "highlight_note", "period", "axes",
            "execution_notes", "session_id", "expected_rev", "parent_ids", "expected_branch_rev",
        ):
            val = getattr(args, field, None)
            if val is not None:
                body[field] = val
        for jflag, jkey in (
            ("comparison_table_json", "comparison_table"),
            ("extra_tables_json", "extra_tables"),
            ("protocol_json", "protocol"),
            ("step_plan_json", "step_plan"),
            ("preflight_json", "preflight"),
        ):
            raw_j = getattr(args, jflag, None)
            if raw_j is not None:
                body[jkey] = _parse_json_flag(raw_j, flag_name=f"--{jflag.replace('_', '-')}")
        if not str(body.get("title") or "").strip():
            raise ValidationError("--title is required (or provide 'title' in --from-file)")
        body.setdefault("status", "planned")
        body.setdefault("priority", "normal")
        body.setdefault("view_kind", "summary")
        _apply_report_args(args, body)
        res = store.create_branch(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Created branch {res['branch']['id']} (rev={res['rev']})")
            _emit_warnings(res, as_json=False)
        return 0

    if args.branch_cmd == "update":
        body = {}
        if getattr(args, "from_file", None):
            body.update(_load_json_file_or_stdin(args.from_file))
        for field in (
            "id",
            "title",
            "subtitle",
            "parent_id",
            "status",
            "priority",
            "view_kind",
            "purpose",
            "takeaway",
            "rationale",
            "changes",
            "decision_gate",
            "append_finding",
            "node_ids",
            "highlight_node_id",
            "highlight_note",
            "period",
            "axes",
            "execution_notes",
            "owner_session_id", "parent_ids", "expected_branch_rev",
            "session_id",
            "expected_rev",
        ):
            val = getattr(args, field, None)
            if val is not None:
                body[field] = val
        for jflag, jkey in (
            ("comparison_table_json", "comparison_table"),
            ("extra_tables_json", "extra_tables"),
            ("protocol_json", "protocol"),
            ("step_plan_json", "step_plan"),
            ("preflight_json", "preflight"),
        ):
            raw_j = getattr(args, jflag, None)
            if raw_j is not None:
                body[jkey] = _parse_json_flag(raw_j, flag_name=f"--{jflag.replace('_', '-')}")
        if not str(body.get("id") or "").strip():
            raise ValidationError("--id is required (or provide 'id' in --from-file)")
        _apply_report_args(args, body)
        res = store.update_branch(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Updated branch {body['id']} (rev={res['rev']})")
            _emit_warnings(res, as_json=False)
        return 0

    if args.branch_cmd == "add-finding":
        finding_val: str | dict[str, Any]
        if getattr(args, "from_file", None):
            loaded = _load_json_file_or_stdin(args.from_file)
            finding_val = loaded["finding"] if "finding" in loaded else loaded
        elif args.headline is not None or args.tag is not None or args.detail is not None:
            finding_val = {
                "tag": args.tag or "结论",
                "headline": args.headline or (args.finding or ""),
                "detail": args.detail or "",
            }
        elif args.finding is not None:
            finding_val = args.finding
        else:
            raise ValidationError("Pass --finding, --headline/--detail, or --from-file")
        body = dict(id=args.id, append_finding=finding_val, session_id=args.session_id,
                    expected_rev=args.expected_rev, expected_branch_rev=args.expected_branch_rev)
        if args.parent_ids is not None:
            body["parent_ids"] = args.parent_ids
        res = store.update_branch(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Appended finding to {args.id} (rev={res['rev']})")
            _emit_warnings(res, as_json=False)
        return 0

    if args.branch_cmd == "delete":
        res = store.delete_branch({
            "id": args.id,
            "mode": args.mode,
            "session_id": args.session_id,
            "expected_rev": args.expected_rev,
        }, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Deleted branch ({args.mode}): {', '.join(res['deleted_ids'])} (rev={res['rev']})")
        return 0

    raise ValidationError(f"Unknown command: {args.command}")


def _cmd_node(args: argparse.Namespace, store: CockpitStore) -> int:
    as_json = bool(args.json)
    if args.node_cmd == "create":
        return _execute_log_run(args, store, as_json)

    if args.node_cmd == "adopt":
        if getattr(args, "adopt_all", False):
            res = store.adopt_all_discovered({
                "branch_id": args.branch_id,
                "stage": args.stage,
                "session_id": args.session_id,
                "expected_rev": args.expected_rev,
                "harness": "cli",
            }, include_data=False)
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Batch-adopted {res['count']} runs: {', '.join(res['adopted_ids']) or '(none)'} (rev={res['rev']})")
            return 0
        if not args.id:
            raise ValidationError("Pass --id <node_id> or --all to adopt discovered runs")
        body = {
            "action": "adopt_discovered",
            "id": args.id,
            "expected_rev": args.expected_rev,
        }
        for field in (
            "branch_id",
            "stage",
            "parents",
            "pivot_badge",
            "plain_name",
            "title",
            "status",
            "priority",
            "session_id",
        ):
            val = getattr(args, field, None)
            if val is not None:
                body[field] = val
        res = store.update_node(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Adopted node {res['node']['id']} (rev={res['rev']})")
        return 0

    if args.node_cmd == "invalidate":
        res = store.invalidate_node({
            "id": args.id,
            "reason": args.reason,
            "myth": args.myth,
            "truth": args.truth,
            "session_id": args.session_id,
            "expected_rev": args.expected_rev,
            "harness": "cli",
        }, include_data=False)
        if as_json:
            _print_json(res)
        else:
            aff = res.get("affected_beliefs") or []
            print(f"[ok] Invalidated {args.id} -> Graveyard (rev={res['rev']})")
            if aff:
                print(f"[warn] {len(aff)} active belief(s) still cite {args.id}: {', '.join(str(b['id']) for b in aff)}")
        return 0

    if args.node_cmd == "update":
        body = {
            "action": "update",
            "id": args.id,
            "expected_rev": args.expected_rev,
        }
        _apply_report_args(args, body)
        for field in (
            "status",
            "priority",
            "stage",
            "plain_name",
            "title",
            "pivot_badge",
            "hypothesis",
            "notes",
            "parents",
            "is_graveyard",
            "graveyard_reason",
            "session_id",
        ):
            val = getattr(args, field, None)
            if val is not None:
                body[field] = val
        res = store.update_node(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Updated node {args.id} (rev={res['rev']})")
        return 0

    raise ValidationError(f"Unknown command: {args.command}")


def _cmd_session(args: argparse.Namespace, store: CockpitStore) -> int:
    as_json = bool(args.json)
    if args.session_cmd == "list":
        res = store.get_sessions(limit=args.limit)
        if as_json:
            _print_json(res)
        else:
            print(f"rev={res['rev']} | sessions={len(res['sessions'])} | events={len(res['recent_events'])}")
            for s in res["sessions"]:
                stale = " [STALE]" if s.get("is_stale") else ""
                print(f"- {s.get('session_id')} [{s.get('status')}{stale}] ({s.get('harness')}) {s.get('intent') or ''}")
        return 0

    if args.session_cmd == "claim":
        body = {
            "session_id": args.session_id,
            "harness": args.harness,
            "intent": args.intent,
            "ttl_sec": args.ttl_sec,
            "set_branch_owner": not args.no_branch_owner,
            "expected_rev": args.expected_rev,
        }
        if args.label is not None:
            body["label"] = args.label
        if args.branch_ids is not None:
            body["branch_ids"] = args.branch_ids
        if args.node_ids is not None:
            body["node_ids"] = args.node_ids
        res = store.claim_session(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Claimed session {args.session_id} (rev={res['rev']})")
        return 0

    if args.session_cmd == "handoff":
        body = {
            "session_id": args.session_id,
            "to_session_id": args.to_session_id,
            "branch_id": args.branch_id,
            "summary": args.summary,
            "next_step": args.next_step,
            "close_session": args.close,
            "append_finding": args.append_finding,
            "decision_gate": args.decision_gate,
            "expected_rev": args.expected_rev,
        }
        res = store.handoff_session(body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Handed off {args.session_id} -> {args.to_session_id or 'closed/handoff'} (rev={res['rev']})")
        return 0

    if args.session_cmd == "release":
        res = store.release_session({
            "session_id": args.session_id,
            "reason": args.reason,
            "expected_rev": args.expected_rev,
        }, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Released session {args.session_id} (rev={res['rev']})")
        return 0

    raise ValidationError(f"Unknown command: {args.command}")


def _cmd_belief(args: argparse.Namespace, store: CockpitStore) -> int:
    as_json = bool(args.json)
    if args.belief_cmd == "list":
        res = store.list_beliefs(status=args.status, branch_id=args.branch_id)
        if as_json:
            _print_json(res)
        else:
            print(f"rev={res['rev']} | beliefs={len(res['beliefs'])}")
            for b in res["beliefs"]:
                sup_n = len(b.get("supporting_nodes") or [])
                con_n = len(b.get("contradicting_nodes") or [])
                print(
                    f"- {b.get('id')} [{b.get('status')} | proof={b.get('proof_count', 0)} +{sup_n}/-{con_n} | conf={b.get('confidence')}] {b.get('claim')}"
                )
        return 0

    if args.belief_cmd == "upsert":
        body = {
            "id": args.id,
            "claim": args.claim,
            "status": args.status,
            "confidence": args.confidence,
            "branch_ids": args.branch_ids,
            "supporting_nodes": args.supporting_nodes,
            "contradicting_nodes": args.contradicting_nodes,
            "evidence_kind": args.evidence_kind,
            "evidence_node": args.evidence_node,
            "evidence_note": args.evidence_note,
            "superseded_by": args.superseded_by,
            "tags": args.tags,
            "session_id": args.session_id,
            "harness": args.harness,
            "expected_rev": args.expected_rev,
        }
        clean_body = {k: v for k, v in body.items() if v is not None}
        res = store.upsert_belief(clean_body, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            verb = "Created" if res.get("created") else "Updated"
            b = res["belief"]
            print(f"[ok] {verb} belief {b['id']} [{b['status']} | proof={b.get('proof_count', 0)}] (rev={res['rev']})")
        return 0

    if args.belief_cmd == "delete":
        res = store.delete_belief({
            "id": args.id,
            "session_id": args.session_id,
            "expected_rev": args.expected_rev,
        }, include_data=as_json)
        if as_json:
            _print_json(res)
        else:
            print(f"[ok] Deleted belief {res['deleted_id']} (rev={res['rev']})")
        return 0

    raise ValidationError(f"Unknown command: {args.command}")


def _cmd_memory(args: argparse.Namespace, store: CockpitStore) -> int:
    as_json = bool(args.json)
    if args.command == "brief":
        if as_json:
            payload = store.get_merged_payload(event_limit=5)
            _print_json({
                "ok": True,
                "rev": payload["rev"],
                "project": payload["state"]["project"],
                "north_star": payload["state"]["north_star"],
                "branches": [
                    {
                        "id": b.get("id"),
                        "title": b.get("title"),
                        "status": b.get("status"),
                        "priority": b.get("priority"),
                        "owner_session_id": b.get("owner_session_id"),
                    }
                    for b in payload["state"].get("branches", [])
                ],
                "queues": payload.get("queues", []),
                "discovered_nodes": payload.get("discovered_nodes", []),
                "sessions": [s for s in payload.get("sessions", []) if s.get("status") == "active"],
                "recent_events": payload.get("recent_events", []),
                "brief": render_brief_from_state(payload, max_chars=args.max_chars),
            })
        else:
            print(store.brief(max_chars=args.max_chars))
        return 0

    if args.command == "retain":
        body = {
            "summary": args.summary,
            "kind": args.kind,
            "branch_id": args.branch_id,
            "node_id": args.node_id,
            "belief_id": args.belief_id,
            "as_belief": args.as_belief,
            "evidence_kind": args.evidence_kind,
            "append_finding": args.append_finding,
            "update_north_star": args.update_north_star,
            "tags": args.tags or [],
            "session_id": args.session_id,
            "harness": args.harness,
            "expected_rev": args.expected_rev,
        }
        res = store.retain_memory(body)
        if as_json:
            _print_json(res)
        else:
            red = f" (redacted={res['redactions']})" if res.get("redactions") else ""
            bel_note = f" | belief={res['belief']['id']}[{res['belief']['status']}]" if res.get("belief") else ""
            print(f"[ok] Retained {args.kind} (rev={res['rev']}){bel_note}{red}: {res['event']['summary']}")
        return 0

    if args.command == "recall":
        res = store.recall(
            args.query,
            branch_id=args.branch_id,
            include_graveyard=not args.no_graveyard,
            max_chars=args.max_chars,
            top_k=args.top_k,
        )
        if as_json:
            _print_json(res)
        else:
            print(res["rendered"])
        return 0

    if args.command == "reflect":
        res = store.reflect(max_chars=args.max_chars)
        if as_json:
            _print_json(res)
        else:
            print(res["rendered"])
        return 0

    raise ValidationError(f"Unknown command: {args.command}")


def _cmd_ops(args: argparse.Namespace, store: CockpitStore) -> int:
    as_json = bool(args.json)
    if args.command == "log":
        return _execute_log_run(args, store, as_json)

    if args.command == "diff":
        _print_json(paired_diff_from_payload(store.get_merged_payload(), store._repo_root(), args.node_a, args.node_b))
        return 0

    if args.command == "directive":
        if args.directive_cmd == "list":
            res = store.list_directives(args.status, args.target_kind, args.target_id)
        else:
            keys = ("id", "kind", "target_kind", "target_id", "text", "author", "resolution_note",
                    "session_id", "expected_rev", "expected_branch_rev")
            body = {key: getattr(args, key) for key in keys if getattr(args, key, None) is not None}
            write = store.add_directive if args.directive_cmd == "add" else store.resolve_directive
            res = write(dict(body, harness="cli"), include_data=False)
        _print_json(res)
        return 0

    if args.command == "import":
        m_cols = [c.strip() for c in args.metric_cols.split(",") if c.strip()] if args.metric_cols else None
        p_cols = [c.strip() for c in args.param_cols.split(",") if c.strip()] if args.param_cols else None
        res = import_runs(
            store,
            args.source,
            branch_id=args.branch_id,
            tier=args.tier,
            id_col=args.id_col,
            metric_cols=m_cols,
            param_cols=p_cols,
            seed_col=args.seed_col,
            group_col=args.group_col,
            url_col=args.url_col,
            status_col=args.status_col,
            glob_pattern=args.glob_pattern,
            dry_run=args.dry_run,
            session_id=args.session_id,
        )
        if as_json:
            _print_json(res)
        elif res.get("dry_run"):
            print(f"[dry-run] Parsed {res['count']} runs from {res['source']} (kind={res['source_kind']})")
            for item in res.get("preview", [])[:8]:
                print(f"  - {item['id']} metrics={item.get('metrics')} params={item.get('params')}")
        else:
            print(
                f"[ok] Imported {res['count']} runs ({res['created']} created, {res['updated']} updated, "
                f"kind={res['source_kind']}, rev={res['rev']})"
            )
        if res.get("errors"):
            if not as_json:
                for error in res["errors"]:
                    print(f"[error] {error}", file=sys.stderr)
            return 1
        return 0

    if args.command in ("pull", "refresh"):
        res = store.refresh_remote()
        if as_json:
            _print_json(res)
        else:
            if res.get("ok"):
                data = res.get("data") or {}
                n_q = len(data.get("queues") or [])
                n_disc = len(data.get("discovered_nodes") or [])
                print(
                    f"[ok] Synced ({res.get('duration_ms')}ms) at {res.get('fetched_at')} "
                    f"| queues={n_q} discovered={n_disc}"
                )
            else:
                print(f"[warn] Sync failed: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if args.command == "export":
        html_str, default_name = store.export_static_html()
        out_path = Path(args.out).expanduser().resolve() if args.out else (Path.cwd() / default_name).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html_str, encoding="utf-8")
        if as_json:
            _print_json({"ok": True, "path": str(out_path), "bytes": len(html_str.encode("utf-8"))})
        else:
            print(f"[ok] Exported offline snapshot -> {out_path} ({len(html_str.encode('utf-8')):,} bytes)")
        return 0

    if args.command == "doctor":
        diag = store.diagnose()
        if as_json:
            _print_json(diag)
        else:
            icons = {"ok": "✓", "warn": "!", "error": "✗"}
            print(f"LabTree Doctor · {diag['data_dir']}")
            for c in diag["checks"]:
                ic = icons.get(c["status"], "?")
                print(f"  [{ic}] {c['name']:<18} {c['detail']}")
            summary = f"{len(diag['checks'])} checks · {diag['errors']} errors · {diag['warnings']} warnings"
            print(f"Summary: {summary}")
        return 0 if diag["ok"] else 1

    raise ValidationError(f"Unknown command: {args.command}")


def _cmd_projects(args: argparse.Namespace) -> int:
    if args.projects_cmd == "list":
        projects = list_projects(include_missing=args.include_missing)
        if args.json:
            _print_json({"ok": True, "projects": projects})
        else:
            print(f"Projects ({len(projects)})")
            for entry in projects:
                print(f"- {entry['slug']}  {entry['title']}  {entry['data_dir']}")
    elif args.projects_cmd == "register":
        entry = register_project(args.path or args.dir or Path.cwd(), slug=args.slug,
                                 project=args.project, title=args.title)
        if args.json:
            _print_json({"ok": True, "project": entry})
        else:
            verb = "Skipped" if entry.get("skipped") else "Registered"
            print(f"{verb} {entry['slug']}  {entry['data_dir']}")
    else:
        removed = unregister_project(args.target)
        if args.json:
            _print_json({"ok": removed, "removed": removed, "target": args.target})
        elif removed:
            print(f"Unregistered {args.target}")
        else:
            print(f"Project not found: {args.target}", file=sys.stderr)
        return 0 if removed else 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "init":
        args._explicit_metric_kind = args.metric_kind is not None
        if args.metric_kind is None:
            args.metric_kind = "scalar" if args.metric_key else "ratio"

    explicit_dir = getattr(args, "sub_dir", None) or getattr(args, "root_dir", None)
    as_json = bool(getattr(args, "sub_json", False) or getattr(args, "root_json", False))
    args.dir = explicit_dir
    args.json = as_json

    try:
        if args.command == "init":
            return _init_project(args)

        if args.command == "projects":
            return _cmd_projects(args)

        if args.command == "demo":
            return _run_demo(args)

        if args.command == "scan":
            report = scan_repo(args.repo, max_depth=args.max_depth, max_items=args.max_items)
            if as_json:
                _print_json({"ok": True, **report})
            else:
                print(f"LabTree Scan · {report['repo']}")
                print(f"  Suggested adapter : {report['suggested_adapter']}")
                print(f"  Result files      : {len(report['sample_result_files'])} | Tabular: {len(report['candidate_tabular_files'])} | Hydra: {len(report['candidate_hydra_dirs'])}")
                if report["detected_numeric_metric_keys"]:
                    top_m = ", ".join(m["key"] for m in report["detected_numeric_metric_keys"][:6])
                    print(f"  Numeric metrics   : {top_m}")
                print(f"  Suggested init    : {report['suggested_init_cmd']}")
                for cmd in report.get("suggested_import_cmds") or []:
                    print(f"  Suggested import  : {cmd}")
            return 0

        if args.command == "setup":
            return _handle_setup(args)

        data_dir = resolve_data_dir(explicit_dir, for_init=False)
        if args.command == "open":
            return _serve_and_optionally_open(
                data_dir,
                host=args.host,
                port=args.port,
                port_fallback=not args.no_port_fallback,
                open_browser=not args.no_browser,
                watch=bool(args.watch),
                auto_adopt=bool(args.auto_adopt),
                watch_interval=args.watch_interval,
                watch_branch=args.watch_branch,
                watch_imports=args.watch_imports,
                hub=bool(args.hub),
            )

        if args.command == "mcp":
            return run_mcp_stdio(data_dir)

        store = CockpitStore(data_dir)
        return _handle_store_command(args, store)

    except ConflictError as exc:
        if as_json:
            _print_json(exc.to_dict())
        else:
            print(f"[conflict] {exc}", file=sys.stderr)
        return 2
    except RefreshBusyError as exc:
        if as_json:
            _print_json(exc.to_dict())
        else:
            print(f"[busy] {exc}", file=sys.stderr)
        return 1
    except (ValidationError, NotFoundError, ValueError, KeyError, FileNotFoundError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"[error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
