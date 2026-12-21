"""Pure text renderers for cockpit snapshots and memory results."""
from __future__ import annotations

from typing import Any

from .schema import branch_parents, finding_to_text

_BELIEF_ICON = {
    "supported": "✓",
    "weakened": "⚠",
    "refuted": "✗",
    "superseded": "↪",
    "hypothesis": "?",
}


def _format_node_metric(node: dict[str, Any], meta: dict[str, Any]) -> str:
    metrics = node.get("metrics") if isinstance(node.get("metrics"), dict) else {}
    pm = meta.get("primary_metric") if isinstance(meta.get("primary_metric"), dict) else {}
    kind = str(pm.get("kind") or ("scalar" if pm.get("key") and not pm.get("denominator_key") else "ratio")).strip().lower()
    unit = str(pm.get("unit") or "").strip()
    fmt = str(pm.get("format") or "").strip().lower()

    if kind == "scalar":
        key = str(pm.get("key") or pm.get("numerator_key") or "score")
        val = metrics.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            if fmt == "percent":
                s = f"{float(val):.1f}%"
            elif fmt == "currency":
                s = f"${float(val):.2f}"
            elif float(val).is_integer():
                s = str(int(val))
            else:
                s = f"{float(val):.4g}"
            return f"{s}{unit}" if unit and not s.endswith(unit) else s
        return str(node.get("status") or "-")

    num_k = str(pm.get("numerator_key") or pm.get("key") or "passed")
    den_k = str(pm.get("denominator_key") or "total")
    comp_k = str(pm.get("completed_key") or "completed")
    num = metrics.get(num_k)
    den = metrics.get(den_k)
    comp = metrics.get(comp_k)
    if isinstance(num, (int, float)) and not isinstance(num, bool) and isinstance(den, (int, float)) and not isinstance(den, bool) and den > 0:
        denom_eff = comp if isinstance(comp, (int, float)) and not isinstance(comp, bool) and comp > 0 and comp < den else den
        pct = (float(num) / float(denom_eff)) * 100.0
        prog = f" (done {int(comp)}/{int(den)})" if isinstance(comp, (int, float)) and not isinstance(comp, bool) and comp < den else ""
        return f"{int(num) if float(num).is_integer() else num}/{int(denom_eff) if float(denom_eff).is_integer() else denom_eff} ({pct:.1f}%){prog}"
    if isinstance(num, (int, float)) and not isinstance(num, bool):
        s = str(int(num)) if float(num).is_integer() else f"{float(num):.4g}"
        return f"{s}{unit}" if unit and not s.endswith(unit) else s
    return str(node.get("status") or "-")


def _safe_prose_clip(text: str, limit: int) -> str:
    """Clip non-threshold prose at a clause/word boundary without ever splitting numbers/units/operators."""
    s = " ".join(str(text or "").split())
    if len(s) <= limit:
        return s
    # Never slice if the text contains comparison thresholds or numeric conditions within the clipped tail
    # unless we can cut cleanly at a sentence/clause boundary before any broken expression.
    if limit <= 12:
        return s[:limit]
    window = s[: limit - 1]
    for sep in ("。", "；", "; ", ". ", "，", ", ", " | ", " — ", " "):
        idx = window.rfind(sep)
        if idx >= max(16, int(limit * 0.45)):
            head = window[:idx].rstrip(" ,;，；。.|-")
            return f"{head}…"
    return f"{window.rstrip()}…"


def _directive_lines(items: list[dict[str, Any]]) -> list[str]:
    lines = [f"Human Directives ({len(items)} open):"]
    for d in reversed(items[-3:]):
        lines.append(f"- [{d['kind']}] {d.get('target_id') or 'project'}: {' '.join(d['text'].split())}"[:90])
    if len(items) > 3:
        lines.append(f"(+{len(items)-3} more — labtree directive list)")
    return lines


def _pack_semantic_blocks(
    required_blocks: list[list[str]],
    optional_blocks: list[tuple[str, list[str]]],
    max_chars: int,
) -> str:
    """Pack complete semantic blocks/lines within max_chars without mid-threshold truncation.

    Priority:
    1. Keep all required blocks (goal, freshness, grouped conflicts, confirmed recommendation
       + boundary, latest != recommended, graveyard firewall, full next-action go/stop/rollback
       gates) completely intact — NEVER slice numbers, units, operators, or rollback targets.
    2. Add optional blocks (new evidence, gaps, branches, beliefs, queues, sessions, events)
       line-by-line only when whole lines fit, appending an explicit pointer when omitted.
    3. Only if required blocks themselves exceed an extremely small max_chars, gracefully
       replace verbose gate lines with explicit 'see branch <id> details' pointers instead
       of cutting mid-threshold.
    """
    out_lines: list[str] = []
    for blk in required_blocks:
        out_lines.extend(blk)

    def _cur_len(lines_list: list[str]) -> int:
        return len("\n".join(lines_list))

    # If even required blocks exceed max_chars (very tight budget), first shrink prose lines while keeping Go/Stop intact
    if _cur_len(out_lines) > max_chars:
        rewritten: list[str] = []
        for ln in out_lines:
            if ln.startswith("  Go: ") or ln.startswith("  Stop: "):
                rewritten.append(ln)
            elif len(ln) > 120 and not any(tok in ln for tok in ("<=", ">=", "<", ">", "≤", "≥")):
                rewritten.append(_safe_prose_clip(ln, 110))
            else:
                rewritten.append(ln)
        out_lines = rewritten

    if _cur_len(out_lines) > max_chars:
        # Replace long Go/Stop lines with an explicit whole-block pointer (NEVER slice a number/unit!)
        shrunk: list[str] = []
        for ln in out_lines:
            if ln.startswith("  Go: ") and len(ln) > 48:
                shrunk.append("  Go: (full criteria in branch details — open UI to verify)")
            elif ln.startswith("  Stop: ") and len(ln) > 48:
                shrunk.append("  Stop: (full stop/rollback criteria in branch details — open UI to verify)")
            else:
                shrunk.append(ln)
        out_lines = shrunk

    if _cur_len(out_lines) > max_chars:
        # Compact invalidations to IDs and reserve safety lines before trimming other blocks.
        grave = next((b for b in required_blocks if b[0].startswith("Graveyard")), [])
        directives = next((b for b in required_blocks if b[0].startswith("Human Directives")), [])
        warnings = grave[:1]
        for line in grave[1:]:
            short = line.split(" (", 1)[0]
            if _cur_len(warnings + [short]) <= max_chars:
                warnings.append(short)
        notices = []
        if _cur_len(directives[:1] + warnings) <= max_chars:
            notices = directives[:1]
            for line in directives[1:]:
                if _cur_len(notices + [line] + warnings) <= max_chars:
                    notices.append(line)
        # Keep the identity block first, followed by the reserved notices.
        head = []
        kept = notices + warnings
        pointer = "... (see LabTree UI for full details)"
        offset = 0
        for block in required_blocks:
            lines = out_lines[offset:offset + len(block)]
            offset += len(block)
            if block is directives or block is grave:
                continue
            for line in lines:
                if _cur_len(head + kept + [line, pointer]) > max_chars:
                    return "\n".join(head + kept + [pointer])[:max_chars]
                (head if block is required_blocks[0] else kept).append(line)
        return "\n".join(head + kept)[:max_chars]

    # Pack optional blocks strictly by whole lines (reserve room for omission notice if needed)
    omitted_sections: list[str] = []
    for sec_name, blk in optional_blocks:
        if not blk:
            continue
        footer_reserve = 56
        header = blk[0]
        items = blk[1:]
        # Check if header + at least 1 item (or whole single-line block) fits
        if not items:
            cand = out_lines + [header]
            if _cur_len(cand) + footer_reserve <= max_chars:
                out_lines.append(header)
            else:
                omitted_sections.append(sec_name)
            continue

        cand_first = out_lines + [header, items[0]]
        if _cur_len(cand_first) + footer_reserve > max_chars:
            omitted_sections.append(sec_name)
            continue

        out_lines.append(header)
        added_items = 0
        for item in items:
            cand = out_lines + [item]
            if _cur_len(cand) + footer_reserve <= max_chars:
                out_lines.append(item)
                added_items += 1
            else:
                break
        rem = len(items) - added_items
        if rem > 0:
            note = f"  ... (+{rem} more {sec_name} in UI)"
            if _cur_len(out_lines + [note]) <= max_chars:
                out_lines.append(note)

    if omitted_sections:
        tail = f"... (omitted for length: {', '.join(omitted_sections)} — see UI)"
        if _cur_len(out_lines + [tail]) <= max_chars:
            out_lines.append(tail)

    return "\n".join(out_lines)


def render_brief_from_state(payload: dict[str, Any], max_chars: int = 1600) -> str:
    st = payload["state"]
    nodes = payload.get("nodes") or []
    ns = st.get("north_star") or {}
    live = payload.get("live") or {}
    branches = st.get("branches") or []
    beliefs = st.get("beliefs") or []
    queues = payload.get("queues") or []
    sessions = payload.get("sessions") or []
    discovered = payload.get("discovered_nodes") or []
    events = payload.get("recent_events") or []
    diag = payload.get("diagnostics") if isinstance(payload.get("diagnostics"), dict) else {}
    freshness = diag.get("freshness") if isinstance(diag.get("freshness"), dict) else {}
    handoff = diag.get("handoff") if isinstance(diag.get("handoff"), dict) else {}

    confirmed_at = freshness.get("overview_confirmed_at") or "unconfirmed"
    latest_ev_at = freshness.get("latest_evidence_at") or st.get("updated_at") or "-"

    required_blocks: list[list[str]] = []

    # Block 1: Identity, Goal, Freshness, Baseline
    head_blk: list[str] = [
        f"[{st.get('project')}] rev={payload['rev']} updated={st.get('updated_at') or '-'} live={live.get('fetched_at') or 'none'}",
        f"Freshness: status={freshness.get('status') or 'synced'} | confirmed_at={confirmed_at} | latest_evidence={latest_ev_at}",
        f"P0: {ns.get('p0_question') or '-'}",
    ]
    ch = (st.get("overview") or {}).get("charter") if isinstance(st.get("overview"), dict) else None
    if isinstance(ch, dict):
        mot_hl = ((ch.get("motivation") or {}).get("headline") or "").strip()
        goal_ns = ((ch.get("goals") or {}).get("north_star") or "").strip()
        if mot_hl:
            head_blk.append(f"Motivation: {mot_hl}")
        if goal_ns:
            head_blk.append(f"North-Star Goal: {goal_ns}")
    if ns.get("baseline_id"):
        head_blk.append(f"Baseline: {ns['baseline_id']} | Active: {ns.get('active_node_id') or '-'}")
    required_blocks.append(head_blk)
    if payload.get("open_directives"):
        required_blocks.append(_directive_lines(payload["open_directives"]))

    # Block 2: Confirmed Recommendation (with scope boundary) & Latest != Recommended
    rec_blk: list[str] = []
    conf_conc = handoff.get("confirmed_conclusion") if isinstance(handoff.get("confirmed_conclusion"), dict) else {}
    latest_run = freshness.get("latest_run") if isinstance(freshness.get("latest_run"), dict) else None
    if conf_conc.get("present"):
        tag = " [INVALIDATED/CONFLICTED]" if conf_conc.get("is_invalid") else (" [STALE — new evidence exists]" if conf_conc.get("is_stale") else "")
        scope_s = f" | Boundary: {conf_conc['scope_note']}" if conf_conc.get("scope_note") else ""
        rec_blk.append(
            f"Confirmed Recommendation{tag}: {conf_conc.get('name')} ({conf_conc.get('node_id') or '-'}) {conf_conc.get('metric_text') or ''}{scope_s}".strip()
        )
    if latest_run and latest_run.get("differs_from_recommended"):
        caut = f" | {latest_run['caution_en']}" if latest_run.get("caution_en") else ""
        rec_blk.append(
            f"Latest Run (NOT auto-recommended): {latest_run.get('node_id')} [{latest_run.get('status')}] {latest_run.get('metric_text') or ''}{caut}"
        )
    if rec_blk:
        required_blocks.append(rec_blk)

    # Block 3: Grouped Freshness Conflicts (deduplicated per target)
    conflict_groups = freshness.get("conflict_groups") or []
    conflicts = freshness.get("conflicts") or []
    if conflict_groups:
        c_blk = [f"CONFLICTS / STALE SUMMARY ({len(conflict_groups)} target(s) / {len(conflicts)} check(s) — verify before acting):"]
        for grp in conflict_groups[:4]:
            c_blk.append(f"- [{grp.get('severity', 'warn').upper()}] {grp.get('summary_en') or grp.get('target_title')}")
        required_blocks.append(c_blk)
    elif conflicts:
        c_blk = [f"CONFLICTS / STALE SUMMARY ({len(conflicts)} — verify before acting):"]
        for c in conflicts[:4]:
            c_blk.append(f"- [{c.get('severity', 'warn').upper()}] {str(c.get('title') or '')}")
        required_blocks.append(c_blk)

    # Block 4: Graveyard & Withdrawn Firewall (MANDATORY exact header)
    grave_nodes = [
        n for n in nodes
        if isinstance(n, dict) and (n.get("is_graveyard") or n.get("status") in ("invalidated", "withdrawn"))
    ]
    if grave_nodes:
        g_blk = ["Graveyard (DO NOT cite as valid):"]
        for gn in grave_nodes[:4]:
            ovt = gn.get("old_vs_truth") if isinstance(gn.get("old_vs_truth"), dict) else {}
            st_lbl = "WITHDRAWN" if gn.get("status") == "withdrawn" else "INVALIDATED"
            reason = str(ovt.get("truth") or gn.get("withdrawal_reason") or gn.get("graveyard_reason") or st_lbl).strip()
            g_blk.append(f"- [{st_lbl}] {gn.get('id')} ({gn.get('plain_name') or gn.get('title')}): {reason}")
        required_blocks.append(g_blk)

    # Block 5: Actionable Next Steps (preserve FULL numeric thresholds, units, operators, multi-conditions, rollback targets!)
    next_acts = handoff.get("next_actions") or []
    br_conf_map = freshness.get("branch_conflict_map") if isinstance(freshness.get("branch_conflict_map"), dict) else {}
    if next_acts:
        na_blk = ["Next Actions:"]
        for act in next_acts[:3]:
            bid = act.get("branch_id") or ""
            st_lbl = act.get("status") or "planned"
            if bid and bid in br_conf_map and br_conf_map[bid].get("has_status_conflict"):
                st_lbl = f"{st_lbl} -> {br_conf_map[bid].get('badge_en', 'verify_status')}"
            miss_s = f" | Missing: {', '.join(act['missing_fields'])}" if act.get("missing_fields") else ""
            na_blk.append(f"- [{st_lbl}/{act.get('priority')}] {act.get('title')}{miss_s}")
            if act.get("continue_criteria"):
                na_blk.append(f"  Go: {str(act['continue_criteria']).strip()}")
            if act.get("stop_criteria"):
                na_blk.append(f"  Stop: {str(act['stop_criteria']).strip()}")
        required_blocks.append(na_blk)

    # Optional blocks packed cleanly by whole lines
    optional_blocks: list[tuple[str, list[str]]] = []

    new_ev = freshness.get("new_evidence") or []
    if freshness.get("is_overview_stale") and new_ev:
        ev_tags = ", ".join(f"{e.get('id')}({e.get('status')})" for e in new_ev[:6])
        optional_blocks.append(("new_evidence", [f"New Evidence Since Last Confirmation ({len(new_ev)}): {ev_tags}"]))

    missing_gaps = handoff.get("missing_gaps") or []
    if missing_gaps:
        gap_blk = [f"Information Gaps ({len(missing_gaps)} — do not guess):"]
        for g in missing_gaps[:4]:
            gap_blk.append(f"- [{g.get('category')}] {str(g.get('reader_note') or '').strip()}")
        optional_blocks.append(("gaps", gap_blk))

    if branches:
        br_blk = ["Branches:"]
        for b in branches[:10]:
            bid = str(b.get("id") or "")
            bst = str(b.get("status") or "planned")
            if bid in br_conf_map and br_conf_map[bid].get("has_status_conflict"):
                bst = f"{bst}*{br_conf_map[bid].get('badge_en', 'verify')}"
            owner = f" @{b['owner_session_id']}" if b.get("owner_session_id") else ""
            purpose_s = f" | Goal: {_safe_prose_clip(str(b['purpose']), 65)}" if b.get("purpose") else ""
            takeaway_s = f" -> {_safe_prose_clip(str(b['takeaway']), 80)}" if b.get("takeaway") else ""
            br_blk.append(f"- {bid} [{bst}/{b.get('priority')}] {b.get('title')}{owner}{purpose_s}{takeaway_s}")
        optional_blocks.append(("branches", br_blk))

    if beliefs:
        bel_blk = ["Beliefs:"]
        for bel in beliefs[:4]:
            bel_blk.append(
                f"- {bel.get('id')} [{bel.get('status')}|proof={bel.get('proof_count', 0)}] {_safe_prose_clip(str(bel.get('claim') or ''), 110)}"
            )
        optional_blocks.append(("beliefs", bel_blk))

    hl_branches = [b for b in branches if isinstance(b, dict) and b.get("highlighted")]
    hl_nodes = [n for n in nodes if isinstance(n, dict) and n.get("highlighted")]
    if hl_branches or hl_nodes:
        hl_blk = ["Starred Focus:"]
        for hb in hl_branches[:3]:
            note_s = f" — {_safe_prose_clip(str(hb.get('highlight_note') or ''), 80)}" if hb.get("highlight_note") else ""
            hl_blk.append(f"- ★ branch {hb.get('id')} [{hb.get('highlight_color') or 'amber'}] {hb.get('title')}{note_s}")
        for hn in hl_nodes[:3]:
            note_s = f" — {_safe_prose_clip(str(hn.get('highlight_note') or ''), 80)}" if hn.get("highlight_note") else ""
            hl_blk.append(f"- ★ node {hn.get('id')} [{hn.get('highlight_color') or 'amber'}] {hn.get('plain_name') or hn.get('title')}{note_s}")
        optional_blocks.append(("starred", hl_blk))

    if queues:
        q_blk = ["Queues:"]
        for q in queues[:6]:
            prog = f" ({q.get('progress_done', 0)}/{q['progress_total']})" if q.get("progress_total") else ""
            q_blk.append(f"- {q.get('queue_id')}: [{q.get('status')}] {q.get('current_task') or '-'}{prog}")
        optional_blocks.append(("queues", q_blk))

    if discovered:
        disc_ids = ", ".join(str(d.get("id")) for d in discovered[:6])
        optional_blocks.append(("discovered", [f"Discovered(unadopted): {disc_ids}"]))

    active_sessions = [s for s in sessions if s.get("status") == "active"]
    if active_sessions:
        s_blk = ["Active Sessions:"]
        for s in active_sessions[:6]:
            stale_tag = " [STALE]" if s.get("is_stale") else ""
            s_blk.append(f"- {s.get('session_id')} ({s.get('harness')}){stale_tag}: {s.get('intent') or '-'}")
        optional_blocks.append(("sessions", s_blk))
    else:
        optional_blocks.append(("sessions", ["Active Sessions: none"]))

    if events:
        ev_blk = ["Recent Events:"]
        for ev in events[-3:]:
            ev_blk.append(f"- r{ev.get('rev')} {ev.get('action')} {ev.get('target_id')}: {ev.get('summary')}")
        optional_blocks.append(("events", ev_blk))

    return _pack_semantic_blocks(required_blocks, optional_blocks, max_chars=max_chars)


def render_recall_text(
    payload: dict[str, Any], result: dict[str, Any], highlights: list[dict[str, Any]], max_chars: int = 2400,
) -> str:
    state = payload.get("state") or {}
    meta = payload.get("adapter_meta") or {}
    ns = state.get("north_star") or {}
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    nodes = [n for n in (payload.get("nodes") or []) if isinstance(n, dict)]
    queues = [q for q in (payload.get("queues") or []) if isinstance(q, dict)]
    discovered = [d for d in (payload.get("discovered_nodes") or []) if isinstance(d, dict)]
    q_clean = result["query"]
    target_bid = result["branch_id"]
    graph_ancestors = result["graph_context"]["ancestors"]
    graph_children = result["graph_context"]["children"]
    # Render compact agent-ready text within max_chars budget (highest-leverage safety info first).
    lines: list[str] = [
        f"[LabTree Recall · {state.get('project') or 'project'}] rev={payload.get('rev', 1)}"
        + (f" | q={q_clean!r}" if q_clean else "")
        + (f" | branch={target_bid}" if target_bid else ""),
    ]
    required = [lines]
    if result.get("open_directives"):
        required.append(_directive_lines(result["open_directives"]))
    warnings = []
    if result["graveyard_warnings"]:
        warnings.append("Graveyard Warnings (DO NOT compare against invalidated runs):")
        for nd in result["graveyard_warnings"]:
            ovt = nd.get("old_vs_truth") if isinstance(nd.get("old_vs_truth"), dict) else {}
            reason = ovt.get("truth") or nd.get("graveyard_reason") or "Invalidated"
            warnings.append(f"- [INVALIDATED] {nd.get('id')} ({nd.get('plain_name') or nd.get('title')}): {str(reason)[:150]}")
        required.append(warnings)
    lines = []
    if ns.get("p0_question"):
        lines.append(f"P0: {ns['p0_question']}")
    ch = (state.get("overview") or {}).get("charter") if isinstance(state.get("overview"), dict) else None
    if isinstance(ch, dict):
        mot_hl = str((ch.get("motivation") or {}).get("headline") or "").strip()
        goal_ns = str((ch.get("goals") or {}).get("north_star") or "").strip()
        if mot_hl:
            lines.append(f"Motivation: {mot_hl[:160]}")
        if goal_ns:
            lines.append(f"North-Star Goal: {goal_ns[:160]}")
    if ns.get("latest_pivot"):
        lines.append(f"Latest Pivot: {ns['latest_pivot']}")

    if target_bid and (graph_ancestors or graph_children):
        lineage = graph_ancestors + [target_bid]
        by_id = {b["id"]: b for b in branches if isinstance(b, dict) and b.get("id")}
        parents = {bid: branch_parents(by_id.get(bid, {})) for bid in lineage}
        ch_str = f" | children={', '.join(graph_children)}" if graph_children else ""
        if any(len(ids) > 1 for ids in parents.values()):
            edges = [f"({' + '.join(ids)}) -> {bid}" for bid, ids in parents.items() if ids]
            lines.append(f"DAG Parents: {'; '.join(edges)}{ch_str}")
        else:
            lines.append(f"DAG Path: {' -> '.join(lineage)}{ch_str}")

    if result["beliefs"]:
        lines.append("Beliefs (Evolving Observations):")
        for b in result["beliefs"]:
            ic = _BELIEF_ICON.get(str(b.get("status") or ""), "?")
            sup_n = len(b.get("supporting_nodes") or [])
            con_n = len(b.get("contradicting_nodes") or [])
            proof = int(b.get("proof_count") or 0)
            ev_str = f"proof={proof}, +{sup_n}/-{con_n}"
            lines.append(f"- [{ic} {b.get('status')} | {ev_str}] ({b.get('id')}) {str(b.get('claim') or '')[:160]}")

    if result["branches"]:
        lines.append("Relevant Branches:")
        for br in result["branches"]:
            parent = br.get("parent_id") or "ROOT"
            lines.append(
                f"- {br.get('id')} (parent={parent}) [{br.get('status')}/{br.get('priority')}] {br.get('title')}"
            )
            if br.get("purpose"):
                lines.append(f"  purpose: {str(br['purpose'])[:130]}")
            elif br.get("rationale"):
                lines.append(f"  why: {str(br['rationale'])[:130]}")
            if br.get("takeaway"):
                lines.append(f"  takeaway: {str(br['takeaway'])[:140]}")
            if br.get("findings"):
                lines.append(f"  finding: {finding_to_text(br['findings'][-1])[:130]}")
            if br.get("decision_gate"):
                lines.append(f"  gate: {str(br['decision_gate'])[:120]}")

    if result["nodes"]:
        lines.append("Relevant Runs/Nodes:")
        for nd in result["nodes"]:
            m_str = _format_node_metric(nd, meta)
            cav = f" | caveat: {nd['caveats'][0]}" if nd.get("caveats") else ""
            lines.append(f"- {nd.get('id')} [{nd.get('status')}] {nd.get('plain_name') or nd.get('title')}: {m_str}{cav}")

    if result["recent_actions"]:
        lines.append("Recent Actions/Events:")
        for ev in result["recent_actions"]:
            lines.append(f"- r{ev.get('rev', '?')} {ev.get('action')} {ev.get('target_id') or ''}: {str(ev.get('summary') or '')[:120]}")

    hl_branches = [b for b in branches if isinstance(b, dict) and b.get("highlighted")]
    hl_nodes = [n for n in nodes if isinstance(n, dict) and n.get("highlighted")]
    if hl_branches or hl_nodes or highlights:
        lines.append("Highlights:")
        for hb in hl_branches[:3]:
            note_s = f" — {str(hb.get('highlight_note') or '')[:90]}" if hb.get("highlight_note") else ""
            lines.append(f"- ★ branch {hb.get('id')} [{hb.get('highlight_color') or 'amber'}] {hb.get('title')}{note_s}")
        for hn in hl_nodes[:2]:
            note_s = f" — {str(hn.get('highlight_note') or '')[:90]}" if hn.get("highlight_note") else ""
            lines.append(f"- ★ node {hn.get('id')} [{hn.get('highlight_color') or 'amber'}] {hn.get('plain_name') or hn.get('title')}{note_s}")
        for th in highlights[:3]:
            note_s = f" | note: {str(th.get('note') or '')[:80]}" if th.get("note") else ""
            lines.append(f"- [{th.get('color') or 'amber'}] \"{str(th.get('quote') or '')[:80]}\"{note_s}")

    if queues:
        active_q = [q for q in queues if q.get("status") in ("running", "paused")]
        if active_q:
            q_parts = [f"{q.get('queue_id')}[{q.get('status')}]" for q in active_q[:4]]
            lines.append("Live Queues: " + ", ".join(q_parts))

    if discovered:
        lines.append("Unadopted Runs: " + ", ".join(str(d.get("id")) for d in discovered[:5]))

    return _pack_semantic_blocks(required, [("recall", lines)], max_chars)


def render_reflect_text(result: dict[str, Any], max_chars: int = 3200) -> str:
    graveyard_contaminated_beliefs = result["graveyard_contaminated_beliefs"]
    contradicted_beliefs = result["contradicted_beliefs"]
    unresolved_hypotheses = result["unresolved_hypotheses"]
    graveyard_in_active_branches = result["graveyard_in_active_branches"]
    small_sample_caveats = result["small_sample_caveats"]
    orphans = result["orphan_causal_nodes"]
    discovered = result["unadopted_runs"]
    ghost_queues = result["ghost_queues"]
    ready_planned_branches = result["ready_planned_branches"]
    unpromoted_findings = result["unpromoted_findings"]
    shell_corruptions = result.get("shell_corruptions") or []
    incomplete_p0_branches = result.get("incomplete_p0_branches") or []
    stale_north_star = result.get("stale_north_star") or []
    freshness_conflicts = result.get("freshness_conflicts") or []
    handoff_gaps = result.get("handoff_gaps") or []
    stale_sessions = result["stale_sessions"]
    orthogonal_coverage = result["orthogonal_coverage"]
    preflight_warnings = result["preflight_warnings"]
    weight_decay_items = result["weight_decay_items"]
    suggested_actions = result["suggested_actions"]
    counts = result["counts"]
    lines: list[str] = [
        f"[LabTree Reflect · {result['project']}] rev={result['rev']} | beliefs={counts['beliefs']} | branches={counts['branches']} | nodes={counts['nodes']} | attention={result['attention_count']}",
    ]
    if graveyard_contaminated_beliefs:
        lines.append("CRITICAL · Beliefs citing Graveyard (invalidated) nodes:")
        for x in graveyard_contaminated_beliefs:
            lines.append(f"- {x['belief_id']} [{x['status']}] cites {', '.join(x['invalidated_supporting_nodes'])}: {x['claim']}")
    if contradicted_beliefs:
        lines.append("Tensions · Contradicted / Weakened Beliefs:")
        for x in contradicted_beliefs:
            lines.append(
                f"- {x['belief_id']} [{x['status']}] (+{len(x['supporting_nodes'])}/-{len(x['contradicting_nodes'])}): {x['claim']}"
            )
    if unresolved_hypotheses:
        lines.append("Hypotheses Ready to Judge:")
        for x in unresolved_hypotheses[:4]:
            lines.append(f"- {x['belief_id']} (done nodes: {', '.join(x['completed_nodes']) or 'evidence logged'}): {x['claim']}")
    if graveyard_in_active_branches:
        lines.append("Graveyard Nodes Linked in Active Branches:")
        for x in graveyard_in_active_branches[:4]:
            lines.append(f"- {x['branch_id']} ({x['title']}): {', '.join(x['graveyard_nodes'])}")
    if discovered or ghost_queues:
        parts = []
        if discovered:
            parts.append(f"unadopted_nodes={', '.join(str(d.get('id')) for d in discovered[:5])}")
        if ghost_queues:
            parts.append(f"ghost_queues={', '.join(str(g.get('id')) for g in ghost_queues[:5])}")
        lines.append("Pending Adoption: " + " | ".join(parts))
    if ready_planned_branches:
        lines.append("Planned Branches Ready for Go/No-Go:")
        for x in ready_planned_branches[:4]:
            lines.append(f"- {x['branch_id']} (after {x['parent_id']}): {x['title']}")
    if small_sample_caveats:
        lines.append(f"Small-Sample / Caveat Reminders ({len(small_sample_caveats)} nodes):")
        for x in small_sample_caveats[:5]:
            lines.append(f"- {x['node_id']} [{x['status']}]: {'; '.join(x['reasons'])}")
    if orphans:
        lines.append("Orphan Causal Nodes (missing parent/pivot_badge): " + ", ".join(str(o.get("id")) for o in orphans[:6]))
    if stale_sessions:
        lines.append("Stale Sessions: " + ", ".join(str(s.get("session_id")) for s in stale_sessions[:5]))
    if preflight_warnings:
        lines.append(f"Pre-flight Trap Alerts ({len(preflight_warnings)}):")
        for w in preflight_warnings[:4]:
            lines.append(f"- [{w.get('severity', 'warn')}] {w.get('branch_id')} ({w.get('ref_id') or w.get('source')}): {str(w.get('note') or '')[:110]}")
    if weight_decay_items:
        lines.append(f"Hygiene / Cleanup Items ({len(weight_decay_items)}):")
        for d in weight_decay_items[:4]:
            lines.append(f"- [{d.get('kind')}] {str(d.get('title') or '')[:110]}")
    if orthogonal_coverage.get("has_axes_tagged"):
        col = ", ".join(orthogonal_coverage.get("collinear_axes") or [])
        blk = ", ".join(orthogonal_coverage.get("blank_axes") or [])
        cov_parts = [f"{orthogonal_coverage.get('covered_count', 0)}/{orthogonal_coverage.get('total_axes', 0)} axes covered"]
        if col:
            cov_parts.append(f"over-concentrated={col}")
        if blk:
            cov_parts.append(f"unexplored={blk}")
        lines.append("Axis Coverage: " + " | ".join(cov_parts))
    if unpromoted_findings:
        lines.append(f"Unpromoted Branch Findings ({len(unpromoted_findings)} branches without structured beliefs):")
        for x in unpromoted_findings[:4]:
            lines.append(f"- {x['branch_id']} ({x['findings_count']} findings): {x['sample_finding']}")
    if shell_corruptions:
        lines.append(f"Shell `$` Expansion Corruptions ({len(shell_corruptions)}):")
        for x in shell_corruptions[:4]:
            lines.append(f"- {x['path']} ({x['rule']}): {x['snippet']!r}")
    if incomplete_p0_branches:
        lines.append(f"Incomplete P0 Branches ({len(incomplete_p0_branches)} missing structured records):")
        for x in incomplete_p0_branches[:4]:
            lines.append(f"- {x['branch_id']} ({x['title']}): {'; '.join(x['reasons'])}")
    if stale_north_star:
        lines.append(f"Stale North Star ({len(stale_north_star)}):")
        for x in stale_north_star[:3]:
            lines.append(f"- {x['field']}: {x['detail']}")
    if freshness_conflicts:
        lines.append(f"Freshness & Status Conflicts ({len(freshness_conflicts)}):")
        for x in freshness_conflicts[:4]:
            lines.append(f"- [{x.get('severity', 'warn')}] {str(x.get('title') or '')[:130]}")
    if handoff_gaps:
        lines.append(f"Handoff & Comparability Gaps ({len(handoff_gaps)} — recorder feedback):")
        for x in handoff_gaps[:4]:
            lines.append(f"- [{x.get('category')}] {str(x.get('recorder_hint') or '')[:130]}")
    if suggested_actions:
        lines.append("Suggested Next Actions:")
        for act in suggested_actions[:6]:
            lines.append(f"- {act}")
    elif not preflight_warnings and not weight_decay_items:
        lines.append("Status: Clean — no contradictions, graveyard leaks, or pending adoptions detected.")

    rendered = "\n".join(lines)
    budget = max(256, int(max_chars))
    if len(rendered) > budget:
        rendered = rendered[: budget - 16].rstrip() + "\n... (truncated)"
    return rendered
