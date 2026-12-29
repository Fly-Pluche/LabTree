"""Deterministic freshness, comparability, and onboarding handoff audit engine.

Single source of truth consumed by PayloadProjector, Web UI, Research Brief,
Reflect, and Doctor. Zero LLM calls, zero fabrication, zero project hardcoding.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from .memory_diagnostics import compute_north_star_drift, _domain_tokens
from .paths import open_repo_data_file
from .storage import NotFoundError, ValidationError
from .schema import (
    normalize_eval_mode,
    normalize_eval_scope,
    parse_iso_ts,
)

EXCLUDED_NODE_STATUSES = frozenset({"invalidated", "withdrawn"})
EXCLUDED_BRANCH_STATUSES = frozenset({"invalidated", "withdrawn"})
TERMINAL_BRANCH_STATUSES = frozenset({"completed", "failed", "stopped", "withdrawn", "abandoned", "invalidated"})
ACTIVE_RUN_RESULT_STATUSES = frozenset({"completed", "done", "running", "failed", "stopped", "blocked", "withdrawn", "invalidated"})

_PLANNED_PHRASE_RE = re.compile(
    r"(计划中|待启动|尚未开始|尚未启动|未开始|未启动|未运行|暂未运行|暂未实测|待执行|待运行|排期中|"
    r"\bplanned\b|\bnot\s+started\b|\bpending\s+(?:run|launch|eval|execution)\b|\bscheduled\b|\bto\s+be\s+run\b|\bnot\s+yet\s+run\b)",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"\[([A-Za-z]{1,6}\d+(?:[._-][A-Za-z0-9]+)*)\]")
_SENTENCE_SPLIT_RE = re.compile(r"[。！？.!?\n;；]+")


def is_excluded_node(node: dict[str, Any] | None) -> bool:
    if not isinstance(node, dict):
        return False
    return bool(node.get("is_graveyard")) or str(node.get("status") or "").strip().lower() in EXCLUDED_NODE_STATUSES


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def extract_primary_metric(
    node: dict[str, Any],
    meta: dict[str, Any] | None,
) -> tuple[float | None, str, bool]:
    """Return (numeric_value, display_text, is_percent_like) for a node's primary metric."""
    metrics = node.get("metrics") if isinstance(node.get("metrics"), dict) else {}
    pm = (meta or {}).get("primary_metric") if isinstance((meta or {}).get("primary_metric"), dict) else {}
    kind = str(pm.get("kind") or ("scalar" if pm.get("key") and not pm.get("denominator_key") else "ratio")).strip().lower()
    unit = str(pm.get("unit") or "").strip()
    fmt = str(pm.get("format") or "").strip().lower()

    if kind == "scalar":
        key = str(pm.get("key") or pm.get("numerator_key") or "score")
        val = metrics.get(key)
        if _is_num(val):
            fval = float(val)
            if fmt == "percent":
                s = f"{fval:.1f}%"
            elif fmt == "currency":
                s = f"${fval:.3f}"
            elif fval.is_integer():
                s = str(int(fval))
            else:
                s = f"{fval:.4g}"
            disp = f"{s}{unit}" if unit and not s.endswith(unit) else s
            return fval, disp, fmt == "percent" or unit == "%"
        return None, str(node.get("status") or "-"), False

    num_k = str(pm.get("numerator_key") or pm.get("key") or "passed")
    den_k = str(pm.get("denominator_key") or "total")
    comp_k = str(pm.get("completed_key") or "completed")
    num = metrics.get(num_k)
    den = metrics.get(den_k)
    comp = metrics.get(comp_k)
    if _is_num(num) and _is_num(den) and float(den) > 0:
        denom_eff = float(comp) if _is_num(comp) and 0 < float(comp) < float(den) else float(den)
        pct = (float(num) / denom_eff) * 100.0
        n_s = str(int(num)) if float(num).is_integer() else f"{float(num):.4g}"
        d_s = str(int(denom_eff)) if denom_eff.is_integer() else f"{denom_eff:.4g}"
        prog = f" [{int(comp)}/{int(den)}]" if _is_num(comp) and float(comp) < float(den) else ""
        return pct, f"{n_s}/{d_s} ({pct:.1f}%){prog}", True
    if _is_num(num):
        fval = float(num)
        s = str(int(fval)) if fval.is_integer() else f"{fval:.4g}"
        disp = f"{s}{unit}" if unit and not s.endswith(unit) else s
        return fval, disp, False
    return None, str(node.get("status") or "-"), False


def _protocol_lookup(proto: Any, patterns: tuple[str, ...]) -> str | None:
    if not isinstance(proto, dict):
        return None
    for k, v in proto.items():
        if v is None:
            continue
        kl = str(k).strip().lower()
        if any(p in kl for p in patterns):
            sv = str(v).strip()
            if sv:
                return sv
    return None


def _format_budget(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, dict):
        parts = [f"{k}={v}" for k, v in val.items() if v is not None and str(v).strip() != ""]
        return ", ".join(parts) if parts else None
    s = str(val).strip()
    return s if s else None


def _node_timestamp(node: dict[str, Any]) -> tuple[float | None, str | None]:
    best_ts: float | None = None
    best_iso: str | None = None
    for k in ("timestamp", "remote_updated_at", "local_status_updated_at", "confirmed_at", "updated_at"):
        raw = node.get(k)
        ts = parse_iso_ts(raw)
        if ts is not None and (best_ts is None or ts > best_ts):
            best_ts = ts
            best_iso = str(raw).strip()
    return best_ts, best_iso


def _branch_timestamp(branch: dict[str, Any]) -> tuple[float | None, str | None]:
    best_ts: float | None = None
    best_iso: str | None = None
    # Prefer explicit update/confirmation timestamps; only fall back to created_at
    # when absent (schema normalization defaults missing created_at to state.updated_at).
    for k in ("updated_at", "confirmed_at"):
        raw = branch.get(k)
        ts = parse_iso_ts(raw)
        if ts is not None and (best_ts is None or ts > best_ts):
            best_ts = ts
            best_iso = str(raw).strip()
    if best_ts is not None:
        return best_ts, best_iso
    raw = branch.get("created_at")
    ts = parse_iso_ts(raw)
    if ts is not None:
        return ts, str(raw).strip()
    return None, None


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        try:
            return int(val)
        except ValueError:
            return default
    return default


def _as_dict(val: Any) -> dict[str, Any]:
    return val if isinstance(val, dict) else {}


def _dict_list(val: Any) -> list[dict[str, Any]]:
    return [x for x in val if isinstance(x, dict)] if isinstance(val, list) else []


def _raw_list(val: Any) -> list[Any]:
    return val if isinstance(val, list) else []


def _str_list(val: Any) -> list[str]:
    if not isinstance(val, list):
        return []
    return [str(x) for x in val if x is not None and not isinstance(x, (dict, list))]


def compute_metric_spec(meta: dict[str, Any] | None, state: dict[str, Any]) -> dict[str, Any]:
    """Build explicit metric specification & identify missing metric definitions."""
    state = _as_dict(state)
    m = _as_dict(meta)
    pm = m.get("primary_metric") if isinstance(m.get("primary_metric"), dict) else {}
    secs = m.get("secondary_metrics") if isinstance(m.get("secondary_metrics"), list) else []

    kind = str(pm.get("kind") or ("scalar" if pm.get("key") and not pm.get("denominator_key") else "ratio")).strip().lower()
    label = str(pm.get("label") or pm.get("key") or pm.get("numerator_key") or "").strip()
    unit = str(pm.get("unit") or ("%" if pm.get("format") == "percent" else "")).strip()
    higher = pm.get("higher_is_better")
    higher_defined = isinstance(higher, bool)
    higher_val = higher if higher_defined else True
    description = str(pm.get("description") or pm.get("meaning") or "").strip()
    denom_key = str(pm.get("denominator_key") or ("total" if kind == "ratio" else "")).strip()
    denom_label = str(pm.get("denominator_label") or denom_key).strip()
    eval_method = str(pm.get("eval_method") or pm.get("protocol") or "").strip()
    budget_note = str(pm.get("budget_note") or "").strip()

    missing: list[str] = []
    if not description:
        missing.append("description")
    if not unit and kind == "scalar":
        missing.append("unit")
    if not higher_defined:
        missing.append("direction")
    if kind == "ratio" and not denom_label:
        missing.append("denominator")

    sec_specs = []
    for s in secs:
        if not isinstance(s, dict) or not s.get("key"):
            continue
        sec_specs.append({
            "key": str(s["key"]),
            "label": str(s.get("label") or s["key"]),
            "unit": str(s.get("suffix") or s.get("prefix") or s.get("unit") or ""),
            "higher_is_better": s.get("higher_is_better") if isinstance(s.get("higher_is_better"), bool) else None,
            "description": str(s.get("description") or s.get("meaning") or "").strip(),
        })

    ns = state.get("north_star") if isinstance(state.get("north_star"), dict) else {}
    return {
        "primary": {
            "kind": kind,
            "key": str(pm.get("key") or pm.get("numerator_key") or ""),
            "label": label or "Primary Metric",
            "description": description,
            "unit": unit,
            "higher_is_better": higher_val,
            "direction_explicit": higher_defined,
            "denominator_key": denom_key,
            "denominator_label": denom_label,
            "eval_method": eval_method,
            "budget_note": budget_note,
            "small_sample_threshold": _safe_int(m.get("small_sample_threshold"), 0),
        },
        "secondary": sec_specs,
        "baseline_id": str(ns.get("baseline_id") or "").strip(),
        "baseline_label": str(m.get("baseline_label") or "Baseline"),
        "missing_fields": missing,
    }


def compute_node_comparability_map(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    meta: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """Compute canonical comparability envelope for every node (zero fabrication)."""
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    m = _as_dict(meta)
    branches = _dict_list(state.get("branches"))
    branch_by_node: dict[str, dict[str, Any]] = {}
    for br in branches:
        for nid in _str_list(br.get("node_ids")):
            branch_by_node.setdefault(nid, br)

    pm = m.get("primary_metric") if isinstance(m.get("primary_metric"), dict) else {}
    kind = str(pm.get("kind") or ("scalar" if pm.get("key") and not pm.get("denominator_key") else "ratio")).strip().lower()
    den_k = str(pm.get("denominator_key") or "total")
    comp_k = str(pm.get("completed_key") or "completed")
    small_thresh = _safe_int(m.get("small_sample_threshold"), 0)

    cohorts_in_project = {
        str(n.get("cohort")).strip()
        for n in nodes
        if isinstance(n, dict) and isinstance(n.get("cohort"), str) and str(n.get("cohort")).strip()
    }
    has_cohorts = len(cohorts_in_project) > 0

    out: dict[str, dict[str, Any]] = {}
    for nd in nodes:
        if not isinstance(nd, dict) or not nd.get("id"):
            continue
        nid = str(nd["id"])
        st = str(nd.get("status") or "").strip().lower()
        br = branch_by_node.get(nid)
        proto = br.get("protocol") if isinstance(br, dict) and isinstance(br.get("protocol"), dict) else {}
        metrics = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
        sig = nd.get("signal") if isinstance(nd.get("signal"), dict) else {}

        score, disp, _ = extract_primary_metric(nd, meta)
        has_score = score is not None
        excluded = is_excluded_node(nd)

        cohort = str(nd.get("cohort") or "").strip() or None
        metric_kind = str(nd.get("metric_kind") or "").strip() or None

        # Sample size & denominator
        raw_den = metrics.get(den_k)
        raw_comp = metrics.get(comp_k)
        is_partial = (
            (_is_num(raw_comp) and _is_num(raw_den) and 0 < float(raw_comp) < float(raw_den))
            or str(nd.get("confidence") or "").strip().lower() == "partial"
            or st == "running"
        )
        eff_den: float | int | None = None
        if _is_num(nd.get("sample_size")):
            ss = float(nd["sample_size"])
            eff_den = int(ss) if ss.is_integer() else ss
        elif kind == "ratio" and _is_num(raw_den) and float(raw_den) > 0:
            v = float(raw_comp) if _is_num(raw_comp) and 0 < float(raw_comp) < float(raw_den) else float(raw_den)
            eff_den = int(v) if v.is_integer() else v
        elif _is_num(sig.get("n")) and float(sig["n"]) > 0:
            v = float(sig["n"])
            eff_den = int(v) if v.is_integer() else v
        else:
            for mk in ("sample_size", "n", "num_samples", "total"):
                mv = metrics.get(mk)
                if _is_num(mv) and float(mv) > 0:
                    v = float(mv)
                    eff_den = int(v) if v.is_integer() else v
                    break

        is_small = (
            str(nd.get("confidence") or "").strip().lower() == "smoke"
            or (small_thresh > 0 and eff_den is not None and 0 < float(eff_den) < small_thresh)
        )

        # Eval scope (overall/full vs local/subset vs partial)
        eval_scope = normalize_eval_scope(nd.get("eval_scope"))
        if not eval_scope:
            proto_scope = _protocol_lookup(proto, ("eval_scope", "scope", "评测范围", "评估范围"))
            eval_scope = normalize_eval_scope(proto_scope)
        if not eval_scope:
            if is_partial:
                eval_scope = "partial"
            elif is_small or metric_kind:
                eval_scope = "local"
            elif small_thresh > 0 and eff_den is not None and float(eff_den) >= small_thresh:
                eval_scope = "full"
            else:
                eval_scope = "unknown"

        # Eval mode (real vs simulated)
        eval_mode = normalize_eval_mode(nd.get("eval_mode") or nd.get("environment"))
        if not eval_mode:
            proto_mode = _protocol_lookup(proto, ("eval_mode", "environment", "env", "评测环境", "运行环境", "实验环境"))
            eval_mode = normalize_eval_mode(proto_mode)
        if not eval_mode:
            eval_mode = "unknown"

        # Eval method & budget (never present project default as if confirmed on this run!)
        eval_method = str(nd.get("eval_method") or nd.get("eval_protocol") or "").strip() or None
        eval_method_source = "node" if eval_method else "missing"
        if not eval_method:
            proto_em = _protocol_lookup(proto, ("eval_method", "eval_protocol", "evaluation", "评测方式", "评测协议", "基准"))
            if proto_em:
                eval_method = proto_em
                eval_method_source = "branch_protocol"
        project_default_eval_method = (
            pm["eval_method"].strip()
            if isinstance(pm.get("eval_method"), str) and pm["eval_method"].strip()
            else None
        )
        if not eval_method and project_default_eval_method:
            eval_method_source = "project_default"

        budget = _format_budget(nd.get("budget"))
        if not budget:
            budget = _protocol_lookup(proto, ("budget", "预算", "cost_cap", "time_cap", "compute", "算力", "token_budget"))

        denom_label = str(nd.get("denominator_label") or pm.get("denominator_label") or (den_k if kind == "ratio" else "")).strip() or None

        missing_fields: list[str] = []
        if has_score and not excluded:
            if has_cohorts and not cohort:
                missing_fields.append("cohort")
            if eff_den is None:
                missing_fields.append("sample_size")
            if eval_scope == "unknown":
                missing_fields.append("eval_scope")
            if eval_mode == "unknown":
                missing_fields.append("eval_mode")
            if not eval_method:
                missing_fields.append("eval_method")
            if not budget:
                missing_fields.append("budget")

        if excluded:
            completeness = "excluded"
        elif not has_score:
            completeness = "unscored"
        elif not missing_fields:
            completeness = "complete"
        elif len(missing_fields) <= 2 and (cohort is not None or eff_den is not None):
            completeness = "partial"
        else:
            completeness = "missing"

        out[nid] = {
            "node_id": nid,
            "status": st,
            "dataset_hash": nd.get("dataset_hash"),
            "git_diff_hash": nd.get("git_diff_hash"),
            "git_diff_status": nd.get("git_diff_status"),
            "params_hash": nd.get("params_hash"),
            "fact_sealed": bool(nd.get("fact_sealed")),
            "fact_mutated": bool(nd.get("fact_mutated")),
            "tier": nd.get("tier", "milestone"),
            "has_score": has_score,
            "score": score,
            "display": disp,
            "is_excluded": excluded,
            "cohort": cohort,
            "metric_kind": metric_kind,
            "eval_scope": eval_scope,
            "eval_mode": eval_mode,
            "eval_method": eval_method,
            "eval_method_source": eval_method_source,
            "project_default_eval_method": project_default_eval_method,
            "sample_size": eff_den,
            "denominator_label": denom_label,
            "budget": budget,
            "is_partial": is_partial,
            "is_small_sample": is_small,
            "control_id": str(nd.get("control_id") or "").strip() or None,
            "missing_fields": missing_fields,
            "completeness": completeness,
        }
    return out


def compare_two_nodes(
    node_a: dict[str, Any] | None,
    node_b: dict[str, Any] | None,
    comp_map: dict[str, dict[str, Any]],
    *,
    allow_in_flight_delta: bool = False,
) -> dict[str, Any]:
    """Determine whether two runs can be directly compared to declare a winner."""
    if not isinstance(node_a, dict) or not isinstance(node_b, dict):
        return {
            "comparable": False,
            "verdict": "incomparable",
            "blockers": [{"en": "Missing reference run", "zh": "缺少参照实验"}],
            "cautions": [],
        }
    aid = str(node_a.get("id") or "")
    bid = str(node_b.get("id") or "")
    ca = comp_map.get(aid) or {}
    cb = comp_map.get(bid) or {}

    blockers: list[dict[str, str]] = []
    cautions: list[dict[str, str]] = []

    if ca.get("dataset_hash") and cb.get("dataset_hash") and ca["dataset_hash"] != cb["dataset_hash"]:
        blockers.append({"en": "Different dataset fingerprint", "zh": "数据集物理指纹不同"})
    if node_a.get("git_commit") and node_a["git_commit"] == node_b.get("git_commit") and (
        ca.get("git_diff_status") != cb.get("git_diff_status")
        or ca.get("git_diff_hash") != cb.get("git_diff_hash")
        or node_a.get("git_dirty") != node_b.get("git_dirty")
    ):
        cautions.append({"en": "Different working tree state or diff fingerprint at the same commit",
                         "zh": "同一提交下工作区状态或差异指纹不同"})
    if ca.get("fact_mutated") or cb.get("fact_mutated"):
        cautions.append({"en": "Metrics mutated after initial completion seal", "zh": "终态封存后指标曾被人工改写"})

    if ca.get("is_excluded") or cb.get("is_excluded"):
        who = [x for x, c in ((aid, ca), (bid, cb)) if c.get("is_excluded")]
        blockers.append({
            "en": f"Excluded/invalidated/withdrawn run ({', '.join(who)}) cannot be used to declare a winner",
            "zh": f"包含已作废或已撤回记录（{', '.join(who)}），不可参与胜负比较",
        })

    if (ca.get("metric_kind") or "") != (cb.get("metric_kind") or ""):
        blockers.append({
            "en": f"Different metric domains ({ca.get('metric_kind') or 'primary'} vs {cb.get('metric_kind') or 'primary'})",
            "zh": f"指标口径域不同（{ca.get('metric_kind') or '主口径'} vs {cb.get('metric_kind') or '主口径'}）",
        })

    coh_a = ca.get("cohort")
    coh_b = cb.get("cohort")
    if coh_a and coh_b and coh_a != coh_b:
        blockers.append({
            "en": f"Different evaluation cohorts ({coh_a} vs {coh_b})",
            "zh": f"评测口径/数据集不同（{coh_a} vs {coh_b}）",
        })
    elif bool(coh_a) != bool(coh_b):
        missing_id = bid if coh_a else aid
        blockers.append({
            "en": f"Missing evaluation cohort on {missing_id} (cannot verify comparability with {coh_a or coh_b})",
            "zh": f"{missing_id} 缺少评测口径标记，无法确认与「{coh_a or coh_b}」同口径可比",
        })

    mode_a = ca.get("eval_mode") or "unknown"
    mode_b = cb.get("eval_mode") or "unknown"
    if mode_a != "unknown" and mode_b != "unknown" and mode_a != mode_b:
        blockers.append({
            "en": f"Simulation vs Real mismatch ({mode_a} vs {mode_b})",
            "zh": f"模拟与实际环境不同（{mode_a} vs {mode_b}），不可直接判胜负",
        })
    elif (mode_a == "unknown") != (mode_b == "unknown"):
        cautions.append({
            "en": f"Eval environment unspecified on one run ({mode_a} vs {mode_b})",
            "zh": f"其中一条未标明实际/模拟环境（{mode_a} vs {mode_b}）",
        })

    scope_a = ca.get("eval_scope") or "unknown"
    scope_b = cb.get("eval_scope") or "unknown"
    if scope_a != "unknown" and scope_b != "unknown" and scope_a != scope_b:
        if not (allow_in_flight_delta and "partial" in (scope_a, scope_b) and "local" not in (scope_a, scope_b)):
            blockers.append({
                "en": f"Local/Partial vs Overall scope mismatch ({scope_a} vs {scope_b})",
                "zh": f"局部/部分评测与整体评测范围不一致（{scope_a} vs {scope_b}）",
            })

    na = ca.get("sample_size")
    nb = cb.get("sample_size")
    if na is None and nb is None and not coh_a and not coh_b and not ca.get("eval_method") and not cb.get("eval_method"):
        cautions.append({
            "en": "Both runs are missing sample size, cohort, and eval protocol — treat delta as unverified",
            "zh": "双方均缺少样本量、评测口径与评测方式，差值仅供参考，暂不能直接宣布胜负",
        })
    elif (na is None) != (nb is None):
        missing_n_id = bid if na is not None else aid
        blockers.append({
            "en": f"Missing sample size / denominator on {missing_n_id}",
            "zh": f"{missing_n_id} 缺少样本量/分母，无法确认同口径可比",
        })
    elif na is not None and nb is not None and float(na) != float(nb):
        if not allow_in_flight_delta:
            cautions.append({
                "en": f"Sample size differs (n={na} vs n={nb})",
                "zh": f"样本量不一致（n={na} vs n={nb}），需谨慎解读差异",
            })

    bud_a = ca.get("budget")
    bud_b = cb.get("budget")
    if bud_a and bud_b and bud_a.strip().lower() != bud_b.strip().lower():
        blockers.append({
            "en": f"Different budget constraints ({bud_a} vs {bud_b})",
            "zh": f"预算/算力约束不同（{bud_a} vs {bud_b}），不可直接判胜负",
        })
    elif bool(bud_a) != bool(bud_b):
        cautions.append({
            "en": f"Budget missing on one run ({bud_a or 'unspecified'} vs {bud_b or 'unspecified'})",
            "zh": f"一方未登记预算约束（{bud_a or '未登记'} vs {bud_b or '未登记'}）",
        })

    if not allow_in_flight_delta and (ca.get("is_partial") or cb.get("is_partial")):
        blockers.append({
            "en": "Includes an in-flight / partial run; wait for completion before declaring winner",
            "zh": "包含运行中/未完成样本的实验，暂不能直接宣布胜负",
        })

    if ca.get("is_small_sample") or cb.get("is_small_sample"):
        cautions.append({
            "en": "Includes small-sample probe; directional signal only",
            "zh": "包含小样本探针，仅作方向参考，不宜直接拍板",
        })

    if not ca.get("eval_method") or not cb.get("eval_method"):
        cautions.append({
            "en": "Evaluation method not explicitly documented on one or both runs",
            "zh": "至少一方未明确登记评测方式，建议核对后再推广结论",
        })

    if blockers:
        verdict = "incomparable"
    elif cautions:
        verdict = "caution"
    else:
        verdict = "comparable"

    return {
        "comparable": len(blockers) == 0,
        "verdict": verdict,
        "blockers": blockers,
        "cautions": cautions,
    }


def _read_item_results(node, repo_root):
    path = node.get("item_results_path")
    if not path:
        raise ValidationError(f"Missing item_results_path on {node['id']}")
    try:
        with open_repo_data_file(repo_root, path) as f:
            raw = f.read(20 * 1024 * 1024 + 1)
        if len(raw) > 20 * 1024 * 1024:
            raise ValueError("Data file grew beyond size limit")
        text = raw.decode("utf-8")
        try:
            rows = json.loads(text)
        except json.JSONDecodeError:
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        if isinstance(rows, dict):
            rows = rows.get("items", rows.get("results", [rows]))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValidationError(f"Cannot read item results {path}: {exc}") from exc
    if not isinstance(rows, list):
        raise ValidationError(f"Expected an array of items in {path}")
    results = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("id")) not in (str, int) or not str(row["id"]).strip():
            raise ValidationError(f"Expected a nonempty string or integer id in {path}")
        key = str(row["id"])
        if key in results:
            raise ValidationError(f"Duplicate item id {key} in {path}")
        if type(row.get("passed")) is not bool:
            raise ValidationError(f"Expected boolean passed for {key} in {path}")
        results[key] = row["passed"]
    return results, hashlib.sha256(raw).hexdigest()[:12] != node.get("item_results_hash")


def compute_paired_diff(node_a, node_b, repo_root: Path, *, comp_map=None) -> dict[str, Any]:
    a, drift_a = _read_item_results(node_a, repo_root)
    b, drift_b = _read_item_results(node_b, repo_root)
    if comp_map is None:
        comp_map = compute_node_comparability_map({}, [node_a, node_b], None)
    cmp = compare_two_nodes(node_a, node_b, comp_map)
    shared = a.keys() & b.keys()
    fixed = sorted(k for k in shared if b[k] and not a[k])
    regressed = sorted(k for k in shared if a[k] and not b[k])
    both = sum(a[k] and b[k] for k in shared)
    n = len(fixed) + len(regressed)
    result = dict(ok=True, shared_items=len(shared), both_pass=both, both_fail=len(shared)-both-n,
                  a_only_pass=len(regressed), b_only_pass=len(fixed), fixed_ids=fixed[:20], regressed_ids=regressed[:20],
                  file_drifted_a=drift_a, file_drifted_b=drift_b, file_drifted=drift_a or drift_b,
                  comparability_blocked=not cmp["comparable"], blockers=cmp["blockers"],
                  delta=None, test_kind=None, p_value=None)
    if not cmp["comparable"] or not shared:
        result["verdict"] = "blocked_incomparable" if not cmp["comparable"] else "no_shared_items"
        return result
    gain = len(fixed) - len(regressed)
    result["delta"] = round(gain / len(shared), 6)
    result["verdict"] = "b_better" if gain > 0 else "a_better" if gain < 0 else "tie"
    if n <= 25:
        tail = sum(math.comb(n, k) for k in range(min(len(fixed), len(regressed)) + 1))
        result.update(test_kind="mcnemar_exact", p_value=min(1.0, 2 * tail / 2**n))
    else:
        chi2 = max(0, abs(gain) - 1) ** 2 / n
        result.update(test_kind="mcnemar_chi2_cc", p_value=math.erfc(math.sqrt(chi2 / 2.0)))
    return result


def paired_diff_from_payload(payload, repo_root, a, b):
    if not a or not b:
        raise ValidationError("Two node IDs (a and b) are required")
    nodes = {n["id"]: n for n in payload["nodes"]}
    for key in (a, b):
        if key not in nodes:
            raise NotFoundError(f"Node not found: {key}")
    return compute_paired_diff(nodes[a], nodes[b], repo_root, comp_map=payload["diagnostics"]["comparability"])


def _match_branch_for_text(text: str, branches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Find branches explicitly referenced by id, [TAG], or strong title/token overlap."""
    if not text:
        return []
    text_low = text.lower()
    text_tags = {m.group(1).upper() for m in _TAG_RE.finditer(text)}
    text_toks = _domain_tokens(text)
    matched: list[dict[str, Any]] = []
    seen: set[str] = set()
    for br in branches:
        bid = str(br.get("id") or "")
        if not bid or bid in seen:
            continue
        title = str(br.get("title") or "").strip()
        br_tags = {m.group(1).upper() for m in _TAG_RE.finditer(title)}
        hit = False
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(bid.lower())}(?![A-Za-z0-9_-])", text_low):
            hit = True
        elif text_tags and br_tags and (text_tags & br_tags):
            hit = True
        elif title and len(title) >= 4 and title.lower() in text_low:
            hit = True
        elif len(text_toks) >= 2:
            br_toks = _domain_tokens(title)
            shared = text_toks & br_toks
            if len(shared) >= 2 and len(shared) >= max(2, int(len(br_toks) * 0.5)):
                hit = True
        if hit:
            seen.add(bid)
            matched.append(br)
    return matched


def compute_freshness_and_conflicts(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    meta: dict[str, Any] | None,
    comp_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Detect stale summaries, subsequent new evidence, and overview/branch/node conflicts."""
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    meta = _as_dict(meta)
    comp_map = _as_dict(comp_map)
    ov = state.get("overview") if isinstance(state.get("overview"), dict) else {}
    charter = ov.get("charter") if isinstance(ov.get("charter"), dict) else {}
    ns = state.get("north_star") if isinstance(state.get("north_star"), dict) else {}
    branches = _dict_list(state.get("branches"))
    beliefs = _dict_list(state.get("beliefs"))
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if isinstance(n, dict) and n.get("id")}

    # 1. Determine last confirmed timestamp of overview / charter
    confirmed_iso: str | None = None
    confirmed_ts: float | None = None
    for cand in (ov.get("confirmed_at"), ov.get("updated_at"), charter.get("updated_at")):
        ts = parse_iso_ts(cand)
        if ts is not None:
            confirmed_ts = ts
            confirmed_iso = str(cand).strip()
            break

    # 2. Find latest evidence timestamp & all subsequent updates after confirmed_ts
    latest_ev_ts: float | None = None
    latest_ev_iso: str | None = None
    new_evidence: list[dict[str, Any]] = []

    for br in branches:
        bid = str(br.get("id") or "")
        bts, biso = _branch_timestamp(br)
        if bts is not None:
            if latest_ev_ts is None or bts > latest_ev_ts:
                latest_ev_ts = bts
                latest_ev_iso = biso
            if confirmed_ts is not None and bts > confirmed_ts:
                new_evidence.append({
                    "kind": "branch",
                    "id": bid,
                    "title": str(br.get("title") or bid),
                    "status": str(br.get("status") or "planned"),
                    "timestamp": biso,
                    "summary": str(br.get("takeaway") or br.get("purpose") or "").strip()[:140],
                    "_ts": bts,
                })

    for nd in nodes:
        nid = str(nd.get("id") or "")
        nts, niso = _node_timestamp(nd)
        if nts is not None:
            if latest_ev_ts is None or nts > latest_ev_ts:
                latest_ev_ts = nts
                latest_ev_iso = niso
            if confirmed_ts is not None and nts > confirmed_ts:
                _, disp, _ = extract_primary_metric(nd, meta)
                new_evidence.append({
                    "kind": "node",
                    "id": nid,
                    "title": str(nd.get("plain_name") or nd.get("title") or nid),
                    "status": str(nd.get("status") or ""),
                    "timestamp": niso,
                    "summary": disp,
                    "_ts": nts,
                })

    new_evidence.sort(key=lambda x: x["_ts"], reverse=True)
    for item in new_evidence:
        item.pop("_ts", None)

    is_overview_stale = bool(ov and confirmed_ts is not None and len(new_evidence) > 0)

    # 3. Conflicts detection
    conflicts: list[dict[str, Any]] = []
    seen_conflict_keys: set[tuple[str, str, str]] = set()

    def _add_conflict(
        kind: str,
        severity: str,
        target_kind: str,
        target_id: str,
        title: str,
        zh_title: str,
        detail: str,
        zh_detail: str,
        action: str,
        zh_action: str,
        related_id: str | None = None,
    ) -> None:
        ckey = (kind, target_id, related_id or "")
        if ckey in seen_conflict_keys:
            return
        seen_conflict_keys.add(ckey)
        conflicts.append({
            "kind": kind,
            "severity": severity,
            "target_kind": target_kind,
            "target_id": target_id,
            "related_id": related_id,
            "title": title,
            "zh_title": zh_title,
            "detail": detail,
            "zh_detail": zh_detail,
            "action": action,
            "zh_action": zh_action,
        })

    # 3a. Branch status vs linked node reality
    for br in branches:
        bid = str(br.get("id") or "")
        bst = str(br.get("status") or "planned").strip().lower()
        linked = [node_by_id[nid] for nid in _str_list(br.get("node_ids")) if nid in node_by_id]
        if bst == "planned":
            active_results = [
                nd for nd in linked
                if str(nd.get("status") or "").strip().lower() in ACTIVE_RUN_RESULT_STATUSES
                and not nd.get("is_baseline")
            ]
            if active_results:
                ids_s = ", ".join(str(nd["id"]) for nd in active_results[:4])
                statuses_s = ", ".join(sorted({str(nd.get("status") or "") for nd in active_results}))
                _add_conflict(
                    "branch_status_vs_nodes",
                    "blocker",
                    "branch",
                    bid,
                    f"Branch '{br.get('title') or bid}' is marked 'planned' but already has run results ({ids_s})",
                    f"分支「{br.get('title') or bid}」仍标为「计划中」，但已有实验结果（{ids_s}）",
                    f"Linked run(s) already reached status [{statuses_s}]. Do not treat this branch as unstarted.",
                    f"关联节点已产生 [{statuses_s}] 记录，请勿把该分支误判为尚未开始。",
                    f"Update branch '{bid}' status and takeaway to match actual run results.",
                    f"请更新分支 {bid} 的状态与结论，使分支摘要与实测结果一致。",
                    related_id=str(active_results[0]["id"]),
                )
        elif bst == "completed" and linked:
            own_non_base = [nd for nd in linked if not nd.get("is_baseline")]
            if own_non_base and all(
                str(nd.get("status") or "").strip().lower() in ("failed", "blocked", "invalidated", "withdrawn", "planned")
                for nd in own_non_base
            ):
                ids_s = ", ".join(str(nd["id"]) for nd in own_non_base[:3])
                _add_conflict(
                    "branch_status_vs_nodes",
                    "warn",
                    "branch",
                    bid,
                    f"Branch '{br.get('title') or bid}' is marked 'completed' while all own runs are failed/excluded/planned ({ids_s})",
                    f"分支「{br.get('title') or bid}」标为「已完赛」，但自有节点均为失败/作废/撤回或未运行（{ids_s}）",
                    "Review whether this branch should be marked failed/stopped/withdrawn instead of completed.",
                    "请核对是否应改标为失败/停止/撤回，避免误认为该路线已验证通过。",
                    f"Verify branch '{bid}' status against its linked nodes.",
                    f"核对分支 {bid} 状态并补充失败或停止说明。",
                )

    # 3b. Charter milestones vs actual branch status
    goals = charter.get("goals") if isinstance(charter.get("goals"), dict) else {}
    milestones = goals.get("milestones") if isinstance(goals.get("milestones"), list) else []
    for idx, ms in enumerate(milestones):
        if not isinstance(ms, dict):
            continue
        mst = str(ms.get("status") or "planned").strip().lower()
        if mst not in ("planned", "active"):
            continue
        ms_bid = str(ms.get("branch_id") or "").strip()
        matched_brs: list[dict[str, Any]] = []
        if ms_bid and ms_bid in branch_by_id:
            matched_brs = [branch_by_id[ms_bid]]
        else:
            ms_text = f"{ms.get('horizon') or ''} {ms.get('target') or ''} {ms.get('metric') or ''}"
            cands = _match_branch_for_text(ms_text, branches)
            if len(cands) == 1:
                matched_brs = cands
        for br in matched_brs:
            bst = str(br.get("status") or "planned").strip().lower()
            bid = str(br.get("id") or "")
            linked_has_res = any(
                str((node_by_id.get(nid) or {}).get("status") or "").lower() in ACTIVE_RUN_RESULT_STATUSES
                for nid in _str_list(br.get("node_ids"))
                if nid in node_by_id and not (node_by_id[nid].get("is_baseline"))
            )
            br_has_results = bst in ("completed", "running", "failed", "stopped", "withdrawn", "abandoned", "invalidated") or linked_has_res
            if mst == "planned" and br_has_results:
                actual_s = bst if bst != "planned" else "has run results"
                _add_conflict(
                    "overview_plan_vs_branch",
                    "blocker",
                    "branch",
                    bid,
                    f"Overview Charter still lists '{ms.get('target') or ms.get('horizon')}' as planned, but branch '{br.get('title') or bid}' already {actual_s}",
                    f"首页立项里程碑仍写「{ms.get('target') or ms.get('horizon')}」为计划中，但分支「{br.get('title') or bid}」实际已有结果（{actual_s}）",
                    f"Branch '{bid}' takeaway: {str(br.get('takeaway') or br.get('stop_reason') or 'see branch details')[:140]}",
                    f"分支 {bid} 实测进展：{str(br.get('takeaway') or br.get('stop_reason') or '请点击分支查看最新结果')[:140]}",
                    f"Reconfirm overview charter milestone #{idx + 1} to match branch '{bid}'.",
                    f"请同步更新首页立项里程碑状态并刷新最后确认时间。",
                    related_id=f"milestone:{idx}",
                )
            elif mst == "active" and bst in TERMINAL_BRANCH_STATUSES:
                _add_conflict(
                    "overview_plan_vs_branch",
                    "warn",
                    "branch",
                    bid,
                    f"Overview Charter marks '{ms.get('target') or ms.get('horizon')}' as active, while branch '{br.get('title') or bid}' is already {bst}",
                    f"首页立项里程碑仍标「{ms.get('target') or ms.get('horizon')}」为进行中，但分支「{br.get('title') or bid}」已 {bst}",
                    "Verify whether this milestone is achieved, failed, or superseded.",
                    "请核对最新分支结论并更新首页里程碑状态。",
                    f"Update charter milestone status for branch '{bid}'.",
                    f"更新首页里程碑状态以反映分支 {bid} 的最终结果。",
                    related_id=f"milestone:{idx}",
                )

    # 3c. Overview prose / decision_matrix claiming planned/pending while referenced branch/node already ran
    prose_blocks: list[tuple[str, str]] = []
    for k in ("headline", "summary", "recommended_sequence"):
        if isinstance(ov.get(k), str) and ov[k].strip():
            prose_blocks.append((f"overview.{k}", ov[k]))
    for s_idx, sec in enumerate(_dict_list(ov.get("sections"))):
        for k in ("summary", "callout"):
            if isinstance(sec.get(k), str) and sec[k].strip():
                prose_blocks.append((f"overview.section[{s_idx}]", sec[k]))
        for b_item in _raw_list(sec.get("bullets")):
            if isinstance(b_item, str) and b_item.strip():
                prose_blocks.append((f"overview.section[{s_idx}]", b_item))
    dm = ov.get("decision_matrix") if isinstance(ov.get("decision_matrix"), dict) else None
    if dm:
        for r_idx, row in enumerate(_raw_list(dm.get("rows"))):
            cells = row.get("cells") if isinstance(row, dict) else (row if isinstance(row, list) else [])
            row_txt = " ".join(str(c) for c in _raw_list(cells) if c is not None)
            if isinstance(row, dict) and row.get("desc"):
                row_txt += " " + str(row["desc"])
            if row_txt.strip():
                prose_blocks.append((f"decision_matrix[{r_idx}]", row_txt))

    for src_label, block in prose_blocks:
        for sent in _SENTENCE_SPLIT_RE.split(block):
            sent_s = sent.strip()
            if not sent_s or not _PLANNED_PHRASE_RE.search(sent_s):
                continue
            for br in _match_branch_for_text(sent_s, branches):
                bst = str(br.get("status") or "planned").strip().lower()
                bid = str(br.get("id") or "")
                linked_has_res = any(
                    str((node_by_id.get(str(nid)) or {}).get("status") or "").lower() in ACTIVE_RUN_RESULT_STATUSES
                    for nid in (br.get("node_ids") or [])
                    if str(nid) in node_by_id and not (node_by_id[str(nid)].get("is_baseline"))
                )
                if bst in ("completed", "running", "failed", "stopped", "withdrawn", "abandoned", "invalidated") or linked_has_res:
                    _add_conflict(
                        "overview_text_stale",
                        "blocker",
                        "branch",
                        bid,
                        f"Overview ({src_label}) still describes '{br.get('title') or bid}' as planned/pending, while branch already has status '{bst}'",
                        f"首页文案（{src_label}）仍称「{br.get('title') or bid}」在计划中/待启动，但分支实际已为「{bst}」或已有实验结果",
                        f"Stale excerpt: \"{sent_s[:120]}\"",
                        f"疑似过期描述：「{sent_s[:120]}」——请以分支实测记录为准。",
                        f"Refresh {src_label} and update overview.confirmed_at after reviewing branch '{bid}'.",
                        f"核对分支 {bid} 最新结果后更新首页摘要与确认时间。",
                        related_id=src_label,
                    )

    # 3d. Current champion validity & newer comparable challenger check
    champ = ov.get("current_champion") if isinstance(ov.get("current_champion"), dict) else None
    champ_nid = str(champ.get("node_id") or "").strip() if champ else ""
    champ_bid = str(champ.get("branch_id") or "").strip() if champ else ""
    champ_node = node_by_id.get(champ_nid) if champ_nid else None
    champ_invalid = False
    if champ_node:
        cst = str(champ_node.get("status") or "").strip().lower()
        if is_excluded_node(champ_node) or cst in ("failed", "blocked", "stopped"):
            champ_invalid = True
            _add_conflict(
                "champion_invalid",
                "blocker",
                "node",
                champ_nid,
                f"Overview champion '{champ.get('name') or champ_nid}' points to {cst} run {champ_nid}",
                f"首页推荐方案「{champ.get('name') or champ_nid}」指向已 {cst} 的节点 {champ_nid}",
                str(champ_node.get("graveyard_reason") or champ_node.get("withdrawal_reason") or "Do not treat this run as the valid recommendation."),
                str(champ_node.get("graveyard_reason") or champ_node.get("withdrawal_reason") or "该推荐节点已失效或失败，切勿直接采用。"),
                "Update overview.current_champion to a verified valid run or mark recommendation as pending.",
                "请将首页推荐方案更新为已验证有效节点，或显式标为待重新确认。",
            )
    if champ_bid and champ_bid in branch_by_id:
        cbr = branch_by_id[champ_bid]
        cbst = str(cbr.get("status") or "").strip().lower()
        if cbst in ("failed", "withdrawn", "invalidated", "abandoned"):
            champ_invalid = True
            _add_conflict(
                "champion_invalid",
                "blocker",
                "branch",
                champ_bid,
                f"Overview champion branch '{cbr.get('title') or champ_bid}' is now '{cbst}'",
                f"首页推荐分支「{cbr.get('title') or champ_bid}」当前已为「{cbst}」",
                "Do not rely on the stale overview recommendation without reviewing branch evidence.",
                "该分支已失败/撤回/作废，请勿沿用首页旧推荐。",
                "Revise overview.current_champion.",
                "请修订首页推荐结论并记录新的确认时间。",
            )

    # Check if a newer strictly comparable completed run beats the confirmed champion
    pm = (meta or {}).get("primary_metric") if isinstance((meta or {}).get("primary_metric"), dict) else {}
    higher_is_better = bool(pm.get("higher_is_better", True))
    if champ_node and not champ_invalid:
        c_score, _, _ = extract_primary_metric(champ_node, meta)
        if c_score is not None:
            for nd in nodes:
                nid = str(nd.get("id") or "")
                if not nid or nid == champ_nid or is_excluded_node(nd):
                    continue
                if str(nd.get("status") or "").strip().lower() not in ("completed", "done"):
                    continue
                n_score, n_disp, _ = extract_primary_metric(nd, meta)
                if n_score is None:
                    continue
                is_better = (n_score > c_score + 1e-9) if higher_is_better else (n_score < c_score - 1e-9)
                if not is_better:
                    continue
                pair_cmp = compare_two_nodes(champ_node, nd, comp_map)
                if pair_cmp["comparable"]:
                    nts, _ = _node_timestamp(nd)
                    is_newer = confirmed_ts is None or (nts is not None and nts > confirmed_ts)
                    if is_newer:
                        _add_conflict(
                            "newer_challenger_pending_review",
                            "warn",
                            "node",
                            nid,
                            f"Newer comparable run {nid} ({n_disp}) outperforms confirmed champion {champ_nid}",
                            f"后续同口径新记录 {nid}（{n_disp}）优于已确认推荐 {champ_nid}，待人工核对",
                            "Latest better score is NOT auto-promoted; verify cost, failure modes, and boundaries before replacing the confirmed recommendation.",
                            "系统不会自动把最新更高分设为推荐方案，请核对成本、边界与失败模式后再决定是否更新推荐。",
                            f"Inspect {nid} vs {champ_nid} and update overview.current_champion + confirmed_at if promoted.",
                            f"对比核查 {nid} 与 {champ_nid}，确认后再更新首页推荐与确认时间。",
                            related_id=champ_nid,
                        )

    # 3e. North star drift
    for drift in compute_north_star_drift(state, nodes):
        _add_conflict(
            str(drift.get("kind") or "north_star_drift"),
            "warn",
            "node" if drift.get("field") == "north_star.active_node_id" else "branch",
            str(drift.get("value") or "north_star"),
            str(drift.get("detail") or "North-star focus appears out of date"),
            f"核心焦点（north_star）可能已过期：{drift.get('detail') or ''}",
            "Active research frontier has moved ahead of the top-level north_star pointer.",
            "当前研究前沿已推进，顶部核心问题/活跃节点指针尚未同步更新。",
            "Refresh north_star.p0_question and active_node_id.",
            "同步更新 north_star.p0_question 与 active_node_id。",
        )

    # 3f. Graveyard-contaminated or contradicted beliefs
    for bel in beliefs:
        bel_id = str(bel.get("id") or "")
        bst = str(bel.get("status") or "hypothesis")
        sup = _str_list(bel.get("supporting_nodes"))
        con = _str_list(bel.get("contradicting_nodes"))
        bad_sup = [nid for nid in sup if nid in node_by_id and is_excluded_node(node_by_id[nid])]
        if bad_sup and bst not in ("refuted", "superseded"):
            _add_conflict(
                "belief_cites_excluded",
                "blocker",
                "belief",
                bel_id,
                f"Belief {bel_id} still cites invalidated/withdrawn node(s): {', '.join(bad_sup)}",
                f"研究信念 {bel_id} 仍引用已作废/撤回节点：{', '.join(bad_sup)}",
                str(bel.get("claim") or "")[:160],
                str(bel.get("claim") or "")[:160],
                f"Downgrade or revise belief {bel_id} and remove excluded supporting nodes.",
                f"请降级或修订信念 {bel_id}，移除无效支持证据。",
                related_id=bad_sup[0],
            )
        elif sup and con and bst == "supported":
            _add_conflict(
                "belief_tension",
                "warn",
                "belief",
                bel_id,
                f"Belief {bel_id} is marked 'supported' despite contradicting evidence ({', '.join(con)})",
                f"研究信念 {bel_id} 存在反驳证据（{', '.join(con)}），却仍标为「已支持」",
                str(bel.get("claim") or "")[:160],
                str(bel.get("claim") or "")[:160],
                f"Review contradicting run(s) {', '.join(con)} and update belief status/scope.",
                f"核对反证节点 {', '.join(con)} 并界定结论适用边界或降级信念状态。",
                related_id=con[0],
            )

    # 3g. Branch mixing incomparable active nodes (cohorts / sim vs real / local vs full)
    for br in branches:
        bid = str(br.get("id") or "")
        done_ns = [
            node_by_id[nid]
            for nid in _str_list(br.get("node_ids"))
            if nid in node_by_id
            and not is_excluded_node(node_by_id[nid])
            and str(node_by_id[nid].get("status") or "").lower() in ("completed", "done")
        ]
        if len(done_ns) < 2:
            continue
        cohs = sorted({comp_map[str(n["id"])]["cohort"] for n in done_ns if comp_map.get(str(n["id"]), {}).get("cohort")})
        modes = sorted({
            comp_map[str(n["id"])]["eval_mode"]
            for n in done_ns
            if comp_map.get(str(n["id"]), {}).get("eval_mode") not in (None, "unknown")
        })
        if len(cohs) >= 2:
            _add_conflict(
                "incomparable_branch_mix",
                "warn",
                "branch",
                bid,
                f"Branch '{br.get('title') or bid}' mixes multiple cohorts ({', '.join(cohs[:3])})",
                f"分支「{br.get('title') or bid}」混杂了多个不同评测口径（{', '.join(cohs[:3])}）",
                "Do not compare scores across cohorts directly inside this branch.",
                "不同评测口径分数不可直接宣布胜负，请按口径拆分对比。",
                "Split cohorts into separate branches or compare strictly within one cohort.",
                "按评测口径拆分支或在对比视图中锁定单一有效口径。",
            )
        elif len(modes) >= 2:
            _add_conflict(
                "incomparable_branch_mix",
                "warn",
                "branch",
                bid,
                f"Branch '{br.get('title') or bid}' mixes simulated and real evaluations ({', '.join(modes)})",
                f"分支「{br.get('title') or bid}」混杂了模拟与实际评测（{', '.join(modes)}）",
                "Separate simulated proxy scores from real-environment results.",
                "模拟结果与实际环境结果不可直接划等号或直接判胜负。",
                "Distinguish simulated vs real results explicitly.",
                "明确区分模拟与实际结果，切勿直接跨环境判胜负。",
            )

    # 4. Identify latest recorded run vs confirmed recommendation
    non_planned = [
        nd for nd in nodes
        if isinstance(nd, dict) and nd.get("id") and str(nd.get("status") or "").lower() not in ("planned", "queued")
    ]
    latest_node: dict[str, Any] | None = None
    latest_node_ts: float | None = None
    latest_node_iso: str | None = None
    for nd in non_planned:
        nts, niso = _node_timestamp(nd)
        if nts is not None and (latest_node_ts is None or nts > latest_node_ts):
            latest_node_ts = nts
            latest_node_iso = niso
            latest_node = nd
    if latest_node is None and non_planned:
        latest_node = non_planned[-1]

    latest_run_info: dict[str, Any] | None = None
    if latest_node is not None:
        lid = str(latest_node["id"])
        lst = str(latest_node.get("status") or "").strip().lower()
        _, ldisp, _ = extract_primary_metric(latest_node, meta)
        lcomp = comp_map.get(lid) or {}
        differs = bool(champ_nid and lid != champ_nid) or (not champ_nid and (is_excluded_node(latest_node) or lst in ("failed", "running", "stopped", "blocked")))
        caution_en = ""
        caution_zh = ""
        if is_excluded_node(latest_node):
            caution_en = f"Latest record is {lst} — NOT a valid recommendation."
            caution_zh = f"最新记录已{('作废' if lst == 'invalidated' else '撤回')}，并非推荐方案。"
        elif lst in ("failed", "blocked", "stopped"):
            caution_en = f"Latest record ended as {lst} — do NOT treat latest as recommended."
            caution_zh = f"最新记录状态为「{lst}」，最新一条不是推荐方案。"
        elif lst == "running" or lcomp.get("is_partial"):
            caution_en = "Latest record is still running/partial — wait for completion before promoting."
            caution_zh = "最新记录仍在运行中/为部分结果，不可直接替代已确认推荐。"
        elif champ_nid and lid != champ_nid:
            if champ_node:
                pc = compare_two_nodes(champ_node, latest_node, comp_map)
                if not pc["comparable"]:
                    caution_en = f"Latest record differs from confirmed champion ({champ_nid}) and is NOT directly comparable ({pc['blockers'][0]['en']})."
                    caution_zh = f"最新记录与当前推荐（{champ_nid}）口径不可直接比较（{pc['blockers'][0]['zh']}），请勿默认最新即推荐。"
                else:
                    caution_en = f"Latest record ({lid}) is newer than confirmed champion ({champ_nid}); verify before promoting."
                    caution_zh = f"最新记录（{lid}）晚于当前推荐（{champ_nid}），最新一条未必是推荐方案，需结合成本与边界核对。"
        latest_run_info = {
            "node_id": lid,
            "name": str(latest_node.get("plain_name") or latest_node.get("title") or lid),
            "status": lst,
            "timestamp": latest_node_iso,
            "metric_text": ldisp,
            "cohort": lcomp.get("cohort"),
            "eval_scope": lcomp.get("eval_scope"),
            "eval_mode": lcomp.get("eval_mode"),
            "differs_from_recommended": differs,
            "caution_en": caution_en,
            "caution_zh": caution_zh,
        }

    # 5. Group conflicts by target entity + build in-place branch & overview reconciliation map
    conflict_groups: list[dict[str, Any]] = []
    group_map: dict[tuple[str, str], dict[str, Any]] = {}
    overview_stale_sources: set[str] = set()
    stale_milestone_indices: set[int] = set()

    sev_rank = {"blocker": 2, "warn": 1, "info": 0}
    for c in conflicts:
        tk = str(c.get("target_kind") or "project")
        tid = str(c.get("target_id") or "")
        rid = str(c.get("related_id") or "")
        if c.get("kind") == "overview_text_stale" and rid:
            overview_stale_sources.add(rid)
        if c.get("kind") == "overview_plan_vs_branch" and rid.startswith("milestone:"):
            try:
                stale_milestone_indices.add(int(rid.split(":", 1)[1]))
            except ValueError:
                pass
        gkey = (tk, tid)
        grp = group_map.get(gkey)
        if grp is None:
            if tk == "branch" and tid in branch_by_id:
                ttitle = str(branch_by_id[tid].get("title") or tid)
            elif tk == "node" and tid in node_by_id:
                ttitle = str(node_by_id[tid].get("plain_name") or node_by_id[tid].get("title") or tid)
            else:
                ttitle = tid or str(state.get("project") or "project")
            grp = {
                "group_id": f"{tk}:{tid}",
                "target_kind": tk,
                "target_id": tid,
                "target_title": ttitle,
                "severity": str(c.get("severity") or "warn"),
                "kinds": [],
                "count": 0,
                "historical_sources": [],
                "actual_evidence": [],
                "is_partial_or_local_only": False,
                "summary_en": "",
                "summary_zh": "",
            }
            group_map[gkey] = grp
            conflict_groups.append(grp)
        if sev_rank.get(str(c.get("severity") or "warn"), 0) > sev_rank.get(grp["severity"], 0):
            grp["severity"] = str(c.get("severity") or "warn")
        ck = str(c.get("kind") or "")
        if ck and ck not in grp["kinds"]:
            grp["kinds"].append(ck)
        grp["count"] += 1
        grp["historical_sources"].append({
            "kind": ck,
            "source": rid or tk,
            "severity": str(c.get("severity") or "warn"),
            "title_en": str(c.get("title") or ""),
            "title_zh": str(c.get("zh_title") or c.get("title") or ""),
            "detail_en": str(c.get("detail") or ""),
            "detail_zh": str(c.get("zh_detail") or c.get("detail") or ""),
        })

    branch_conflict_map: dict[str, dict[str, Any]] = {}
    for grp in conflict_groups:
        tk = grp["target_kind"]
        tid = grp["target_id"]
        if tk == "branch" and tid in branch_by_id:
            br = branch_by_id[tid]
            bst = str(br.get("status") or "planned").strip().lower()
            own_runs = [
                node_by_id[nid]
                for nid in _str_list(br.get("node_ids"))
                if nid in node_by_id and not node_by_id[nid].get("is_baseline")
            ]
            ev_list = []
            for nd in own_runs:
                nc = comp_map.get(str(nd["id"])) or {}
                ev_list.append({
                    "node_id": str(nd["id"]),
                    "name": str(nd.get("plain_name") or nd.get("title") or nd["id"]),
                    "status": str(nd.get("status") or ""),
                    "eval_scope": nc.get("eval_scope") or "unknown",
                    "eval_mode": nc.get("eval_mode") or "unknown",
                    "cohort": nc.get("cohort"),
                    "sample_size": nc.get("sample_size"),
                    "display": nc.get("display") or "",
                    "missing_fields": nc.get("missing_fields") or [],
                })
            grp["actual_evidence"] = ev_list
            # Distinguish "partial/local/sim/missing-cohort probe exists" vs "full real route completed"
            is_probe_only = bool(ev_list) and all(
                e["eval_scope"] in ("local", "partial", "unknown")
                or e["eval_mode"] in ("simulated", "unknown")
                or not e["cohort"]
                or e["sample_size"] is None
                or e["status"] in ("running", "paused")
                for e in ev_list
            )
            grp["is_partial_or_local_only"] = is_probe_only
            has_plan_conflict = any(
                k in grp["kinds"] for k in ("branch_status_vs_nodes", "overview_plan_vs_branch", "overview_text_stale")
            )
            run_ids_s = ", ".join(e["node_id"] for e in ev_list[:3])
            if has_plan_conflict and ev_list:
                if is_probe_only:
                    grp["summary_en"] = (
                        f"'{grp['target_title']}' is still labeled '{bst}' (with {grp['count']} stale reference(s)), "
                        f"but already has local/partial/uncalibrated run {run_ids_s} — status pending verification (local probe ≠ full route completion)."
                    )
                    grp["summary_zh"] = (
                        f"「{grp['target_title']}」仍标为「{bst}」（涉及 {grp['count']} 处历史状态不一致），"
                        f"但已有局部/模拟或缺口径试跑记录（{run_ids_s}）——已有记录，分支状态待核（仅局部试过，不等于整条路线完成）。"
                    )
                    badge_en = "Has Probe · Verify Status"
                    badge_zh = "已有试跑 · 状态待核"
                    note_en = f"Recorded as '{bst}', but run(s) {run_ids_s} exist (local/partial/uncalibrated probe ≠ full completion)."
                    note_zh = f"原标「未进行」，但已有记录 {run_ids_s}（局部/模拟或缺口径试跑，不代表整条路线完成），状态待核。"
                else:
                    grp["summary_en"] = (
                        f"'{grp['target_title']}' is still labeled '{bst}' (with {grp['count']} stale reference(s)), "
                        f"but already has run result(s) {run_ids_s} — verify branch status before acting."
                    )
                    grp["summary_zh"] = (
                        f"「{grp['target_title']}」仍标为「{bst}」（涉及 {grp['count']} 处状态不一致），"
                        f"但已有实测记录（{run_ids_s}）——已有记录，分支状态待核。"
                    )
                    badge_en = "Has Runs · Verify Status"
                    badge_zh = "已有记录 · 状态待核"
                    note_en = f"Recorded as '{bst}', but run(s) {run_ids_s} already exist — reconcile branch status."
                    note_zh = f"原标「未进行」，但已有实测记录 {run_ids_s}，分支状态待核。"
                branch_conflict_map[tid] = {
                    "has_status_conflict": True,
                    "recorded_status": bst,
                    "badge_en": badge_en,
                    "badge_zh": badge_zh,
                    "note_en": note_en,
                    "note_zh": note_zh,
                    "is_partial_or_local_only": is_probe_only,
                    "run_ids": [e["node_id"] for e in ev_list],
                    "conflict_count": grp["count"],
                }
            else:
                first_src = grp["historical_sources"][0]
                grp["summary_en"] = first_src["title_en"]
                grp["summary_zh"] = first_src["title_zh"]
        else:
            first_src = grp["historical_sources"][0]
            grp["summary_en"] = first_src["title_en"]
            grp["summary_zh"] = first_src["title_zh"]

    blocker_count = sum(1 for c in conflicts if c.get("severity") == "blocker")
    blocker_group_count = sum(1 for g in conflict_groups if g.get("severity") == "blocker")
    warn_count = sum(1 for c in conflicts if c.get("severity") == "warn")
    if not branches and not nodes and not ov:
        overall_status = "empty"
    elif blocker_count > 0:
        overall_status = "conflict"
    elif is_overview_stale or warn_count > 0:
        overall_status = "needs_review"
    else:
        overall_status = "synced"

    return {
        "status": overall_status,
        "has_overview": bool(ov),
        "overview_confirmed_at": confirmed_iso,
        "latest_evidence_at": latest_ev_iso,
        "is_overview_stale": is_overview_stale,
        "new_evidence_count": len(new_evidence),
        "new_evidence": new_evidence[:12],
        "conflict_count": len(conflicts),
        "conflict_group_count": len(conflict_groups),
        "blocker_count": blocker_count,
        "blocker_group_count": blocker_group_count,
        "warn_count": warn_count,
        "conflicts": conflicts,
        "conflict_groups": conflict_groups,
        "branch_conflict_map": branch_conflict_map,
        "overview_stale_sources": sorted(overview_stale_sources),
        "stale_milestone_indices": sorted(stale_milestone_indices),
        "champion_invalid": champ_invalid,
        "latest_run": latest_run_info,
    }


def compute_handoff_package(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    meta: dict[str, Any] | None,
    comp_map: dict[str, dict[str, Any]],
    freshness: dict[str, Any],
    metric_spec: dict[str, Any],
) -> dict[str, Any]:
    """Assemble zero-fabrication newcomer handoff summary, next actions, and recorder gap feedback."""
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    meta = _as_dict(meta)
    comp_map = _as_dict(comp_map)
    freshness = _as_dict(freshness)
    metric_spec = _as_dict(metric_spec)
    ov = state.get("overview") if isinstance(state.get("overview"), dict) else {}
    charter = ov.get("charter") if isinstance(ov.get("charter"), dict) else {}
    ns = state.get("north_star") if isinstance(state.get("north_star"), dict) else {}
    branches = _dict_list(state.get("branches"))
    beliefs = _dict_list(state.get("beliefs"))
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if isinstance(n, dict) and n.get("id")}

    # 1. Research origin / why started
    mot = charter.get("motivation") if isinstance(charter.get("motivation"), dict) else {}
    origin_text = str(mot.get("headline") or ov.get("summary") or "").strip()
    origin_points = [str(x).strip() for x in (mot.get("points") or []) if isinstance(x, str) and x.strip()]
    if not origin_text:
        root_br = next((b for b in branches if not b.get("parent_id") and (b.get("purpose") or b.get("rationale"))), None)
        if root_br:
            origin_text = str(root_br.get("purpose") or root_br.get("rationale") or "").strip()
    origin_missing = not bool(origin_text or origin_points)

    # 2. Current problem to solve
    current_problem = str(ns.get("p0_question") or ov.get("headline") or "").strip()
    if not current_problem:
        active_p0 = next(
            (b for b in branches if b.get("priority") == "P0" and str(b.get("status") or "") in ("running", "planned")),
            None,
        )
        if active_p0:
            current_problem = str(active_p0.get("purpose") or active_p0.get("title") or "").strip()
    problem_missing = not bool(current_problem)

    # 3. Confirmed conclusion
    champ = ov.get("current_champion") if isinstance(ov.get("current_champion"), dict) else None
    confirmed_conclusion: dict[str, Any] = {
        "present": False,
        "name": "",
        "metric_text": "",
        "node_id": None,
        "branch_id": None,
        "detail": "",
        "scope_note": "",
        "confirmed_at": freshness.get("overview_confirmed_at"),
        "is_stale": bool(freshness.get("is_overview_stale")),
        "is_invalid": bool(freshness.get("champion_invalid")),
    }
    if champ:
        cnid = str(champ.get("node_id") or "").strip() or None
        cbid = str(champ.get("branch_id") or "").strip() or None
        cnode = node_by_id.get(cnid) if cnid else None
        _, ndisp, _ = extract_primary_metric(cnode, meta) if cnode else (None, "", False)
        confirmed_conclusion.update({
            "present": True,
            "name": str(champ.get("name") or (cnode.get("plain_name") if cnode else "") or cnid or ""),
            "metric_text": str(champ.get("metric") or ndisp or ""),
            "node_id": cnid,
            "branch_id": cbid,
            "detail": str(champ.get("detail") or "").strip(),
            "scope_note": str(champ.get("scope_note") or champ.get("caveat") or "").strip(),
            "confirmed_at": str(champ.get("confirmed_at") or freshness.get("overview_confirmed_at") or "").strip() or None,
        })

    # 4. Next actions (never fabricate commands, materials, or gates!)
    handoff_entries = ov.get("engineering_handoff") if isinstance(ov.get("engineering_handoff"), list) else []
    global_repro = [
        {
            "label": str(item.get("label") or "Entry"),
            "value": str(item.get("value") or item.get("copy_value") or "").strip(),
            "copy_value": str(item.get("copy_value") or item.get("value") or "").strip(),
            "note": str(item.get("note") or "").strip(),
        }
        for item in handoff_entries
        if isinstance(item, dict) and (item.get("value") or item.get("copy_value"))
    ]

    next_actions: list[dict[str, Any]] = []
    seen_action_branches: set[str] = set()

    # 4a. Explicit overview.next_actions if provided
    for raw_act in (ov.get("next_actions") if isinstance(ov.get("next_actions"), list) else []):
        if not isinstance(raw_act, dict):
            continue
        title = str(raw_act.get("action") or raw_act.get("title") or "").strip()
        if not title:
            continue
        bid = str(raw_act.get("branch_id") or "").strip() or None
        if bid:
            seen_action_branches.add(bid)
        br = branch_by_id.get(bid) if bid else None
        raw_mats = raw_act.get("required_materials") if isinstance(raw_act.get("required_materials"), list) else (br.get("required_materials") if isinstance(br, dict) and isinstance(br.get("required_materials"), list) else [])
        mats = [str(x).strip() for x in raw_mats if isinstance(x, str) and x.strip()]
        repro_list: list[str] = []
        for rv in (raw_act.get("repro_entrypoint"), br.get("repro_entrypoint") if br else None):
            if isinstance(rv, str) and rv.strip() and rv.strip() not in repro_list:
                repro_list.append(rv.strip())
        if br:
            br_nodes = [node_by_id[nid] for nid in _str_list(br.get("node_ids")) if nid in node_by_id]
            ctrl_ids = {str(nd.get("control_id")).strip() for nd in br_nodes if nd.get("control_id")}
            own_nodes = [nd for nd in br_nodes if not nd.get("is_baseline") and str(nd.get("id")) not in ctrl_ids]
            cmd_nodes = own_nodes if own_nodes else ([] if repro_list else br_nodes)
            for nd in cmd_nodes:
                if nd.get("command") and str(nd["command"]).strip() not in repro_list:
                    repro_list.append(str(nd["command"]).strip())
        cont = str(raw_act.get("continue_criteria") or (br.get("continue_criteria") if br else "") or (br.get("decision_gate") if br else "") or "").strip()
        stop = str(raw_act.get("stop_criteria") or (br.get("stop_criteria") if br else "") or ((br.get("step_plan") or {}).get("stop_loss_gate") if isinstance(br, dict) and isinstance(br.get("step_plan"), dict) else "") or "").strip()
        rat = str(raw_act.get("rationale") or (br.get("purpose") or br.get("rationale") if br else "") or "").strip()
        ev_refs = [str(x).strip() for x in _raw_list(raw_act.get("evidence_nodes")) if isinstance(x, str) and x.strip()]
        miss = []
        if not rat:
            miss.append("rationale")
        if not mats:
            miss.append("required_materials")
        if not repro_list:
            miss.append("repro_entrypoint")
        if not cont:
            miss.append("continue_criteria")
        if not stop:
            miss.append("stop_criteria")
        next_actions.append({
            "title": title,
            "branch_id": bid,
            "status": str(raw_act.get("status") or (br.get("status") if br else "planned")),
            "priority": str(raw_act.get("priority") or (br.get("priority") if br else "P0")),
            "rationale": rat,
            "evidence_refs": ev_refs,
            "required_materials": mats,
            "repro_entrypoints": repro_list,
            "continue_criteria": cont,
            "stop_criteria": stop,
            "missing_fields": miss,
        })

    # 4b. Active / planned / paused branches (ordered by running -> planned -> paused, then P0 -> P1 -> normal)
    st_rank = {"running": 0, "planned": 1, "paused": 2}
    pri_rank = {"P0": 0, "P1": 1, "normal": 2, "low": 3}
    cand_branches = [
        b for b in branches
        if str(b.get("status") or "planned").lower() in ("running", "planned", "paused")
        and b.get("hygiene_status") != "parked_intentional"
        and str(b.get("id") or "") not in seen_action_branches
    ]
    cand_branches.sort(key=lambda b: (
        st_rank.get(str(b.get("status") or "planned").lower(), 9),
        pri_rank.get(str(b.get("priority") or "normal"), 9),
    ))
    for br in cand_branches[:4]:
        bid = str(br.get("id") or "")
        sp = br.get("step_plan") if isinstance(br.get("step_plan"), dict) else {}
        rat = str(br.get("purpose") or br.get("hypothesis") or br.get("rationale") or "").strip()
        mats = [str(x).strip() for x in _raw_list(br.get("required_materials")) if isinstance(x, str) and x.strip()]
        repro_list = []
        if isinstance(br.get("repro_entrypoint"), str) and br["repro_entrypoint"].strip():
            repro_list.append(br["repro_entrypoint"].strip())
        ev_refs: list[str] = []
        if br.get("parent_id"):
            ev_refs.append(f"branch:{br['parent_id']}")
        br_nodes = [node_by_id[nid] for nid in _str_list(br.get("node_ids")) if nid in node_by_id]
        ctrl_ids = {str(nd.get("control_id")).strip() for nd in br_nodes if nd.get("control_id")}
        own_node_ids = {str(nd.get("id")) for nd in br_nodes if not nd.get("is_baseline") and str(nd.get("id")) not in ctrl_ids}
        allow_ctrl_cmd = not own_node_ids and not repro_list
        for nid in _str_list(br.get("node_ids")):
            nd = node_by_id.get(nid)
            if not nd:
                continue
            ev_refs.append(str(nid))
            if (str(nid) in own_node_ids or allow_ctrl_cmd) and nd.get("command") and str(nd["command"]).strip() not in repro_list:
                repro_list.append(str(nd["command"]).strip())
            if not mats and (str(nid) in own_node_ids or not own_node_ids) and isinstance(nd.get("artifacts"), list):
                for art in nd["artifacts"][:2]:
                    ap = art if isinstance(art, str) else (art.get("label") or art.get("path") if isinstance(art, dict) else "")
                    if ap and str(ap).strip() not in mats:
                        mats.append(str(ap).strip())
        cont = str(br.get("continue_criteria") or br.get("decision_gate") or sp.get("full_step") or "").strip()
        stop = str(br.get("stop_criteria") or sp.get("stop_loss_gate") or "").strip()
        if not stop and sp.get("rollback_anchor"):
            stop = f"Rollback -> {sp['rollback_anchor']}"
        miss = []
        if not rat:
            miss.append("rationale")
        if not mats:
            miss.append("required_materials")
        if not repro_list:
            miss.append("repro_entrypoint")
        if not cont:
            miss.append("continue_criteria")
        if not stop:
            miss.append("stop_criteria")
        next_actions.append({
            "title": str(br.get("title") or bid),
            "branch_id": bid,
            "status": str(br.get("status") or "planned"),
            "priority": str(br.get("priority") or "normal"),
            "rationale": rat,
            "evidence_refs": ev_refs[:5],
            "required_materials": mats,
            "repro_entrypoints": repro_list,
            "continue_criteria": cont,
            "stop_criteria": stop,
            "missing_fields": miss,
        })

    # 5. Missing information gaps & actionable recorder feedback
    missing_gaps: list[dict[str, Any]] = []

    def _add_gap(
        category: str,
        severity: str,
        target_kind: str,
        target_id: str,
        field_path: str,
        reader_note: str,
        zh_reader_note: str,
        recorder_hint: str,
        zh_recorder_hint: str,
    ) -> None:
        missing_gaps.append({
            "category": category,
            "severity": severity,
            "target_kind": target_kind,
            "target_id": target_id,
            "field_path": field_path,
            "reader_note": reader_note,
            "zh_reader_note": zh_reader_note,
            "recorder_hint": recorder_hint,
            "zh_recorder_hint": zh_recorder_hint,
        })

    if origin_missing:
        _add_gap(
            "origin",
            "warn",
            "project",
            str(state.get("project") or "project"),
            "overview.charter.motivation",
            "Research origin / motivation is not recorded yet; do not guess why this project started.",
            "尚未登记立项动机与研究起因，请勿自行猜测项目背景。",
            "Fill overview.charter.motivation (headline + pain points) so newcomers understand why the work began.",
            "补录 overview.charter.motivation（立项动机与痛点），让接手者一眼看清研究为何启动。",
        )

    if problem_missing:
        _add_gap(
            "problem",
            "warn",
            "project",
            str(state.get("project") or "project"),
            "north_star.p0_question",
            "Current core problem (P0 question) is not specified.",
            "尚未明确当前要解决的核心问题（P0 问题）。",
            "Set north_star.p0_question to the active decision question.",
            "补录 north_star.p0_question，写清当前最核心的待解问题。",
        )

    if ov and not freshness.get("overview_confirmed_at"):
        _add_gap(
            "freshness",
            "warn",
            "project",
            str(state.get("project") or "project"),
            "overview.confirmed_at",
            "Overview has no last-confirmed timestamp; verify summary claims against individual branch timestamps.",
            "首页摘要缺少最后确认时间，阅读结论时请结合分支实测时间戳逐条核对。",
            "Record overview.confirmed_at (ISO timestamp) whenever confirming conclusions or champion recommendations.",
            "每次确认首页结论或推荐方案时，请同步写入 overview.confirmed_at（ISO 时间戳）。",
        )

    if metric_spec.get("missing_fields") and nodes:
        mf_s = ", ".join(metric_spec["missing_fields"])
        _add_gap(
            "metric_spec",
            "warn",
            "project",
            "primary_metric",
            "project.json:primary_metric",
            f"Primary metric metadata is incomplete (missing: {mf_s}); check branch details before interpreting scores.",
            f"主指标说明不完整（缺少：{mf_s}），解读分数前请先核对口径。",
            f"Complete primary_metric.{mf_s} (description, unit, higher_is_better, denominator_label) in project.json.",
            f"请在 project.json 的 primary_metric 中补齐 {mf_s}（含义、单位、优劣方向、分母说明）。",
        )

    # Scored active runs missing comparability fields
    incomp_nodes = [
        cid for cid, c in comp_map.items()
        if c.get("has_score") and not c.get("is_excluded") and c.get("missing_fields")
    ]
    if incomp_nodes:
        sample_details = []
        for nid in incomp_nodes[:4]:
            miss = "/".join(comp_map[nid]["missing_fields"][:3])
            sample_details.append(f"{nid}({miss})")
        _add_gap(
            "comparability",
            "blocker" if any(comp_map[nid]["completeness"] == "missing" for nid in incomp_nodes) else "warn",
            "node",
            incomp_nodes[0],
            "nodes[].{cohort,sample_size,eval_scope,eval_mode,eval_method,budget}",
            f"{len(incomp_nodes)} scored run(s) lack full comparability metadata ({', '.join(sample_details)}); do not declare winners across unspecified protocols.",
            f"有 {len(incomp_nodes)} 条已出分记录缺少完整可比口径（{', '.join(sample_details)}），缺口径记录不能直接宣布胜负。",
            "When logging runs, always record cohort, sample_size/denominator, eval_scope (full/local), eval_mode (real/simulated), eval_method, and budget.",
            "下次录入实验节点时，请一并填写 cohort（评测口径）、sample_size/分母、eval_scope（整体/局部）、eval_mode（实际/模拟）、eval_method 与 budget。",
        )

    # Active/planned next actions missing repro or stop/continue criteria or materials
    for act in next_actions[:3]:
        act_miss = act.get("missing_fields") or []
        if not act_miss:
            continue
        bid = act.get("branch_id") or act.get("title")
        if any(k in act_miss for k in ("repro_entrypoint", "continue_criteria", "stop_criteria", "required_materials")):
            miss_en = ", ".join(act_miss)
            zh_map = {
                "rationale": "依据",
                "required_materials": "所需材料",
                "repro_entrypoint": "复现入口",
                "continue_criteria": "继续条件",
                "stop_criteria": "停止条件",
            }
            miss_zh = "、".join(zh_map.get(m, m) for m in act_miss)
            _add_gap(
                "handoff_action",
                "warn",
                "branch" if act.get("branch_id") else "project",
                str(bid),
                f"branches[{bid}].{{required_materials,repro_entrypoint,continue_criteria,stop_criteria}}",
                f"Next step '{act['title']}' is missing: {miss_en}. Do not invent commands or thresholds.",
                f"下一步「{act['title']}」缺少：{miss_zh}。请勿自行假造命令或判定阈值。",
                f"Fill {miss_en} on branch '{bid}' (via branch update or linked node command/artifacts).",
                f"请在分支 {bid} 中补录 {miss_zh}（可在分支字段或关联节点 command/artifacts 中登记）。",
            )

    # Failed/stopped/withdrawn/invalidated branches or nodes missing explicit reason
    unexplained_neg: list[tuple[str, str, str]] = []
    for br in branches:
        bst = str(br.get("status") or "").lower()
        if bst in ("failed", "stopped", "withdrawn", "invalidated", "abandoned"):
            has_reason = bool(
                br.get("stop_reason") or br.get("withdrawal_reason") or br.get("takeaway") or br.get("findings")
            )
            if not has_reason:
                unexplained_neg.append(("branch", str(br.get("id") or ""), bst))
    for nd in nodes:
        nst = str(nd.get("status") or "").lower()
        if nst in ("failed", "stopped", "withdrawn", "invalidated") or nd.get("is_graveyard"):
            has_reason = bool(
                nd.get("graveyard_reason") or nd.get("withdrawal_reason") or nd.get("stop_reason")
                or nd.get("failure_modes") or nd.get("notes") or (isinstance(nd.get("old_vs_truth"), dict) and nd["old_vs_truth"].get("truth"))
            )
            if not has_reason:
                unexplained_neg.append(("node", str(nd.get("id") or ""), nst))
    if unexplained_neg:
        tk, tid, tst = unexplained_neg[0]
        sample_s = ", ".join(f"{x[1]}({x[2]})" for x in unexplained_neg[:4])
        _add_gap(
            "negative_reason",
            "warn",
            tk,
            tid,
            "stop_reason / withdrawal_reason / graveyard_reason",
            f"{len(unexplained_neg)} failed/stopped/withdrawn/invalidated item(s) have no recorded reason: {sample_s}.",
            f"有 {len(unexplained_neg)} 条失败/停止/撤回/作废记录未写明原因：{sample_s}。",
            "Record stop_reason, withdrawal_reason, or graveyard_reason so future engineers do not repeat dead ends.",
            "请为失败/停止/撤回/作废的分支或节点补写原因（stop_reason / withdrawal_reason / graveyard_reason），避免后人踩坑。",
        )

    # Non-baseline scored runs with no explicit parent and no control_id
    orphan_scored = [
        str(n.get("id"))
        for n in nodes
        if isinstance(n, dict)
        and n.get("id")
        and not n.get("is_baseline")
        and not is_excluded_node(n)
        and not (n.get("parents") or [])
        and not str(n.get("control_id") or "").strip()
        and (comp_map.get(str(n["id"]), {}).get("has_score"))
    ]
    if len(orphan_scored) >= 1 and len(nodes) >= 2:
        _add_gap(
            "causality",
            "info",
            "node",
            orphan_scored[0],
            "nodes[].{parents,control_id}",
            f"Run(s) {', '.join(orphan_scored[:4])} declare neither parent run nor paired control; do not infer causality from order.",
            f"节点 {', '.join(orphan_scored[:4])} 未声明上游父节点或配对对照，请勿按先后顺序推测因果关系。",
            "Set explicit parents and control_id on experimental runs to preserve causal lineage and valid baselines.",
            "录入实验时请显式填写 parents（上游来源）与 control_id（对照基线），不要依赖记录顺序。",
        )

    # Build copyable recorder feedback text (EN & ZH)
    if missing_gaps:
        en_lines = [f"[LabTree Recorder Feedback · {state.get('project') or 'project'}]"]
        zh_lines = [f"【LabTree 给记录者的补录反馈 · {state.get('project') or 'project'}】"]
        for i, g in enumerate(missing_gaps, 1):
            en_lines.append(f"{i}. [{g['category']}] {g['recorder_hint']} ({g['field_path']})")
            zh_lines.append(f"{i}. [{g['category']}] {g['zh_recorder_hint']}（字段：{g['field_path']}）")
        recorder_feedback_en = "\n".join(en_lines)
        recorder_feedback_zh = "\n".join(zh_lines)
    else:
        recorder_feedback_en = f"[LabTree Recorder Feedback · {state.get('project') or 'project'}]\nAll key handoff & comparability fields are present."
        recorder_feedback_zh = f"【LabTree 给记录者的补录反馈 · {state.get('project') or 'project'}】\n关键接手信息与可比口径字段均已齐备。"

    return {
        "research_origin": {
            "text": origin_text,
            "points": origin_points[:4],
            "missing": origin_missing,
        },
        "current_problem": {
            "text": current_problem,
            "missing": problem_missing,
        },
        "confirmed_conclusion": confirmed_conclusion,
        "recommended_sequence": str(ov.get("recommended_sequence") or "").strip(),
        "next_actions": next_actions,
        "global_repro_entrypoints": global_repro,
        "missing_gaps": missing_gaps,
        "missing_gap_count": len(missing_gaps),
        "recorder_feedback": recorder_feedback_en,
        "zh_recorder_feedback": recorder_feedback_zh,
    }


def compute_handoff_audit(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute complete canonical freshness, comparability, and handoff bundle."""
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    meta = _as_dict(meta)
    metric_spec = compute_metric_spec(meta, state)
    comp_map = compute_node_comparability_map(state, nodes, meta)
    freshness = compute_freshness_and_conflicts(state, nodes, meta, comp_map)
    handoff = compute_handoff_package(state, nodes, meta, comp_map, freshness, metric_spec)
    return {
        "metric_spec": metric_spec,
        "comparability": comp_map,
        "freshness": freshness,
        "handoff": handoff,
    }
