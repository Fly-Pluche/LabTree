"""Thread-safe, cross-process flock atomic CockpitStore with CAS rev, refresh lock, and multi-session sync."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .adapter import ProjectAdapter
from .doctor import diagnose
from .exporter import (
    BUNDLED_WEB_DIR,
    export_static_html as _export_static_html,
    resolve_html_path as _resolve_html_path,
    resolve_static_roots as _resolve_static_roots,
)
from .handoff_audit import is_excluded_node
from .memory_renderers import render_brief_from_state
from .paths import hash_repo_data_file
from .projector import PayloadProjector
from .storage import (
    ConflictError, NotFoundError, RefreshBusyError, StateStorage, ValidationError, atomic_write_json,
)
from .memory import recall_memory, reflect_memory
from .redact import redact_text, scan_shell_corruption
from .registry import register_project
from .schema import (
    BELIEF_EVIDENCE_KINDS,
    BRANCH_PRIORITY_VALUES,
    DIRECTIVE_STATUSES,
    DIRECTIVE_TARGET_KINDS,
    GIT_DIFF_STATUSES,
    HIGHLIGHT_COLORS,
    ID_CLEAN_RE,
    MEMORY_EVENT_KINDS,
    NODE_STATUSES,
    PRIORITY_VALUES,
    SESSION_HARNESSES,
    VIEW_KINDS,
    comparison_metadata,
    finding_to_text,
    norm_path_key,
    normalize_ablation_spec,
    normalize_axes,
    normalize_belief_record,
    normalize_belief_status,
    normalize_branch_status,
    normalize_charter,
    normalize_directive_record,
    normalize_eval_mode,
    normalize_eval_scope,
    normalize_finding_item,
    normalize_findings_list,
    normalize_highlight_record,
    normalize_hygiene_status,
    normalize_node_status,
    normalize_node_tier,
    normalize_preflight,
    normalize_reports_list,
    normalize_signal,
    normalize_step_plan,
    normalize_str_list,
    now_iso,
    smart_short_label,
    strip_surrogates,
    sync_branch_aliases,
    would_create_cycle,
)

FACT_FIELDS = {"tier", "git_diff_hash", "git_diff_status", "params_hash", "dataset_path", "dataset_hash",
               "item_results_path", "item_results_hash", "fact_sealed", "fact_mutated", "fact_mutation_count", "fact_snapshot"}

ALLOWED_NODE_FIELDS = frozenset({
    *FACT_FIELDS,
    "title",
    "short_label",
    "plain_name",
    "stage",
    "status",
    "priority",
    "parents",
    "pivot_badge",
    "hypothesis",
    "config_diff",
    "is_baseline",
    "is_graveyard",
    "graveyard_reason",
    "notes",
    "caveats",
    "needs_causality",
    "session_id",
    "metrics",
    "cohort",
    "control_id",
    "stats",
    "breakdowns",
    "hyperparams",
    "failure_modes",
    "artifacts",
    "reports",
    "signal",
    "highlighted",
    "highlight_color",
    "highlight_note",
    "git_commit",
    "git_dirty",
    "command",
    "external_url",
    "seed",
    "group",
    "params",
    "timestamp",
    "old_vs_truth",
    "eval_scope",
    "eval_mode",
    "eval_method",
    "sample_size",
    "denominator_label",
    "budget",
    "withdrawal_reason",
    "stop_reason",
    "confirmed_at",
    "metric_kind",
})

ALLOWED_BRANCH_FIELDS = frozenset({
    "title",
    "subtitle",
    "parent_id", "parent_ids", "branch_rev",
    "status",
    "priority",
    "purpose",
    "hypothesis",
    "prior_bottleneck",
    "takeaway",
    "decision",
    "limitations",
    "stop_reason",
    "withdrawal_reason",
    "required_materials",
    "repro_entrypoint",
    "continue_criteria",
    "stop_criteria",
    "confirmed_at",
    "rationale",
    "trigger",
    "changes",
    "key_change",
    "findings",
    "reports",
    "key_details",
    "execution_notes",
    "decision_gate",
    "view_kind",
    "node_ids",
    "highlight_node_id",
    "highlight_note",
    "highlighted",
    "highlight_color",
    "matrix",
    "ablation",
    "comparison_table",
    "extra_tables",
    "protocol",
    "period",
    "dynamics",
    "case_studies",
    "owner_session_id",
    "axes",
    "intervention_axis",
    "step_plan",
    "preflight",
    "hygiene_status",
})


def _apply_evidence(
    target: dict[str, Any], ev_kind: str, ev_node: str, ev_note: str,
    stamp: str, session_id: str | None, *, infer_status: bool = True, adjust_confidence: bool = False,
) -> None:
    ev_entry: dict[str, Any] = {
        "ts": stamp,
        "kind": ev_kind,
        "note": ev_note,
    }
    if ev_node:
        ev_entry["node_id"] = ev_node
    if session_id:
        ev_entry["session_id"] = session_id
    target.setdefault("evidence_log", []).append(ev_entry)

    if ev_kind == "support":
        if ev_node and ev_node not in target["supporting_nodes"]:
            target["supporting_nodes"].append(ev_node)
        target["proof_count"] = max(int(target.get("proof_count") or 0) + 1, len(target["supporting_nodes"]))
        if infer_status and target["status"] in ("hypothesis", "weakened"):
            target["status"] = "supported"
        if adjust_confidence:
            target["confidence"] = round(min(0.99, float(target.get("confidence") or 0.5) + 0.12), 3)
    elif ev_kind == "contradict":
        if ev_node and ev_node not in target["contradicting_nodes"]:
            target["contradicting_nodes"].append(ev_node)
        if infer_status and target["status"] in ("hypothesis", "supported"):
            target["status"] = "weakened"
        if adjust_confidence:
            target["confidence"] = round(max(0.05, float(target.get("confidence") or 0.5) - 0.2), 3)

def _merge_params(target: dict[str, Any], body: dict[str, Any], *, clear_null: bool = False) -> None:
    """Overlay both aliases. Empty mappings add nothing, explicit patch null clears both."""
    keys = ("hyperparams", "params")
    if not any(k in body for k in keys):
        return
    merged: dict[str, Any] = {}
    for key in keys:
        if isinstance(target.get(key), dict):
            merged.update(target[key])
    for key in keys:
        if key not in body:
            continue
        incoming = body[key]
        if incoming is None:
            if clear_null:
                merged.clear()
            continue
        if not isinstance(incoming, dict):
            raise ValidationError("params/hyperparams must be a JSON object")
        merged.update(incoming)
    target["params"] = merged
    target["hyperparams"] = copy.deepcopy(merged)


def _merge_metrics(target: dict[str, Any], values: Any) -> None:
    if not isinstance(values, dict):
        raise ValidationError("metrics must be a JSON object")
    target["metrics"].update(values)


def _sync_node_facts_unlocked(target, state, body, *, repo_root, stamp, session_id, harness, action):
    patch = action == "node.update"
    if action.startswith("node.adopt"):
        for key in ("git_commit", "git_dirty", "seed"):
            if key in body:
                target[key] = body[key]
    _merge_params(target, body, clear_null=patch)
    params = {**(target.get("hyperparams") or {}), **(target.get("params") or {})}
    target["params_hash"] = hashlib.sha256(
        json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()[:12] if params else None
    try:
        target["tier"] = normalize_node_tier(body.get("tier", target.get("tier")))
        for prefix in ("dataset", "item_results"):
            path_key, hash_key = prefix + "_path", prefix + "_hash"
            if path_key in body:
                path = target[path_key] = body[path_key]
                target[hash_key] = hash_repo_data_file(repo_root, path) if path is not None else None
            else:
                target.setdefault(path_key, None)
                target.setdefault(hash_key, None)
    except (ValueError, OSError) as exc:
        raise ValidationError(str(exc)) from exc

    status = body.get("git_diff_status", target.get("git_diff_status"))
    if status not in (None, *GIT_DIFF_STATUSES):
        raise ValidationError("Invalid git_diff_status")
    target["git_diff_status"] = status
    diff = body.get("git_diff_hash", target.get("git_diff_hash"))
    if diff is not None and not isinstance(diff, str):
        raise ValidationError("git_diff_hash must be a string or null")
    target["git_diff_hash"] = diff if status in (None, "ok") else None
    target.setdefault("fact_sealed", False)
    target.setdefault("fact_mutated", False)
    target.setdefault("fact_mutation_count", 0)
    target.setdefault("fact_snapshot", None)
    before = dict(target["metrics"]) if target["fact_sealed"] else {}
    if (patch and "metrics" in body) or (action.startswith("run.") and body.get("metrics") is not None):
        _merge_metrics(target, body["metrics"])
    metrics = target["metrics"]
    if not target["fact_sealed"]:
        if target.get("status") in ("completed", "done") and metrics:
            keys = ("git_commit", "git_dirty", "git_diff_hash", "git_diff_status", "params_hash", "dataset_hash", "seed")
            target["fact_snapshot"] = {
                "metrics": copy.deepcopy(metrics), "sealed_at": stamp,
                "input_fingerprint": {k: target.get(k) for k in keys},
                "item_results_hash": target["item_results_hash"],
            }
            target.update(fact_sealed=True, fact_mutated=False)
    elif metrics != before:
        target["fact_mutated"] = True
        target["fact_mutation_count"] += 1
        return {"fact_mutated_keys": {
            k: {
                "before": "<missing>" if k not in before else str(before[k])[:120],
                "after": "<missing>" if k not in metrics else str(metrics[k])[:120],
            }
            for k in sorted(set(before) | set(metrics))
            if k not in before or k not in metrics or before[k] != metrics[k]
        }}
    return {}


def _set_ablation(branch: dict[str, Any], value: Any) -> None:
    if value is not None and not isinstance(value, dict):
        raise ValidationError("ablation must be an object or null")
    spec = normalize_ablation_spec(value)
    if spec is None:
        branch.pop("ablation", None)
    else:
        branch["ablation"] = copy.deepcopy(spec)


def _branch_edges(branches, bid, body, current=()):
    if "parent_ids" in body:
        parents = body["parent_ids"]
        if not isinstance(parents, list) or any(not isinstance(p, str) or not p.strip() for p in parents):
            raise ValidationError("parent_ids must be a list of nonempty strings")
    else:
        primary = body.get("parent_id")
        if primary is not None and not isinstance(primary, str):
            raise ValidationError("parent_id must be a string or null")
        parents = ([primary] if primary and primary.strip() else []) + list(current[1:])
    parents = list(dict.fromkeys(p.strip() for p in parents))
    ids = {b["id"] for b in branches}
    for pid in parents:
        if pid not in ids:
            raise ValidationError(f"Parent branch not found: {pid}")
    if would_create_cycle(branches, bid, parents):
        raise ValidationError("Cannot reparent branch (would create a cycle)")
    return {"parent_ids": parents, "parent_id": parents[0] if parents else None}


def _references_node(branch, node_ids):
    return branch.get("highlight_node_id") in node_ids or not node_ids.isdisjoint(branch["node_ids"])


def _bump_node_branches(state, node_ids):
    for branch in state["branches"]:
        if _references_node(branch, node_ids):
            branch["branch_rev"] += 1


def _sync_node_branches(state, target, body):
    touched = {target["id"]}
    if body.get("is_baseline") is not None:
        if body["is_baseline"]:
            touched.update(n["id"] for n in state["nodes"] if n.get("is_baseline"))
        _set_baseline(state, target, bool(body["is_baseline"]))
    _bump_node_branches(state, touched)


def _set_baseline(state: dict[str, Any], target: dict[str, Any], enabled: bool) -> None:
    if not enabled:
        target["is_baseline"] = False
        return
    for node in state["nodes"]:
        node["is_baseline"] = node["id"] == target["id"]
    state.setdefault("north_star", {})["baseline_id"] = target["id"]


def _node_text(value: Any, limit: int = 500) -> str:
    return strip_surrogates(value).strip()[:limit]


def _normalize_seed(value: Any) -> Any:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value) if float(value).is_integer() else value
    return _node_text(value, 40)


def _shell_corruption_warnings(payload: Any) -> list[str]:
    hits = scan_shell_corruption(payload, limit=6)
    if not hits:
        return []
    sample = ", ".join(f"{h['snippet']!r} ({h['rule']})" for h in hits[:3])
    return [
        f"Suspected shell $-expansion corruption detected: {sample}. "
        "Use single quotes, --from-file -, or MCP to avoid losing '$0'/'$1'..'$9' in double quotes."
    ]


class CockpitStore(StateStorage, PayloadProjector):
    """Atomic, multi-session, CAS-protected cockpit state and live-cache store."""

    def __init__(self, base_dir: Path, adapter: ProjectAdapter | None = None) -> None:
        super().__init__(base_dir, adapter)
        self.html_path = _resolve_html_path(self.base_dir)
        self._registered_key: tuple[str, str] | None = None
        if self.state_path.is_file():
            self._maybe_register_project()

    def _maybe_register_project(self) -> None:
        try:
            key = (str(self.base_dir), os.environ.get("LABTREE_REGISTRY_PATH", ""))
            if self._registered_key == key or os.environ.get("LABTREE_NO_REGISTRY") == "1":
                return
            if self.state_path.is_file() or (self.base_dir / "project.json").is_file():
                self._registered_key = key
                register_project(self.base_dir)
        except Exception:
            # Hub availability must never affect a local state commit.
            pass

    def _repo_root(self) -> Path:
        return self.base_dir.parent if self.base_dir.name == ".experiments" else self.base_dir

    def _reports(self, value: Any, field_name: str = "reports") -> list[dict[str, str]]:
        try:
            return normalize_reports_list(value, field_name, repo_root=self._repo_root())
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    def resolve_html_path(self) -> Path:
        return _resolve_html_path(self.base_dir)

    def resolve_static_roots(self) -> list[Path]:
        return _resolve_static_roots(self.base_dir)

    def get_merged_payload(
        self,
        *,
        static_mode: bool = False,
        refresh_error: str | None = None,
        event_limit: int = 50,
    ) -> dict[str, Any]:
        self.ensure_fresh_adapter()
        def _load_all():
            st = self._load_state_unlocked()
            lv = self._read_json_unlocked(self.live_path)
            ev = self._read_events_unlocked(limit=event_limit)
            return st, lv, ev

        state, live, events = self._with_state_lock(False, _load_all)
        payload = self._merge(
            state,
            live,
            static_mode=static_mode,
            refresh_error=refresh_error,
            recent_events=events,
        )
        payload["state"]["directives"] = state["directives"]
        return payload

    def get_sessions(self, limit: int = 50) -> dict[str, Any]:
        clamped = max(1, min(int(limit), 500))

        def _load():
            st = self._load_state_unlocked()
            ev = self._read_events_unlocked(limit=clamped)
            return st, ev

        state, events = self._with_state_lock(False, _load)
        sessions = self._compute_sessions_status(state.get("sessions") or [])
        return {
            "ok": True,
            "rev": int(state.get("rev") or 1),
            "sessions": sessions,
            "recent_events": events,
        }

    def _mutation_result(self, result: dict[str, Any], include_data: bool) -> dict[str, Any]:
        self._maybe_register_project()
        if include_data:
            result["data"] = self.get_merged_payload()
        return {"ok": True, **result}

    def _check_write_rev_unlocked(self, state, body):
        self._check_expected_rev_unlocked(state, body.get("expected_rev"))
        self._check_branch_rev_unlocked(state, body, None)

    def _check_branch_rev_unlocked(self, state, body, branch):
        expected = body.get("expected_branch_rev")
        if expected is None:
            return
        if branch is None:
            raise ValidationError("expected_branch_rev requires a single branch without shared writes; use expected_rev")
        if type(expected) is not int:
            raise ValidationError("expected_branch_rev must be an integer")
        current = branch["branch_rev"]
        if current != expected:
            payload = self._merge(state, self._read_json_unlocked(self.live_path), recent_events=self._read_events_unlocked())
            payload["current_branch_rev"] = current
            err = ConflictError(state["rev"], payload, f"Revision conflict: rev={state['rev']}, current_branch_rev={current}")
            err.current_branch_rev = current
            raise err

    def create_branch(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            branches = state.setdefault("branches", [])
            by_id = {str(b.get("id")): b for b in branches if isinstance(b, dict) and b.get("id")}
            node_ids_set = {str(n.get("id")) for n in (state.get("nodes") or []) if isinstance(n, dict)}

            title = body.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValidationError("Branch title is required and cannot be empty")

            try:
                status = normalize_branch_status(body.get("status"), default="planned")
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc

            priority = str(body.get("priority") or "normal").strip()
            if priority not in BRANCH_PRIORITY_VALUES:
                raise ValidationError(f"Invalid branch priority: {priority}")

            view_kind = str(body.get("view_kind") or "summary").strip()
            if view_kind not in VIEW_KINDS:
                raise ValidationError(f"Invalid branch view_kind: {view_kind}")

            raw_findings = body.get("findings") if "findings" in body else body.get("key_details")
            try:
                findings = normalize_findings_list(raw_findings, "findings")
                raw_node_ids = normalize_str_list(body.get("node_ids"), "node_ids")
                raw_exec_notes = (
                    [strip_surrogates(x).strip() for x in normalize_str_list(body.get("execution_notes"), "execution_notes") if strip_surrogates(x).strip()]
                    if "execution_notes" in body
                    else []
                )
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            node_ids = [nid for nid in raw_node_ids if nid in node_ids_set]

            raw_id = body.get("id")
            if isinstance(raw_id, str) and raw_id.strip():
                bid = ID_CLEAN_RE.sub("_", raw_id.strip()).strip("._-")[:64]
                if not bid:
                    raise ValidationError("Invalid branch id")
                if bid in by_id:
                    raise ValidationError(f"Branch id already exists: {bid}")
            else:
                bid = f"br_{uuid.uuid4().hex[:8]}"
                while bid in by_id:
                    bid = f"br_{uuid.uuid4().hex[:8]}"

            rationale = strip_surrogates(body.get("rationale") if body.get("rationale") is not None else (body.get("trigger") or "")).strip()
            changes = strip_surrogates(body.get("changes") if body.get("changes") is not None else (body.get("key_change") or "")).strip()
            purpose_val = strip_surrogates(body.get("purpose")).strip()[:260] if body.get("purpose") is not None else ""
            takeaway_val = strip_surrogates(body.get("takeaway")).strip()[:320] if body.get("takeaway") is not None else ""

            stamp = now_iso()
            branch: dict[str, Any] = {
                "id": bid,
                **_branch_edges(branches, bid, body),
                "branch_rev": state["branch_rev_high_water"].get(bid, 0) + 1,
                "status": status,
                "priority": priority,
                "view_kind": view_kind,
                "title": strip_surrogates(title).strip(),
                "subtitle": strip_surrogates(body.get("subtitle") or "").strip(),
                "rationale": rationale,
                "changes": changes,
                "findings": copy.deepcopy(findings),
                "decision_gate": strip_surrogates(body.get("decision_gate") or "").strip(),
                "node_ids": node_ids,
                "highlight_node_id": (
                    body["highlight_node_id"].strip()
                    if isinstance(body.get("highlight_node_id"), str) and body["highlight_node_id"].strip()
                    else None
                ),
                "highlight_note": strip_surrogates(body.get("highlight_note") or "").strip(),
                "matrix": body["matrix"] if isinstance(body.get("matrix"), dict) else None,
                "owner_session_id": (
                    str(body.get("owner_session_id")).strip()
                    if isinstance(body.get("owner_session_id"), str) and str(body.get("owner_session_id")).strip()
                    else session_id
                ),
                "created_at": stamp,
                "updated_at": stamp,
            }
            if body.get("reports") is not None:
                branch["reports"] = self._reports(body["reports"])
            if purpose_val:
                branch["purpose"] = purpose_val
            if takeaway_val:
                branch["takeaway"] = takeaway_val
            for opt_txt_key, max_len in (
                ("hypothesis", 400),
                ("prior_bottleneck", 400),
                ("decision", 320),
                ("stop_reason", 320),
                ("withdrawal_reason", 320),
                ("repro_entrypoint", 500),
                ("continue_criteria", 320),
                ("stop_criteria", 320),
                ("confirmed_at", 64),
            ):
                if opt_txt_key in body and body.get(opt_txt_key) is not None:
                    tv = strip_surrogates(body.get(opt_txt_key)).strip()[:max_len]
                    if tv:
                        branch[opt_txt_key] = tv
            for opt_list_key in ("limitations", "required_materials"):
                if opt_list_key in body and body.get(opt_list_key) is not None:
                    try:
                        lv = [
                            strip_surrogates(x).strip()[:300]
                            for x in normalize_str_list(body.get(opt_list_key), opt_list_key)
                            if strip_surrogates(x).strip()
                        ]
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    if lv:
                        branch[opt_list_key] = lv
            if raw_exec_notes:
                branch["execution_notes"] = raw_exec_notes
            if "axes" in body or "intervention_axis" in body:
                raw_ax = body.get("axes") if "axes" in body else body.get("intervention_axis")
                branch["axes"] = normalize_axes(raw_ax)
            if "step_plan" in body:
                sp = normalize_step_plan(body.get("step_plan"))
                if sp is not None:
                    branch["step_plan"] = sp
            if "preflight" in body:
                pf = normalize_preflight(body.get("preflight"))
                if pf is not None:
                    branch["preflight"] = pf
            if "hygiene_status" in body:
                hs = normalize_hygiene_status(body.get("hygiene_status"))
                if hs:
                    branch["hygiene_status"] = hs
            if "ablation" in body:
                _set_ablation(branch, body["ablation"])
            if "comparison_table" in body and body["comparison_table"] is not None:
                if not isinstance(body["comparison_table"], dict):
                    raise ValidationError("comparison_table must be a JSON object")
                branch["comparison_table"] = copy.deepcopy(body["comparison_table"])
            if "extra_tables" in body and body["extra_tables"] is not None:
                if not isinstance(body["extra_tables"], list):
                    raise ValidationError("extra_tables must be a list of table objects")
                branch["extra_tables"] = copy.deepcopy(body["extra_tables"])
            if "protocol" in body and body["protocol"] is not None:
                if isinstance(body["protocol"], dict):
                    branch["protocol"] = copy.deepcopy(body["protocol"])
                elif isinstance(body["protocol"], str) and body["protocol"].strip():
                    branch["protocol"] = strip_surrogates(body["protocol"]).strip()
            if "period" in body and isinstance(body["period"], str) and body["period"].strip():
                branch["period"] = strip_surrogates(body["period"]).strip()[:120]
            branches.append(branch)
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="branch.create",
                target_id=bid,
                summary=f"Created branch: {branch['title']}",
            )
            return {"rev": event_entry["rev"], "branch": branch}

        result = self._with_state_lock(True, _mutate)
        warns = _shell_corruption_warnings(body)
        if warns:
            result["warnings"] = warns
        return self._mutation_result(result, include_data)

    def update_branch(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            branches = state.setdefault("branches", [])
            bid = str(body.get("id") or "").strip()
            if not bid:
                raise ValidationError("Missing branch id")
            by_id = {str(b.get("id")): b for b in branches if isinstance(b, dict) and b.get("id")}
            target = by_id.get(bid)
            if target is None:
                raise NotFoundError(f"Branch not found: {bid}")
            node_ids_set = {str(n.get("id")) for n in (state.get("nodes") or []) if isinstance(n, dict)}

            edge_update = "parent_id" in body or "parent_ids" in body
            try:
                requested = normalize_str_list(body.get("node_ids"), "node_ids")
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            if body.get("expected_branch_rev") is not None:
                refs = set(requested)
                if body.get("highlight_node_id"):
                    refs.add(str(body["highlight_node_id"]).strip())
                shared = any(_references_node(b, refs) for b in branches if b is not target)
                self._check_branch_rev_unlocked(state, body, None if edge_update or shared else target)
            if edge_update:
                target.update(_branch_edges(branches, bid, body, target["parent_ids"]))
            for key, val in body.items():
                if key not in ALLOWED_BRANCH_FIELDS or key in ("parent_id", "parent_ids", "branch_rev"):
                    continue
                if key == "title":
                    if not isinstance(val, str) or not val.strip():
                        raise ValidationError("Branch title cannot be empty")
                    target["title"] = val.strip()
                elif key == "status":
                    try:
                        target["status"] = normalize_branch_status(val)
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                elif key == "priority":
                    if not isinstance(val, str) or val.strip() not in BRANCH_PRIORITY_VALUES:
                        raise ValidationError(f"Invalid branch priority: {val}")
                    target["priority"] = val.strip()
                elif key == "view_kind":
                    if not isinstance(val, str) or val.strip() not in VIEW_KINDS:
                        raise ValidationError(f"Invalid branch view_kind: {val}")
                    target["view_kind"] = val.strip()
                elif key in ("rationale", "trigger"):
                    if key == "trigger" and "rationale" in body:
                        continue
                    txt = val.strip() if isinstance(val, str) else ""
                    target["rationale"] = txt
                    target.pop("trigger", None)
                elif key in ("changes", "key_change"):
                    if key == "key_change" and "changes" in body:
                        continue
                    txt = val.strip() if isinstance(val, str) else ""
                    target["changes"] = txt
                    target.pop("key_change", None)
                elif key == "reports":
                    target["reports"] = self._reports(val)
                elif key in ("findings", "key_details"):
                    if key == "key_details" and "findings" in body:
                        continue
                    try:
                        flist = normalize_findings_list(val, key)
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    target["findings"] = copy.deepcopy(flist)
                    target.pop("key_details", None)
                elif key == "purpose":
                    pv = strip_surrogates(val).strip()[:260] if isinstance(val, str) else ""
                    if pv:
                        target["purpose"] = pv
                    elif val is None or isinstance(val, str):
                        target.pop("purpose", None)
                    else:
                        raise ValidationError("purpose must be a string or null")
                elif key == "takeaway":
                    tv = strip_surrogates(val).strip()[:320] if isinstance(val, str) else ""
                    if tv:
                        target["takeaway"] = tv
                    elif val is None or isinstance(val, str):
                        target.pop("takeaway", None)
                    else:
                        raise ValidationError("takeaway must be a string or null")
                elif key == "execution_notes":
                    try:
                        en_list = [
                            strip_surrogates(x).strip()
                            for x in normalize_str_list(val, "execution_notes")
                            if strip_surrogates(x).strip()
                        ]
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    if en_list:
                        target["execution_notes"] = en_list
                    else:
                        target.pop("execution_notes", None)
                elif key == "node_ids":
                    target["node_ids"] = [nid for nid in requested if nid in node_ids_set]
                elif key == "ablation":
                    _set_ablation(target, val)
                elif key in ("matrix", "comparison_table", "protocol"):
                    if val is None or isinstance(val, dict):
                        target[key] = val
                    else:
                        raise ValidationError(f"{key} must be an object or null")
                elif key == "extra_tables":
                    if val is None:
                        target[key] = []
                    elif isinstance(val, list) and all(isinstance(t, dict) for t in val):
                        target[key] = val
                    else:
                        raise ValidationError("extra_tables must be a list of objects or null")
                elif key in ("dynamics", "case_studies"):
                    if val is None:
                        target[key] = []
                    elif isinstance(val, list) and all(isinstance(x, dict) for x in val):
                        target[key] = val
                    elif key == "dynamics" and isinstance(val, dict):
                        target[key] = [val]
                    else:
                        raise ValidationError(f"{key} must be a list of objects or null")
                elif key in ("highlight_node_id", "owner_session_id"):
                    if val is None or (isinstance(val, str) and not val.strip()):
                        target[key] = None
                    elif isinstance(val, str):
                        target[key] = val.strip()
                    else:
                        raise ValidationError(f"{key} must be a string or null")
                elif key == "highlighted":
                    target["highlighted"] = bool(val)
                    if target["highlighted"] and not target.get("highlight_color"):
                        target["highlight_color"] = "amber"
                elif key == "highlight_color":
                    c = str(val or "").strip().lower()
                    if c not in HIGHLIGHT_COLORS:
                        raise ValidationError(f"Invalid highlight color: {val} (allowed: amber/emerald/sky/rose)")
                    target["highlight_color"] = c
                elif key in ("axes", "intervention_axis"):
                    if key == "intervention_axis" and "axes" in body:
                        continue
                    target["axes"] = normalize_axes(val)
                elif key == "step_plan":
                    if val is None:
                        target.pop("step_plan", None)
                    elif isinstance(val, dict):
                        target["step_plan"] = normalize_step_plan(val)
                    else:
                        raise ValidationError("step_plan must be an object or null")
                elif key == "preflight":
                    if val is None:
                        target.pop("preflight", None)
                    elif isinstance(val, dict):
                        target["preflight"] = normalize_preflight(val)
                    else:
                        raise ValidationError("preflight must be an object or null")
                elif key == "hygiene_status":
                    if val is None or (isinstance(val, str) and not val.strip()):
                        target.pop("hygiene_status", None)
                    else:
                        hs = normalize_hygiene_status(val)
                        if not hs:
                            raise ValidationError(f"Invalid hygiene_status: {val}")
                        target["hygiene_status"] = hs
                elif key in ("limitations", "required_materials"):
                    try:
                        lv = [
                            strip_surrogates(x).strip()[:300]
                            for x in normalize_str_list(val, key)
                            if strip_surrogates(x).strip()
                        ]
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    if lv:
                        target[key] = lv
                    else:
                        target.pop(key, None)
                elif key in (
                    "hypothesis", "prior_bottleneck", "decision", "stop_reason",
                    "withdrawal_reason", "repro_entrypoint", "continue_criteria",
                    "stop_criteria", "confirmed_at",
                ):
                    tv = strip_surrogates(val).strip()[:500] if isinstance(val, str) else ""
                    if tv:
                        target[key] = tv
                    elif val is None or isinstance(val, str):
                        target.pop(key, None)
                    else:
                        raise ValidationError(f"{key} must be a string or null")
                elif isinstance(val, str):
                    target[key] = val.strip()
                elif val is None:
                    target[key] = ""

            append_finding = body.get("append_finding")
            appended_text = ""
            if "append_finding" in body and append_finding is not None:
                if not isinstance(append_finding, (str, dict)):
                    raise ValidationError("append_finding must be a non-empty string or structured finding object")
                norm_af = normalize_finding_item(append_finding)
                if norm_af is None:
                    raise ValidationError("append_finding cannot be empty")
                cur_findings = target.get("findings")
                if not isinstance(cur_findings, list):
                    cur_findings = []
                cur_findings.append(norm_af)
                target["findings"] = cur_findings
                target.pop("key_details", None)
                appended_text = finding_to_text(norm_af)

            target["branch_rev"] += 1
            sync_branch_aliases(target)
            target["updated_at"] = now_iso()
            action_name = "branch.add_finding" if appended_text else "branch.update"
            summary = (
                f"Added finding: {appended_text[:80]}"
                if action_name == "branch.add_finding"
                else f"Updated branch: {target.get('title', bid)}"
            )
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action=action_name,
                target_id=bid,
                summary=summary,
            )
            return {"rev": event_entry["rev"], "branch": target}

        result = self._with_state_lock(True, _mutate)
        warns = _shell_corruption_warnings(body)
        if warns:
            result["warnings"] = warns
        return self._mutation_result(result, include_data)

    def add_branch_finding(
        self,
        branch_id: str,
        finding: str | dict[str, Any],
        *,
        expected_rev: int | None = None,
        expected_branch_rev: int | None = None,
        session_id: str | None = None,
        harness: str | None = None,
        include_data: bool = True,
    ) -> dict[str, Any]:
        norm = normalize_finding_item(finding)
        if norm is None:
            raise ValidationError("finding cannot be empty")
        return self.update_branch({
            "id": branch_id,
            "append_finding": norm,
            "expected_rev": expected_rev,
            "expected_branch_rev": expected_branch_rev,
            "session_id": session_id,
            "harness": harness,
        }, include_data=include_data)

    def delete_branch(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            branches = state.setdefault("branches", [])
            bid = str(body.get("id") or "").strip()
            if not bid:
                raise ValidationError("Missing branch id")
            mode = str(body.get("mode") or "reparent").strip()
            if mode not in ("reparent", "cascade"):
                raise ValidationError("mode must be reparent or cascade")

            by_id = {str(b.get("id")): b for b in branches if isinstance(b, dict) and b.get("id")}
            target = by_id.get(bid)
            if target is None:
                raise NotFoundError(f"Branch not found: {bid}")

            to_delete = {bid}
            if mode == "cascade":
                while True:
                    more = {b["id"] for b in branches if b["parent_ids"] and set(b["parent_ids"]) <= to_delete}
                    if more <= to_delete:
                        break
                    to_delete.update(more)
            deleted_ids = sorted(to_delete)
            high_water = state["branch_rev_high_water"]
            for key in deleted_ids:
                high_water[key] = max(high_water.get(key, 0), by_id[key]["branch_rev"])
            state["branches"] = [b for b in branches if b["id"] not in to_delete]
            replacement = target["parent_ids"] if mode == "reparent" else []
            for b in state["branches"]:
                if to_delete.isdisjoint(b["parent_ids"]):
                    continue
                parents = list(dict.fromkeys(
                    p for old in b["parent_ids"] for p in (replacement if old in to_delete else [old])
                    if p != b["id"]
                ))
                b.update(parent_ids=parents, parent_id=parents[0] if parents else None)
                b["branch_rev"] += 1
            stamp = now_iso()
            for d in state["directives"]:
                if d["target_kind"] == "branch" and d["target_id"] in to_delete and d["status"] == "open":
                    d.update(status="resolved", resolved_at=stamp, resolution_note="Target branch deleted")

            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="branch.delete",
                target_id=bid,
                summary=f"Deleted branch ({mode}): {', '.join(deleted_ids)}",
            )
            return {"rev": event_entry["rev"], "mode": mode, "deleted_ids": deleted_ids}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def update_node(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        action = str(body.get("action") or "update").strip()
        handler = {
            "ignore_ghost": self._ignore_ghost,
            "update_north_star": self._update_north_star,
            "claim_ghost": self._claim_ghost,
            "adopt_discovered": self._adopt_discovered,
            "update": self._patch_node,
        }.get(action)
        if handler is None:
            raise ValidationError(f"Unsupported action: {action}")

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)
            result = handler(state, body, now_iso())
            return {"action": action, **result}

        result = self._with_state_lock(True, _mutate)
        warns = _shell_corruption_warnings(body)
        if warns:
            result["warnings"] = warns
        return self._mutation_result(result, include_data)

    def _ignore_ghost(
        self, state: dict[str, Any], body: dict[str, Any], stamp: str,
    ) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        gid = norm_path_key(body.get("ghost_id") or body.get("id"))
        gpath = norm_path_key(body.get("path"))
        if not gid and not gpath:
            raise ValidationError("Missing ghost_id or path")
        ignored = state.setdefault("ignored_ghosts", [])
        for token in (gid, gpath):
            if token and token not in ignored:
                ignored.append(token)
        self._save_runtime_unlocked(state.get("sessions") or [], ignored)
        cur_rev = int(state.get("rev") or 1)
        self._append_event_unlocked(
            rev=cur_rev,
            stamp=stamp,
            session_id=session_id,
            harness=harness,
            action="node.ignore_ghost",
            target_id=gid or gpath,
            summary=f"Ignore remote ghost item: {gid or gpath}",
        )
        return {"rev": cur_rev, "ignored": gid or gpath}

    def _update_north_star(
        self, state: dict[str, Any], body: dict[str, Any], stamp: str,
    ) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        ns = state.setdefault("north_star", {})
        for key in (
            "p0_question",
            "hero_sub",
            "latest_pivot",
            "falsification",
            "baseline_id",
            "active_node_id",
            "queued_hint",
            "metric_label",
        ):
            if key in body and isinstance(body[key], str):
                ns[key] = body[key].strip()
        event_entry = self._commit_unlocked(
            state,
            session_id=session_id,
            harness=harness,
            action="north_star.update",
            target_id="north_star",
            summary="Updated research north star",
        )
        return {"rev": event_entry["rev"], "north_star": ns}

    def _claim_ghost(
        self, state: dict[str, Any], body: dict[str, Any], stamp: str,
    ) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        nodes = state["nodes"]
        ghost_id = str(body.get("ghost_id") or body.get("id") or "").strip()
        raw_id = str(body.get("node_id") or ghost_id).strip()
        if not raw_id:
            raise ValidationError("node_id or ghost_id is required to claim a ghost queue")
        clean_id = ID_CLEAN_RE.sub("_", raw_id).strip("._-")[:48] or f"GHOST_{int(time.time())}"
        existing_ids = {str(n.get("id")) for n in nodes}
        base_id = clean_id
        suffix = 2
        while clean_id in existing_ids:
            clean_id = f"{base_id}_{suffix}"
            suffix += 1

        stage_ids = [s.get("id") for s in state["stages"]]
        active_stages = [s.get("id") for s in state["stages"] if not s.get("collapsed_by_default")]
        stage = str(body.get("stage") or "").strip()
        if stage not in stage_ids:
            stage = active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main")

        try:
            status = normalize_node_status(body.get("status"), default="running")
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        priority = str(body.get("priority") or "normal").strip()
        if priority not in PRIORITY_VALUES:
            priority = "normal"

        parents_raw = body.get("parents") or []
        if not isinstance(parents_raw, list):
            parents_raw = []
        parents = [str(p).strip() for p in parents_raw if isinstance(p, str) and str(p).strip() in existing_ids]

        pivot_badge = str(body.get("pivot_badge") or "").strip()
        hypothesis = str(body.get("hypothesis") or "").strip()
        gpath = str(body.get("path") or "").strip()
        qdir = Path(gpath.rstrip("/")).name if gpath else ghost_id
        meta = self.adapter.get_meta()

        new_node: dict[str, Any] = {
            "id": clean_id,
            "title": str(body.get("title") or clean_id).strip() or clean_id,
            "short_label": smart_short_label(body.get("short_label") or clean_id, max_len=32, fallback=clean_id),
            "plain_name": str(body.get("plain_name") or body.get("title") or clean_id).strip() or clean_id,
            "stage": stage,
            "status": "invalidated" if status == "invalidated" else status,
            "priority": priority,
            "is_baseline": False,
            "is_graveyard": status == "invalidated",
            "graveyard_reason": str(body.get("graveyard_reason") or "").strip(),
            "parents": parents,
            "pivot_badge": pivot_badge,
            "hypothesis": hypothesis,
            "config_diff": body.get("config_diff") or "",
            "metrics": copy.deepcopy(body["metrics"]) if isinstance(body.get("metrics"), dict) else {},
            "confidence": "live",
            "confidence_label": "Just adopted remote queue",
            "caveats": [],
            "retries": 0,
            "remote": {
                "host": str(body.get("host") or meta.get("remote_label") or "remote").strip(),
                "remote_key": ghost_id or qdir,
                "path": gpath,
                "queue_dir": qdir,
                "pid": body.get("pid"),
                "ports": str(body.get("ports") or "").strip(),
            },
            "session_id": str(body.get("session_id") or "ui-claimed").strip(),
            "notes": str(body.get("notes") or "").strip(),
            "needs_causality": not (parents or pivot_badge or hypothesis),
            "local_status_updated_at": stamp,
        }
        extra = _sync_node_facts_unlocked(new_node, state, body, repo_root=self._repo_root(), stamp=stamp,
                                          session_id=session_id, harness=harness, action="node.claim_ghost")
        nodes.append(new_node)

        branch_id = str(body.get("branch_id") or "").strip()
        if branch_id:
            target_branch = next(
                (b for b in state["branches"] if isinstance(b, dict) and str(b.get("id")) == branch_id),
                None,
            )
            if target_branch is None:
                raise NotFoundError(f"Branch not found: {branch_id}")
            nids = target_branch.setdefault("node_ids", [])
            if clean_id not in nids:
                nids.append(clean_id)
            target_branch["updated_at"] = stamp
            target_branch["branch_rev"] += 1

        event_entry = self._commit_unlocked(
            state,
            session_id=session_id,
            harness=harness,
            action="node.claim_ghost",
            target_id=clean_id,
            summary=f"Claimed ghost queue as node: {clean_id}",
            event_extra=extra or None,
        )
        return {"rev": event_entry["rev"], "node": new_node}

    def _adopt_discovered(
        self, state: dict[str, Any], body: dict[str, Any], stamp: str,
    ) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        nodes = state["nodes"]
        nid = str(body.get("node_id") or body.get("id") or "").strip()
        inline_node = body.get("node") if isinstance(body.get("node"), dict) else None
        if not nid and inline_node:
            nid = str(inline_node.get("id") or "").strip()
        if not nid:
            raise ValidationError("node_id or id is required to adopt a discovered run")

        existing_ids = {str(n.get("id")) for n in nodes}
        if nid in existing_ids:
            raise ValidationError(f"Node already exists: {nid}")

        live = self._read_json_unlocked(self.live_path) or {}
        discovered_list = live.get("discovered_nodes") or []
        found = None
        if isinstance(discovered_list, list):
            for item in discovered_list:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("id") or "").strip()
                item_rkey = str(((item.get("remote") or {}) if isinstance(item.get("remote"), dict) else {}).get("remote_key") or "").strip()
                if item_id == nid or (item_rkey and item_rkey == nid):
                    found = item
                    break

        src = copy.deepcopy(found) if found is not None else (copy.deepcopy(inline_node) if inline_node is not None else None)
        if src is None:
            # Allow explicit registration if caller provided title/plain_name/remote directly.
            if any(k in body for k in ("title", "plain_name", "remote", "metrics")):
                src = {"id": nid}
            else:
                raise NotFoundError(f"Discovered node not found: {nid}")

        final_id = str(src.get("id") or nid).strip()
        if final_id in existing_ids:
            raise ValidationError(f"Node already exists: {final_id}")

        stage_ids = [s.get("id") for s in state["stages"]]
        active_stages = [s.get("id") for s in state["stages"] if not s.get("collapsed_by_default")]
        stage = str(body.get("stage") or src.get("stage") or "").strip()
        if stage not in stage_ids:
            stage = active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main")

        explicit_status = "status" in body and body.get("status") is not None
        raw_status = body.get("status") if explicit_status else src.get("status")
        try:
            status = normalize_node_status(raw_status, default="running")
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        priority = str(body.get("priority") or src.get("priority") or "normal").strip()
        if priority not in PRIORITY_VALUES:
            priority = "normal"

        raw_parents = body.get("parents") if "parents" in body else src.get("parents")
        if raw_parents is None:
            raw_parents = []
        if not isinstance(raw_parents, list):
            raise ValidationError("parents must be a list of strings")
        parents = [str(p).strip() for p in raw_parents if isinstance(p, str) and str(p).strip() in existing_ids]

        pivot_badge = str(body.get("pivot_badge") if "pivot_badge" in body else (src.get("pivot_badge") or "")).strip()
        hypothesis = str(body.get("hypothesis") if "hypothesis" in body else (src.get("hypothesis") or "")).strip()
        config_diff = body.get("config_diff") if "config_diff" in body else (src.get("config_diff") or "")
        plain_name = str(body.get("plain_name") or src.get("plain_name") or src.get("title") or final_id).strip()
        title = str(body.get("title") or src.get("title") or plain_name or final_id).strip()
        short_label = smart_short_label(body.get("short_label") or src.get("short_label") or plain_name or final_id, max_len=32, fallback=final_id)

        metrics = copy.deepcopy(src.get("metrics")) if isinstance(src.get("metrics"), dict) else {}
        if isinstance(body.get("metrics"), dict):
            metrics.update(body["metrics"])

        remote = copy.deepcopy(src.get("remote")) if isinstance(src.get("remote"), dict) else {}
        if isinstance(body.get("remote"), dict):
            remote.update(body["remote"])

        if "needs_causality" in body:
            needs_causality = bool(body["needs_causality"])
        else:
            needs_causality = not bool(parents or pivot_badge)

        new_node: dict[str, Any] = {
            "id": final_id,
            "plain_name": plain_name,
            "title": title,
            "short_label": short_label,
            "stage": stage,
            "status": "invalidated" if status == "invalidated" else status,
            "priority": priority,
            "is_baseline": False,
            "is_graveyard": status == "invalidated",
            "graveyard_reason": str(body.get("graveyard_reason") or "").strip() or None,
            "parents": parents,
            "pivot_badge": pivot_badge,
            "hypothesis": hypothesis,
            "config_diff": config_diff,
            "metrics": metrics,
            "confidence": str(src.get("confidence") or "live"),
            "confidence_label": str(src.get("confidence_label") or ""),
            "caveats": list(src.get("caveats")) if isinstance(src.get("caveats"), list) else [],
            "retries": int(src.get("retries") or 0),
            "remote": remote,
            "session_id": str(body.get("session_id") or src.get("session_id") or "adopted").strip(),
            "notes": str(body.get("notes") or src.get("notes") or "").strip(),
            "needs_causality": needs_causality,
        }
        new_node.update(comparison_metadata({**src, **body}))
        _merge_params(new_node, src)
        facts = {k: src[k] for k in (*FACT_FIELDS, "git_commit", "git_dirty", "seed") if k in src}
        facts.update(body)
        _sync_node_facts_unlocked(new_node, state, facts, repo_root=self._repo_root(), stamp=stamp,
                                  session_id=session_id, harness=harness, action="node.adopt_discovered")
        if src.get("live_detail") is not None:
            new_node["live_detail"] = src["live_detail"]
        if src.get("remote_updated_at"):
            new_node["remote_updated_at"] = src["remote_updated_at"]
        if explicit_status:
            new_node["local_status_updated_at"] = stamp

        nodes.append(new_node)
        if body.get("is_baseline") is True or (
            "is_baseline" not in body and src.get("is_baseline") is True
            and not state.get("north_star", {}).get("baseline_id") and not any(n.get("is_baseline") for n in nodes)
        ):
            _sync_node_branches(state, new_node, {"is_baseline": True})

        branch_id = str(body.get("branch_id") or "").strip()
        if branch_id:
            target_branch = next(
                (b for b in state["branches"] if isinstance(b, dict) and str(b.get("id")) == branch_id),
                None,
            )
            if target_branch is None:
                raise NotFoundError(f"Branch not found: {branch_id}")
            nids = target_branch.setdefault("node_ids", [])
            if final_id not in nids:
                nids.append(final_id)
            target_branch["updated_at"] = stamp
            target_branch["branch_rev"] += 1

        event_entry = self._commit_unlocked(
            state,
            session_id=session_id,
            harness=harness,
            action="node.adopt_discovered",
            target_id=final_id,
            summary=f"Adopted discovered run: {final_id}" + (f" -> branch {branch_id}" if branch_id else ""),
        )
        return {"rev": event_entry["rev"], "node": new_node}

    def _patch_node(
        self, state: dict[str, Any], body: dict[str, Any], stamp: str,
    ) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        nodes = state["nodes"]
        nid = str(body.get("id") or "").strip()
        if not nid:
            raise ValidationError("Missing node id")
        target = next((n for n in nodes if str(n.get("id")) == nid), None)
        if target is None:
            raise NotFoundError(f"Node not found: {nid}")

        existing_ids = {str(n.get("id")) for n in nodes}
        stage_ids = [s.get("id") for s in state["stages"]]
        graveyard_stage = next(
            (s.get("id") for s in state["stages"] if s.get("collapsed_by_default")),
            None,
        )

        def _key_order(k: str) -> tuple[int, str]:
            if k == "is_graveyard":
                return (0, k)
            if k == "status":
                return (1, k)
            return (2, k)

        ordered_keys = sorted(
            (k for k in body.keys() if k in ALLOWED_NODE_FIELDS),
            key=_key_order,
        )
        grave_transition: str | None = None

        def _enter_graveyard() -> None:
            nonlocal grave_transition
            was_grave = bool(target.get("is_graveyard"))
            target["is_graveyard"] = True
            target["local_status_updated_at"] = stamp
            if not was_grave:
                grave_transition = "enter"
                if target.get("stage") != graveyard_stage:
                    target["prev_stage"] = target.get("stage")
                if target.get("status") != "invalidated":
                    target["prev_status"] = target.get("status")
            target["status"] = "invalidated"
            if graveyard_stage:
                target["stage"] = graveyard_stage

        def _leave_graveyard() -> None:
            nonlocal grave_transition
            was_grave = bool(target.get("is_graveyard"))
            target["is_graveyard"] = False
            target["local_status_updated_at"] = stamp
            if was_grave:
                grave_transition = "leave"
                restored_status = target.pop("prev_status", None)
                if restored_status in NODE_STATUSES and restored_status != "invalidated":
                    target["status"] = restored_status
                elif target.get("status") == "invalidated":
                    target["status"] = "completed"
                restored_stage = target.pop("prev_stage", None)
                if restored_stage in stage_ids and restored_stage != graveyard_stage:
                    target["stage"] = restored_stage
                elif target.get("stage") == graveyard_stage:
                    active_st = [s.get("id") for s in state["stages"] if not s.get("collapsed_by_default")]
                    if active_st:
                        target["stage"] = active_st[0]

        prev_commit = target.get("git_commit")
        new_commit = _node_text(body.get("git_commit")) if body.get("git_commit") is not None else ""
        if new_commit and new_commit != prev_commit:
            target.pop("git_dirty", None)
            target.update(git_diff_status=None, git_diff_hash=None)
        for key in ordered_keys:
            if key in FACT_FIELDS or key in ("params", "hyperparams", "metrics"):
                continue
            val = body[key]
            if key == "reports":
                target["reports"] = self._reports(val)
            elif key == "is_graveyard":
                if bool(val):
                    _enter_graveyard()
                else:
                    _leave_graveyard()
            elif key == "status":
                try:
                    norm_st = normalize_node_status(val, default="")
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                if not norm_st:
                    raise ValidationError(f"Invalid status: {val}")
                if norm_st == "invalidated":
                    _enter_graveyard()
                else:
                    target["status"] = norm_st
                    target["local_status_updated_at"] = stamp
            elif key == "priority":
                if not isinstance(val, str) or val.strip() not in PRIORITY_VALUES:
                    raise ValidationError(f"Invalid priority: {val}")
                target["priority"] = val.strip()
            elif key == "stage":
                if isinstance(val, str) and (not stage_ids or val in stage_ids):
                    if grave_transition == "enter" or (target.get("is_graveyard") and graveyard_stage):
                        target["stage"] = graveyard_stage
                    elif grave_transition == "leave" and graveyard_stage and val == graveyard_stage:
                        pass
                    else:
                        target["stage"] = val
            elif key == "parents":
                if not isinstance(val, list):
                    raise ValidationError("parents must be a list of strings")
                cleaned = []
                for p in val:
                    if isinstance(p, str):
                        ps = p.strip()
                        if ps and ps != nid and ps in existing_ids and ps not in cleaned:
                            cleaned.append(ps)
                target["parents"] = cleaned
            elif key == "caveats":
                if not isinstance(val, list):
                    raise ValidationError("caveats must be a list of strings")
                target["caveats"] = [str(x).strip() for x in val if str(x).strip()]
            elif key == "needs_causality":
                target["needs_causality"] = bool(val)
            elif key == "config_diff":
                target["config_diff"] = val
            elif key in ("sample_size", "budget"):
                if val is None:
                    target.pop(key, None)
                else:
                    target.update(comparison_metadata({key: val}))
            elif key in ("cohort", "control_id"):
                if val is None or (isinstance(val, str) and not val.strip()):
                    target[key] = None
                elif isinstance(val, str):
                    target[key] = val.strip()
                else:
                    raise ValidationError(f"{key} must be a string or null")
            elif key in ("stats", "old_vs_truth"):
                if val is not None and not isinstance(val, dict):
                    raise ValidationError(f"{key} must be an object or null")
                target[key] = val
            elif key == "git_dirty":
                target["git_dirty"] = bool(val)
            elif key == "external_url":
                if val is None or (isinstance(val, str) and not val.strip()):
                    target.pop("external_url", None)
                elif isinstance(val, str) and (val.strip().startswith("http://") or val.strip().startswith("https://")):
                    target["external_url"] = _node_text(val)
                else:
                    raise ValidationError("external_url must be http(s) URL or null")
            elif key == "seed":
                if val is None or val == "":
                    target.pop("seed", None)
                elif isinstance(val, (int, float, str)) and not isinstance(val, bool):
                    target["seed"] = _normalize_seed(val)
            elif key in ("git_commit", "command", "group", "timestamp"):
                if val is None or (isinstance(val, str) and not val.strip()):
                    target.pop(key, None)
                elif isinstance(val, str):
                    target[key] = _node_text(val)
            elif key == "signal":
                if val is None:
                    target.pop("signal", None)
                elif isinstance(val, dict):
                    target["signal"] = normalize_signal(val)
                else:
                    raise ValidationError("signal must be an object or null")
            elif key in ("breakdowns", "failure_modes", "artifacts"):
                if val is None:
                    target[key] = []
                elif isinstance(val, list):
                    target[key] = val
                else:
                    raise ValidationError(f"{key} must be a list or null")
            elif key == "highlighted":
                target["highlighted"] = bool(val)
                if target["highlighted"] and not target.get("highlight_color"):
                    target["highlight_color"] = "amber"
            elif key == "highlight_color":
                c = str(val or "").strip().lower()
                if c not in HIGHLIGHT_COLORS:
                    raise ValidationError(f"Invalid highlight color: {val} (allowed: amber/emerald/sky/rose)")
                target["highlight_color"] = c
            elif key == "highlight_note":
                target["highlight_note"] = strip_surrogates(val).strip()[:240]
            elif isinstance(val, str):
                target[key] = val.strip()
            elif val is None and key == "graveyard_reason":
                target[key] = None

        if target.get("parents") or str(target.get("pivot_badge") or "").strip():
            target["needs_causality"] = False

        extra = _sync_node_facts_unlocked(target, state, body, repo_root=self._repo_root(), stamp=stamp,
                                         session_id=session_id, harness=harness, action="node.update")
        _sync_node_branches(state, target, body)
        event_entry = self._commit_unlocked(
            state,
            session_id=session_id,
            harness=harness,
            action="node.update", event_extra=extra,
            target_id=nid,
            summary=f"Updated node {nid} (status={target.get('status')})",
        )
        return {"rev": event_entry["rev"], "node": target}

    # Backward-compatible alias used by V3 server callers.
    def update_state(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        return self.update_node(body, include_data=include_data)

    def log_run(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """Idempotently create or update an experiment run node and optionally attach to a branch."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            stamp = now_iso()
            nodes = state.setdefault("nodes", [])
            by_id = {str(n.get("id")): n for n in nodes if isinstance(n, dict) and n.get("id")}

            raw_id = body.get("id") or body.get("run_id") or body.get("node_id")
            if isinstance(raw_id, str) and raw_id.strip():
                nid = ID_CLEAN_RE.sub("_", raw_id.strip()).strip("._-")[:64]
                if not nid:
                    raise ValidationError("Invalid run id")
            else:
                nid = f"run_{uuid.uuid4().hex[:8]}"
                while nid in by_id:
                    nid = f"run_{uuid.uuid4().hex[:8]}"

            branch_id = str(body.get("branch_id") or body.get("branch") or "").strip()
            target_branch = None
            new_branch = False
            if branch_id:
                branches_list = state.setdefault("branches", [])
                target_branch = next(
                    (b for b in branches_list if isinstance(b, dict) and str(b.get("id")) == branch_id),
                    None,
                )
                if body.get("expected_branch_rev") is not None:
                    shared = any(_references_node(b, {nid}) for b in branches_list if b is not target_branch)
                    safe = not shared and body.get("is_baseline") is None
                    self._check_branch_rev_unlocked(state, body, target_branch if safe else None)
                if target_branch is None:
                    if body.get("auto_create_branch", True):
                        new_branch = True
                        clean_bid = ID_CLEAN_RE.sub("_", branch_id).strip("._-")[:64] or f"br_{uuid.uuid4().hex[:8]}"
                        existing_bids = {str(b.get("id")) for b in branches_list if isinstance(b, dict) and b.get("id")}
                        parent_req = str(body.get("parent_branch_id") or "").strip()
                        if clean_bid in existing_bids:
                            raise ValidationError(f"Branch id already exists: {clean_bid}")
                        edges = body if "parent_ids" in body else {"parent_id": parent_req if parent_req in existing_bids else None}
                        br_pri = str(body.get("branch_priority") or "P0").strip()
                        if br_pri not in BRANCH_PRIORITY_VALUES:
                            br_pri = "P0"
                        raw_run_st = str(body.get("status") or "completed").strip().lower()
                        target_branch = {
                            "id": clean_bid,
                            **_branch_edges(branches_list, clean_bid, edges),
                            "branch_rev": state["branch_rev_high_water"].get(clean_bid, 0) + 1,
                            "status": "running" if raw_run_st == "running" else "completed",
                            "priority": br_pri,
                            "view_kind": "summary",
                            "title": strip_surrogates(body.get("branch_title") or clean_bid).strip(),
                            "subtitle": "",
                            "rationale": strip_surrogates(body.get("branch_rationale") or "").strip(),
                            "changes": "",
                            "findings": [],
                            "decision_gate": "",
                            "node_ids": [],
                            "highlight_node_id": None,
                            "highlight_note": "",
                            "matrix": None,
                            "owner_session_id": session_id,
                            "created_at": stamp,
                            "updated_at": stamp,
                        }
                        branch_id = clean_bid
                    else:
                        raise NotFoundError(f"Branch not found: {branch_id}")

            else:
                self._check_branch_rev_unlocked(state, body, None)
            existing = by_id.get(nid)
            created = existing is None
            stage_ids = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict)]
            active_stages = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict) and not s.get("collapsed_by_default")]

            if existing is None:
                stage = str(body.get("stage") or "").strip()
                stage_label = strip_surrogates(body.get("stage_label") or "").strip()[:120]
                if stage and stage not in stage_ids:
                    if stage_label:
                        state.setdefault("stages", []).append({
                            "id": stage,
                            "label": stage_label,
                            "collapsed_by_default": False,
                        })
                        stage_ids.append(stage)
                    else:
                        stage = active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main")
                elif not stage:
                    stage = active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main")
                try:
                    status = normalize_node_status(body.get("status"), default="completed")
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                priority = str(body.get("priority") or "normal").strip()
                if priority not in PRIORITY_VALUES:
                    priority = "normal"

                plain_name = strip_surrogates(body.get("plain_name") or body.get("title") or nid).strip() or nid
                title = strip_surrogates(body.get("title") or plain_name).strip() or nid
                short_label = smart_short_label(body.get("short_label") or plain_name, max_len=32, fallback=nid)

                target: dict[str, Any] = {
                    "id": nid,
                    "plain_name": plain_name,
                    "title": title,
                    "short_label": short_label,
                    "stage": stage,
                    "status": status,
                    "priority": priority,
                    "is_baseline": False,
                    "is_graveyard": status == "invalidated",
                    "graveyard_reason": None,
                    "parents": [],
                    "pivot_badge": "",
                    "hypothesis": "",
                    "config_diff": "",
                    "metrics": {},
                    "confidence": "verified" if status == "completed" else "live",
                    "confidence_label": "",
                    "caveats": [],
                    "retries": 0,
                    "remote": {},
                    "session_id": session_id or "",
                    "notes": "",
                    "needs_causality": False,
                    "timestamp": strip_surrogates(body.get("timestamp") or stamp).strip()[:64],
                }
                nodes.append(target)
                by_id[nid] = target
            else:
                target = existing
                prev_commit = target.get("git_commit")
                new_commit = _node_text(body.get("git_commit")) if body.get("git_commit") is not None else ""
                if new_commit and new_commit != prev_commit:
                    target.pop("git_dirty", None)
                    target.update(git_diff_status=None, git_diff_hash=None)
                if "status" in body and body.get("status") is not None:
                    try:
                        status = normalize_node_status(body.get("status"), default=str(target.get("status") or "completed"))
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    # Only an explicit node patch may take a run out of the graveyard.
                    if target.get("is_graveyard") or target.get("status") == "invalidated":
                        status = "invalidated"
                    target["status"] = status
                    if status == "invalidated":
                        target["is_graveyard"] = True
                    target["local_status_updated_at"] = stamp
                if not target.get("is_graveyard") and "stage" in body and isinstance(body.get("stage"), str) and body["stage"].strip():
                    st_val = body["stage"].strip()
                    st_lbl = strip_surrogates(body.get("stage_label") or "").strip()[:120]
                    if st_val not in stage_ids and st_lbl:
                        state.setdefault("stages", []).append({
                            "id": st_val,
                            "label": st_lbl,
                            "collapsed_by_default": False,
                        })
                        stage_ids.append(st_val)
                    if not stage_ids or st_val in stage_ids:
                        target["stage"] = st_val
                if "priority" in body and isinstance(body.get("priority"), str) and body["priority"].strip() in PRIORITY_VALUES:
                    target["priority"] = body["priority"].strip()
                if "plain_name" in body and isinstance(body.get("plain_name"), str) and body["plain_name"].strip():
                    target["plain_name"] = strip_surrogates(body["plain_name"]).strip()
                if "title" in body and isinstance(body.get("title"), str) and body["title"].strip():
                    target["title"] = strip_surrogates(body["title"]).strip()
                if "short_label" in body and isinstance(body.get("short_label"), str) and body["short_label"].strip():
                    target["short_label"] = smart_short_label(body["short_label"], max_len=32, fallback=nid)

            if "parents" in body and body.get("parents") is not None:
                if not isinstance(body["parents"], list):
                    raise ValidationError("parents must be a list of strings")
                cleaned_p: list[str] = []
                for p in body["parents"]:
                    ps = str(p).strip()
                    if ps and ps != nid and ps in by_id and ps not in cleaned_p:
                        cleaned_p.append(ps)
                target["parents"] = cleaned_p

            if "caveats" in body and body.get("caveats") is not None:
                if not isinstance(body["caveats"], list):
                    raise ValidationError("caveats must be a list of strings")
                target["caveats"] = [strip_surrogates(x).strip() for x in body["caveats"] if strip_surrogates(x).strip()]

            for str_field in ("pivot_badge", "hypothesis", "notes", "confidence", "confidence_label"):
                if str_field in body and isinstance(body.get(str_field), str):
                    target[str_field] = strip_surrogates(body[str_field]).strip()
            if "config_diff" in body and body.get("config_diff") is not None:
                target["config_diff"] = body["config_diff"]
            for opt_str in (
                "git_commit", "command", "group", "timestamp", "cohort", "control_id",
                "eval_method", "denominator_label", "withdrawal_reason", "stop_reason",
                "confirmed_at", "metric_kind",
            ):
                if opt_str in body and body.get(opt_str) is not None:
                    sv = _node_text(body[opt_str])
                    if sv:
                        target[opt_str] = sv
            if "eval_scope" in body and body.get("eval_scope") is not None:
                es = normalize_eval_scope(body["eval_scope"])
                if es:
                    target["eval_scope"] = es
            if "eval_mode" in body or "environment" in body:
                raw_em = body.get("eval_mode") if "eval_mode" in body else body.get("environment")
                if raw_em is not None:
                    em = normalize_eval_mode(raw_em)
                    if em:
                        target["eval_mode"] = em
            if "sample_size" in body and body.get("sample_size") is not None:
                ss = body["sample_size"]
                if isinstance(ss, (int, float)) and not isinstance(ss, bool) and ss >= 0:
                    target["sample_size"] = int(ss) if float(ss).is_integer() else float(ss)
            if "budget" in body and body.get("budget") is not None:
                bv = body["budget"]
                if isinstance(bv, dict):
                    target["budget"] = copy.deepcopy(bv)
                elif isinstance(bv, (int, float)) and not isinstance(bv, bool):
                    target["budget"] = str(bv)
                elif isinstance(bv, str) and strip_surrogates(bv).strip():
                    target["budget"] = strip_surrogates(bv).strip()[:200]
            if "git_dirty" in body and body.get("git_dirty") is not None:
                target["git_dirty"] = bool(body["git_dirty"])
            if "seed" in body and body.get("seed") is not None and body.get("seed") != "":
                target["seed"] = _normalize_seed(body["seed"])
            if "external_url" in body and body.get("external_url") is not None:
                uval = strip_surrogates(body["external_url"]).strip()
                if uval:
                    if not (uval.startswith("http://") or uval.startswith("https://")):
                        raise ValidationError("external_url must start with http:// or https://")
                    target["external_url"] = uval[:500]
                else:
                    target.pop("external_url", None)
            if "stats" in body and isinstance(body.get("stats"), dict):
                target["stats"] = copy.deepcopy(body["stats"])
            if "signal" in body and isinstance(body.get("signal"), dict):
                target["signal"] = normalize_signal(body["signal"])
            if body.get("reports") is not None:
                target["reports"] = self._reports(body["reports"])
            for list_field in ("breakdowns", "failure_modes", "artifacts"):
                if list_field in body and isinstance(body.get(list_field), list):
                    target[list_field] = copy.deepcopy(body[list_field])
            if "remote" in body and isinstance(body.get("remote"), dict):
                cur_rem = target.get("remote") if isinstance(target.get("remote"), dict) else {}
                merged_rem = dict(cur_rem)
                merged_rem.update(copy.deepcopy(body["remote"]))
                target["remote"] = merged_rem
            action = "run.log" if created else "run.update"
            extra = _sync_node_facts_unlocked(target, state, body, repo_root=self._repo_root(), stamp=stamp,
                                             session_id=session_id, harness=harness, action=action)

            hygiene_warnings: list[str] = []
            if target_branch is not None:
                nids = target_branch.setdefault("node_ids", [])
                if nid not in nids:
                    nids.append(nid)
                target_branch["updated_at"] = stamp
                active_in_branch = [
                    by_id[str(x)]
                    for x in nids
                    if str(x) in by_id
                    and not is_excluded_node(by_id[str(x)])
                ]
                milestones = sum(n["tier"] != "raw" for n in active_in_branch)
                if milestones > 12:
                    hygiene_warnings.append(
                        f"Branch '{target_branch.get('id')}' now has {milestones} active milestones (>12); "
                        "keep raw sweep/neutral trials in external logs and curate milestones/champions only."
                    )
                cohorts = sorted({
                    str(nd.get("cohort")).strip()
                    for nd in active_in_branch
                    if isinstance(nd.get("cohort"), str) and str(nd.get("cohort")).strip()
                })
                if len(cohorts) >= 2:
                    hygiene_warnings.append(
                        f"Branch '{target_branch.get('id')}' mixes cohorts ({', '.join(cohorts[:4])}); "
                        "split incomparable eval scopes into separate branches."
                    )

            if session_id and not target.get("session_id"):
                target["session_id"] = session_id

            # Auto-maintain north_star.active_node_id with zero extra LLM calls.
            ns = state.setdefault("north_star", {})
            if isinstance(ns, dict):
                cur_aid = str(ns.get("active_node_id") or "").strip()
                cur_nd = by_id.get(cur_aid) if cur_aid else None
                cur_is_running = bool(cur_nd and cur_nd.get("status") == "running" and not cur_nd.get("is_graveyard"))
                if target.get("status") == "running" and not target.get("is_graveyard"):
                    if not cur_is_running:
                        ns["active_node_id"] = nid
                elif cur_aid == nid and target.get("status") in ("completed", "done", "failed", "abandoned", "stopped", "invalidated"):
                    next_run = next(
                        (
                            str(n.get("id"))
                            for n in reversed(nodes)
                            if isinstance(n, dict) and n.get("id") and n.get("status") == "running" and not n.get("is_graveyard")
                        ),
                        None,
                    )
                    if next_run:
                        ns["active_node_id"] = next_run

            _sync_node_branches(state, target, body)
            if new_branch:
                branches_list.append(target_branch)
            verb = "Logged" if created else "Updated"
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action=action, event_extra=extra,
                target_id=nid,
                summary=f"{verb} run {nid}" + (f" -> {branch_id}" if branch_id else ""),
            )
            res_payload: dict[str, Any] = {
                "rev": event_entry["rev"], "created": created, "node": target, "branch_id": branch_id or None,
            }
            if target_branch:
                res_payload["branch_rev"] = target_branch["branch_rev"]
            if hygiene_warnings:
                res_payload["warnings"] = hygiene_warnings
            return res_payload

        result = self._with_state_lock(True, _mutate)
        warns = _shell_corruption_warnings(body)
        if warns:
            result["warnings"] = warns
        return self._mutation_result(result, include_data)

    def update_cockpit(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """Atomically update top-level cockpit metadata: north_star, overview, stages, matrices, glossary, warnings & guide."""
        if not isinstance(body, dict):
            raise ValidationError("update_cockpit body must be a JSON object")
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)
            updated_sections: list[str] = []

            if "north_star" in body and body["north_star"] is not None:
                raw_ns = body["north_star"]
                if not isinstance(raw_ns, dict):
                    raise ValidationError("north_star must be a JSON object")
                ns = state.setdefault("north_star", {})
                if not isinstance(ns, dict):
                    ns = {}
                    state["north_star"] = ns
                for k in (
                    "p0_question",
                    "hero_sub",
                    "latest_pivot",
                    "falsification",
                    "baseline_id",
                    "active_node_id",
                    "queued_hint",
                    "metric_label",
                ):
                    if k in raw_ns and raw_ns[k] is not None:
                        ns[k] = strip_surrogates(raw_ns[k]).strip()[:600]
                updated_sections.append("north_star")

            if "overview" in body and body["overview"] is not None:
                raw_ov = body["overview"]
                if not isinstance(raw_ov, dict):
                    raise ValidationError("overview must be a JSON object")
                ov = state.setdefault("overview", {})
                if not isinstance(ov, dict):
                    ov = {}
                    state["overview"] = ov
                for k in (
                    "eyebrow",
                    "headline",
                    "summary",
                    "dataset_note",
                    "recommended_sequence",
                    "handoff_title",
                ):
                    if k in raw_ov and raw_ov[k] is not None:
                        ov[k] = strip_surrogates(raw_ov[k]).strip()
                for k in (
                    "current_champion",
                    "sections",
                    "dataset_map",
                    "decision_matrix",
                    "decision_board",
                    "engineering_handoff",
                    "diagrams",
                ):
                    if k in raw_ov:
                        ov[k] = copy.deepcopy(raw_ov[k])
                if "reports" in raw_ov:
                    if raw_ov["reports"] is None:
                        ov.pop("reports", None)
                    else:
                        ov["reports"] = self._reports(raw_ov["reports"], "overview.reports")
                if "charter" in raw_ov:
                    if raw_ov["charter"] is None:
                        ov.pop("charter", None)
                    elif isinstance(raw_ov["charter"], dict):
                        ov["charter"] = normalize_charter(raw_ov["charter"])
                    else:
                        raise ValidationError("overview.charter must be a JSON object or null")
                if isinstance(raw_ov.get("upsert_sections"), list):
                    secs = ov.setdefault("sections", [])
                    if isinstance(secs, list):
                        for item in raw_ov["upsert_sections"]:
                            if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                                continue
                            t = str(item["title"]).strip()
                            idx = next((i for i, s in enumerate(secs) if isinstance(s, dict) and str(s.get("title") or "").strip() == t), None)
                            if idx is not None:
                                secs[idx] = copy.deepcopy(item)
                            else:
                                secs.append(copy.deepcopy(item))
                if isinstance(raw_ov.get("upsert_handoffs"), list):
                    eh = ov.setdefault("engineering_handoff", [])
                    if isinstance(eh, list):
                        for item in reversed(raw_ov["upsert_handoffs"]):
                            if not isinstance(item, dict) or not str(item.get("label") or "").strip():
                                continue
                            lbl = str(item["label"]).strip()
                            idx = next((i for i, x in enumerate(eh) if isinstance(x, dict) and str(x.get("label") or "").strip() == lbl), None)
                            if idx is not None:
                                eh[idx] = copy.deepcopy(item)
                            else:
                                eh.insert(0, copy.deepcopy(item))
                updated_sections.append("overview")

            if "stages" in body and body["stages"] is not None:
                raw_stages = body["stages"]
                if not isinstance(raw_stages, list):
                    raise ValidationError("stages must be a list of stage objects")
                if body.get("replace_stages"):
                    state["stages"] = [copy.deepcopy(s) for s in raw_stages if isinstance(s, dict) and s.get("id")]
                else:
                    stages = state.setdefault("stages", [])
                    for st_item in raw_stages:
                        if not isinstance(st_item, dict) or not str(st_item.get("id") or "").strip():
                            raise ValidationError("Each stage must be an object with non-empty 'id'")
                        sid = str(st_item["id"]).strip()
                        clean_st = {
                            "id": sid,
                            "label": strip_surrogates(st_item.get("label") or sid).strip(),
                            "collapsed_by_default": bool(st_item.get("collapsed_by_default", False)),
                        }
                        idx = next((i for i, s in enumerate(stages) if isinstance(s, dict) and str(s.get("id")) == sid), None)
                        if idx is not None:
                            stages[idx] = clean_st
                        else:
                            stages.append(clean_st)
                updated_sections.append("stages")

            if "comparison_matrices" in body and body["comparison_matrices"] is not None:
                raw_mats = body["comparison_matrices"]
                if not isinstance(raw_mats, list):
                    raise ValidationError("comparison_matrices must be a list of matrix objects")
                mats = state.setdefault("comparison_matrices", [])
                prepend = bool(body.get("prepend_matrices", True))
                ordered = list(reversed(raw_mats)) if prepend else raw_mats
                for mat in ordered:
                    if not isinstance(mat, dict) or not str(mat.get("id") or "").strip():
                        raise ValidationError("Each comparison matrix must be an object with non-empty 'id'")
                    mid = str(mat["id"]).strip()
                    idx = next((i for i, m in enumerate(mats) if isinstance(m, dict) and str(m.get("id")) == mid), None)
                    if idx is not None:
                        mats[idx] = copy.deepcopy(mat)
                    elif prepend:
                        mats.insert(0, copy.deepcopy(mat))
                    else:
                        mats.append(copy.deepcopy(mat))
                updated_sections.append("comparison_matrices")

            if isinstance(body.get("delete_matrix_ids"), list) and body["delete_matrix_ids"]:
                del_ids = {str(x).strip() for x in body["delete_matrix_ids"] if str(x).strip()}
                mats = state.get("comparison_matrices")
                if isinstance(mats, list):
                    state["comparison_matrices"] = [m for m in mats if not (isinstance(m, dict) and str(m.get("id")) in del_ids)]
                    if "comparison_matrices" not in updated_sections:
                        updated_sections.append("comparison_matrices")

            if "glossary" in body and body["glossary"] is not None:
                raw_gloss = body["glossary"]
                if not isinstance(raw_gloss, list):
                    raise ValidationError("glossary must be a list of glossary term objects")
                gloss = state.setdefault("glossary", [])
                for g in reversed(raw_gloss):
                    if not isinstance(g, dict) or not str(g.get("term") or "").strip():
                        raise ValidationError("Each glossary item must be an object with non-empty 'term'")
                    term = str(g["term"]).strip()
                    idx = next((i for i, x in enumerate(gloss) if isinstance(x, dict) and str(x.get("term") or "").strip() == term), None)
                    if idx is not None:
                        gloss[idx] = copy.deepcopy(g)
                    else:
                        gloss.insert(0, copy.deepcopy(g))
                updated_sections.append("glossary")

            if "methodology_warnings" in body and body["methodology_warnings"] is not None:
                raw_mw = body["methodology_warnings"]
                if not isinstance(raw_mw, list):
                    raise ValidationError("methodology_warnings must be a list of objects or strings")
                mw = state.setdefault("methodology_warnings", [])
                for w in reversed(raw_mw):
                    if isinstance(w, str):
                        ws = strip_surrogates(w).strip()
                        if ws and ws not in mw:
                            mw.insert(0, ws)
                        continue
                    if not isinstance(w, dict) or not (str(w.get("id") or "").strip() or str(w.get("title") or "").strip()):
                        continue
                    wid = str(w.get("id") or "").strip()
                    wt = str(w.get("title") or "").strip()
                    idx = next(
                        (
                            i for i, x in enumerate(mw)
                            if isinstance(x, dict) and ((wid and str(x.get("id") or "").strip() == wid) or (wt and str(x.get("title") or "").strip() == wt))
                        ),
                        None,
                    )
                    if idx is not None:
                        mw[idx] = copy.deepcopy(w)
                    else:
                        mw.insert(0, copy.deepcopy(w))
                updated_sections.append("methodology_warnings")

            if "comparison_guide" in body and body["comparison_guide"] is not None:
                raw_cg = body["comparison_guide"]
                if not isinstance(raw_cg, dict):
                    raise ValidationError("comparison_guide must be a JSON object")
                cg = state.setdefault("comparison_guide", {})
                if not isinstance(cg, dict):
                    cg = {}
                    state["comparison_guide"] = cg
                for k in ("title", "subtitle", "default_open", "cards"):
                    if k in raw_cg:
                        cg[k] = copy.deepcopy(raw_cg[k])
                if isinstance(raw_cg.get("upsert_cards"), list):
                    cards = cg.setdefault("cards", [])
                    if isinstance(cards, list):
                        for card in reversed(raw_cg["upsert_cards"]):
                            if not isinstance(card, dict) or not str(card.get("title") or "").strip():
                                continue
                            ct = str(card["title"]).strip()
                            idx = next((i for i, c in enumerate(cards) if isinstance(c, dict) and str(c.get("title") or "").strip() == ct), None)
                            if idx is not None:
                                cards[idx] = copy.deepcopy(card)
                            else:
                                cards.insert(0, copy.deepcopy(card))
                updated_sections.append("comparison_guide")

            if not updated_sections:
                raise ValidationError(
                    "Provide at least one cockpit section to update "
                    "(north_star, overview, stages, comparison_matrices, glossary, methodology_warnings, comparison_guide)"
                )

            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="cockpit.update",
                target_id="cockpit",
                summary=f"Updated cockpit sections: {', '.join(updated_sections)}",
            )
            return {
                "rev": event_entry["rev"],
                "updated_sections": updated_sections,
                "north_star": state.get("north_star"),
            }

        result = self._with_state_lock(True, _mutate)
        warns = _shell_corruption_warnings(body)
        if warns:
            result["warnings"] = warns
        return self._mutation_result(result, include_data)

    def invalidate_node(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """Move a run into the Graveyard with explicit Myth vs Truth and report affected beliefs."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            nid = str(body.get("id") or body.get("node_id") or "").strip()
            if not nid:
                raise ValidationError("Missing node id")
            nodes = state.setdefault("nodes", [])
            target = next((n for n in nodes if isinstance(n, dict) and str(n.get("id")) == nid), None)
            if target is None:
                raise NotFoundError(f"Node not found: {nid}")

            reason = strip_surrogates(body.get("reason") or body.get("graveyard_reason") or "").strip()
            myth = strip_surrogates(body.get("myth") or body.get("misleading") or "").strip()
            truth = strip_surrogates(body.get("truth") or "").strip()
            if not reason and not truth:
                raise ValidationError("Please provide a graveyard reason or truth explanation")
            if not reason:
                reason = truth

            stages = state.setdefault("stages", [])
            graveyard_stage = next((s.get("id") for s in stages if isinstance(s, dict) and s.get("collapsed_by_default")), None)
            if not graveyard_stage:
                graveyard_stage = "graveyard"
                stages.insert(0, {"id": "graveyard", "label": "🪦 Graveyard (Invalidated)", "collapsed_by_default": True})

            stamp = now_iso()
            if not target.get("is_graveyard"):
                if target.get("stage") != graveyard_stage:
                    target["prev_stage"] = target.get("stage")
                if target.get("status") != "invalidated":
                    target["prev_status"] = target.get("status")
            _bump_node_branches(state, {nid})
            target["is_graveyard"] = True
            target["status"] = "invalidated"
            target["stage"] = graveyard_stage
            target["graveyard_reason"] = reason
            target["confidence"] = "invalidated"
            target["confidence_label"] = "Invalidated"
            target["local_status_updated_at"] = stamp
            if myth or truth:
                target["old_vs_truth"] = {
                    "misleading": myth or f"Previously treated {nid} as a valid comparison point",
                    "truth": truth or reason,
                }

            # Never leave north_star.active_node_id pointing at an invalidated graveyard node.
            ns = state.get("north_star")
            if isinstance(ns, dict) and str(ns.get("active_node_id") or "").strip() == nid:
                next_run = next(
                    (
                        str(n.get("id"))
                        for n in reversed(nodes)
                        if isinstance(n, dict) and n.get("id") and n.get("status") == "running" and not n.get("is_graveyard")
                    ),
                    "",
                )
                ns["active_node_id"] = next_run

            affected_beliefs: list[dict[str, Any]] = []
            for bel in state.get("beliefs") or []:
                if not isinstance(bel, dict):
                    continue
                if bel.get("status") in ("refuted", "superseded"):
                    continue
                sup = [str(x) for x in (bel.get("supporting_nodes") or [])]
                if nid in sup:
                    affected_beliefs.append({
                        "id": bel.get("id"),
                        "claim": bel.get("claim"),
                        "status": bel.get("status"),
                        "confidence": bel.get("confidence"),
                    })

            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="node.invalidate",
                target_id=nid,
                summary=f"Invalidated run {nid} -> Graveyard: {reason[:120]}",
            )
            new_rev = event_entry["rev"]
            return {
                "rev": new_rev,
                "node": target,
                "affected_beliefs": affected_beliefs,
            }

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def adopt_all_discovered(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """Batch-adopt all unadopted discovered_nodes from live_cache.json in one atomic commit."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        default_branch_id = str(body.get("branch_id") or "").strip() or None
        default_stage = str(body.get("stage") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            live = self._read_json_unlocked(self.live_path) or {}
            discovered_list = live.get("discovered_nodes") or []
            if not isinstance(discovered_list, list):
                discovered_list = []

            nodes = state.setdefault("nodes", [])
            existing_ids = {str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("id")}
            existing_rkeys = {
                str(((n.get("remote") or {}) if isinstance(n.get("remote"), dict) else {}).get("remote_key") or "").strip()
                for n in nodes if isinstance(n, dict)
            }
            existing_rkeys.discard("")

            branches_by_id = {
                str(b.get("id")): b
                for b in state.setdefault("branches", [])
                if isinstance(b, dict) and b.get("id")
            }
            if default_branch_id and default_branch_id not in branches_by_id:
                raise NotFoundError(f"Branch not found: {default_branch_id}")

            stage_ids = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict)]
            active_stages = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict) and not s.get("collapsed_by_default")]
            fallback_stage = (
                default_stage if (default_stage and default_stage in stage_ids)
                else (active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main"))
            )

            stamp = now_iso()
            adopted_ids: list[str] = []
            touched = set()
            cap = body.get("max_branch_nodes", 0)
            if type(cap) is not int or cap < 0:
                raise ValidationError("max_branch_nodes must be a nonnegative integer")
            for item in discovered_list:
                if not isinstance(item, dict):
                    continue
                nid = str(item.get("id") or "").strip()
                rkey = str(((item.get("remote") or {}) if isinstance(item.get("remote"), dict) else {}).get("remote_key") or "").strip()
                if not nid or nid in existing_ids or (rkey and rkey in existing_rkeys):
                    continue
                try:
                    status = normalize_node_status(item.get("status"), default="completed")
                except ValueError:
                    status = "completed"
                stage = str(item.get("stage") or "").strip()
                if stage not in stage_ids:
                    stage = fallback_stage
                plain_name = strip_surrogates(item.get("plain_name") or item.get("title") or nid).strip() or nid
                title = strip_surrogates(item.get("title") or plain_name).strip() or nid
                new_node: dict[str, Any] = {
                    "id": nid,
                    "plain_name": plain_name,
                    "title": title,
                    "short_label": smart_short_label(item.get("short_label") or plain_name, max_len=32, fallback=nid),
                    "stage": stage,
                    "status": status,
                    "priority": str(item.get("priority") or "normal") if str(item.get("priority") or "normal") in PRIORITY_VALUES else "normal",
                    "is_baseline": False,
                    "is_graveyard": status == "invalidated",
                    "graveyard_reason": None,
                    "parents": [],
                    "pivot_badge": str(item.get("pivot_badge") or "").strip(),
                    "hypothesis": str(item.get("hypothesis") or "").strip(),
                    "config_diff": item.get("config_diff") or "",
                    "metrics": copy.deepcopy(item.get("metrics")) if isinstance(item.get("metrics"), dict) else {},
                    "confidence": str(item.get("confidence") or "live"),
                    "confidence_label": str(item.get("confidence_label") or ""),
                    "caveats": list(item.get("caveats")) if isinstance(item.get("caveats"), list) else [],
                    "retries": int(item.get("retries") or 0),
                    "remote": copy.deepcopy(item.get("remote")) if isinstance(item.get("remote"), dict) else {},
                    "session_id": session_id or str(item.get("session_id") or "adopted"),
                    "notes": str(item.get("notes") or "").strip(),
                    "needs_causality": not bool(item.get("pivot_badge")),
                }
                new_node.update(comparison_metadata(item))
                facts = {**item, "tier": body.get("tier", item.get("tier"))}
                _sync_node_facts_unlocked(new_node, state, facts, repo_root=self._repo_root(), stamp=stamp,
                                          session_id=session_id, harness=harness, action="node.adopt_all")
                if item.get("remote_updated_at"):
                    new_node["remote_updated_at"] = item["remote_updated_at"]
                nodes.append(new_node)
                # A discovered record must never silently replace the project's baseline.
                if (item.get("is_baseline") is True and not state.get("north_star", {}).get("baseline_id")
                        and not any(n.get("is_baseline") for n in nodes)):
                    _set_baseline(state, new_node, True)
                existing_ids.add(nid)
                if rkey:
                    existing_rkeys.add(rkey)
                adopted_ids.append(nid)

                bid = default_branch_id or str(item.get("suggested_branch_id") or "").strip()
                if bid and bid in branches_by_id:
                    touched.add(bid)
                    nids = branches_by_id[bid].setdefault("node_ids", [])
                    if nid not in nids:
                        nids.append(nid)
                    branches_by_id[bid]["updated_at"] = stamp

            if not adopted_ids:
                return {"rev": int(state.get("rev") or 1), "adopted_ids": [], "count": 0}

            # Count the actual deduplicated batch and existing milestones under the same lock.
            if cap and default_branch_id and body.get("tier") != "raw":
                members = set(branches_by_id[default_branch_id]["node_ids"])
                active = sum(n["id"] in members and n["tier"] != "raw" and not is_excluded_node(n)
                             for n in nodes)
                if active > cap:
                    if body.get("overflow_tier") != "raw":
                        return {"rev": state["rev"], "adopted_ids": [], "count": 0,
                                "adopt_paused_reason": f"branch '{default_branch_id}' would exceed max_branch_nodes={cap}"}
                    for node in nodes[-len(adopted_ids):]:
                        node["tier"] = "raw"
            for bid in touched:
                branches_by_id[bid]["branch_rev"] += 1
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="node.adopt_all",
                target_id=adopted_ids[0],
                summary=f"Batch-adopted {len(adopted_ids)} discovered runs: {', '.join(adopted_ids[:5])}",
            )
            return {"rev": event_entry["rev"], "adopted_ids": adopted_ids, "count": len(adopted_ids)}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def claim_session(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            sid = str(body.get("session_id") or "").strip()
            if not sid:
                raise ValidationError("session_id is required and cannot be empty")

            harness = str(body.get("harness") or "cli").strip().lower()
            if harness not in SESSION_HARNESSES:
                raise ValidationError(f"Invalid harness: {harness}; allowed: {sorted(SESSION_HARNESSES)}")

            label = str(body.get("label") or sid).strip()
            intent = str(body.get("intent") or "").strip()

            try:
                branch_ids = normalize_str_list(body.get("branch_ids"), "branch_ids")
                node_ids = normalize_str_list(body.get("node_ids"), "node_ids")
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc

            raw_ttl = body.get("ttl_sec")
            if raw_ttl is None:
                ttl_sec = 3600
            elif isinstance(raw_ttl, bool) or not isinstance(raw_ttl, int) or raw_ttl <= 0:
                raise ValidationError("ttl_sec must be a positive integer")
            else:
                ttl_sec = raw_ttl

            stamp = now_iso()
            sessions = state.setdefault("sessions", [])
            existing = next((s for s in sessions if isinstance(s, dict) and s.get("session_id") == sid), None)
            if existing is None:
                sess: dict[str, Any] = {
                    "session_id": sid,
                    "harness": harness,
                    "label": label,
                    "intent": intent,
                    "branch_ids": branch_ids,
                    "node_ids": node_ids,
                    "status": "active",
                    "claimed_at": stamp,
                    "last_heartbeat_at": stamp,
                    "ttl_sec": ttl_sec,
                    "handoff_note": "",
                }
                sessions.append(sess)
            else:
                existing["harness"] = harness
                if "label" in body and body["label"] is not None:
                    existing["label"] = label
                if "intent" in body and body["intent"] is not None:
                    existing["intent"] = intent
                if "branch_ids" in body and body["branch_ids"] is not None:
                    existing["branch_ids"] = branch_ids
                if "node_ids" in body and body["node_ids"] is not None:
                    existing["node_ids"] = node_ids
                existing["status"] = "active"
                existing["last_heartbeat_at"] = stamp
                existing["ttl_sec"] = ttl_sec
                existing.setdefault("claimed_at", stamp)
                existing.setdefault("handoff_note", "")
                sess = existing

            branch_mutated = False
            if body.get("set_branch_owner", True):
                claimed_branches = set(sess.get("branch_ids") or [])
                for b in state.get("branches") or []:
                    if isinstance(b, dict) and b.get("id") in claimed_branches:
                        if b.get("owner_session_id") != sid:
                            b["owner_session_id"] = sid
                            b["updated_at"] = stamp
                            b["branch_rev"] += 1
                            branch_mutated = True

            self._save_runtime_unlocked(sessions, state.get("ignored_ghosts") or [])
            if branch_mutated:
                event_entry = self._commit_unlocked(
                    state,
                    session_id=sid,
                    harness=harness,
                    action="session.claim",
                    target_id=sid,
                    summary=intent or f"Claim session {label}",
                )
                new_rev = event_entry["rev"]
            else:
                new_rev = int(state.get("rev") or 1)
                self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=sid,
                    harness=harness,
                    action="session.claim",
                    target_id=sid,
                    summary=intent or f"Heartbeat session {label}",
                )
            return {"rev": new_rev, "session": sess}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def handoff_session(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            sid = str(body.get("session_id") or "").strip()
            if not sid:
                raise ValidationError("session_id is required and cannot be empty")

            sessions = state.setdefault("sessions", [])
            sess = next((s for s in sessions if isinstance(s, dict) and s.get("session_id") == sid), None)
            if sess is None:
                raise NotFoundError(f"Session not found: {sid}")

            to_sid = str(body.get("to_session_id") or "").strip() or None
            branch_id = str(body.get("branch_id") or "").strip() or None
            summary = str(body.get("summary") or "").strip()
            next_step = str(body.get("next_step") or "").strip()
            close_session = bool(body.get("close_session", False))
            decision_gate = body.get("decision_gate")
            append_finding = body.get("append_finding")

            stamp = now_iso()
            if branch_id:
                target_branch = next(
                    (b for b in state.get("branches") or [] if isinstance(b, dict) and b.get("id") == branch_id),
                    None,
                )
                if target_branch is None:
                    raise NotFoundError(f"Branch not found: {branch_id}")

                if isinstance(append_finding, str) and append_finding.strip():
                    finding_text = append_finding.strip()
                elif append_finding is True and summary:
                    finding_text = f"[{sid}] {summary}"
                else:
                    finding_text = ""

                if finding_text:
                    findings = target_branch.get("findings")
                    if not isinstance(findings, list):
                        findings = []
                    findings.append(finding_text)
                    target_branch["findings"] = findings
                    target_branch.pop("key_details", None)

                if isinstance(decision_gate, str) and decision_gate.strip():
                    target_branch["decision_gate"] = decision_gate.strip()
                elif next_step and bool(body.get("update_decision_gate", False)):
                    target_branch["decision_gate"] = next_step

                if to_sid:
                    target_branch["owner_session_id"] = to_sid
                elif close_session and target_branch.get("owner_session_id") == sid:
                    target_branch["owner_session_id"] = None
                target_branch["updated_at"] = stamp
                target_branch["branch_rev"] += 1

            note_parts = [p for p in (summary, f"Next: {next_step}" if next_step else "") if p]
            handoff_note = " | ".join(note_parts)

            sess["status"] = "closed" if close_session else "handed_off"
            sess["last_heartbeat_at"] = stamp
            if handoff_note:
                sess["handoff_note"] = handoff_note
            if to_sid:
                sess["handed_off_to"] = to_sid

            self._save_runtime_unlocked(sessions, state.get("ignored_ghosts") or [])
            if branch_id:
                event_entry = self._commit_unlocked(
                    state,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.handoff",
                    target_id=branch_id or to_sid or sid,
                    summary=handoff_note or f"Handoff session {sid}" + (f" -> {to_sid}" if to_sid else ""),
                )
                new_rev = event_entry["rev"]
            else:
                new_rev = int(state.get("rev") or 1)
                self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.handoff",
                    target_id=to_sid or sid,
                    summary=handoff_note or f"Handoff session {sid}" + (f" -> {to_sid}" if to_sid else ""),
                )
            return {"rev": new_rev, "session": sess}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def release_session(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            sid = str(body.get("session_id") or "").strip()
            if not sid:
                raise ValidationError("session_id is required and cannot be empty")

            sessions = state.setdefault("sessions", [])
            sess = next((s for s in sessions if isinstance(s, dict) and s.get("session_id") == sid), None)
            if sess is None:
                raise NotFoundError(f"Session not found: {sid}")

            stamp = now_iso()
            sess["status"] = "closed"
            sess["last_heartbeat_at"] = stamp
            reason = str(body.get("reason") or body.get("handoff_note") or "").strip()
            if reason:
                sess["handoff_note"] = reason

            branch_mutated = False
            for b in state.get("branches") or []:
                if isinstance(b, dict) and b.get("owner_session_id") == sid:
                    b["owner_session_id"] = None
                    b["updated_at"] = stamp
                    b["branch_rev"] += 1
                    branch_mutated = True

            self._save_runtime_unlocked(sessions, state.get("ignored_ghosts") or [])
            if branch_mutated:
                event_entry = self._commit_unlocked(
                    state,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.release",
                    target_id=sid,
                    summary=reason or f"Release session {sid}",
                )
                new_rev = event_entry["rev"]
            else:
                new_rev = int(state.get("rev") or 1)
                self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.release",
                    target_id=sid,
                    summary=reason or f"Release session {sid}",
                )
            return {"rev": new_rev, "session": sess}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def list_directives(self, status=None, target_kind=None, target_id=None) -> dict[str, Any]:
        state = self.read_state()
        if status is not None and status not in DIRECTIVE_STATUSES:
            raise ValidationError("Invalid directive status")
        if target_kind is not None and target_kind not in DIRECTIVE_TARGET_KINDS:
            raise ValidationError("Invalid directive target_kind")
        items = [d for d in state["directives"] if (status is None or d["status"] == status)
                 and (target_kind is None or d["target_kind"] == target_kind)
                 and (target_id is None or d["target_id"] == target_id)]
        return {"ok": True, "rev": state["rev"], "directives": items}

    def add_directive(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        return self._write_directive(body, "directive.add", include_data)

    def resolve_directive(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        return self._write_directive(body, "directive.resolve", include_data)

    def _write_directive(self, body, action, include_data):
        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))
            stamp = now_iso()
            items = state["directives"]
            did = str(body.get("id") or "").strip()
            existing = next((d for d in items if d["id"] == did), None)
            if action == "directive.add":
                if existing:
                    raise ValidationError(f"Directive already exists: {did}")
                try:
                    directive = normalize_directive_record({
                        **body, "status": "open", "created_at": stamp, "resolved_at": None, "resolution_note": "",
                    }, stamp)
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
            else:
                if existing is None:
                    raise NotFoundError(f"Directive not found: {did}")
                if existing["status"] == "resolved":
                    raise ValidationError("Directive already resolved")
                directive = existing

            kind, tid = directive["target_kind"], directive["target_id"]
            branch = None
            if kind == "branch":
                branch = next((b for b in state["branches"] if b["id"] == tid), None)
                if branch is None:
                    raise ValidationError(f"Branch not found: {tid}")
            elif kind == "node":
                if not any(n["id"] == tid for n in state["nodes"]):
                    raise ValidationError(f"Node not found: {tid}")
            elif tid and tid != state["project"]:
                raise ValidationError(f"Project not found: {tid}")
            self._check_branch_rev_unlocked(state, body, branch)
            if action == "directive.add":
                items.append(directive)
            else:
                directive.update(status="resolved", resolved_at=stamp,
                                 resolution_note=strip_surrogates(body.get("resolution_note")).strip())
            if branch:
                branch["branch_rev"] += 1
            elif kind == "node":
                _bump_node_branches(state, {tid})
            event = self._commit_unlocked(
                state, session_id=body.get("session_id"), harness=body.get("harness"),
                action=action, target_id=directive["id"], summary=f"{directive['kind']} on {kind} {tid}",
                event_extra={"target_kind": kind, "branch_id": tid if branch else None},
            )
            return {"rev": event["rev"], "directive": directive}

        return self._mutation_result(self._with_state_lock(True, _mutate), include_data)

    def list_beliefs(
        self,
        *,
        status: str | None = None,
        branch_id: str | None = None,
    ) -> dict[str, Any]:
        state = self.read_state()
        beliefs = list(state.get("beliefs") or [])
        if status:
            try:
                norm_st = normalize_belief_status(status)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            beliefs = [b for b in beliefs if b.get("status") == norm_st]
        if branch_id:
            bid = str(branch_id).strip()
            beliefs = [b for b in beliefs if bid in (b.get("branch_ids") or [])]
        return {
            "ok": True,
            "rev": int(state.get("rev") or 1),
            "beliefs": beliefs,
        }

    def upsert_belief(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """Create or evolve an evidence-backed Research Belief with automatic proof_count tracking."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            beliefs = state.setdefault("beliefs", [])
            by_id = {str(b.get("id")): b for b in beliefs if isinstance(b, dict) and b.get("id")}
            stamp = now_iso()

            raw_id = str(body.get("id") or "").strip()
            existing = by_id.get(raw_id) if raw_id else None
            created = existing is None

            if created:
                claim = body.get("claim")
                if not isinstance(claim, str) or not claim.strip():
                    raise ValidationError("claim is required when creating a belief")
                if raw_id:
                    bel_id = ID_CLEAN_RE.sub("_", raw_id).strip("._-")[:64]
                    if not bel_id:
                        raise ValidationError("Invalid belief id")
                else:
                    bel_id = f"bel_{uuid.uuid4().hex[:8]}"
                    while bel_id in by_id:
                        bel_id = f"bel_{uuid.uuid4().hex[:8]}"

                try:
                    status = normalize_belief_status(body.get("status"), default="hypothesis")
                    b_ids = normalize_str_list(body.get("branch_ids"), "branch_ids") if body.get("branch_ids") is not None else []
                    s_nodes = normalize_str_list(body.get("supporting_nodes"), "supporting_nodes") if body.get("supporting_nodes") is not None else []
                    c_nodes = normalize_str_list(body.get("contradicting_nodes"), "contradicting_nodes") if body.get("contradicting_nodes") is not None else []
                    b_tags = normalize_str_list(body.get("tags"), "tags") if body.get("tags") is not None else []
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc

                target = normalize_belief_record(
                    {
                        "id": bel_id,
                        "claim": claim.strip(),
                        "status": status,
                        "confidence": body.get("confidence"),
                        "branch_ids": b_ids,
                        "supporting_nodes": s_nodes,
                        "contradicting_nodes": c_nodes,
                        "tags": b_tags,
                        "superseded_by": body.get("superseded_by"),
                        "evidence_log": [],
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                    stamp,
                )
                if "status" not in body or body.get("status") is None:
                    if target["contradicting_nodes"] and target["supporting_nodes"]:
                        target["status"] = "weakened"
                    elif target["supporting_nodes"]:
                        target["status"] = "supported"
                        target["confidence"] = max(target["confidence"], 0.75)
                beliefs.append(target)
            else:
                target = existing
                assert target is not None
                if "claim" in body and body.get("claim") is not None:
                    if not isinstance(body["claim"], str) or not body["claim"].strip():
                        raise ValidationError("claim cannot be empty")
                    target["claim"] = body["claim"].strip()
                if "status" in body and body.get("status") is not None:
                    try:
                        target["status"] = normalize_belief_status(body["status"])
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                if "confidence" in body and body.get("confidence") is not None:
                    raw_c = body["confidence"]
                    if isinstance(raw_c, bool) or not isinstance(raw_c, (int, float)):
                        raise ValidationError("confidence must be a number in [0, 1]")
                    target["confidence"] = round(max(0.0, min(1.0, float(raw_c))), 3)
                for list_key in ("branch_ids", "supporting_nodes", "contradicting_nodes", "tags"):
                    if list_key in body and body.get(list_key) is not None:
                        try:
                            vals = normalize_str_list(body[list_key], list_key)
                        except ValueError as exc:
                            raise ValidationError(str(exc)) from exc
                        if body.get("replace_lists", False):
                            target[list_key] = list(dict.fromkeys(vals))
                        else:
                            merged_l = list(target.get(list_key) or [])
                            for v in vals:
                                if v not in merged_l:
                                    merged_l.append(v)
                            target[list_key] = merged_l
                if "superseded_by" in body:
                    sup = body.get("superseded_by")
                    target["superseded_by"] = str(sup).strip() if isinstance(sup, str) and sup.strip() else None
                    if target["superseded_by"] and "status" not in body:
                        target["status"] = "superseded"

            ev_obj = body.get("evidence")
            if isinstance(ev_obj, dict) or body.get("evidence_kind"):
                ev_kind_raw = (ev_obj or {}).get("kind") if isinstance(ev_obj, dict) else body.get("evidence_kind")
                ev_kind = str(ev_kind_raw or "note").strip().lower()
                if ev_kind not in BELIEF_EVIDENCE_KINDS:
                    raise ValidationError(f"Invalid evidence_kind: {ev_kind}; allowed: {sorted(BELIEF_EVIDENCE_KINDS)}")
                ev_node = str(
                    ((ev_obj or {}).get("node_id") if isinstance(ev_obj, dict) else body.get("evidence_node")) or ""
                ).strip()
                ev_note = str(
                    ((ev_obj or {}).get("note") if isinstance(ev_obj, dict) else body.get("evidence_note")) or ""
                ).strip()
                _apply_evidence(
                    target, ev_kind, ev_node, ev_note, stamp, session_id,
                    infer_status=body.get("status") is None, adjust_confidence=body.get("confidence") is None,
                )

            support_ev_n = sum(
                1 for e in (target.get("evidence_log") or []) if isinstance(e, dict) and e.get("kind") == "support"
            )
            target["proof_count"] = max(int(target.get("proof_count") or 0), len(target["supporting_nodes"]), support_ev_n)
            target["updated_at"] = stamp

            action_name = "belief.create" if created else "belief.update"
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action=action_name,
                target_id=target["id"],
                summary=f"[{target['status']}] {target['claim'][:100]}",
                event_extra={"kind": "observation", "branch_id": (target["branch_ids"][0] if target["branch_ids"] else "")},
            )
            return {"rev": event_entry["rev"], "created": created, "belief": target}

        result = self._with_state_lock(True, _mutate)
        warns = _shell_corruption_warnings(body)
        if warns:
            result["warnings"] = warns
        return self._mutation_result(result, include_data)

    def delete_belief(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)
            bel_id = str(body.get("id") or "").strip()
            if not bel_id:
                raise ValidationError("Missing belief id")
            beliefs = state.setdefault("beliefs", [])
            before = len(beliefs)
            state["beliefs"] = [b for b in beliefs if not (isinstance(b, dict) and str(b.get("id")) == bel_id)]
            if len(state["beliefs"]) == before:
                raise NotFoundError(f"Belief not found: {bel_id}")
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="belief.delete",
                target_id=bel_id,
                summary=f"Deleted belief: {bel_id}",
            )
            return {"rev": event_entry["rev"], "deleted_id": bel_id}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def retain_memory(self, body: dict[str, Any]) -> dict[str, Any]:
        """Record a low-friction Research Memory experience/action/observation with secret redaction."""
        summary_raw = body.get("summary")
        if not isinstance(summary_raw, str) or not summary_raw.strip():
            raise ValidationError("summary is required and cannot be empty")

        kind = str(body.get("kind") or "action").strip().lower()
        if kind not in MEMORY_EVENT_KINDS:
            raise ValidationError(f"Invalid memory event kind: {kind}; allowed: {sorted(MEMORY_EVENT_KINDS)}")

        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        branch_id = str(body.get("branch_id") or "").strip() or None
        node_id = str(body.get("node_id") or "").strip() or None
        belief_id = str(body.get("belief_id") or "").strip() or None
        append_finding = bool(body.get("append_finding", False))
        update_pivot = bool(body.get("update_north_star", False))
        as_belief = bool(body.get("as_belief", False))
        evidence_kind = str(body.get("evidence_kind") or "").strip().lower() or None

        try:
            tags = normalize_str_list(body.get("tags"), "tags")
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        if evidence_kind and evidence_kind not in BELIEF_EVIDENCE_KINDS:
            raise ValidationError(f"Invalid evidence_kind: {evidence_kind}; allowed: {sorted(BELIEF_EVIDENCE_KINDS)}")

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            clean_summary, redactions = redact_text(summary_raw.strip())
            stamp = now_iso()
            mutated_state = False
            touched_branch: dict[str, Any] | None = None
            touched_belief: dict[str, Any] | None = None

            if branch_id:
                target_branch = next(
                    (b for b in (state.get("branches") or []) if isinstance(b, dict) and str(b.get("id")) == branch_id),
                    None,
                )
                if target_branch is None:
                    raise NotFoundError(f"Branch not found: {branch_id}")
                if append_finding:
                    findings = target_branch.get("findings")
                    if not isinstance(findings, list):
                        findings = []
                    findings.append(clean_summary)
                    target_branch["findings"] = findings
                    target_branch.pop("key_details", None)
                    target_branch["updated_at"] = stamp
                    target_branch["branch_rev"] += 1
                    touched_branch = target_branch
                    mutated_state = True

            if update_pivot or (kind == "pivot" and body.get("update_north_star", True)):
                ns = state.setdefault("north_star", {})
                ns["latest_pivot"] = clean_summary
                mutated_state = True

            if belief_id or as_belief:
                beliefs = state.setdefault("beliefs", [])
                by_id = {str(b.get("id")): b for b in beliefs if isinstance(b, dict) and b.get("id")}
                if belief_id and belief_id in by_id:
                    bel = by_id[belief_id]
                    ev_k = evidence_kind or "note"
                    _apply_evidence(bel, ev_k, node_id, clean_summary, stamp, session_id)
                    if branch_id and branch_id not in bel["branch_ids"]:
                        bel["branch_ids"].append(branch_id)
                    bel["updated_at"] = stamp
                    touched_belief = bel
                    mutated_state = True
                else:
                    new_bid = (
                        ID_CLEAN_RE.sub("_", belief_id).strip("._-")[:64]
                        if belief_id
                        else f"bel_{uuid.uuid4().hex[:8]}"
                    )
                    while new_bid in by_id:
                        new_bid = f"bel_{uuid.uuid4().hex[:8]}"
                    ev_k = evidence_kind or ("support" if node_id else "note")
                    bel = normalize_belief_record(
                        {
                            "id": new_bid,
                            "claim": clean_summary,
                            "status": "supported" if ev_k == "support" and node_id else "hypothesis",
                            "branch_ids": [branch_id] if branch_id else [],
                            "supporting_nodes": [node_id] if (node_id and ev_k == "support") else [],
                            "contradicting_nodes": [node_id] if (node_id and ev_k == "contradict") else [],
                            "tags": tags,
                            "evidence_log": [
                                {
                                    "ts": stamp,
                                    "kind": ev_k,
                                    "note": clean_summary,
                                    **({"node_id": node_id} if node_id else {}),
                                    **({"session_id": session_id} if session_id else {}),
                                }
                            ],
                            "created_at": stamp,
                            "updated_at": stamp,
                        },
                        stamp,
                    )
                    beliefs.append(bel)
                    touched_belief = bel
                    mutated_state = True

            extra = {
                "kind": kind,
                "branch_id": branch_id or "",
                "node_id": node_id or "",
                "tags": tags,
            }
            if mutated_state:
                event_entry = self._commit_unlocked(
                    state,
                    session_id=session_id,
                    harness=harness,
                    action=f"memory.{kind}",
                    target_id=branch_id or node_id or (touched_belief["id"] if touched_belief else "memory"),
                    summary=clean_summary,
                    event_extra=extra,
                )
            else:
                new_rev = int(state.get("rev") or 1)
                event_entry = self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=session_id,
                    harness=harness,
                    action=f"memory.{kind}",
                    target_id=branch_id or node_id or "memory",
                    summary=clean_summary,
                    extra=extra,
                )

            return {
                "rev": event_entry["rev"],
                "mutated_state": mutated_state,
                "redactions": redactions,
                "event": event_entry,
                "branch": touched_branch,
                "belief": touched_belief,
            }

        result = self._with_state_lock(True, _mutate)
        self._maybe_register_project()
        warns = _shell_corruption_warnings(body)
        out = {"ok": True, **result}
        if warns:
            out["warnings"] = warns
        return out

    def recall(
        self,
        query: str = "",
        *,
        branch_id: str | None = None,
        include_graveyard: bool = True,
        max_chars: int = 2400,
        top_k: int = 8,
    ) -> dict[str, Any]:
        """Run multi-signal BM25 + DAG graph + Graveyard warning recall over Research Memory."""
        payload = self.get_merged_payload(event_limit=120)
        return recall_memory(
            payload,
            query=query,
            branch_id=branch_id,
            include_graveyard=include_graveyard,
            max_chars=max_chars,
            top_k=top_k,
        )

    def reflect(self, *, max_chars: int = 3200) -> dict[str, Any]:
        """Generate a zero-LLM structured reflection packet of contradictions, risks, and stale frontiers."""
        payload = self.get_merged_payload(event_limit=80)
        return reflect_memory(payload, max_chars=max_chars)

    def update_charter(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """CAS-protected update for overview.charter (Project Charter: Motivation/Survey/Consensus/Goals)."""
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)

            raw_charter = body.get("charter") if "charter" in body else body
            if raw_charter is None:
                norm_ch = None
            elif isinstance(raw_charter, dict):
                norm_ch = normalize_charter(raw_charter)
            else:
                raise ValidationError("charter must be an object or null")

            ov = state.get("overview")
            if not isinstance(ov, dict):
                ov = {"headline": state.get("title") or state.get("project") or "Project Overview"}
                state["overview"] = ov

            if norm_ch is not None:
                norm_ch["updated_at"] = norm_ch.get("updated_at") or now_iso()[:10]
                ov["charter"] = norm_ch
            else:
                ov.pop("charter", None)

            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="charter.update",
                target_id="overview.charter",
                summary="Updated project charter (Motivation / Survey / Consensus / Goals)",
            )
            return {"rev": event_entry["rev"], "charter": ov.get("charter")}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def toggle_branch_highlight(self, branch_id: str, body: dict[str, Any] | None = None, *, include_data: bool = True) -> dict[str, Any]:
        return self._toggle_entity_highlight("branch", branch_id, body, include_data=include_data)

    def toggle_node_highlight(self, node_id: str, body: dict[str, Any] | None = None, *, include_data: bool = True) -> dict[str, Any]:
        return self._toggle_entity_highlight("node", node_id, body, include_data=include_data)

    def _toggle_entity_highlight(
        self, kind: str, entity_id: str, body: dict[str, Any] | None, *, include_data: bool,
    ) -> dict[str, Any]:
        payload_in = body if isinstance(body, dict) else {}
        entity_id = str(entity_id or payload_in.get("id") or "").strip()
        if not entity_id:
            raise ValidationError(f"Missing {kind} id")
        session_id = str(payload_in.get("session_id") or "").strip() or None
        harness = str(payload_in.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, payload_in)
            entities = state.setdefault("branches" if kind == "branch" else "nodes", [])
            target = next((b for b in entities if isinstance(b, dict) and str(b.get("id")) == entity_id), None)
            if target is None:
                raise NotFoundError(f"{kind.title()} not found: {entity_id}")

            if "highlighted" in payload_in:
                new_hl = bool(payload_in.get("highlighted"))
            else:
                new_hl = not bool(target.get("highlighted"))
            target["highlighted"] = new_hl

            if "highlight_color" in payload_in and payload_in.get("highlight_color") is not None:
                c = str(payload_in.get("highlight_color") or "").strip().lower()
                if c not in HIGHLIGHT_COLORS:
                    raise ValidationError(f"Invalid highlight_color: {payload_in.get('highlight_color')}")
                target["highlight_color"] = c
            elif new_hl and not target.get("highlight_color"):
                target["highlight_color"] = "amber"

            if "highlight_note" in payload_in:
                target["highlight_note"] = strip_surrogates(payload_in.get("highlight_note")).strip()[:240]

            if kind == "branch":
                target["updated_at"] = now_iso()
                target["branch_rev"] += 1
            else:
                _bump_node_branches(state, {entity_id})
            action_lbl = "Starred" if new_hl else "Unstarred"
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action=f"{kind}.highlight",
                target_id=entity_id,
                summary=f"{action_lbl} {kind} {entity_id} ({target.get('highlight_color') or 'amber'})",
            )
            return {"rev": event_entry["rev"], kind: target}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def list_highlights(self) -> dict[str, Any]:
        st = self.read_state()
        hl_branches = [b for b in (st.get("branches") or []) if isinstance(b, dict) and b.get("highlighted")]
        hl_nodes = [n for n in (st.get("nodes") or []) if isinstance(n, dict) and n.get("highlighted")]
        return {
            "ok": True,
            "rev": st.get("rev", 1),
            "highlights": st.get("highlights") or [],
            "highlighted_branch_ids": [b.get("id") for b in hl_branches],
            "highlighted_node_ids": [n.get("id") for n in hl_nodes],
        }

    def create_highlight(self, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """CAS-protected creation of a reader-style text highlight / annotation (Highlight B)."""
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        quote = str(body.get("quote") or "").strip()
        if len(quote) < 2:
            raise ValidationError("Highlight quote must be at least 2 characters")
        if "color" in body and body.get("color") is not None:
            c = str(body.get("color") or "").strip().lower()
            if c not in HIGHLIGHT_COLORS:
                raise ValidationError(f"Invalid highlight color: {body.get('color')} (allowed: amber/emerald/sky/rose)")
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)
            stamp = now_iso()
            rec = normalize_highlight_record(body, stamp)
            if rec is None:
                raise ValidationError("Invalid highlight record")
            hls = state.setdefault("highlights", [])
            existing_ids = {str(h.get("id")) for h in hls if isinstance(h, dict)}
            while rec["id"] in existing_ids:
                rec = normalize_highlight_record({**rec, "id": ""}, stamp)
                assert rec is not None
            hls.append(rec)
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="highlight.create",
                target_id=rec["id"],
                summary=f"Created highlight [{rec['color']}]: {rec['quote'][:60]}",
            )
            new_rev = event_entry["rev"]
            saved = next((h for h in state.get("highlights", []) if h.get("id") == rec["id"]), rec)
            return {"rev": new_rev, "highlight": saved}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def update_highlight(self, hl_id: str, body: dict[str, Any], *, include_data: bool = True) -> dict[str, Any]:
        """CAS-protected update (color / note) of an existing text highlight."""
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        hid = str(hl_id or body.get("id") or "").strip()
        if not hid:
            raise ValidationError("Missing highlight id")
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, body)
            hls = state.setdefault("highlights", [])
            target = next((h for h in hls if isinstance(h, dict) and str(h.get("id")) == hid), None)
            if target is None:
                raise NotFoundError(f"Highlight not found: {hid}")
            if "color" in body and body.get("color") is not None:
                c = str(body.get("color") or "").strip().lower()
                if c not in HIGHLIGHT_COLORS:
                    raise ValidationError(f"Invalid highlight color: {body.get('color')}")
                target["color"] = c
            if "note" in body:
                target["note"] = strip_surrogates(body.get("note")).strip()[:500]
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="highlight.update",
                target_id=hid,
                summary=f"Updated highlight {hid} ({target.get('color')})",
            )
            return {"rev": event_entry["rev"], "highlight": target}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def delete_highlight(self, hl_id: str, body: dict[str, Any] | None = None, *, include_data: bool = True) -> dict[str, Any]:
        """CAS-protected deletion of a text highlight."""
        payload_in = body if isinstance(body, dict) else {}
        hid = str(hl_id or payload_in.get("id") or "").strip()
        if not hid:
            raise ValidationError("Missing highlight id")
        session_id = str(payload_in.get("session_id") or "").strip() or None
        harness = str(payload_in.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_write_rev_unlocked(state, payload_in)
            hls = state.setdefault("highlights", [])
            idx = next((i for i, h in enumerate(hls) if isinstance(h, dict) and str(h.get("id")) == hid), None)
            if idx is None:
                raise NotFoundError(f"Highlight not found: {hid}")
            removed = hls.pop(idx)
            event_entry = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="highlight.delete",
                target_id=hid,
                summary=f"Deleted highlight {hid}",
            )
            return {"rev": event_entry["rev"], "deleted": removed}

        result = self._with_state_lock(True, _mutate)
        return self._mutation_result(result, include_data)

    def brief(self, max_chars: int = 1600) -> str:
        """Render a compact <=500-token structured summary for agent & human alignment.

        Single source of truth for CLI, MCP, Web UI brief modal, and hooks.
        Always includes Graveyard Firewall warnings so agents never cite invalidated runs.
        """
        payload = self.get_merged_payload(event_limit=5)
        return render_brief_from_state(payload, max_chars=max_chars)

    def export_static_html(self) -> tuple[str, str]:
        return _export_static_html(self)

    def diagnose(self) -> dict[str, Any]:
        self.ensure_fresh_adapter()
        return diagnose(self)
