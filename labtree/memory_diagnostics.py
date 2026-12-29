"""Shared text and graph primitives and deterministic diagnostics."""
from __future__ import annotations

import re
import time
from typing import Any

from .schema import branch_parents, DEFAULT_EXPLORATION_AXES, LEGACY_EXPLORATION_AXES, parse_iso_ts

_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_ASCII_SUB_RE = re.compile(r"[A-Za-z0-9]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_MILESTONE_TAG_RE = re.compile(r"\[([A-Za-z]{1,4}\d+(?:-[A-Za-z0-9]+)?)\]")

_GENERIC_STOPWORDS = frozenset({
    "模型", "实验", "基线", "评测", "通过", "效果", "结果", "测试", "方案", "分支",
    "任务", "数据", "训练", "推理", "验证", "策略", "问题", "方法", "系统", "状态",
    "对比", "评估", "指标", "样本", "分数", "成本", "时间", "运行", "阶段", "版本",
    "model", "test", "eval", "run", "base", "task", "data", "train", "branch",
    "baseline", "result", "score", "metric", "experiment", "policy", "check", "with",
    "from", "that", "this", "only", "still", "next", "after", "before", "into",
})


def _as_dict(val: Any) -> dict[str, Any]:
    return val if isinstance(val, dict) else {}


def _dict_list(val: Any) -> list[dict[str, Any]]:
    return [x for x in val if isinstance(x, dict)] if isinstance(val, list) else []


def _str_list(val: Any) -> list[str]:
    if not isinstance(val, list):
        return []
    return [str(x) for x in val if x is not None and not isinstance(x, (dict, list))]


def tokenize(text: str) -> list[str]:
    """Tokenize mixed English/code identifiers and CJK text with zero external dependencies."""
    if not isinstance(text, str) or not text:
        return []
    tokens: list[str] = []
    for m in _ASCII_TOKEN_RE.finditer(text):
        tok = m.group(0).lower().strip("._/-")
        if not tok:
            continue
        tokens.append(tok)
        sub_parts = _ASCII_SUB_RE.findall(tok)
        if len(sub_parts) > 1:
            for sp in sub_parts:
                if len(sp) >= 2 or sp.isdigit():
                    tokens.append(sp)
    for m in _CJK_RUN_RE.finditer(text):
        run = m.group(0)
        for ch in run:
            tokens.append(ch)
        if len(run) >= 2:
            for i in range(len(run) - 1):
                tokens.append(run[i : i + 2])
    return tokens


def _branch_ancestors(
    by_id: dict[str, dict[str, Any]],
    branch_id: str,
    *,
    parents_map: dict[str, list[str]] | None = None,
) -> list[str]:
    # Traverse breadth-first, then emit root-most layers first as in legacy recall.
    seen = {branch_id}
    levels = []
    layer = [branch_id]
    while layer:
        parents = []
        for bid in layer:
            p_list = parents_map.get(bid, ()) if parents_map is not None else branch_parents(by_id.get(bid, {}))
            for pid in p_list:
                if pid not in seen and pid in by_id:
                    seen.add(pid)
                    parents.append(pid)
        levels.append(parents)
        layer = parents
    chain = [pid for level in reversed(levels) for pid in level]
    return chain


def _domain_tokens(text: str) -> set[str]:
    out: set[str] = set()
    for tok in tokenize(text):
        if len(tok) < 2 or tok in _GENERIC_STOPWORDS:
            continue
        if tok.isdigit():
            continue
        out.add(tok)
    return out


def resolve_exploration_axes(state: dict[str, Any]) -> list[dict[str, str]]:
    """Resolve exploration axes definitions for a project (explicit -> legacy-aware -> universal)."""
    state = _as_dict(state)
    raw_axes = state.get("exploration_axes")
    if isinstance(raw_axes, list) and raw_axes:
        cleaned = [
            {
                "id": str(a["id"]).strip().lower(),
                "label": str(a.get("label") or a["id"]).strip(),
                "en": str(a.get("en") or a.get("label") or a["id"]).strip(),
                "desc": str(a.get("desc") or "").strip(),
            }
            for a in raw_axes
            if isinstance(a, dict) and str(a.get("id") or "").strip()
        ]
        if cleaned:
            return cleaned

    branches = _dict_list(state.get("branches"))
    used_axes = {
        str(a).strip().lower()
        for b in branches
        for a in (b.get("axes") if isinstance(b.get("axes"), list) else ())
        if isinstance(a, str) and str(a).strip()
    }
    legacy_only_ids = {"base_model", "algorithm", "protocol", "policy"}
    new_only_ids = {"model", "objective", "hparam", "strategy"}
    if (used_axes & legacy_only_ids) and not (used_axes & new_only_ids):
        # Preserve clean 7-axis view for existing v0.2 boards using legacy axis IDs.
        return [
            dict(LEGACY_EXPLORATION_AXES["base_model"]),
            dict(LEGACY_EXPLORATION_AXES["algorithm"]),
            {"id": "data", "label": "数据与题池", "en": "Data & Pool", "desc": "Dataset curation, filtering, and replay"},
            dict(LEGACY_EXPLORATION_AXES["protocol"]),
            dict(LEGACY_EXPLORATION_AXES["policy"]),
            {"id": "infra", "label": "工程与安全护栏", "en": "Infra & Safety", "desc": "Timeouts, reliability, and guardrails"},
            {"id": "eval", "label": "评测与口径校准", "en": "Eval & Calibration", "desc": "Benchmarks, held-out splits, and audits"},
        ]
    return [dict(a) for a in DEFAULT_EXPLORATION_AXES]


def compute_orthogonal_coverage(state: dict[str, Any]) -> dict[str, Any]:
    """Axis coverage & over-concentration detector (zero fabrication)."""
    state = _as_dict(state)
    branches = _dict_list(state.get("branches"))
    beliefs = _dict_list(state.get("beliefs"))
    axes_defs = resolve_exploration_axes(state)

    axis_map: dict[str, dict[str, Any]] = {}
    ordered_ids: list[str] = []
    for ad in axes_defs:
        aid = str(ad["id"]).strip().lower()
        if not aid or aid in axis_map:
            continue
        ordered_ids.append(aid)
        axis_map[aid] = {
            "id": aid,
            "label": str(ad.get("label") or aid),
            "en": str(ad.get("en") or ad.get("label") or aid),
            "desc": str(ad.get("desc") or ""),
            "total": 0,
            "completed": 0,
            "running": 0,
            "planned": 0,
            "positive": 0,
            "diminishing_or_negative": 0,
            "branch_ids": [],
            "dots": [],
        }

    neg_belief_branches: set[str] = set()
    for bel in beliefs:
        if bel.get("status") in ("refuted", "weakened"):
            for bid in _str_list(bel.get("branch_ids")):
                neg_belief_branches.add(bid)

    tagged_branches = 0
    for br in branches:
        bid = str(br.get("id") or "")
        st = str(br.get("status") or "planned")
        b_axes = br.get("axes") if isinstance(br.get("axes"), list) else []
        clean_axes = [str(a).strip().lower() for a in b_axes if isinstance(a, str) and str(a).strip()]
        if not clean_axes:
            continue
        tagged_branches += 1
        is_dim = (
            st in ("failed", "abandoned")
            or (st == "paused" and br.get("hygiene_status") != "parked_intentional")
            or (bid in neg_belief_branches)
        )
        is_pos = st == "completed" and not is_dim
        dot_color = (
            "var(--sky)" if st == "running"
            else ("var(--rose)" if is_dim else ("var(--emerald)" if is_pos else "var(--text-3)"))
        )
        for aid in clean_axes:
            if aid not in axis_map:
                leg = LEGACY_EXPLORATION_AXES.get(aid) or {}
                ordered_ids.append(aid)
                axis_map[aid] = {
                    "id": aid,
                    "label": str(leg.get("label") or aid),
                    "en": str(leg.get("en") or aid),
                    "desc": str(leg.get("desc") or ""),
                    "total": 0,
                    "completed": 0,
                    "running": 0,
                    "planned": 0,
                    "positive": 0,
                    "diminishing_or_negative": 0,
                    "branch_ids": [],
                    "dots": [],
                }
            slot = axis_map[aid]
            slot["total"] += 1
            if bid and bid not in slot["branch_ids"]:
                slot["branch_ids"].append(bid)
            slot["dots"].append(dot_color)
            if st == "completed":
                slot["completed"] += 1
            elif st == "running":
                slot["running"] += 1
            elif st in ("planned", "paused"):
                slot["planned"] += 1
            if is_pos:
                slot["positive"] += 1
            if is_dim:
                slot["diminishing_or_negative"] += 1

    denom = max(1, tagged_branches)
    rows: list[dict[str, Any]] = []
    collinear_axes: list[str] = []
    blank_axes: list[str] = []
    covered = 0
    for aid in ordered_ids:
        slot = axis_map[aid]
        share = round(slot["total"] / denom, 3) if tagged_branches > 0 else 0.0
        slot["share"] = share
        if slot["total"] >= 3 and (slot["diminishing_or_negative"] >= 2 or (share >= 0.4 and slot["diminishing_or_negative"] >= 1)):
            status = "collinear"
            collinear_axes.append(aid)
        elif slot["positive"] >= 1 and slot["diminishing_or_negative"] == 0:
            status = "breakthrough"
        elif slot["total"] == 0 or slot["completed"] == 0:
            status = "blank"
            blank_axes.append(aid)
        else:
            status = "balanced"
        if slot["completed"] > 0 or slot["running"] > 0:
            covered += 1
        slot["status"] = status
        rows.append(slot)

    return {
        "has_axes_tagged": tagged_branches > 0,
        "has_axes": tagged_branches > 0,
        "tagged_branches": tagged_branches,
        "total_branches": len(branches),
        "covered_count": covered,
        "covered": covered,
        "total_axes": len(rows),
        "collinear_axes": collinear_axes,
        "blank_axes": blank_axes,
        "axes": rows,
    }


def compute_preflight_warnings(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Nesterov lookahead pre-flight trap matching (Explicit -> Lineage -> Guarded lexical fallback)."""
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    branches = _dict_list(state.get("branches"))
    beliefs = _dict_list(state.get("beliefs"))
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}

    grave_nodes = [n for n in nodes if n.get("is_graveyard") or n.get("status") == "invalidated"]
    neg_beliefs = [b for b in beliefs if b.get("status") in ("refuted", "weakened")]

    out: list[dict[str, Any]] = []
    for br in branches:
        bid = str(br.get("id") or "")
        st = str(br.get("status") or "planned")
        if st not in ("running", "planned", "paused"):
            continue
        pf = br.get("preflight") if isinstance(br.get("preflight"), dict) else {}
        checked = {x for x in _str_list(pf.get("checked_traps"))}
        explicit_warns = _dict_list(pf.get("warnings"))

        items: list[dict[str, Any]] = []
        seen_refs: set[str] = set()

        # Priority 1: Explicit branch.preflight.warnings
        for w in explicit_warns:
            ref_id = str(w.get("ref_id") or "")
            if ref_id:
                seen_refs.add(ref_id)
            items.append({
                "branch_id": bid,
                "branch_title": br.get("title") or bid,
                "ref_id": ref_id,
                "ref_kind": w.get("ref_kind") or "belief",
                "severity": w.get("severity") or "warn",
                "source": "explicit",
                "note": str(w.get("note") or ""),
            })

        # Priority 2: Lineage hits (self + ancestors linked refuted/weakened beliefs & graveyard nodes)
        anc_chain = _branch_ancestors(branch_by_id, bid) + [bid]
        anc_set = set(anc_chain)
        for bel in neg_beliefs:
            bel_id = str(bel.get("id") or "")
            if not bel_id or bel_id in seen_refs or bel_id in checked:
                continue
            bel_branches = set(_str_list(bel.get("branch_ids")))
            if bel_branches & anc_set:
                seen_refs.add(bel_id)
                items.append({
                    "branch_id": bid,
                    "branch_title": br.get("title") or bid,
                    "ref_id": bel_id,
                    "ref_kind": "belief",
                    "severity": "blocker" if bel.get("status") == "refuted" else "warn",
                    "source": "lineage",
                    "note": str(bel.get("claim") or "")[:140],
                })

        for abid in anc_chain:
            ab = branch_by_id.get(abid)
            if not ab:
                continue
            for nid in _str_list(ab.get("node_ids")):
                nd = node_by_id.get(nid)
                if nd and (nd.get("is_graveyard") or nd.get("status") == "invalidated"):
                    if nid in seen_refs or nid in checked:
                        continue
                    seen_refs.add(nid)
                    items.append({
                        "branch_id": bid,
                        "branch_title": br.get("title") or bid,
                        "ref_id": nid,
                        "ref_kind": "graveyard",
                        "severity": "warn",
                        "source": "lineage",
                        "note": str(nd.get("graveyard_reason") or nd.get("plain_name") or nid)[:140],
                    })

        # Priority 3: Guarded lexical overlap fallback ONLY when no explicit preflight warnings exist
        if not explicit_warns:
            br_text = " ".join([
                str(br.get("title") or ""),
                str(br.get("rationale") or ""),
                str(br.get("changes") or ""),
                str(br.get("decision_gate") or ""),
            ])
            br_toks = _domain_tokens(br_text)
            auto_added = 0
            if len(br_toks) >= 2:
                for gnd in grave_nodes:
                    gid = str(gnd.get("id") or "")
                    if not gid or gid in seen_refs or gid in checked:
                        continue
                    ovt = gnd.get("old_vs_truth") if isinstance(gnd.get("old_vs_truth"), dict) else {}
                    g_toks = _domain_tokens(" ".join([
                        str(gnd.get("plain_name") or ""),
                        str(gnd.get("graveyard_reason") or ""),
                        str(ovt.get("truth") or ""),
                    ]))
                    shared = br_toks & g_toks
                    if len(shared) >= 2:
                        seen_refs.add(gid)
                        items.append({
                            "branch_id": bid,
                            "branch_title": br.get("title") or bid,
                            "ref_id": gid,
                            "ref_kind": "graveyard",
                            "severity": "warn",
                            "source": "auto_hint",
                            "note": f"Auto-hint (shared: {', '.join(sorted(shared)[:3])}): {str(gnd.get('graveyard_reason') or gnd.get('plain_name') or gid)[:110]}",
                            "zh_note": f"自动提示（重叠词 {', '.join(sorted(shared)[:3])}）：{str(gnd.get('graveyard_reason') or gnd.get('plain_name') or gid)[:110]}",
                        })
                        auto_added += 1
                        if auto_added >= 2:
                            break
                if auto_added < 2:
                    for bel in neg_beliefs:
                        bel_id = str(bel.get("id") or "")
                        if not bel_id or bel_id in seen_refs or bel_id in checked:
                            continue
                        b_toks = _domain_tokens(str(bel.get("claim") or "") + " " + " ".join(_str_list(bel.get("tags"))))
                        shared = br_toks & b_toks
                        if len(shared) >= 2:
                            seen_refs.add(bel_id)
                            items.append({
                                "branch_id": bid,
                                "branch_title": br.get("title") or bid,
                                "ref_id": bel_id,
                                "ref_kind": "belief",
                                "severity": "warn",
                                "source": "auto_hint",
                                "note": f"Auto-hint (shared: {', '.join(sorted(shared)[:3])}): {str(bel.get('claim') or '')[:110]}",
                                "zh_note": f"自动提示（重叠词 {', '.join(sorted(shared)[:3])}）：{str(bel.get('claim') or '')[:110]}",
                            })
                            auto_added += 1
                            if auto_added >= 2:
                                break
        out.extend(items)
    sev_rank = {"blocker": 0, "warn": 1, "info": 2}
    out.sort(key=lambda x: (sev_rank.get(str(x.get("severity")), 2), str(x.get("branch_id"))))
    return out


def is_session_stale(session: dict[str, Any], now_ts: float) -> bool:
    if not isinstance(session, dict) or session.get("status") != "active":
        return False
    heartbeat = parse_iso_ts(session.get("last_heartbeat_at"))
    if heartbeat is None:
        heartbeat = parse_iso_ts(session.get("claimed_at"))
    ttl = session.get("ttl_sec")
    return (
        heartbeat is not None and isinstance(ttl, (int, float))
        and not isinstance(ttl, bool) and now_ts - heartbeat > ttl
    )


def compute_weight_decay_items(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    now_ts: float | None = None,
) -> list[dict[str, Any]]:
    """Report hygiene issues using the same instant as the session view."""
    snapshot_time = time.time() if now_ts is None else now_ts
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    sessions = _dict_list(sessions)
    branches = _dict_list(state.get("branches"))
    beliefs = _dict_list(state.get("beliefs"))
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}
    session_by_id = {str(s.get("session_id")): s for s in sessions if s.get("session_id")}
    graveyard_ids = {str(n.get("id")) for n in nodes if n.get("id") and (n.get("is_graveyard") or n.get("status") == "invalidated")}

    items: list[dict[str, Any]] = []

    # 1. graveyard_leak
    for bel in beliefs:
        bid = str(bel.get("id") or "")
        st = str(bel.get("status") or "hypothesis")
        bel_branches = _str_list(bel.get("branch_ids"))
        bad_sup = [nid for nid in _str_list(bel.get("supporting_nodes")) if nid in graveyard_ids]
        if bad_sup and st not in ("refuted", "superseded"):
            items.append({
                "kind": "graveyard_leak",
                "severity": "blocker",
                "target_kind": "belief",
                "target_id": bid,
                "branch_id": bel_branches[0] if bel_branches else None,
                "title": f"Belief {bid} cites invalidated graveyard node(s): {', '.join(bad_sup)}",
                "action": "Downgrade to weakened/refuted or remove invalid supporting node(s)",
                "zh_title": f"信念 {bid} 引用了墓地节点 {', '.join(bad_sup)}",
                "zh_action": "降级为 weakened/refuted 或移除无效支持节点",
            })
    for br in branches:
        if br.get("status") not in ("running", "planned", "paused"):
            continue
        bad = [nid for nid in _str_list(br.get("node_ids")) if nid in graveyard_ids]
        if bad:
            items.append({
                "kind": "graveyard_leak",
                "severity": "info",
                "target_kind": "branch",
                "target_id": str(br.get("id") or ""),
                "branch_id": str(br.get("id") or ""),
                "title": f"Active branch {br.get('title') or br.get('id')} still references invalidated node(s): {', '.join(bad)}",
                "action": "Verify if kept intentionally as a counter-example; otherwise detach from active branch",
                "zh_title": f"分支 {br.get('title') or br.get('id')} 仍关联已作废节点 {', '.join(bad)}",
                "zh_action": "确认是否仅作反面对照，否则移出活跃分支列表",
            })

    # 2. belief_drift
    for bel in beliefs:
        bid = str(bel.get("id") or "")
        st = str(bel.get("status") or "hypothesis")
        bel_branches = _str_list(bel.get("branch_ids"))
        sup = _str_list(bel.get("supporting_nodes"))
        con = _str_list(bel.get("contradicting_nodes"))
        if con and not sup and st in ("supported", "hypothesis", "weakened"):
            items.append({
                "kind": "belief_drift",
                "severity": "warn",
                "target_kind": "belief",
                "target_id": bid,
                "branch_id": bel_branches[0] if bel_branches else None,
                "title": f"Belief {bid} has only contradicting evidence ({', '.join(con)}) while still marked '{st}'",
                "action": "Decay status to refuted or attach supporting evidence",
                "zh_title": f"信念 {bid} 仅存反证 ({', '.join(con)}) 却仍停在 {st}",
                "zh_action": "衰减状态为 refuted 或补充正例证据",
            })
        unrun_sup = []
        for nid in sup:
            nd = node_by_id.get(nid)
            if not nd:
                continue
            m = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
            comp = m.get("completed")
            if nd.get("status") == "planned" or (nd.get("status") in ("paused", "queued") and (not isinstance(comp, (int, float)) or isinstance(comp, bool) or comp <= 0)):
                unrun_sup.append(nid)
        if unrun_sup:
            items.append({
                "kind": "belief_drift",
                "severity": "warn",
                "target_kind": "belief",
                "target_id": bid,
                "branch_id": bel_branches[0] if bel_branches else None,
                "title": f"Belief {bid} cites unexecuted node(s) {', '.join(unrun_sup)} as empirical support",
                "action": "Remove from supporting_nodes and record as static prior/rationale instead",
                "zh_title": f"信念 {bid} 将未运行节点 {', '.join(unrun_sup)} 作为实证支持",
                "zh_action": "移出 supporting_nodes，改记为静态审计/前置依据",
            })

    # 3. zombie_branch (skip hygiene_status == "parked_intentional")
    for br in branches:
        bid = str(br.get("id") or "")
        st = str(br.get("status") or "planned")
        if st not in ("paused", "planned"):
            continue
        if br.get("hygiene_status") == "parked_intentional":
            continue
        pid = br.get("parent_id")
        parent = branch_by_id.get(str(pid)) if pid else None
        if not parent or parent.get("status") != "completed":
            continue
        nids = _str_list(br.get("node_ids"))
        any_progress = False
        for nid in nids:
            nd = node_by_id.get(nid)
            if not nd:
                continue
            m = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
            comp = m.get("completed")
            if nd.get("status") in ("completed", "done", "running") or (isinstance(comp, (int, float)) and comp > 0):
                any_progress = True
                break
        if not any_progress and br.get("priority") in ("low", "normal"):
            items.append({
                "kind": "zombie_branch",
                "severity": "warn",
                "target_kind": "branch",
                "target_id": bid,
                "branch_id": bid,
                "title": f"Stalled branch {br.get('title') or bid} ({st}, 0 progress) after parent completed",
                "action": "Launch validation, archive/abandon, or mark hygiene_status='parked_intentional'",
                "zh_title": f"滞留分支 {br.get('title') or bid} ({st}, 0 进展)，父分支已完成",
                "zh_action": "启动验证、归档关闭，或显式标为「有意暂缓 (parked_intentional)」",
            })

    # 4. stale_node_label (bilingual EN + ZH)
    stale_lbl_re = re.compile(r"实时|运行中|刚纳管|\blive\b|\brunning\b|just adopted", re.IGNORECASE)
    for nd in nodes:
        nid = str(nd.get("id") or "")
        st = str(nd.get("status") or "")
        if nd.get("is_graveyard") or st == "invalidated":
            continue
        m = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
        comp = m.get("completed")
        is_zero_idle = st in ("planned", "paused") and (not isinstance(comp, (int, float)) or comp <= 0)
        is_terminal = st in ("completed", "done", "stopped")
        conf = str(nd.get("confidence") or "")
        clbl = str(nd.get("confidence_label") or "")
        if (is_terminal or is_zero_idle) and (conf == "live" or stale_lbl_re.search(clbl)):
            items.append({
                "kind": "stale_node_label",
                "severity": "warn",
                "target_kind": "node",
                "target_id": nid,
                "title": f"Node {nid} ({st}) still carries stale live label (confidence={conf or '-'} / {clbl or '-'})",
                "action": "Update confidence to verified/planned and clear stale live wording",
                "zh_title": f"节点 {nid} ({st}) 仍挂过期标记 confidence={conf or '-'} / {clbl or '-'}",
                "zh_action": "刷新为 verified/planned 并清理陈旧实时文案",
            })

    # 5. stale_session
    for br in branches:
        oid = br.get("owner_session_id")
        if not oid:
            continue
        sess = session_by_id.get(str(oid))
        if sess and sess.get("status") in ("handed_off", "closed"):
            items.append({
                "kind": "stale_session",
                "severity": "warn",
                "target_kind": "branch",
                "target_id": str(br.get("id") or ""),
                "branch_id": str(br.get("id") or ""),
                "title": f"Branch {br.get('title') or br.get('id')} is still owned by closed session {oid} ({sess.get('status')})",
                "action": "Clear owner or hand off to an active session",
                "zh_title": f"分支 {br.get('title') or br.get('id')} 仍归属已结束会话 {oid} ({sess.get('status')})",
                "zh_action": "清空或交接给当前活跃会话",
            })
    for sess in sessions:
        # A legacy snapshot may already have a stale flag but no diagnostics.
        stale = sess.get("is_stale") if now_ts is None else None
        if stale is None:
            stale = is_session_stale(sess, snapshot_time)
        if stale:
            items.append({
                "kind": "stale_session",
                "severity": "warn",
                "target_kind": "session",
                "target_id": str(sess.get("session_id") or ""),
                "title": f"Session {sess.get('session_id')} heartbeat exceeded TTL",
                "action": "Renew or release the claim in the Sessions drawer",
                "zh_title": f"会话 {sess.get('session_id')} 心跳已超期",
                "zh_action": "在会话面板确认续约或释放",
            })

    sev_rank = {"blocker": 0, "warn": 1, "info": 2}
    items.sort(key=lambda x: (sev_rank.get(str(x.get("severity")), 2), str(x.get("kind")), str(x.get("target_id"))))
    return items


def compute_diagnostics(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    meta: dict[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Single canonical backend diagnostics bundle consumed by Web UI, CLI, MCP & static export."""
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    sessions = _dict_list(sessions)
    meta = meta if isinstance(meta, dict) else None
    branches = _dict_list(state.get("branches"))
    beliefs = _dict_list(state.get("beliefs"))
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    axes_defs = resolve_exploration_axes(state)
    coverage = compute_orthogonal_coverage(state)
    preflight = compute_preflight_warnings(state, nodes)
    hygiene = compute_weight_decay_items(state, nodes, sessions, now_ts=now_ts)

    # Precompute momentum chains for every branch
    parents_map = {bid: branch_parents(b) for bid, b in branch_by_id.items()}
    refuted_branches = {
        x
        for bel in beliefs
        if bel.get("status") == "refuted"
        for x in _str_list(bel.get("branch_ids"))
    }
    momentum: dict[str, dict[str, Any]] = {}
    for br in branches:
        bid = str(br.get("id") or "")
        if not bid:
            continue
        anc_ids = _branch_ancestors(branch_by_id, bid, parents_map=parents_map) + [bid]
        hops = [
            {"id": aid, "title": str((branch_by_id.get(aid) or {}).get("title") or aid)}
            for aid in anc_ids
            if aid in branch_by_id
        ]
        st = str(br.get("status") or "planned")
        neg_cnt = 0
        pos_cnt = 0
        for aid in anc_ids:
            ab = branch_by_id.get(aid) or {}
            ast = str(ab.get("status") or "planned")
            has_ref = aid in refuted_branches
            if ast in ("failed", "abandoned") or has_ref:
                neg_cnt += 1
            elif ast == "completed":
                pos_cnt += 1
        if st in ("failed", "abandoned") or (neg_cnt >= 2 and pos_cnt == 0):
            tone, zh_lbl, en_lbl = "pill-failed", "↘ 负向 / 需变轨", "↘ Negative / Pivot"
        elif st == "running":
            tone, zh_lbl, en_lbl = "pill-running", "→ 推进中", "→ In Progress"
        elif pos_cnt >= 2 and neg_cnt == 0:
            tone, zh_lbl, en_lbl = "pill-done", "↗ 持续正向", "↗ Sustaining Gain"
        elif neg_cnt >= 1 and pos_cnt >= 1:
            tone, zh_lbl, en_lbl = "pill-queued", "↱ 变轨修正", "↱ Pivoted"
        else:
            tone, zh_lbl, en_lbl = "pill-planned", "• 待验证", "• Unverified"
        momentum[bid] = {
            "tone": tone,
            "label": zh_lbl,
            "en_label": en_lbl,
            "hops": hops,
        }

    # Precompute step-plan qualitative priority verdicts
    step_plans: dict[str, dict[str, Any]] = {}
    for br in branches:
        bid = str(br.get("id") or "")
        if not bid:
            continue
        sp = br.get("step_plan") if isinstance(br.get("step_plan"), dict) else {}
        g = sp.get("gain_score")
        c = sp.get("cost_score")
        risk = str(sp.get("risk_level") or "").lower()
        if isinstance(g, int) and isinstance(c, int):
            net = g - c - (1 if risk == "high" else 0)
            if net >= 2:
                tier, zh_lbl, en_lbl, pill = "high", "高性价比 · 优先推进", "High Leverage", "pill-done"
            elif net >= 0:
                tier, zh_lbl, en_lbl, pill = "mid", "均衡推进", "Balanced", "pill-running"
            else:
                tier, zh_lbl, en_lbl, pill = "low", "高成本 / 高风险", "High Cost / Risk", "pill-failed"
            score = net + 10
        else:
            pri = str(br.get("priority") or "normal")
            if pri == "P0":
                tier, zh_lbl, en_lbl, pill, score = "high", "P0 主线 · 待补成本", "P0 · Fill Plan", "pill-p0", 8
            elif pri == "P1":
                tier, zh_lbl, en_lbl, pill, score = "mid", "P1 候选", "P1 Candidate", "pill-queued", 5
            else:
                tier, zh_lbl, en_lbl, pill, score = "tbd", "待补收益/成本", "Plan TBD", "pill-muted", 2
        step_plans[bid] = {
            "tier": tier,
            "score": score,
            "label": zh_lbl,
            "en_label": en_lbl,
            "pill_cls": pill,
        }

    from .handoff_audit import compute_handoff_audit
    handoff_bundle = compute_handoff_audit(state, nodes, meta)

    has_data = bool(
        coverage.get("has_axes_tagged")
        or preflight
        or hygiene
        or (handoff_bundle.get("freshness") or {}).get("conflict_count", 0) > 0
        or (isinstance(state.get("exploration_axes"), list) and len(state["exploration_axes"]) > 0)
        or any(isinstance(b.get("step_plan"), dict) or isinstance(b.get("preflight"), dict) for b in branches)
    )
    return {
        "has_data": has_data,
        "axes_defs": axes_defs,
        "coverage": coverage,
        "preflight": preflight,
        "hygiene": hygiene,
        "momentum": momentum,
        "step_plans": step_plans,
        "metric_spec": handoff_bundle["metric_spec"],
        "comparability": handoff_bundle["comparability"],
        "freshness": handoff_bundle["freshness"],
        "handoff": handoff_bundle["handoff"],
    }


def compute_branch_completeness(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    detail_level: str = "full",
) -> list[dict[str, Any]]:
    """Check P0 run links and, in full mode, comparison tables and milestone takeaways."""
    mode = "lite" if str(detail_level or "full").strip().lower() == "lite" else "full"
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    branches = _dict_list(state.get("branches"))
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}

    issues: list[dict[str, Any]] = []
    for br in branches:
        bid = str(br.get("id") or "")
        st = str(br.get("status") or "planned")
        pri = str(br.get("priority") or "normal")
        if not bid or st not in ("running", "completed") or pri != "P0":
            continue

        findings = br.get("findings") or []
        findings_count = len(findings) if isinstance(findings, list) else 0
        if findings_count < 3 and (mode == "lite" or st != "completed"):
            continue

        anc_ids = _branch_ancestors(branch_by_id, bid)
        ancestor_node_ids: set[str] = set()
        for aid in anc_ids:
            ab = branch_by_id.get(aid) or {}
            for nid in _str_list(ab.get("node_ids")):
                ancestor_node_ids.add(nid)

        own_nodes = [
            nid
            for nid in _str_list(br.get("node_ids"))
            if nid in node_by_id
            and not node_by_id[nid].get("is_baseline")
            and nid not in ancestor_node_ids
        ]

        ct = br.get("comparison_table")
        has_ct = isinstance(ct, dict) and bool(ct.get("rows"))
        et = br.get("extra_tables")
        has_et = isinstance(et, list) and any(isinstance(t, dict) and bool(t.get("rows")) for t in et)
        metric_nodes = [
            nid for nid in own_nodes
            if not node_by_id[nid].get("is_graveyard")
            and node_by_id[nid].get("status") != "invalidated"
            and isinstance(node_by_id[nid].get("metrics"), dict)
            and bool(node_by_id[nid]["metrics"])
        ]
        # Branches with >=2 own metric-bearing nodes automatically project an auto-derived comparison table
        # only for view kinds handled by projector._synthesize_branch_table.
        vk = str(br.get("view_kind") or "summary").strip()
        can_auto_table = vk in ("", "summary", "comparison_table")
        has_table = has_ct or has_et or (can_auto_table and len(metric_nodes) >= 2)
        has_takeaway = bool(str(br.get("takeaway") or "").strip())

        missing: list[str] = []
        reasons: list[str] = []
        if findings_count >= 3 and not own_nodes:
            missing.append("nodes")
            reasons.append(f"{findings_count} findings logged but 0 own non-baseline run nodes linked")
        if mode == "full" and not has_table and ((st == "completed" and findings_count >= 4) or findings_count >= 6):
            missing.append("comparison_table")
            reasons.append(f"{findings_count} findings logged without a structured comparison_table")
        if (mode == "full" and st == "completed" and not has_takeaway
                and (findings_count or own_nodes or _MILESTONE_TAG_RE.search(str(br.get("title") or "")))):
            missing.append("takeaway")
            reasons.append("completed P0 milestone has no takeaway")

        if reasons:
            issues.append({
                "branch_id": bid,
                "title": str(br.get("title") or bid),
                "status": st,
                "priority": pri,
                "findings_count": findings_count,
                "own_nodes_count": len(own_nodes),
                "has_comparison_table": has_table,
                "missing": missing,
                "reasons": reasons,
            })
    return issues


def compute_north_star_drift(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Detect stale or dangling north_star pointers (active_node_id / milestone tag mismatch)."""
    state = _as_dict(state)
    nodes = _dict_list(nodes)
    ns = state.get("north_star") if isinstance(state.get("north_star"), dict) else {}
    branches = _dict_list(state.get("branches"))
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}
    running_nodes = [
        n for n in nodes
        if n.get("id") and n.get("status") == "running" and not n.get("is_graveyard")
    ]
    running_p0 = [b for b in branches if b.get("status") == "running" and b.get("priority") == "P0"]

    issues: list[dict[str, Any]] = []
    aid = str(ns.get("active_node_id") or "").strip()
    if aid:
        nd = node_by_id.get(aid)
        if nd is None:
            issues.append({
                "kind": "dangling_active_node",
                "field": "north_star.active_node_id",
                "value": aid,
                "detail": f"north_star.active_node_id '{aid}' does not match any known node",
            })
        else:
            nst = str(nd.get("status") or "")
            if nd.get("is_graveyard") or nst == "invalidated":
                issues.append({
                    "kind": "graveyard_active_node",
                    "field": "north_star.active_node_id",
                    "value": aid,
                    "detail": f"north_star.active_node_id '{aid}' points to an invalidated/graveyard node",
                })
            elif nst in ("completed", "done", "failed", "abandoned", "stopped") and running_nodes:
                cands = [str(n["id"]) for n in running_nodes[:3]]
                issues.append({
                    "kind": "stale_active_node",
                    "field": "north_star.active_node_id",
                    "value": aid,
                    "running_candidates": cands,
                    "detail": f"north_star.active_node_id '{aid}' is {nst}, while running node(s) exist: {', '.join(cands)}",
                })

    p0_q = str(ns.get("p0_question") or "")
    ns_tags = {m.group(1).upper() for m in _MILESTONE_TAG_RE.finditer(p0_q)}
    if ns_tags and running_p0:
        running_tags: set[str] = set()
        terminal_tags: set[str] = set()
        for br in branches:
            title = str(br.get("title") or "")
            tags = {m.group(1).upper() for m in _MILESTONE_TAG_RE.finditer(title)}
            if not tags:
                continue
            bst = str(br.get("status") or "")
            if bst == "running":
                running_tags |= tags
            elif bst in ("completed", "abandoned", "failed"):
                terminal_tags |= tags
        if not (ns_tags & running_tags) and (ns_tags & terminal_tags):
            newer_branches = [
                str(b.get("id"))
                for b in running_p0
                if {m.group(1).upper() for m in _MILESTONE_TAG_RE.finditer(str(b.get("title") or ""))} - ns_tags
            ]
            if newer_branches:
                tags_s = ", ".join(sorted(ns_tags))
                issues.append({
                    "kind": "stale_p0_milestone",
                    "field": "north_star.p0_question",
                    "value": tags_s,
                    "running_p0_branches": newer_branches[:3],
                    "detail": f"north_star.p0_question cites finished milestone [{tags_s}] while running P0 branch(es) exist: {', '.join(newer_branches[:3])}",
                })

    return issues
