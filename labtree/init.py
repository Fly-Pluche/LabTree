"""Project initialization and temporary demo lifecycle."""
from __future__ import annotations

import argparse
import inspect
import json
import shutil
import tempfile
import threading
import webbrowser
from pathlib import Path
from typing import Any

from .adapter import load_adapter
from .paths import resolve_data_dir
from .redact import redact_inplace
from .registry import register_project
from .schema import now_iso
from .server import create_server
from .store import CockpitStore, ValidationError, atomic_write_json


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
    detail_level = str(getattr(args, "detail_level", "lite") or "lite").strip().lower()
    detail_level = "lite" if detail_level == "lite" else "full"
    ui_lang = str(getattr(args, "ui_lang", "en") or "en").strip().lower()
    if ui_lang not in ("en", "zh"):
        ui_lang = "en"

    metric_kind = str(getattr(args, "metric_kind", "ratio") or "ratio").strip().lower()
    metric_key = getattr(args, "metric_key", None)
    if metric_key and not getattr(args, "_explicit_metric_kind", False):
        metric_kind = "scalar"

    higher_is_better = not bool(getattr(args, "lower_is_better", False))
    unit = str(getattr(args, "unit", "") or "").strip()

    if metric_kind == "scalar":
        s_key = (metric_key or "val_loss").strip()
        default_label = s_key.replace("_", " ").title()
        metric_label = (args.metric_label or default_label).strip()
        primary_metric: dict[str, Any] = {
            "kind": "scalar",
            "key": s_key,
            "format": "number",
            "label": metric_label,
            "unit": unit,
            "higher_is_better": higher_is_better,
        }
    else:
        metric_label = (args.metric_label or ("通过率" if ui_lang == "zh" else "Pass Rate")).strip()
        primary_metric = {
            "kind": "ratio",
            "numerator_key": args.numerator_key,
            "denominator_key": args.denominator_key,
            "completed_key": "completed",
            "format": "percent",
            "label": metric_label,
            "unit": unit,
            "higher_is_better": higher_is_better,
        }

    is_zh = ui_lang == "zh"
    refresh_lbl = (
        (f"刷新 {args.ssh_host}" if args.ssh_host else "刷新实测")
        if is_zh
        else (f"Sync {args.ssh_host}" if args.ssh_host else "Sync Runs")
    )

    project_cfg: dict[str, Any] = {
        "project": project_name,
        "title": title,
        "adapter": adapter_name,
        "detail_level": detail_level,
        "read_only_ui": True,
        "ui_lang": ui_lang,
        "remote_label": args.ssh_host or ("local" if adapter_name in ("local_json", "local") else "remote"),
        "refresh_button_label": refresh_lbl,
        "primary_metric": primary_metric,
        "secondary_metrics": [],
        "small_sample_threshold": args.small_sample_threshold,
        "small_sample_label": "小样本" if is_zh else "Smoke",
        "baseline_label": "基线" if is_zh else "Baseline",
    }

    if adapter_name in ("local_json", "local"):
        project_cfg["runs_dir"] = args.runs_dir or "../runs"
        project_cfg["summary_glob"] = args.summary_glob or "*/summary.json"
        project_cfg["auto_ingest"] = {
            "enabled": True,
            "auto_adopt": True,
            "max_branch_nodes": 12,
            "interval_sec": 10,
        }
    elif adapter_name in ("ssh_readonly", "ssh"):
        project_cfg["ssh_host"] = args.ssh_host or ""
        project_cfg["remote_runs_dir"] = args.remote_runs_dir or ""
        project_cfg["remote_queues_dir"] = args.remote_queues_dir or ""
        project_cfg["summary_filename"] = "summary.json"
        project_cfg["queue_status_filename"] = "queue-status.json"
        project_cfg["timeout_sec"] = 8

    data_dir.mkdir(parents=True, exist_ok=True)
    redact_inplace(project_cfg)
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
        p0_q = args.question or f"What is the highest-leverage P0 hypothesis for {project_name}?"
        hero_sub = "Use branches to capture divergent hypotheses, pivot triggers, and decision gates."
        queued_hint = "Log your first run via `labtree log` / `labtree import`, or add branches via UI (+ New)."
        initial_state["north_star"].update({
            "p0_question": p0_q,
            "hero_sub": hero_sub,
            "queued_hint": queued_hint,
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
                "purpose": "Establish a clean, reproducible reference baseline before branching experiments.",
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

    redact_inplace(initial_state)
    atomic_write_json(state_file, initial_state)
    try:
        register_project(data_dir, project=project_name, title=title)
    except Exception:
        pass
    if adapter_name == "demo":
        CockpitStore(data_dir).refresh_remote()

    result = {
        "ok": True,
        "data_dir": str(data_dir),
        "project_file": str(project_file),
        "state_file": str(state_file),
        "project": project_name,
        "adapter": adapter_name,
        "detail_level": detail_level,
        "read_only_ui": True,
        "primary_metric": primary_metric,
        "ui_lang": ui_lang,
    }
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[ok] Initialized LabTree cockpit in {data_dir}")
        print(f"     project : {project_name} (adapter={adapter_name}, metric={metric_label} [{metric_kind}])")
        print(f"     next    : labtree open --dir {data_dir}")
    return 0


def _serve_and_optionally_open(
    data_dir: Path,
    *,
    host: str,
    port: int,
    port_fallback: bool,
    open_browser: bool,
    watch: bool = False,
    auto_adopt: bool = False,
    watch_interval: float | None = None,
    watch_branch: str | None = None,
    watch_imports: list[str] | None = None,
    hub: bool = True,
) -> int:
    srv, actual_port = create_server(
        data_dir,
        host=host,
        port=port,
        port_fallback=port_fallback,
        watch=watch,
        auto_adopt=auto_adopt,
        watch_interval=watch_interval,
        watch_branch=watch_branch,
        watch_imports=watch_imports,
        **({"hub": hub} if "hub" in inspect.signature(create_server).parameters else {}),
    )
    meta = srv.store.adapter.get_meta()
    title = str(meta.get("title") or meta.get("project") or "LabTree Cockpit")
    url = f"http://{srv.server_address[0]}:{actual_port}/"
    print("╭──────────────────────────────────────────────────────╮", flush=True)
    print(f"│  {title[:48]:<48}    │", flush=True)
    print(f"│  URL : {url:<45} │", flush=True)
    print(f"│  Data: {str(srv.store.base_dir)[-45:]:<45} │", flush=True)
    if srv.auto_ingest is not None:
        ai_info = f"ON ({srv.auto_ingest.interval_sec:.0f}s, adopt={'yes' if srv.auto_ingest.auto_adopt else 'no'})"
        print(f"│  Sync: {ai_info:<45} │", flush=True)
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
