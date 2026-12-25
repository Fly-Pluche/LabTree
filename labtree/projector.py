"""Project persisted state and live observations into the public payload."""
from __future__ import annotations

import copy
import math
from collections import Counter
import time
from pathlib import Path
from typing import Any

from .handoff_audit import compare_two_nodes, is_excluded_node
from .memory import compute_diagnostics
from .memory_diagnostics import is_session_stale
from .redact import redact_inplace
from .schema import NODE_STATUSES, SCHEMA_VERSION, comparison_metadata, norm_path_key, now_iso, parse_iso_ts


def _default_outcome_badge(node: dict[str, Any]) -> dict[str, str]:
    status = str(node.get("status") or "").strip()
    if node.get("is_graveyard") or status == "invalidated":
        return {"text": "Invalidated", "tone": "invalidated"}
    if status == "withdrawn":
        return {"text": "Withdrawn", "tone": "invalidated"}
    mapping = {
        "running": ("Running", "running"),
        "completed": ("Completed", "done"),
        "done": ("Done", "done"),
        "stopped": ("Stopped", "paused"),
        "blocked": ("Blocked", "blocked"),
        "failed": ("Failed", "blocked"),
        "paused": ("Paused", "paused"),
        "queued": ("Queued", "queued"),
        "planned": ("Planned", "muted"),
    }
    text, tone = mapping.get(status, (status or "Unknown", "muted"))
    return {"text": text, "tone": tone}


def _extract_primary_metric(
    node: dict[str, Any],
    pm: dict[str, Any],
) -> tuple[float | None, str, bool]:
    """Return (numeric_value, display_text, is_percent_like) for a node's primary metric."""
    metrics = node.get("metrics") if isinstance(node.get("metrics"), dict) else {}
    kind = str(pm.get("kind") or ("scalar" if pm.get("key") and not pm.get("denominator_key") else "ratio")).strip().lower()
    unit = str(pm.get("unit") or "").strip()
    fmt = str(pm.get("format") or "").strip().lower()

    if kind == "scalar":
        key = str(pm.get("key") or pm.get("numerator_key") or "score")
        val = metrics.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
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
    if (
        isinstance(num, (int, float)) and not isinstance(num, bool)
        and isinstance(den, (int, float)) and not isinstance(den, bool)
        and den > 0
    ):
        denom_eff = comp if isinstance(comp, (int, float)) and not isinstance(comp, bool) and 0 < comp < den else den
        pct = (float(num) / float(denom_eff)) * 100.0
        n_s = str(int(num)) if float(num).is_integer() else f"{float(num):.4g}"
        d_s = str(int(denom_eff)) if float(denom_eff).is_integer() else f"{float(denom_eff):.4g}"
        prog = f" [{int(comp)}/{int(den)}]" if isinstance(comp, (int, float)) and not isinstance(comp, bool) and comp < den else ""
        return pct, f"{n_s}/{d_s} ({pct:.1f}%){prog}", True
    if isinstance(num, (int, float)) and not isinstance(num, bool):
        fval = float(num)
        s = str(int(fval)) if fval.is_integer() else f"{fval:.4g}"
        disp = f"{s}{unit}" if unit and not s.endswith(unit) else s
        return fval, disp, False
    return None, str(node.get("status") or "-"), False


def _synthesize_branch_table(
    branch: dict[str, Any],
    node_by_id: dict[str, dict[str, Any]],
    meta: dict[str, Any],
    comp_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Zero-token deterministic comparison_table projected from a branch's linked nodes."""
    vk = str(branch.get("view_kind") or "summary").strip()
    if vk not in ("", "summary", "comparison_table"):
        return None
    existing = branch.get("comparison_table")
    if isinstance(existing, dict) and existing.get("rows"):
        return None

    linked = [
        node_by_id[str(nid)]
        for nid in (branch.get("node_ids") or [])
        if str(nid) in node_by_id
        and not is_excluded_node(node_by_id[str(nid)])
    ]
    milestones = [n for n in linked if n.get("tier") != "raw"]
    if sum(bool(n.get("metrics")) for n in milestones) >= 2:
        linked = milestones
    if len(linked) < 2:
        return None

    pm = meta.get("primary_metric") if isinstance(meta.get("primary_metric"), dict) else {}
    pm_label = str(pm.get("label") or pm.get("key") or "Score").strip()
    higher_is_better = bool(pm.get("higher_is_better", True))
    prim_keys = {
        str(pm.get("key") or ""),
        str(pm.get("numerator_key") or "passed"),
        str(pm.get("denominator_key") or "total"),
        str(pm.get("completed_key") or "completed"),
    }

    scored: list[tuple[dict[str, Any], float | None, str, bool]] = [
        (nd, *_extract_primary_metric(nd, pm)) for nd in linked
    ]
    if not any(val is not None for _, val, _, _ in scored):
        return None

    # Resolve up to 3 secondary metric columns (configured first, else up to 2 shared numeric keys).
    sec_specs: list[tuple[str, str, str, str, int | None]] = []
    for sm in (meta.get("secondary_metrics") or []):
        if not isinstance(sm, dict) or not sm.get("key"):
            continue
        k = str(sm["key"])
        if any(isinstance((nd.get("metrics") or {}).get(k), (int, float)) for nd in linked):
            sec_specs.append((
                k,
                str(sm.get("label") or k),
                str(sm.get("prefix") or ""),
                str(sm.get("suffix") or ""),
                sm.get("decimals") if isinstance(sm.get("decimals"), int) else None,
            ))
        if len(sec_specs) >= 3:
            break
    if not sec_specs:
        key_counts: dict[str, int] = {}
        for nd in linked:
            m = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
            for k, v in m.items():
                if k in prim_keys or isinstance(v, bool) or not isinstance(v, (int, float)):
                    continue
                key_counts[k] = key_counts.get(k, 0) + 1
        for k, _ in sorted(key_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:2]:
            pref = "$" if k.endswith("_usd") or "usd" in k.lower() else ""
            sec_specs.append((k, k, pref, "", None))

    # Pick explicit reference row ONLY (is_baseline or most-referenced control_id).
    # Never fabricate row 0 as baseline purely from array order!
    ref_idx = next((i for i, (nd, v, _, _) in enumerate(scored) if nd.get("is_baseline") and v is not None), None)
    if ref_idx is None:
        id_to_idx = {str(nd.get("id")): i for i, (nd, v, _, _) in enumerate(scored) if v is not None}
        ctrl_counts: dict[str, int] = {}
        for nd, _, _, _ in scored:
            cid = str(nd.get("control_id") or "").strip()
            if cid and cid in id_to_idx:
                ctrl_counts[cid] = ctrl_counts.get(cid, 0) + 1
        if ctrl_counts:
            top_cid = max(ctrl_counts.items(), key=lambda kv: kv[1])[0]
            ref_idx = id_to_idx[top_cid]
    ref_node = scored[ref_idx][0] if ref_idx is not None else None
    ref_val = scored[ref_idx][1] if ref_idx is not None else None

    # Check whether scored runs share a comparable protocol before declaring a winner.
    # Strictly forbid in-flight/partial runs from claiming win/loss deltas or highlights.
    comp_lookup = comp_map if isinstance(comp_map, dict) else {}
    incomp_pairs = False
    comparable_anchor = ref_node or next((nd for nd, v, _, _ in scored if v is not None), None)
    if comparable_anchor is not None and comp_lookup:
        for nd, v, _, _ in scored:
            if v is None or nd is comparable_anchor:
                continue
            cmp_res = compare_two_nodes(comparable_anchor, nd, comp_lookup, allow_in_flight_delta=False)
            if not cmp_res["comparable"]:
                incomp_pairs = True
                break

    # Highlight best completed/done row ONLY when runs are comparable (no false winners!),
    # and never highlight the baseline row itself on a branch whose own runs haven't beat it.
    best_idx: int | None = None
    best_val: float | None = None
    if not incomp_pairs:
        for only_done in (True, False):
            for i, (nd, v, _, _) in enumerate(scored):
                if v is None:
                    continue
                if only_done and str(nd.get("status") or "") not in ("completed", "done"):
                    continue
                if best_val is None or (v > best_val if higher_is_better else v < best_val):
                    best_val = v
                    best_idx = i
            if best_idx is not None:
                break
        if ref_idx is not None and best_idx == ref_idx and len(scored) > 1:
            best_idx = None

    columns = ["Run", pm_label, *[lbl for _, lbl, _, _, _ in sec_specs], "Δ", "Status"]
    delta_col = len(columns) - 2
    rows: list[dict[str, Any]] = []
    incomp_reasons: list[str] = []
    for i, (nd, v, disp, is_pct) in enumerate(scored):
        label = str(nd.get("short_label") or nd.get("plain_name") or nd.get("id") or "")
        if str(nd.get("id") or "") and str(nd.get("id")) not in label:
            label = f"{nd['id']} · {label}"
        sec_cells: list[str] = []
        m = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
        for k, _lbl, pref, suff, dec in sec_specs:
            sv = m.get(k)
            if isinstance(sv, (int, float)) and not isinstance(sv, bool):
                if dec is not None:
                    fs = f"{float(sv):.{dec}f}"
                elif float(sv).is_integer():
                    fs = str(int(sv))
                else:
                    fs = f"{float(sv):.4g}"
                sec_cells.append(f"{pref}{fs}{suff}")
            else:
                sec_cells.append("—")
        row_tone: str | None = None
        if v is None:
            delta_s = "—"
        elif i == ref_idx:
            delta_s = "Base"
        elif ref_node is None or ref_val is None:
            # Check individual paired control if present in this table
            cid = str(nd.get("control_id") or "").strip()
            ctrl_nd = node_by_id.get(cid) if cid else None
            ctrl_v = _extract_primary_metric(ctrl_nd, pm)[0] if ctrl_nd else None
            if ctrl_nd is not None and ctrl_v is not None:
                pair_res = compare_two_nodes(ctrl_nd, nd, comp_lookup, allow_in_flight_delta=False) if comp_lookup else {"comparable": True, "blockers": []}
                if pair_res["comparable"]:
                    diff = v - ctrl_v
                    unit_s = "pp" if is_pct else str(pm.get("unit") or "")
                    delta_s = f"{diff:+.1f}{unit_s}" if is_pct else f"{diff:+.4g}{unit_s}"
                    row_tone = "zero" if abs(diff) < 1e-6 else ("pos" if (diff > 0 if higher_is_better else diff < 0) else "neg")
                else:
                    nd_comp = comp_lookup.get(str(nd.get("id") or "")) or {}
                    if nd_comp.get("is_partial"):
                        ss = nd_comp.get("sample_size")
                        delta_s = f"In-flight (n={ss})" if ss is not None else "In-flight"
                    else:
                        delta_s = "Incomp."
                    row_tone = "warn"
                    if pair_res["blockers"]:
                        incomp_reasons.append(pair_res["blockers"][0]["en"])
            else:
                delta_s = "No ref"
                row_tone = "zero"
        else:
            pair_res = compare_two_nodes(ref_node, nd, comp_lookup, allow_in_flight_delta=False) if comp_lookup else {"comparable": True, "blockers": []}
            if pair_res["comparable"]:
                diff = v - ref_val
                unit_s = "pp" if is_pct else str(pm.get("unit") or "")
                delta_s = f"{diff:+.1f}{unit_s}" if is_pct else f"{diff:+.4g}{unit_s}"
                row_tone = "zero" if abs(diff) < 1e-6 else ("pos" if (diff > 0 if higher_is_better else diff < 0) else "neg")
            else:
                nd_comp = comp_lookup.get(str(nd.get("id") or "")) or {}
                if nd_comp.get("is_partial"):
                    ss = nd_comp.get("sample_size")
                    delta_s = f"In-flight (n={ss})" if ss is not None else "In-flight"
                else:
                    delta_s = "Incomp."
                row_tone = "warn"
                if pair_res["blockers"]:
                    incomp_reasons.append(pair_res["blockers"][0]["en"])
        st_s = str(nd.get("status") or "")
        row_rec: dict[str, Any] = {
            "cells": [label[:42], disp, *sec_cells, delta_s, st_s],
            "highlight": i == best_idx,
            "node_id": nd.get("id"),
        }
        if row_tone:
            row_rec["tone"] = row_tone
        rows.append(row_rec)

    stats_note = ""
    if incomp_pairs:
        first_reason = incomp_reasons[0] if incomp_reasons else "Mixed or missing evaluation protocol"
        stats_note = f"⚠ Winner highlight suppressed: {first_reason}"
    elif ref_node is None:
        stats_note = "ℹ No baseline or paired control_id declared; chronological order is not used as baseline."

    tbl_out: dict[str, Any] = {
        "title": "Auto-Derived Run Comparison" if len(rows) <= 12 else f"Auto-Derived Run Comparison ({len(rows)} runs — consider curating <=12)",
        "auto_derived": True,
        "columns": columns,
        "rows": rows,
        "delta_col": delta_col,
        "card_rows": min(6, len(rows)),
    }
    if stats_note:
        tbl_out["stats_note"] = stats_note
    return tbl_out


class PayloadProjector:
    def _compute_sessions_status(
        self, raw_sessions: list[Any], *, now_ts: float | None = None,
    ) -> list[dict[str, Any]]:
        if now_ts is None:
            now_ts = time.time()
        return [
            {**copy.deepcopy(session), "is_stale": is_session_stale(session, now_ts)}
            for session in raw_sessions if isinstance(session, dict)
        ]

    def _merge(
        self,
        state: dict[str, Any],
        live: dict[str, Any] | None,
        *,
        static_mode: bool = False,
        refresh_error: str | None = None,
        recent_events: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        meta = self.adapter.get_meta()
        nodes = copy.deepcopy(state.get("nodes") or [])
        stages = copy.deepcopy(state.get("stages") or [])
        branches = copy.deepcopy(state.get("branches") or [])
        north_star = copy.deepcopy(state.get("north_star") or {})
        ignored_ghosts = {norm_path_key(x) for x in (state.get("ignored_ghosts") or []) if isinstance(x, str)}

        live_copy = copy.deepcopy(live) if isinstance(live, dict) else None
        if live_copy is not None:
            redact_inplace(live_copy)
        node_updates = (live_copy or {}).get("node_updates") or {}
        if not isinstance(node_updates, dict):
            node_updates = {}

        registered_keys: set[str] = set()
        registered_node_ids: set[str] = set()
        for n in nodes:
            nid = str(n.get("id") or "")
            if nid:
                registered_node_ids.add(nid)
                registered_keys.add(nid)
            rem = n.get("remote") or {}
            if isinstance(rem, dict):
                for rk in ("queue_dir", "path", "remote_key"):
                    val = norm_path_key(rem.get(rk))
                    if val:
                        registered_keys.add(val)
                        registered_keys.add(Path(val).name)

        registered_branch_ids = {
            str(b.get("id"))
            for b in branches
            if isinstance(b, dict) and b.get("id")
        }

        active_stages = [s.get("id") for s in stages if not s.get("collapsed_by_default")]
        first_active_stage = active_stages[0] if active_stages else None

        merged_nodes: list[dict[str, Any]] = []
        orphan_nodes: list[dict[str, Any]] = []

        for node in nodes:
            nid = str(node.get("id") or "")
            rem = node.get("remote") if isinstance(node.get("remote"), dict) else {}
            rkey = str(rem.get("remote_key") or "")
            upd = node_updates.get(nid) or (node_updates.get(rkey) if rkey else None)

            if isinstance(upd, dict):
                if not (node.get("fact_sealed") and node.get("status") in ("completed", "done")):
                    base_metrics = node.get("metrics") if isinstance(node.get("metrics"), dict) else {}
                    upd_metrics = upd.get("metrics") if isinstance(upd.get("metrics"), dict) else {}
                    node["metrics"] = {**base_metrics, **{k: v for k, v in upd_metrics.items() if v is not None}}
                    # Keep explicit local experiment definitions. Live summaries may
                    # fill missing context, never redefine the project baseline.
                    for key, value in comparison_metadata(upd).items():
                        if node.get(key) in (None, ""):
                            node[key] = value
                    if not node.get("config_diff") and isinstance(upd.get("config_diff"), str):
                        node["config_diff"] = upd["config_diff"]
                    if not node.get("params") and not node.get("hyperparams") and isinstance(upd.get("params"), dict):
                        node["params"] = copy.deepcopy(upd["params"])
                        node["hyperparams"] = copy.deepcopy(upd["params"])

                if upd.get("live_detail") is not None:
                    node["live_detail"] = upd["live_detail"]
                if upd.get("remote_updated_at"):
                    node["remote_updated_at"] = upd["remote_updated_at"]
                if upd.get("status"):
                    node["remote_status"] = upd["status"]

                # Remote status overrides local status ONLY when not graveyard AND
                # remote_updated_at is valid AND (local_status_updated_at is None or remote > local).
                # Never compare local_status_updated_at against live_fetched_at.
                is_grave = bool(node.get("is_graveyard"))
                local_ts = parse_iso_ts(node.get("local_status_updated_at"))
                remote_ts = parse_iso_ts(upd.get("remote_updated_at"))
                remote_is_newer = (
                    not is_grave
                    and remote_ts is not None
                    and (local_ts is None or remote_ts > local_ts)
                )

                if not is_grave:
                    if upd.get("status") in NODE_STATUSES and remote_is_newer:
                        node["status"] = upd["status"]
                    if upd.get("confidence"):
                        node["confidence"] = upd["confidence"]
                    if upd.get("confidence_label"):
                        node["confidence_label"] = upd["confidence_label"]

            node.setdefault("parents", [])
            if not isinstance(node["parents"], list):
                node["parents"] = []
            node.setdefault("caveats", [])
            if not isinstance(node["caveats"], list):
                node["caveats"] = []
            node.setdefault("metrics", {})
            if not isinstance(node["metrics"], dict):
                node["metrics"] = {}
            node.setdefault("remote", {})
            if not isinstance(node["remote"], dict):
                node["remote"] = {}
            if node.get("is_graveyard"):
                node["status"] = "invalidated"

            is_orphan = False
            if not node.get("is_graveyard") and not node.get("is_baseline"):
                if node.get("needs_causality"):
                    is_orphan = True
                elif (
                    first_active_stage
                    and node.get("stage") != first_active_stage
                    and not node.get("parents")
                    and not str(node.get("pivot_badge") or "").strip()
                ):
                    is_orphan = True
            node["is_orphan_causal"] = is_orphan
            if is_orphan:
                orphan_nodes.append({
                    "id": nid,
                    "title": node.get("title") or nid,
                    "stage": node.get("stage") or "",
                })

            badge = self.adapter.classify_node_outcome(node)
            if not isinstance(badge, dict) or "text" not in badge:
                badge = _default_outcome_badge(node)
            node["outcome_badge"] = badge

            merged_nodes.append(node)

        queues: list[dict[str, Any]] = []
        for q in (live_copy or {}).get("queues") or []:
            if not isinstance(q, dict):
                continue
            q_copy = dict(q)
            qid = norm_path_key(q_copy.get("queue_id"))
            qpath = norm_path_key(q_copy.get("path"))
            linked = q_copy.get("linked_node_ids") or []
            if not isinstance(linked, list):
                linked = []
            for n in merged_nodes:
                rem = n.get("remote") or {}
                qdir = norm_path_key(rem.get("queue_dir"))
                rpath = norm_path_key(rem.get("path"))
                if (qdir and (qdir == qid or qdir == Path(qpath).name)) or (rpath and qpath and rpath == qpath):
                    if n["id"] not in linked:
                        linked.append(n["id"])
            q_copy["linked_node_ids"] = linked
            if linked or qid in registered_keys or qpath in registered_keys or (qpath and Path(qpath).name in registered_keys):
                q_copy["registered"] = True
            queues.append(q_copy)

        ghost_queues: list[dict[str, Any]] = []
        for g in (live_copy or {}).get("ghost_queues") or []:
            if not isinstance(g, dict):
                continue
            gid = norm_path_key(g.get("id"))
            gpath = norm_path_key(g.get("path"))
            gbase = Path(gpath).name if gpath else gid
            if (
                gid in registered_keys
                or gpath in registered_keys
                or gbase in registered_keys
                or gid in ignored_ghosts
                or gpath in ignored_ghosts
                or gbase in ignored_ghosts
            ):
                continue
            ghost_queues.append(dict(g))

        discovered_nodes: list[dict[str, Any]] = []
        for d in (live_copy or {}).get("discovered_nodes") or []:
            if not isinstance(d, dict):
                continue
            did = str(d.get("id") or "").strip()
            drem = d.get("remote") if isinstance(d.get("remote"), dict) else {}
            drkey = norm_path_key(drem.get("remote_key"))
            dpath = norm_path_key(drem.get("path"))
            dbase = Path(dpath).name if dpath else ""
            if (
                (did and (did in registered_node_ids or did in registered_keys or did in ignored_ghosts))
                or (drkey and (drkey in registered_keys or drkey in ignored_ghosts))
                or (dpath and (dpath in registered_keys or dpath in ignored_ghosts))
                or (dbase and (dbase in registered_keys or dbase in ignored_ghosts))
            ):
                continue
            discovered_nodes.append(copy.deepcopy(d))

        ledger_hints: list[dict[str, Any]] = []
        try:
            raw_hints = self.adapter.read_external_hints(state) or []
        except Exception:
            raw_hints = []
        for h in raw_hints:
            if not isinstance(h, dict):
                continue
            hid = str(h.get("id") or "").strip()
            hloc = norm_path_key(h.get("locator"))
            if (
                (hid and (hid in registered_node_ids or hid in registered_branch_ids or hid in ignored_ghosts))
                or (hloc and (hloc in registered_keys or hloc in ignored_ghosts))
            ):
                continue
            ledger_hints.append(copy.deepcopy(h))
        if ledger_hints:
            redact_inplace(ledger_hints)

        now_ts = time.time()
        sessions = self._compute_sessions_status(state.get("sessions") or [], now_ts=now_ts)
        events = list(recent_events) if recent_events is not None else self._read_events_unlocked(limit=50)
        diagnostics = compute_diagnostics(state, merged_nodes, sessions, meta, now_ts=now_ts)

        node_by_id = {str(n.get("id")): n for n in merged_nodes if isinstance(n, dict) and n.get("id")}
        comp_map = diagnostics["comparability"]
        for br in branches:
            if isinstance(br, dict):
                br["raw_node_count"] = sum(
                    comp_map[nid]["tier"] == "raw" and not comp_map[nid]["is_excluded"]
                    for nid in br.get("node_ids", []) if nid in comp_map
                )
                auto_tbl = _synthesize_branch_table(br, node_by_id, meta, comp_map=comp_map)
                if auto_tbl is not None:
                    br["comparison_table"] = auto_tbl

        directives = copy.deepcopy(state.get("directives") or [])
        open_directives = [d for d in directives if d["status"] == "open"]
        primary = diagnostics["metric_spec"]["primary"]
        eligible = [node_by_id[nid] for nid, c in comp_map.items() if not c["is_excluded"]]
        baseline = next((n for n in eligible if n["id"] == north_star.get("baseline_id")), None)
        if baseline is None:
            baseline = next((n for n in eligible if n.get("is_baseline")), None)

        def summary(n):
            c = comp_map[n["id"]]
            return dict(id=n["id"], title=n.get("plain_name") or n.get("title") or n["id"],
                        status=c["status"], score=c["score"], metric_text=c["display"])

        candidates = []
        for n in eligible:
            c = comp_map[n["id"]]
            if (c["status"] in ("completed", "done") and c["tier"] != "raw" and not c["is_small_sample"]
                    and c["has_score"] and math.isfinite(c["score"])):
                candidates.append(n)
        def choose(runs):
            pick = max if primary["higher_is_better"] else min
            return pick(runs, key=lambda n: comp_map[n["id"]]["score"])

        champion = None
        incomparable_candidate = None
        if candidates:
            delta = None
            if not baseline:
                best = choose(candidates)
                status, note = "no_baseline", {"en": "No baseline", "zh": "暂无基线"}
            else:
                challengers = [n for n in candidates if n["id"] != baseline["id"]]
                comparisons = {n["id"]: compare_two_nodes(n, baseline, comp_map) for n in challengers}
                comparable = [n for n in challengers if comparisons[n["id"]]["comparable"]]
                if not challengers:
                    best, status = baseline, "baseline_only"
                    note = {"en": "Baseline only (no completed challengers yet)", "zh": "当前仅有基线（尚无已完赛对比实验）"}
                elif not comparable:
                    best_raw = choose(challengers)
                    incomparable_candidate = {
                        **summary(best_raw),
                        "comparability_status": "incomparable",
                        "comparability_note": comparisons[best_raw["id"]]["blockers"][0],
                    }
                else:
                    challenger = choose(comparable)
                    best = choose([challenger, baseline]) if baseline in candidates else challenger
                    cautions = comparisons[challenger["id"]]["cautions"]
                    status = "caution" if cautions else "verified_comparable"
                    if best is baseline:
                        note = {"en": "Baseline leads among comparable runs", "zh": "在同口径可比实验中基线领先"}
                    else:
                        note = cautions[0] if cautions else {"en": "Comparable with baseline", "zh": "与基线可比"}
                        base_score = comp_map[baseline["id"]]["score"]
                        if base_score is not None:
                            diff = comp_map[best["id"]]["score"] - base_score
                            if primary["kind"] == "ratio" or primary["unit"] == "%":
                                delta = f"{diff:+.1f} pp"
                            else:
                                delta = f"{diff:+.4g}{primary['unit']}"
            if incomparable_candidate is None:
                champion = summary(best)
                champion.update(comparability_status=status, comparability_note=note, delta_text=delta)

        running = [n for n in eligible if comp_map[n["id"]]["status"] == "running"]
        active = [q for q in queues if q.get("status") == "running"]
        queue_fields = ("queue_id", "current_task", "progress_done", "progress_total")
        executive_summary = {
            "p0_question": north_star.get("p0_question"), "baseline": summary(baseline) if baseline else None,
            "champion": champion,
            "incomparable_candidate": incomparable_candidate,
            "running": {"node_count": len(running), "queue_count": len(active),
                        "first_node": summary(running[0]) if running else None,
                        "first_queue": {k: active[0].get(k) for k in queue_fields} if active else None},
            "open_directives_count": len(open_directives),
            "open_directives": [{**d, "text": d["text"][:90]} for d in reversed(open_directives[-3:])],
            "graveyard_count": sum(c["is_excluded"] for c in comp_map.values()),
            "branch_counts": dict(Counter(b["status"] for b in branches)),
        }

        effective_error = refresh_error
        if not effective_error and live_copy and not live_copy.get("ok", True):
            effective_error = live_copy.get("error")

        rev = int(state.get("rev") or 1)
        return {
            "ok": True,
            "static_mode": static_mode,
            "server_time": now_iso(),
            "refresh_error": effective_error,
            "rev": rev,
            "version_token": self._build_version_token(rev),
            "adapter_meta": meta,
            "open_directives": open_directives,
            "executive_summary": executive_summary,
            "state": {
                "schema_version": int(state.get("schema_version") or SCHEMA_VERSION),
                "rev": rev,
                "project": state.get("project") or meta.get("project") or "project",
                "title": state.get("title") or meta.get("title") or "Experiment Cockpit",
                "updated_at": state.get("updated_at"),
                "north_star": north_star,
                "directives": directives,
                "stages": stages,
                "story": copy.deepcopy(state.get("story")),
                "branches": branches,
                "beliefs": copy.deepcopy(state.get("beliefs") or []),
                "comparison_matrices": copy.deepcopy(state.get("comparison_matrices") or []),
                "comparison_guide": copy.deepcopy(state.get("comparison_guide")),
                "overview": copy.deepcopy(state.get("overview")),
                "glossary": copy.deepcopy(state.get("glossary") or []),
                "cluster_snapshot": copy.deepcopy(state.get("cluster_snapshot")),
                "methodology_warnings": copy.deepcopy(state.get("methodology_warnings") or []),
                "exploration_axes": copy.deepcopy(state.get("exploration_axes")),
                "highlights": copy.deepcopy(state.get("highlights") or []),
                "ignored_ghosts": list(state.get("ignored_ghosts") or []),
            },
            "nodes": merged_nodes,
            "diagnostics": diagnostics,
            "live": {
                "ok": bool(live_copy.get("ok")) if live_copy else False,
                "fetched_at": (live_copy or {}).get("fetched_at"),
                "duration_ms": (live_copy or {}).get("duration_ms"),
                "host": (live_copy or {}).get("host") or meta.get("remote_label") or "remote",
                "error": effective_error,
            } if (live_copy or effective_error) else None,
            "queues": queues,
            "ghost_queues": ghost_queues,
            "discovered_nodes": discovered_nodes,
            "sessions": sessions,
            "recent_events": events,
            "ledger_hints": ledger_hints,
            "orphan_nodes": orphan_nodes,
        }
