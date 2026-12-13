"""LabTree CLI — Zero-dependency visual experiment branch tree & multi-agent research cockpit."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from typing import Any

from . import __version__
from .adapter import BUILTIN_ADAPTERS, load_adapter
from .mcp_server import run_mcp_stdio
from .schema import (
    BELIEF_EVIDENCE_KINDS,
    BELIEF_STATUSES,
    BRANCH_PRIORITY_VALUES,
    BRANCH_STATUSES,
    MEMORY_EVENT_KINDS,
    NODE_STATUSES,
    PRIORITY_VALUES,
    SESSION_HARNESSES,
    VIEW_KINDS,
    now_iso,
)
from .server import DEFAULT_HOST, DEFAULT_PORT, create_server
from .store import (
    CockpitStore,
    ConflictError,
    NotFoundError,
    RefreshBusyError,
    ValidationError,
    atomic_write_json,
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


def resolve_data_dir(explicit_dir: Path | None, *, for_init: bool = False) -> Path:
    """Resolve the cockpit data directory (`.experiments/`), git-style auto-discovery."""
    if explicit_dir is not None:
        p = Path(explicit_dir).expanduser().resolve()
        if for_init:
            if p.name == ".experiments" or (p / "project.json").is_file() or (p / "state.json").is_file():
                return p
            return (p / ".experiments").resolve()
        if (p / "project.json").is_file() or (p / "state.json").is_file():
            return p
        if (p / ".experiments").is_dir():
            return (p / ".experiments").resolve()
        return p

    cwd = Path.cwd().resolve()
    if for_init:
        return cwd if cwd.name == ".experiments" else (cwd / ".experiments").resolve()

    if (cwd / ".experiments" / "state.json").is_file() or (cwd / ".experiments" / "project.json").is_file():
        return (cwd / ".experiments").resolve()
    if (cwd / "state.json").is_file() or (cwd / "project.json").is_file():
        return cwd

    for parent in cwd.parents:
        cand = parent / ".experiments"
        if (cand / "state.json").is_file() or (cand / "project.json").is_file():
            return cand.resolve()

    return (cwd / ".experiments").resolve()


def _init_project(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    explicit = args.dir
    data_dir = resolve_data_dir(explicit, for_init=True)
    if getattr(args, "in_place", False) and explicit is not None:
        data_dir = Path(explicit).expanduser().resolve()

    project_file = data_dir / "project.json"
    state_file = data_dir / "state.json"

    if (project_file.exists() or state_file.exists()) and not args.force:
        raise ValidationError(
            f"Cockpit already initialized in {data_dir}. Pass --force to overwrite."
        )

    repo_root = data_dir.parent if data_dir.name == ".experiments" else data_dir
    project_name = (args.project or repo_root.name or "project").strip()
    title = (args.title or f"{project_name} · Experiment Branch Tree").strip()
    adapter_name = str(args.adapter or "local_json").strip()
    metric_label = (args.metric_label or "Pass Rate").strip()

    project_cfg: dict[str, Any] = {
        "project": project_name,
        "title": title,
        "adapter": adapter_name,
        "remote_label": args.ssh_host or ("local" if adapter_name in ("local_json", "local") else "remote"),
        "refresh_button_label": f"刷新 {args.ssh_host}" if args.ssh_host else "刷新实测",
        "primary_metric": {
            "kind": "ratio",
            "numerator_key": args.numerator_key,
            "denominator_key": args.denominator_key,
            "completed_key": "completed",
            "format": "percent",
            "label": metric_label,
            "unit": "",
            "higher_is_better": True,
        },
        "secondary_metrics": [],
        "small_sample_threshold": args.small_sample_threshold,
        "small_sample_label": "小样本",
        "baseline_label": "基线",
    }

    if adapter_name in ("local_json", "local"):
        project_cfg["runs_dir"] = args.runs_dir or "../runs"
        project_cfg["summary_glob"] = args.summary_glob or "*/summary.json"
    elif adapter_name in ("ssh_readonly", "ssh"):
        project_cfg["ssh_host"] = args.ssh_host or ""
        project_cfg["remote_runs_dir"] = args.remote_runs_dir or ""
        project_cfg["remote_queues_dir"] = args.remote_queues_dir or ""
        project_cfg["summary_filename"] = "summary.json"
        project_cfg["queue_status_filename"] = "queue-status.json"
        project_cfg["timeout_sec"] = 8

    data_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(project_file, project_cfg)

    adapter = load_adapter(data_dir)
    if adapter_name == "demo":
        initial_state = adapter.default_state()
    else:
        stamp = now_iso()
        initial_state = adapter.default_state()
        initial_state["project"] = project_name
        initial_state["title"] = title
        initial_state["updated_at"] = stamp
        initial_state["story"] = {
            "hero_question": args.question or f"What is the highest-leverage P0 hypothesis for {project_name}?",
            "hero_sub": "Use branches to capture divergent hypotheses, pivot triggers, and decision gates.",
            "active_node_id": "",
            "queued_hint": "Add your first baseline & divergent branches via UI (+ 新建分支) or `labtree branch create`.",
        }
        initial_state["north_star"].update({
            "p0_question": initial_state["story"]["hero_question"],
            "hero_sub": initial_state["story"]["hero_sub"],
            "metric_label": metric_label,
        })
        initial_state["branches"] = [
            {
                "id": "br_baseline",
                "parent_id": None,
                "title": "Baseline Establishment",
                "subtitle": "Initial reference point",
                "status": "planned",
                "priority": "P0",
                "view_kind": "summary",
                "rationale": "Establish a clean, reproducible baseline before branching experiments.",
                "changes": "Default configuration without experimental modifications.",
                "findings": ["Record baseline metrics and caveats here before pivoting."],
                "decision_gate": "Once baseline is verified, fork divergent hypothesis branches from here.",
                "node_ids": [],
                "owner_session_id": None,
                "created_at": stamp,
                "updated_at": stamp,
            }
        ]

    atomic_write_json(state_file, initial_state)
    store = CockpitStore(data_dir)
    if adapter_name == "demo":
        store.refresh_remote()

    result = {
        "ok": True,
        "data_dir": str(data_dir),
        "project_file": str(project_file),
        "state_file": str(state_file),
        "project": project_name,
        "adapter": adapter_name,
    }
    if as_json:
        _print_json(result)
    else:
        print(f"[ok] Initialized LabTree cockpit in {data_dir}")
        print(f"     project : {project_name} (adapter={adapter_name})")
        print(f"     next    : labtree open --dir {data_dir}")
    return 0


def _serve_and_optionally_open(
    data_dir: Path,
    *,
    host: str,
    port: int,
    port_fallback: bool,
    open_browser: bool,
) -> int:
    srv, actual_port = create_server(data_dir, host=host, port=port, port_fallback=port_fallback)
    meta = srv.store.adapter.get_meta()
    title = str(meta.get("title") or meta.get("project") or "LabTree Cockpit")
    url = f"http://{srv.server_address[0]}:{actual_port}/"
    print("╭──────────────────────────────────────────────────────╮", flush=True)
    print(f"│  {title[:48]:<48}    │", flush=True)
    print(f"│  URL : {url:<45} │", flush=True)
    print(f"│  Data: {str(srv.store.base_dir)[-45:]:<45} │", flush=True)
    print("╰──────────────────────────────────────────────────────╯", flush=True)

    if open_browser:
        threading.Timer(0.35, lambda: webbrowser.open(url)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[labtree] Server stopped.", flush=True)
    finally:
        srv.server_close()
    return 0


def _run_demo(args: argparse.Namespace) -> int:
    tmp_dir = Path(tempfile.mkdtemp(prefix="labtree-demo-"))
    try:
        project_cfg = {
            "project": "CodeAgent-Bench",
            "title": "LabTree Demo · CodeAgent Reasoning & Routing Study",
            "adapter": "demo",
        }
        atomic_write_json(tmp_dir / "project.json", project_cfg)
        store = CockpitStore(tmp_dir)
        atomic_write_json(store.state_path, store.adapter.default_state())
        store.refresh_remote()
        return _serve_and_optionally_open(
            tmp_dir,
            host=args.host,
            port=args.port,
            port_fallback=not args.no_port_fallback,
            open_browser=not args.no_browser,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def build_parser() -> argparse.ArgumentParser:
    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument(
        "--dir",
        dest="sub_dir",
        type=Path,
        default=None,
        help="Cockpit data dir or repo root (auto-detects .experiments/ if omitted)",
    )
    sub_common.add_argument(
        "--json",
        dest="sub_json",
        action="store_true",
        default=False,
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

    # init
    p_init = sub.add_parser("init", parents=[sub_common], help="Initialize a new .experiments/ cockpit (zero .md files)")
    p_init.add_argument("--project", default=None, help="Short project name")
    p_init.add_argument("--title", default=None, help="Cockpit title shown in UI topbar")
    p_init.add_argument(
        "--adapter",
        default="local_json",
        choices=sorted(BUILTIN_ADAPTERS.keys()),
        help="Built-in adapter (default: local_json)",
    )
    p_init.add_argument("--metric-label", default="Pass Rate", help="Primary metric display label")
    p_init.add_argument("--numerator-key", default="passed", help="Primary metric numerator key")
    p_init.add_argument("--denominator-key", default="total", help="Primary metric denominator key")
    p_init.add_argument("--small-sample-threshold", type=int, default=20, help="Small-sample warning threshold")
    p_init.add_argument("--question", default=None, help="Initial P0 research question")
    p_init.add_argument("--runs-dir", default=None, help="[local_json] Directory of run summaries (default: ../runs)")
    p_init.add_argument("--summary-glob", default=None, help="[local_json] Glob for run summaries (default: */summary.json)")
    p_init.add_argument("--ssh-host", default=None, help="[ssh_readonly] SSH host or ~/.ssh/config alias")
    p_init.add_argument("--remote-runs-dir", default=None, help="[ssh_readonly] Remote directory with run summaries")
    p_init.add_argument("--remote-queues-dir", default=None, help="[ssh_readonly] Remote directory with queue-status.json")
    p_init.add_argument("--in-place", action="store_true", help="Write directly into --dir without appending .experiments/")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing project.json/state.json")

    # open
    p_open = sub.add_parser("open", parents=[sub_common], help="Start the local visual cockpit server")
    p_open.add_argument("--host", default=DEFAULT_HOST, help="Loopback bind host (127.0.0.1 or localhost)")
    p_open.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port to bind (default: {DEFAULT_PORT})")
    p_open.add_argument("--no-browser", action="store_true", help="Do not auto-open browser tab")
    p_open.add_argument("--no-port-fallback", action="store_true", help="Fail if port is busy instead of incrementing")

    # demo
    p_demo = sub.add_parser("demo", parents=[sub_common], help="Launch interactive zero-config demo cockpit")
    p_demo.add_argument("--host", default=DEFAULT_HOST, help="Loopback bind host (127.0.0.1 or localhost)")
    p_demo.add_argument("--port", type=int, default=8787, help="Demo server port (default: 8787)")
    p_demo.add_argument("--no-browser", action="store_true", help="Do not auto-open browser tab")
    p_demo.add_argument("--no-port-fallback", action="store_true", help="Fail if port is busy")

    # brief
    p_brief = sub.add_parser("brief", parents=[sub_common], help="Print <=500-token alignment brief for agents/humans")
    p_brief.add_argument("--max-chars", type=int, default=1600, help="Max character budget")

    # retain (Research Memory low-friction write path)
    p_retain = sub.add_parser("retain", parents=[sub_common], help="Retain a research action, observation, decision, caveat, or pivot")
    p_retain.add_argument("summary", help="Concise description of the action, observation, or pivot")
    p_retain.add_argument("--kind", default="action", choices=sorted(MEMORY_EVENT_KINDS), help="Memory event kind (default: action)")
    p_retain.add_argument("--branch-id", default=None, help="Associated branch ID")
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

    # recall (Multi-signal BM25 + DAG graph + Graveyard warnings)
    p_recall = sub.add_parser("recall", parents=[sub_common], help="Recall relevant beliefs, branches, runs & graveyard warnings")
    p_recall.add_argument("query", nargs="?", default="", help="Search query (EN or Chinese)")
    p_recall.add_argument("--branch-id", default=None, help="Anchor graph expansion on a specific branch ID")
    p_recall.add_argument("--no-graveyard", action="store_true", help="Omit graveyard safety warnings")
    p_recall.add_argument("--top-k", type=int, default=8, help="Max ranked hits to inspect (1..25)")
    p_recall.add_argument("--max-chars", type=int, default=2400, help="Max rendered character budget")

    # reflect (Zero-LLM structured reflection packet)
    p_reflect = sub.add_parser("reflect", parents=[sub_common], help="Surface contradictions, graveyard leaks, caveats & stale frontiers")
    p_reflect.add_argument("--max-chars", type=int, default=3200, help="Max rendered character budget")

    # belief ...
    p_bel = sub.add_parser("belief", parents=[sub_common], help="Evidence-backed Research Beliefs CRUD")
    bel_sub = p_bel.add_subparsers(dest="belief_cmd", required=True)

    p_bel_list = bel_sub.add_parser("list", parents=[sub_common], help="List research beliefs")
    p_bel_list.add_argument("--status", default=None, choices=sorted(BELIEF_STATUSES), help="Filter by belief status")
    p_bel_list.add_argument("--branch-id", default=None, help="Filter by linked branch ID")

    p_bel_up = bel_sub.add_parser("upsert", parents=[sub_common], help="Create or update an evidence-backed belief")
    p_bel_up.add_argument("--id", default=None, help="Existing belief ID to update, or custom ID for new belief")
    p_bel_up.add_argument("--claim", default=None, help="Belief statement (required when creating)")
    p_bel_up.add_argument("--status", default=None, choices=sorted(BELIEF_STATUSES), help="Explicit belief status")
    p_bel_up.add_argument("--confidence", type=float, default=None, help="Confidence score in [0.0, 1.0]")
    p_bel_up.add_argument("--branch-id", dest="branch_ids", action="append", default=None, help="Linked branch ID (repeatable)")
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

    # mcp (zero-dependency stdio MCP server)
    sub.add_parser("mcp", parents=[sub_common], help="Start zero-dependency stdio MCP server for Codex / Antigravity / Claude Code / Cursor")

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
    p_s_claim.add_argument("--branch", dest="branch_ids", action="append", default=None, help="Branch ID to claim (repeatable)")
    p_s_claim.add_argument("--node", dest="node_ids", action="append", default=None, help="Node ID to link (repeatable)")
    p_s_claim.add_argument("--ttl", dest="ttl_sec", type=int, default=3600, help="Heartbeat TTL in seconds")
    p_s_claim.add_argument("--no-branch-owner", action="store_true", help="Do not overwrite branch owner_session_id")
    p_s_claim.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_s_handoff = sess_sub.add_parser("handoff", parents=[sub_common], help="Structured session handoff")
    p_s_handoff.add_argument("--session-id", required=True, help="Current session ID")
    p_s_handoff.add_argument("--to-session-id", default=None, help="Next session ID (optional)")
    p_s_handoff.add_argument("--branch-id", default=None, help="Target branch ID (optional)")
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

    # branch ...
    p_br = sub.add_parser("branch", parents=[sub_common], help="Experiment branch tree CRUD")
    br_sub = p_br.add_subparsers(dest="branch_cmd", required=True)

    br_sub.add_parser("list", parents=[sub_common], help="List all branches")

    p_b_create = br_sub.add_parser("create", parents=[sub_common], help="Create a branch")
    p_b_create.add_argument("--id", default=None, help="Custom branch ID (optional)")
    p_b_create.add_argument("--title", required=True, help="Branch title")
    p_b_create.add_argument("--subtitle", default="", help="Short subtitle")
    p_b_create.add_argument("--parent-id", default=None, help="Parent branch ID")
    p_b_create.add_argument("--status", default="planned", choices=sorted(BRANCH_STATUSES | {"done"}), help="Status")
    p_b_create.add_argument("--priority", default="normal", choices=sorted(BRANCH_PRIORITY_VALUES), help="Priority")
    p_b_create.add_argument("--view-kind", default="summary", choices=sorted(VIEW_KINDS), help="Card view style")
    p_b_create.add_argument("--rationale", default="", help="Why this branch exists (pivot trigger)")
    p_b_create.add_argument("--changes", default="", help="Key variable / code / hyperparam change")
    p_b_create.add_argument("--finding", dest="findings", action="append", default=None, help="Key finding (repeatable)")
    p_b_create.add_argument("--decision-gate", default="", help="Go/No-Go decision threshold")
    p_b_create.add_argument("--node-id", dest="node_ids", action="append", default=None, help="Linked node ID (repeatable)")
    p_b_create.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_create.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_b_update = br_sub.add_parser("update", parents=[sub_common], help="Update an existing branch")
    p_b_update.add_argument("--id", required=True, help="Branch ID")
    p_b_update.add_argument("--title", default=None, help="Branch title")
    p_b_update.add_argument("--subtitle", default=None, help="Subtitle")
    p_b_update.add_argument("--parent-id", default=None, help="Parent branch ID ('' to make root)")
    p_b_update.add_argument("--status", default=None, choices=sorted(BRANCH_STATUSES | {"done"}), help="Status")
    p_b_update.add_argument("--priority", default=None, choices=sorted(BRANCH_PRIORITY_VALUES), help="Priority")
    p_b_update.add_argument("--view-kind", default=None, choices=sorted(VIEW_KINDS), help="Card view style")
    p_b_update.add_argument("--rationale", default=None, help="Rationale / trigger")
    p_b_update.add_argument("--changes", default=None, help="Key changes")
    p_b_update.add_argument("--decision-gate", default=None, help="Decision gate")
    p_b_update.add_argument("--append-finding", default=None, help="Append one key finding")
    p_b_update.add_argument("--node-id", dest="node_ids", action="append", default=None, help="Overwrite linked node IDs")
    p_b_update.add_argument("--owner-session-id", default=None, help="Owner session ID")
    p_b_update.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_update.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_b_find = br_sub.add_parser("add-finding", parents=[sub_common], help="Append a key finding to a branch")
    p_b_find.add_argument("--id", required=True, help="Branch ID")
    p_b_find.add_argument("--finding", required=True, help="Finding text")
    p_b_find.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_find.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_b_del = br_sub.add_parser("delete", parents=[sub_common], help="Delete a branch")
    p_b_del.add_argument("--id", required=True, help="Branch ID")
    p_b_del.add_argument("--mode", default="reparent", choices=("reparent", "cascade"), help="Child handling mode")
    p_b_del.add_argument("--session-id", default=None, help="Operator session ID")
    p_b_del.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    # node ...
    p_node = sub.add_parser("node", parents=[sub_common], help="Experiment node adoption & updates")
    node_sub = p_node.add_subparsers(dest="node_cmd", required=True)

    p_n_adopt = node_sub.add_parser("adopt", parents=[sub_common], help="Adopt a discovered unadopted run into state")
    p_n_adopt.add_argument("--id", required=True, help="Discovered node ID")
    p_n_adopt.add_argument("--branch-id", default=None, help="Attach to branch ID")
    p_n_adopt.add_argument("--stage", default=None, help="Target stage ID")
    p_n_adopt.add_argument("--parent", dest="parents", action="append", default=None, help="Parent node ID (repeatable)")
    p_n_adopt.add_argument("--pivot-badge", default=None, help="Causality badge")
    p_n_adopt.add_argument("--plain-name", default=None, help="Human-readable short name")
    p_n_adopt.add_argument("--title", default=None, help="Full title")
    p_n_adopt.add_argument("--status", default=None, choices=sorted(NODE_STATUSES), help="Explicit status override")
    p_n_adopt.add_argument("--priority", default=None, choices=sorted(PRIORITY_VALUES), help="Priority")
    p_n_adopt.add_argument("--session-id", default=None, help="Operator session ID")
    p_n_adopt.add_argument("--expected-rev", type=int, default=None, help="Optimistic CAS rev")

    p_n_upd = node_sub.add_parser("update", parents=[sub_common], help="Update an existing node")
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

    return parser


def _handle_store_command(args: argparse.Namespace, store: CockpitStore) -> int:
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
                "brief": store.brief(max_chars=args.max_chars),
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

    if args.command == "belief":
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
            # Strip None optional fields so updates don't overwrite unless passed
            clean_body = {k: v for k, v in body.items() if v is not None}
            res = store.upsert_belief(clean_body)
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
            })
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Deleted belief {res['deleted_id']} (rev={res['rev']})")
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

    if args.command == "session":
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
            body: dict[str, Any] = {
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
            res = store.claim_session(body)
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
            res = store.handoff_session(body)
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
            })
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Released session {args.session_id} (rev={res['rev']})")
            return 0

    if args.command == "branch":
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
            body = {
                "id": args.id,
                "title": args.title,
                "subtitle": args.subtitle,
                "parent_id": args.parent_id,
                "status": args.status,
                "priority": args.priority,
                "view_kind": args.view_kind,
                "rationale": args.rationale,
                "changes": args.changes,
                "findings": args.findings or [],
                "decision_gate": args.decision_gate,
                "node_ids": args.node_ids or [],
                "session_id": args.session_id,
                "expected_rev": args.expected_rev,
            }
            res = store.create_branch(body)
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Created branch {res['branch']['id']} (rev={res['rev']})")
            return 0

        if args.branch_cmd == "update":
            body = {"id": args.id, "expected_rev": args.expected_rev}
            for field in (
                "title",
                "subtitle",
                "parent_id",
                "status",
                "priority",
                "view_kind",
                "rationale",
                "changes",
                "decision_gate",
                "append_finding",
                "node_ids",
                "owner_session_id",
                "session_id",
            ):
                val = getattr(args, field, None)
                if val is not None:
                    body[field] = val
            res = store.update_branch(body)
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Updated branch {args.id} (rev={res['rev']})")
            return 0

        if args.branch_cmd == "add-finding":
            res = store.add_branch_finding(
                args.id,
                args.finding,
                expected_rev=args.expected_rev,
                session_id=args.session_id,
            )
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Appended finding to {args.id} (rev={res['rev']})")
            return 0

        if args.branch_cmd == "delete":
            res = store.delete_branch({
                "id": args.id,
                "mode": args.mode,
                "session_id": args.session_id,
                "expected_rev": args.expected_rev,
            })
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Deleted branch ({args.mode}): {', '.join(res['deleted_ids'])} (rev={res['rev']})")
            return 0

    if args.command == "node":
        if args.node_cmd == "adopt":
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
            res = store.update_node(body)
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Adopted node {res['node']['id']} (rev={res['rev']})")
            return 0

        if args.node_cmd == "update":
            body = {
                "action": "update",
                "id": args.id,
                "expected_rev": args.expected_rev,
            }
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
            res = store.update_node(body)
            if as_json:
                _print_json(res)
            else:
                print(f"[ok] Updated node {args.id} (rev={res['rev']})")
            return 0

    raise ValidationError(f"Unknown command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    explicit_dir = getattr(args, "sub_dir", None) or getattr(args, "root_dir", None)
    as_json = bool(getattr(args, "sub_json", False) or getattr(args, "root_json", False))
    args.dir = explicit_dir
    args.json = as_json

    try:
        if args.command == "init":
            return _init_project(args)

        if args.command == "demo":
            return _run_demo(args)

        data_dir = resolve_data_dir(explicit_dir, for_init=False)
        if args.command == "open":
            return _serve_and_optionally_open(
                data_dir,
                host=args.host,
                port=args.port,
                port_fallback=not args.no_port_fallback,
                open_browser=not args.no_browser,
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
