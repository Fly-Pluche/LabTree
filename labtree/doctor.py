"""Read-only cockpit health checks."""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from .handoff_audit import compute_handoff_audit
from .memory_diagnostics import compute_branch_completeness, compute_north_star_drift
from .redact import scan_secrets, scan_shell_corruption
from .schema import _parent_chain_reaches

if TYPE_CHECKING:
    from .store import CockpitStore


def _has_overview_content(ov: Any) -> bool:
    return isinstance(ov, dict) and any(ov.get(key) for key in (
        "headline", "summary", "sections", "charter", "reports",
        "current_champion", "decision_matrix", "engineering_handoff",
    ))


def diagnose(store: CockpitStore) -> dict[str, Any]:
    """Run non-destructive health & integrity checks on .experiments/ state & config."""
    checks: list[dict[str, Any]] = []

    def _add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    def _report() -> dict[str, Any]:
        error_count = sum(1 for c in checks if c["status"] == "error")
        warn_count = sum(1 for c in checks if c["status"] == "warn")
        return {
            "ok": error_count == 0,
            "data_dir": str(store.base_dir),
            "detail_level": detail_level,
            "errors": error_count,
            "warnings": warn_count,
            "checks": checks,
        }

    # 1. project.json
    cfg = None
    project_file = store.base_dir / "project.json"
    if project_file.is_file():
        try:
            cfg = json.loads(project_file.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                _add("project_json", "ok", f"Loaded {project_file.name} (adapter={cfg.get('adapter') or 'generic'})")
            else:
                _add("project_json", "error", "project.json must be a JSON object")
        except (OSError, ValueError) as exc:
            _add("project_json", "error", f"Failed to parse project.json: {exc}")
    else:
        _add("project_json", "warn", "No project.json found (using GenericAdapter fallback)")

    # 2. Adapter loadability & metadata
    meta = None
    try:
        meta = store.adapter.get_meta()
        _add("adapter", "ok", f"{type(store.adapter).__name__} (project={meta.get('project')})")
    except Exception as exc:
        _add("adapter", "error", f"Adapter get_meta() failed: {exc}")

    detail_level = "full"
    for source in (cfg, getattr(store.adapter, "config", None),
                   getattr(getattr(store.adapter, "_inner", None), "config", None), meta):
        if isinstance(source, dict) and source.get("detail_level"):
            if str(source["detail_level"]).strip().lower() == "lite":
                detail_level = "lite"
            break

    # Atomic replacement allows read-only inspection without creating a lock file.
    try:
        raw = store._read_state_file_unlocked()
        state = store._normalize_snapshot_unlocked(raw)
    except (ValueError, OSError) as exc:
        _add("state_json", "error", str(exc))
        return _report()
    else:
        if raw is not None:
            _add("state_json", "ok", f"rev={raw.get('rev', 1)}, schema_version={raw.get('schema_version', 1)}")
        else:
            _add("state_json", "warn", "state.json does not exist yet (will seed default_state on first load)")

    # 4. Graph & reference integrity
    branches = state.get("branches") or []
    nodes = state.get("nodes") or []
    branch_ids = [str(b.get("id")) for b in branches if isinstance(b, dict) and b.get("id")]
    node_ids = [str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("id")]
    by_id = {str(b["id"]): b for b in branches if isinstance(b, dict) and b.get("id")}
    node_id_set = set(node_ids)

    if len(branch_ids) != len(by_id):
        _add("branch_ids_unique", "error", "Duplicate branch IDs detected")
    else:
        _add("branch_ids_unique", "ok", f"{len(branch_ids)} unique branches")

    if len(node_ids) != len(node_id_set):
        _add("node_ids_unique", "error", "Duplicate node IDs detected")
    else:
        _add("node_ids_unique", "ok", f"{len(node_ids)} unique nodes")

    # Parent pointers & DAG cycles
    dangling_parents: list[str] = []
    cycles: list[str] = []
    for b in branches:
        if not isinstance(b, dict) or not b.get("id"):
            continue
        bid = str(b["id"])
        for pid in b["parent_ids"]:
            if pid not in by_id:
                dangling_parents.append(f"{bid}->{pid}")
        if _parent_chain_reaches(by_id, bid, b["parent_ids"]):
            cycles.append(bid)
    if dangling_parents or cycles:
        parts = []
        if dangling_parents:
            parts.append(f"dangling parent_id: {', '.join(dangling_parents[:5])}")
        if cycles:
            parts.append(f"cycles involving: {', '.join(cycles[:5])}")
        _add("branch_dag", "error", "; ".join(parts))
    else:
        _add("branch_dag", "ok", "Acyclic graph with valid parent links")

    # Dangling node refs in branches
    dangling_nodes: list[str] = []
    for b in branches:
        if not isinstance(b, dict):
            continue
        for nid in (b.get("node_ids") or []):
            if str(nid) not in node_id_set:
                dangling_nodes.append(f"{b.get('id')}:{nid}")
    if dangling_nodes:
        _add("branch_node_refs", "warn", f"Unmatched node_ids in branches: {', '.join(dangling_nodes[:6])}")
    else:
        _add("branch_node_refs", "ok", "All branch node_ids resolve cleanly")

    # Sessions & stale heartbeat check
    sessions = store._compute_sessions_status(state.get("sessions") or [])
    stale_sessions = [s.get("session_id") for s in sessions if s.get("is_stale")]
    if stale_sessions:
        _add("sessions", "warn", f"{len(stale_sessions)} stale active session(s): {', '.join(str(x) for x in stale_sessions[:4])}")
    else:
        active_n = sum(1 for s in sessions if s.get("status") == "active")
        _add("sessions", "ok", f"{active_n} active, 0 stale")

    # Beliefs & graveyard contamination check
    beliefs = state.get("beliefs") or []
    belief_ids = [str(b.get("id")) for b in beliefs if isinstance(b, dict) and b.get("id")]
    grave_ids = {
        str(n.get("id"))
        for n in nodes
        if isinstance(n, dict) and n.get("id") and (n.get("is_graveyard") or n.get("status") == "invalidated")
    }
    contaminated = [
        str(b.get("id"))
        for b in beliefs
        if isinstance(b, dict)
        and b.get("status") not in ("refuted", "superseded")
        and any(str(nid) in grave_ids for nid in (b.get("supporting_nodes") or []))
    ]
    if len(belief_ids) != len(set(belief_ids)):
        _add("belief_integrity", "error", "Duplicate belief IDs detected")
    elif contaminated:
        _add("belief_integrity", "warn", f"Active belief(s) cite graveyard nodes: {', '.join(contaminated[:4])}")
    else:
        _add("belief_integrity", "ok", f"{len(belief_ids)} belief(s), 0 graveyard leaks")

    # Memory Defense secret hygiene scan
    secret_hits = scan_secrets(state, prefix="state")
    for extra_path, extra_prefix in (
        (project_file, "project"),
        (store.live_path, "live_cache"),
        (store.runtime_path, "runtime"),
    ):
        if extra_path.is_file():
            try:
                secret_hits.extend(
                    scan_secrets(json.loads(extra_path.read_text(encoding="utf-8")), prefix=extra_prefix)
                )
            except (OSError, ValueError):
                pass
    if secret_hits:
        sample = ", ".join(f"{h['path']}({h['rule']})" for h in secret_hits[:4])
        _add("secret_hygiene", "warn", f"Potential unredacted secret(s) detected: {sample}")
    else:
        _add("secret_hygiene", "ok", "0 unredacted secrets detected")

    # Shell `$0`/`$N` expansion text integrity scan
    shell_hits = scan_shell_corruption(state, prefix="state")
    if shell_hits:
        sample = ", ".join(f"{h['path']}={h['snippet']!r}" for h in shell_hits[:4])
        _add("text_integrity", "warn", f"Potential shell $ expansion corruption(s): {sample}")
    else:
        _add("text_integrity", "ok", "0 shell-expansion corruptions detected")

    # P0 branch completeness check (narrative findings without structured nodes / comparison tables)
    incomplete_p0 = compute_branch_completeness(state, nodes, detail_level=detail_level)
    if incomplete_p0:
        sample = "; ".join(f"{x['branch_id']}({','.join(x['missing'])})" for x in incomplete_p0[:4])
        _add("branch_completeness", "warn", f"{len(incomplete_p0)} P0 branch(es) missing structured records: {sample}")
    else:
        _add("branch_completeness", "ok", f"P0 branches meet {detail_level} completeness requirements")

    if detail_level == "lite":
        _add("overview_completeness", "ok", "Skipped in lite detail_level")
    elif len(branches) >= 3 and not _has_overview_content(state.get("overview")):
        _add("overview_completeness", "warn", f"Multi-branch project ({len(branches)} branches, detail_level=full) has empty overview")
    else:
        _add("overview_completeness", "ok", "Overview present or fewer than three branches")

    # North-star alignment with current active frontier
    ns_drift = compute_north_star_drift(state, nodes)
    if ns_drift:
        sample = "; ".join(str(x.get("detail") or x.get("kind")) for x in ns_drift[:3])
        _add("north_star_freshness", "warn", sample)
    else:
        _add("north_star_freshness", "ok", "North star aligned with active research frontier")

    # Overview / branch / champion freshness conflicts (only warns on real blocker conflicts)
    audit = compute_handoff_audit(state, nodes, meta)
    freshness_blockers = [
        c for c in (audit.get("freshness") or {}).get("conflicts") or []
        if c.get("severity") == "blocker"
    ]
    if freshness_blockers:
        sample = "; ".join(str(c.get("title") or c.get("kind")) for c in freshness_blockers[:3])
        _add("freshness_conflicts", "warn", f"{len(freshness_blockers)} blocker conflict(s): {sample}")
    else:
        _add("freshness_conflicts", "ok", "No overview/branch status conflicts detected")

    # Zero .md inside .experiments/
    md_files = sorted(str(p.relative_to(store.base_dir)) for p in store.base_dir.rglob("*.md")) if store.base_dir.is_dir() else []
    if md_files:
        _add("zero_md_hygiene", "warn", f"Found {len(md_files)} .md file(s) inside {store.base_dir.name}: {', '.join(md_files[:4])}")
    else:
        _add("zero_md_hygiene", "ok", f"0 markdown files inside {store.base_dir.name}")

    # Cockpit Readability & Anti-Bloat Guards
    node_by_id = {str(n["id"]): n for n in nodes if isinstance(n, dict) and n.get("id")}
    _ts_sweep_re = re.compile(r"_\d{9,}(?:_\d+)?\b")
    _neutral_sweep_re = re.compile(r"\((?:neutral|regressed|dedup|timeout)\)\s*$", re.I)

    # 1. Branch bloat (prevent dumping dozens of raw HPO/RSI inner-loop trials into one branch)
    bloated_branches: list[str] = []
    for b in branches:
        if not isinstance(b, dict) or not b.get("id"):
            continue
        active_ns = [
            node_by_id[str(nid)]
            for nid in (b.get("node_ids") or [])
            if str(nid) in node_by_id
            and node_by_id[str(nid)].get("tier") != "raw"
            and not node_by_id[str(nid)].get("is_graveyard")
            and node_by_id[str(nid)].get("status") != "invalidated"
        ]
        sweep_ns = [
            nd for nd in active_ns
            if _ts_sweep_re.search(str(nd.get("id") or ""))
            or _neutral_sweep_re.search(str(nd.get("title") or ""))
        ]
        if len(active_ns) > 12 or len(sweep_ns) >= 5:
            bloated_branches.append(f"{b['id']}({len(active_ns)} active, {len(sweep_ns)} raw-sweep)")
    if bloated_branches:
        _add(
            "branch_bloat",
            "warn",
            f"Bloated branch(es): {', '.join(bloated_branches[:4])}. "
            "Keep raw search/neutral iterations in external logs and curate <=12 milestones/champions per branch.",
        )
    else:
        _add("branch_bloat", "ok", "All branches stay concise (<=12 active nodes, no raw sweep spam)")

    # 2. Cohort consistency (prevent silently mixing incomparable eval sets inside one branch)
    mixed_cohorts: list[str] = []
    for b in branches:
        if not isinstance(b, dict) or not b.get("id"):
            continue
        done_ns = [
            node_by_id[str(nid)]
            for nid in (b.get("node_ids") or [])
            if str(nid) in node_by_id
            and not node_by_id[str(nid)].get("is_graveyard")
            and str(node_by_id[str(nid)].get("status") or "") in ("completed", "done")
            and str(node_by_id[str(nid)].get("confidence") or "") != "smoke"
        ]
        explicit_cohorts = sorted({
            str(nd.get("cohort")).strip()
            for nd in done_ns
            if isinstance(nd.get("cohort"), str) and str(nd.get("cohort")).strip()
        })
        if len(explicit_cohorts) >= 2:
            mixed_cohorts.append(f"{b['id']}({','.join(explicit_cohorts[:3])})")
    if mixed_cohorts:
        _add(
            "cohort_consistency",
            "warn",
            f"Branch(es) mix incomparable cohorts: {'; '.join(mixed_cohorts[:4])}. Split into separate branches.",
        )
    else:
        _add("cohort_consistency", "ok", "No mixed eval cohorts detected within branches")

    # 3. Metric readability (scalar boards with rich completed runs should configure secondary_metrics)
    pm_cfg = (meta or {}).get("primary_metric") if isinstance((meta or {}).get("primary_metric"), dict) else {}
    sec_cfg = (meta or {}).get("secondary_metrics") if isinstance((meta or {}).get("secondary_metrics"), list) else []
    completed_active = [
        n for n in nodes
        if isinstance(n, dict)
        and not n.get("is_graveyard")
        and str(n.get("status") or "") in ("completed", "done")
    ]
    if str(pm_cfg.get("kind") or "").lower() == "scalar" and not sec_cfg and len(completed_active) >= 2:
        prim_k = str(pm_cfg.get("key") or "")
        extra_keys: set[str] = set()
        for nd in completed_active:
            m = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
            for k, v in m.items():
                if k != prim_k and isinstance(v, (int, float)) and not isinstance(v, bool):
                    extra_keys.add(str(k))
        if len(extra_keys) >= 2:
            _add(
                "metric_readability",
                "warn",
                f"Scalar primary metric '{pm_cfg.get('label') or prim_k}' has no secondary_metrics in project.json "
                f"(found {len(extra_keys)} extra metrics like {', '.join(sorted(extra_keys)[:3])}); configure 2-3 readable columns.",
            )
        else:
            _add("metric_readability", "ok", "Metric configuration readable")
    else:
        _add("metric_readability", "ok", "Metric configuration readable")

    # 4. Label hygiene (catch Unix-timestamp dumps & broken mid-bracket truncations like '(KV-Ca')
    bad_labels: list[str] = []
    for n in nodes:
        if not isinstance(n, dict) or n.get("is_graveyard") or n.get("status") == "invalidated":
            continue
        sl = str(n.get("short_label") or "").strip()
        if not sl:
            continue
        unclosed = any(sl.count(op) > sl.count(cl) for op, cl in (("(", ")"), ("（", "）"), ("[", "]"), ("【", "】")))
        if unclosed or _ts_sweep_re.search(sl):
            bad_labels.append(f"{n.get('id')}={sl!r}")
    if bad_labels:
        _add(
            "label_hygiene",
            "warn",
            f"Found {len(bad_labels)} raw-timestamp or broken-bracket short_label(s): {', '.join(bad_labels[:4])}",
        )
    else:
        _add("label_hygiene", "ok", "All active short_labels are clean and readable")

    return _report()
