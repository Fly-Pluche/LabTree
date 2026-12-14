"""Zero-dependency Research Memory retrieval (recall) & analytical reflection (reflect).

Combines four complementary signals without any external database, vector index,
or LLM API key:
1. Lexical BM25 over English/alphanumeric tokens + CJK unigrams & bigrams.
2. Experiment DAG graph expansion (ancestor pivot rationale, child forks, linked nodes & beliefs).
3. Priority & recency weighting (P0/running branches, evolving beliefs, recent actions).
4. Mandatory Graveyard safety warnings so agents never compare against invalidated numbers.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .schema import DEFAULT_EXPLORATION_AXES, LEGACY_EXPLORATION_AXES, finding_to_text, parse_iso_ts

_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_ASCII_SUB_RE = re.compile(r"[A-Za-z0-9]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")

_GENERIC_STOPWORDS = frozenset({
    "模型", "实验", "基线", "评测", "通过", "效果", "结果", "测试", "方案", "分支",
    "任务", "数据", "训练", "推理", "验证", "策略", "问题", "方法", "系统", "状态",
    "对比", "评估", "指标", "样本", "分数", "成本", "时间", "运行", "阶段", "版本",
    "model", "test", "eval", "run", "base", "task", "data", "train", "branch",
    "baseline", "result", "score", "metric", "experiment", "policy", "check", "with",
    "from", "that", "this", "only", "still", "next", "after", "before", "into",
})

_BELIEF_ICON = {
    "supported": "✓",
    "weakened": "⚠",
    "refuted": "✗",
    "superseded": "↪",
    "hypothesis": "?",
}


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


def _bm25_scores(
    docs_tokens: list[list[str]],
    query_tokens: list[str],
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    q_unique = list(dict.fromkeys(query_tokens))
    doc_lens = [len(dt) for dt in docs_tokens]
    avgdl = (sum(doc_lens) / n_docs) if n_docs else 1.0
    if avgdl <= 0:
        avgdl = 1.0

    df: Counter[str] = Counter()
    tfs: list[Counter[str]] = []
    for dt in docs_tokens:
        c = Counter(dt)
        tfs.append(c)
        for term in q_unique:
            if c.get(term, 0) > 0:
                df[term] += 1

    scores: list[float] = []
    for idx, c in enumerate(tfs):
        dl = doc_lens[idx]
        s = 0.0
        for term in q_unique:
            freq = c.get(term, 0)
            if freq <= 0:
                continue
            term_df = df.get(term, 0)
            idf = math.log(1.0 + (n_docs - term_df + 0.5) / (term_df + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / avgdl))
            s += idf * ((freq * (k1 + 1.0)) / denom)
        scores.append(s)
    return scores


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


def _branch_ancestors(by_id: dict[str, dict[str, Any]], branch_id: str) -> list[str]:
    chain: list[str] = []
    seen: set[str] = {branch_id}
    cur = (by_id.get(branch_id) or {}).get("parent_id")
    while isinstance(cur, str) and cur.strip():
        pid = cur.strip()
        if pid in seen or pid not in by_id:
            break
        seen.add(pid)
        chain.append(pid)
        cur = (by_id.get(pid) or {}).get("parent_id")
    chain.reverse()
    return chain


def _branch_children(branches: list[dict[str, Any]], branch_id: str) -> list[str]:
    return [
        str(b.get("id"))
        for b in branches
        if isinstance(b, dict) and b.get("id") and str(b.get("parent_id") or "") == branch_id
    ]


def recall_memory(
    payload: dict[str, Any],
    *,
    query: str = "",
    branch_id: str | None = None,
    include_graveyard: bool = True,
    max_chars: int = 2400,
    top_k: int = 8,
) -> dict[str, Any]:
    """Query-focused multi-signal Research Memory recall (BM25 + DAG graph + Graveyard warnings)."""
    state = payload.get("state") or {}
    meta = payload.get("adapter_meta") or {}
    ns = state.get("north_star") or {}
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    nodes = [n for n in (payload.get("nodes") or []) if isinstance(n, dict)]
    beliefs = [b for b in (state.get("beliefs") or []) if isinstance(b, dict)]
    events = [e for e in (payload.get("recent_events") or []) if isinstance(e, dict)]
    queues = [q for q in (payload.get("queues") or []) if isinstance(q, dict)]
    discovered = [d for d in (payload.get("discovered_nodes") or []) if isinstance(d, dict)]

    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}

    q_clean = str(query or "").strip()
    q_tokens = tokenize(q_clean)
    target_bid = str(branch_id).strip() if isinstance(branch_id, str) and branch_id.strip() else None

    # Build unified searchable corpus.
    docs: list[dict[str, Any]] = []

    for b in beliefs:
        bid = str(b.get("id") or "")
        ev_notes = " ".join(str(e.get("note") or "") for e in (b.get("evidence_log") or []) if isinstance(e, dict))
        text = " ".join(
            [
                bid,
                str(b.get("claim") or ""),
                str(b.get("status") or ""),
                " ".join(b.get("tags") or []),
                " ".join(b.get("branch_ids") or []),
                " ".join(b.get("supporting_nodes") or []),
                " ".join(b.get("contradicting_nodes") or []),
                ev_notes,
            ]
        )
        prior = {"refuted": 1.35, "weakened": 1.3, "supported": 1.2, "hypothesis": 1.0, "superseded": 0.7}.get(
            str(b.get("status") or ""), 1.0
        )
        docs.append({
            "kind": "belief",
            "id": bid,
            "item": b,
            "tokens": tokenize(text),
            "prior": prior + min(0.4, 0.1 * int(b.get("proof_count") or 0)),
        })

    for br in branches:
        bid = str(br.get("id") or "")
        sp = br.get("step_plan") if isinstance(br.get("step_plan"), dict) else {}
        pf = br.get("preflight") if isinstance(br.get("preflight"), dict) else {}
        pf_notes = " ".join(
            str(w.get("note") or "")
            for w in (pf.get("warnings") or [])
            if isinstance(w, dict)
        )
        text = " ".join(
            [
                bid,
                str(br.get("title") or ""),
                str(br.get("subtitle") or ""),
                str(br.get("purpose") or ""),
                str(br.get("takeaway") or ""),
                str(br.get("rationale") or ""),
                str(br.get("changes") or ""),
                " ".join(finding_to_text(x) for x in (br.get("findings") or [])),
                " ".join(str(x) for x in (br.get("execution_notes") or [])),
                str(br.get("decision_gate") or ""),
                " ".join(br.get("node_ids") or []),
                " ".join(br.get("axes") or []),
                str(sp.get("warmup_probe") or ""),
                str(sp.get("full_step") or ""),
                str(sp.get("stop_loss_gate") or ""),
                str(sp.get("rollback_anchor") or ""),
                pf_notes,
            ]
        )
        prior = 1.0
        if br.get("status") == "running":
            prior += 0.35
        if br.get("priority") == "P0":
            prior += 0.3
        elif br.get("priority") == "P1":
            prior += 0.15
        if br.get("status") in ("abandoned", "failed"):
            prior += 0.1  # Negative memory has high recall value.
        docs.append({"kind": "branch", "id": bid, "item": br, "tokens": tokenize(text), "prior": prior})

    for nd in nodes:
        nid = str(nd.get("id") or "")
        ovt = nd.get("old_vs_truth") if isinstance(nd.get("old_vs_truth"), dict) else {}
        text = " ".join(
            [
                nid,
                str(nd.get("plain_name") or ""),
                str(nd.get("title") or ""),
                str(nd.get("hypothesis") or ""),
                str(nd.get("config_diff") or ""),
                str(nd.get("pivot_badge") or ""),
                str(nd.get("notes") or ""),
                " ".join(str(c) for c in (nd.get("caveats") or [])),
                str(nd.get("graveyard_reason") or ""),
                str(ovt.get("misleading") or ""),
                str(ovt.get("truth") or ""),
            ]
        )
        prior = 0.9
        if nd.get("is_graveyard"):
            prior = 1.25
        elif nd.get("status") == "running":
            prior = 1.2
        elif nd.get("is_baseline"):
            prior = 1.1
        if nd.get("highlighted"):
            prior += 0.15
        docs.append({"kind": "node", "id": nid, "item": nd, "tokens": tokenize(text), "prior": prior})

    for hl in (state.get("highlights") or []):
        if not isinstance(hl, dict) or not hl.get("quote"):
            continue
        hid = str(hl.get("id") or "")
        text = " ".join([
            str(hl.get("quote") or ""),
            str(hl.get("note") or ""),
            str(hl.get("scope_id") or ""),
            str(hl.get("color") or ""),
        ])
        docs.append({"kind": "highlight", "id": hid, "item": hl, "tokens": tokenize(text), "prior": 1.05})

    for idx, ev in enumerate(events[-60:]):
        text = " ".join(
            [
                str(ev.get("action") or ""),
                str(ev.get("kind") or ""),
                str(ev.get("target_id") or ""),
                str(ev.get("branch_id") or ""),
                str(ev.get("node_id") or ""),
                str(ev.get("session_id") or ""),
                str(ev.get("summary") or ""),
                " ".join(ev.get("tags") or []) if isinstance(ev.get("tags"), list) else "",
            ]
        )
        recency_boost = 0.7 + 0.4 * ((idx + 1) / max(1, min(len(events), 60)))
        docs.append({
            "kind": "event",
            "id": f"r{ev.get('rev', '?')}_{idx}",
            "item": ev,
            "tokens": tokenize(text),
            "prior": recency_boost,
        })

    bm25 = _bm25_scores([d["tokens"] for d in docs], q_tokens) if q_tokens else [0.0] * len(docs)

    # Identify seed branches for DAG graph expansion.
    graph_branches: dict[str, float] = {}
    graph_nodes: dict[str, float] = {}
    graph_ancestors: list[str] = []
    graph_children: list[str] = []

    if target_bid and target_bid in branch_by_id:
        graph_branches[target_bid] = 3.0
        graph_ancestors = _branch_ancestors(branch_by_id, target_bid)
        graph_children = _branch_children(branches, target_bid)
        for anc in graph_ancestors:
            graph_branches[anc] = max(graph_branches.get(anc, 0.0), 1.6)
        for ch in graph_children:
            graph_branches[ch] = max(graph_branches.get(ch, 0.0), 1.4)
    elif q_tokens:
        # Expand around the top lexical branch hit(s) so parent pivot context comes along.
        ranked_br = sorted(
            ((bm25[i], d["id"]) for i, d in enumerate(docs) if d["kind"] == "branch" and bm25[i] > 0),
            reverse=True,
        )
        for score, bid in ranked_br[:2]:
            graph_branches[bid] = max(graph_branches.get(bid, 0.0), 0.9)
            for anc in _branch_ancestors(branch_by_id, bid):
                graph_branches[anc] = max(graph_branches.get(anc, 0.0), 0.65)
            for ch in _branch_children(branches, bid):
                graph_branches[ch] = max(graph_branches.get(ch, 0.0), 0.45)

    for bid, boost in graph_branches.items():
        br = branch_by_id.get(bid)
        if not br:
            continue
        for nid in br.get("node_ids") or []:
            graph_nodes[str(nid)] = max(graph_nodes.get(str(nid), 0.0), boost * 0.6)

    scored: list[dict[str, Any]] = []
    for idx, d in enumerate(docs):
        lex = bm25[idx]
        gboost = 0.0
        kind = d["kind"]
        item = d["item"]

        if kind == "branch":
            gboost = graph_branches.get(d["id"], 0.0)
        elif kind == "node":
            gboost = graph_nodes.get(d["id"], 0.0)
        elif kind == "belief":
            b_branches = [str(x) for x in (item.get("branch_ids") or [])]
            b_nodes = [str(x) for x in (item.get("supporting_nodes") or [])] + [
                str(x) for x in (item.get("contradicting_nodes") or [])
            ]
            for bb in b_branches:
                gboost = max(gboost, graph_branches.get(bb, 0.0) * 0.95)
            for bn in b_nodes:
                gboost = max(gboost, graph_nodes.get(bn, 0.0) * 0.9)
        elif kind == "event":
            ev_br = str(item.get("branch_id") or item.get("target_id") or "")
            if ev_br in graph_branches:
                gboost = graph_branches[ev_br] * 0.6
        elif kind == "highlight":
            sid = str(item.get("scope_id") or "")
            if sid in graph_branches:
                gboost = graph_branches[sid] * 0.75
            elif sid in graph_nodes:
                gboost = graph_nodes[sid] * 0.75

        if q_tokens:
            total = lex * 1.4 + gboost + (0.15 * d["prior"] if (lex > 0 or gboost > 0) else 0.0)
        elif target_bid:
            total = gboost + (0.2 * d["prior"] if gboost > 0 else 0.0)
        else:
            total = d["prior"]

        if total > 0:
            scored.append({
                "kind": kind,
                "id": d["id"],
                "score": round(total, 4),
                "lexical": round(lex, 4),
                "graph_boost": round(gboost, 4),
                "item": item,
            })

    scored.sort(key=lambda x: x["score"], reverse=True)
    clamped_k = max(1, min(int(top_k), 25))

    sel_beliefs = [x for x in scored if x["kind"] == "belief"][: max(3, min(5, clamped_k // 2 + 1))]
    sel_branches = [x for x in scored if x["kind"] == "branch"][: max(3, min(4, clamped_k // 2))]
    sel_nodes = [x for x in scored if x["kind"] == "node" and not x["item"].get("is_graveyard")][: max(3, min(4, clamped_k // 2))]
    sel_events = [x for x in scored if x["kind"] == "event"][:3]
    sel_highlights = [x for x in scored if x["kind"] == "highlight"][:4]

    # Graveyard safety warnings: always include matching graveyard traps (or top traps if graveyard safety enabled).
    graveyard_warnings: list[dict[str, Any]] = []
    if include_graveyard:
        grave_scored = [x for x in scored if x["kind"] == "node" and x["item"].get("is_graveyard")]
        if grave_scored:
            graveyard_warnings = grave_scored[:3]
        else:
            for nd in nodes:
                if nd.get("is_graveyard"):
                    graveyard_warnings.append({
                        "kind": "node",
                        "id": str(nd.get("id") or ""),
                        "score": 0.1,
                        "lexical": 0.0,
                        "graph_boost": 0.0,
                        "item": nd,
                    })
                    if len(graveyard_warnings) >= 2:
                        break

    # Render compact agent-ready text within max_chars budget (highest-leverage safety info first).
    lines: list[str] = [
        f"[LabTree Recall · {state.get('project') or 'project'}] rev={payload.get('rev', 1)}"
        + (f" | q={q_clean!r}" if q_clean else "")
        + (f" | branch={target_bid}" if target_bid else ""),
    ]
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
        anc_str = " -> ".join(graph_ancestors + [target_bid]) if graph_ancestors else target_bid
        ch_str = f" | children={', '.join(graph_children)}" if graph_children else ""
        lines.append(f"DAG Path: {anc_str}{ch_str}")

    if sel_beliefs:
        lines.append("Beliefs (Evolving Observations):")
        for hit in sel_beliefs:
            b = hit["item"]
            ic = _BELIEF_ICON.get(str(b.get("status") or ""), "?")
            sup_n = len(b.get("supporting_nodes") or [])
            con_n = len(b.get("contradicting_nodes") or [])
            proof = int(b.get("proof_count") or 0)
            ev_str = f"proof={proof}, +{sup_n}/-{con_n}"
            lines.append(f"- [{ic} {b.get('status')} | {ev_str}] ({b.get('id')}) {str(b.get('claim') or '')[:160]}")

    if graveyard_warnings:
        lines.append("Graveyard Warnings (DO NOT compare against invalidated runs):")
        for hit in graveyard_warnings:
            nd = hit["item"]
            ovt = nd.get("old_vs_truth") if isinstance(nd.get("old_vs_truth"), dict) else {}
            reason = ovt.get("truth") or nd.get("graveyard_reason") or "Invalidated"
            lines.append(f"- [INVALIDATED] {nd.get('id')} ({nd.get('plain_name') or nd.get('title')}): {str(reason)[:150]}")

    if sel_branches:
        lines.append("Relevant Branches:")
        for hit in sel_branches:
            br = hit["item"]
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

    if sel_nodes:
        lines.append("Relevant Runs/Nodes:")
        for hit in sel_nodes:
            nd = hit["item"]
            m_str = _format_node_metric(nd, meta)
            cav = f" | caveat: {nd['caveats'][0]}" if nd.get("caveats") else ""
            lines.append(f"- {nd.get('id')} [{nd.get('status')}] {nd.get('plain_name') or nd.get('title')}: {m_str}{cav}")

    if sel_events:
        lines.append("Recent Actions/Events:")
        for hit in sel_events:
            ev = hit["item"]
            lines.append(f"- r{ev.get('rev', '?')} {ev.get('action')} {ev.get('target_id') or ''}: {str(ev.get('summary') or '')[:120]}")

    hl_branches = [b for b in branches if isinstance(b, dict) and b.get("highlighted")]
    hl_nodes = [n for n in nodes if isinstance(n, dict) and n.get("highlighted")]
    if hl_branches or hl_nodes or sel_highlights:
        lines.append("Highlights:")
        for hb in hl_branches[:3]:
            note_s = f" — {str(hb.get('highlight_note') or '')[:90]}" if hb.get("highlight_note") else ""
            lines.append(f"- ★ branch {hb.get('id')} [{hb.get('highlight_color') or 'amber'}] {hb.get('title')}{note_s}")
        for hn in hl_nodes[:2]:
            note_s = f" — {str(hn.get('highlight_note') or '')[:90]}" if hn.get("highlight_note") else ""
            lines.append(f"- ★ node {hn.get('id')} [{hn.get('highlight_color') or 'amber'}] {hn.get('plain_name') or hn.get('title')}{note_s}")
        for hit in sel_highlights[:3]:
            th = hit["item"]
            note_s = f" | note: {str(th.get('note') or '')[:80]}" if th.get("note") else ""
            lines.append(f"- [{th.get('color') or 'amber'}] \"{str(th.get('quote') or '')[:80]}\"{note_s}")

    if queues:
        active_q = [q for q in queues if q.get("status") in ("running", "paused")]
        if active_q:
            q_parts = [f"{q.get('queue_id')}[{q.get('status')}]" for q in active_q[:4]]
            lines.append("Live Queues: " + ", ".join(q_parts))

    if discovered:
        lines.append("Unadopted Runs: " + ", ".join(str(d.get("id")) for d in discovered[:5]))

    rendered = "\n".join(lines)
    budget = max(256, int(max_chars))
    if len(rendered) > budget:
        rendered = rendered[: budget - 16].rstrip() + "\n... (truncated)"

    return {
        "ok": True,
        "query": q_clean,
        "branch_id": target_bid,
        "rev": int(payload.get("rev") or 1),
        "project": state.get("project") or "project",
        "north_star": ns,
        "graph_context": {
            "branch_id": target_bid,
            "ancestors": graph_ancestors,
            "children": graph_children,
        },
        "hits": [
            {
                "kind": h["kind"],
                "id": h["id"],
                "score": h["score"],
                "lexical": h["lexical"],
                "graph_boost": h["graph_boost"],
            }
            for h in scored[:clamped_k]
        ],
        "beliefs": [h["item"] for h in sel_beliefs],
        "branches": [h["item"] for h in sel_branches],
        "nodes": [h["item"] for h in sel_nodes],
        "graveyard_warnings": [h["item"] for h in graveyard_warnings],
        "recent_actions": [h["item"] for h in sel_events],
        "rendered": rendered,
    }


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

    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    used_axes = {
        str(a).strip().lower()
        for b in branches
        for a in (b.get("axes") or [])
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
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    beliefs = [b for b in (state.get("beliefs") or []) if isinstance(b, dict)]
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
            for bid in bel.get("branch_ids") or []:
                neg_belief_branches.add(str(bid))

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
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    beliefs = [b for b in (state.get("beliefs") or []) if isinstance(b, dict)]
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
        checked = {str(x) for x in (pf.get("checked_traps") or []) if isinstance(x, str)}
        explicit_warns = [w for w in (pf.get("warnings") or []) if isinstance(w, dict)]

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
            bel_branches = {str(x) for x in (bel.get("branch_ids") or [])}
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
            for nid in ab.get("node_ids") or []:
                nd = node_by_id.get(str(nid))
                if nd and (nd.get("is_graveyard") or nd.get("status") == "invalidated"):
                    if str(nid) in seen_refs or str(nid) in checked:
                        continue
                    seen_refs.add(str(nid))
                    items.append({
                        "branch_id": bid,
                        "branch_title": br.get("title") or bid,
                        "ref_id": str(nid),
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
                        b_toks = _domain_tokens(str(bel.get("claim") or "") + " " + " ".join(bel.get("tags") or []))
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


def compute_weight_decay_items(
    state: dict[str, Any],
    nodes: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """AdamW Decoupled Weight Decay hygiene: strictly 5 high-SNR smells, clocked off state.updated_at."""
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    beliefs = [b for b in (state.get("beliefs") or []) if isinstance(b, dict)]
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}
    session_by_id = {str(s.get("session_id")): s for s in sessions if s.get("session_id")}
    graveyard_ids = {str(n.get("id")) for n in nodes if n.get("id") and (n.get("is_graveyard") or n.get("status") == "invalidated")}
    ref_ts = parse_iso_ts(state.get("updated_at"))

    items: list[dict[str, Any]] = []

    # 1. graveyard_leak
    for bel in beliefs:
        bid = str(bel.get("id") or "")
        st = str(bel.get("status") or "hypothesis")
        bad_sup = [str(nid) for nid in (bel.get("supporting_nodes") or []) if str(nid) in graveyard_ids]
        if bad_sup and st not in ("refuted", "superseded"):
            items.append({
                "kind": "graveyard_leak",
                "severity": "blocker",
                "target_kind": "belief",
                "target_id": bid,
                "branch_id": (bel.get("branch_ids") or [None])[0],
                "title": f"Belief {bid} cites invalidated graveyard node(s): {', '.join(bad_sup)}",
                "action": "Downgrade to weakened/refuted or remove invalid supporting node(s)",
                "zh_title": f"信念 {bid} 引用了墓地节点 {', '.join(bad_sup)}",
                "zh_action": "降级为 weakened/refuted 或移除无效支持节点",
            })
    for br in branches:
        if br.get("status") not in ("running", "planned", "paused"):
            continue
        bad = [str(nid) for nid in (br.get("node_ids") or []) if str(nid) in graveyard_ids]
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
        sup = [str(x) for x in (bel.get("supporting_nodes") or [])]
        con = [str(x) for x in (bel.get("contradicting_nodes") or [])]
        if con and not sup and st in ("supported", "hypothesis", "weakened"):
            items.append({
                "kind": "belief_drift",
                "severity": "warn",
                "target_kind": "belief",
                "target_id": bid,
                "branch_id": (bel.get("branch_ids") or [None])[0],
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
            if nd.get("status") == "planned" or (nd.get("status") in ("paused", "queued") and (not isinstance(comp, (int, float)) or comp <= 0)):
                unrun_sup.append(nid)
        if unrun_sup:
            items.append({
                "kind": "belief_drift",
                "severity": "warn",
                "target_kind": "belief",
                "target_id": bid,
                "branch_id": (bel.get("branch_ids") or [None])[0],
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
        nids = [str(x) for x in (br.get("node_ids") or [])]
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
        if sess.get("status") != "active":
            continue
        hb_ts = parse_iso_ts(sess.get("last_heartbeat_at")) or parse_iso_ts(sess.get("claimed_at"))
        ttl = sess.get("ttl_sec")
        if ref_ts is not None and hb_ts is not None and isinstance(ttl, (int, float)) and not isinstance(ttl, bool):
            if (ref_ts - float(hb_ts)) > float(ttl):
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
) -> dict[str, Any]:
    """Single canonical backend diagnostics bundle consumed by Web UI, CLI, MCP & static export."""
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    beliefs = [b for b in (state.get("beliefs") or []) if isinstance(b, dict)]
    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    axes_defs = resolve_exploration_axes(state)
    coverage = compute_orthogonal_coverage(state)
    preflight = compute_preflight_warnings(state, nodes)
    hygiene = compute_weight_decay_items(state, nodes, sessions)

    # Precompute momentum chains for every branch
    momentum: dict[str, dict[str, Any]] = {}
    for br in branches:
        bid = str(br.get("id") or "")
        if not bid:
            continue
        anc_ids = _branch_ancestors(branch_by_id, bid) + [bid]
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
            ab_bels = [bel for bel in beliefs if aid in (bel.get("branch_ids") or [])]
            has_ref = any(bel.get("status") == "refuted" for bel in ab_bels)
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

    has_data = bool(
        coverage.get("has_axes_tagged")
        or preflight
        or hygiene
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
    }


def reflect_memory(
    payload: dict[str, Any],
    *,
    max_chars: int = 3200,
) -> dict[str, Any]:
    """Generate a zero-LLM structured reflection packet surfacing contradictions, risks, and stale frontiers."""
    state = payload.get("state") or {}
    meta = payload.get("adapter_meta") or {}
    rev = int(payload.get("rev") or 1)
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    nodes = [n for n in (payload.get("nodes") or []) if isinstance(n, dict)]
    beliefs = [b for b in (state.get("beliefs") or []) if isinstance(b, dict)]
    sessions = [s for s in (payload.get("sessions") or []) if isinstance(s, dict)]
    discovered = [d for d in (payload.get("discovered_nodes") or []) if isinstance(d, dict)]
    ghost_queues = [g for g in (payload.get("ghost_queues") or []) if isinstance(g, dict)]
    orphans = [o for o in (payload.get("orphan_nodes") or []) if isinstance(o, dict)]

    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}
    graveyard_ids = {
        str(n.get("id"))
        for n in nodes
        if n.get("id") and (n.get("is_graveyard") or n.get("status") == "invalidated")
    }

    # 1. Beliefs citing invalidated graveyard nodes as supporting evidence!
    graveyard_contaminated_beliefs: list[dict[str, Any]] = []
    # 2. Contradicted / weakened beliefs needing synthesis.
    contradicted_beliefs: list[dict[str, Any]] = []
    # 3. Unresolved hypotheses with finished linked nodes.
    unresolved_hypotheses: list[dict[str, Any]] = []

    branches_with_beliefs: set[str] = set()
    for bel in beliefs:
        bid = str(bel.get("id") or "")
        st = str(bel.get("status") or "hypothesis")
        for b_ref in bel.get("branch_ids") or []:
            branches_with_beliefs.add(str(b_ref))

        sup = [str(x) for x in (bel.get("supporting_nodes") or [])]
        con = [str(x) for x in (bel.get("contradicting_nodes") or [])]
        bad_sup = [nid for nid in sup if nid in graveyard_ids]
        if bad_sup and st not in ("refuted", "superseded"):
            graveyard_contaminated_beliefs.append({
                "belief_id": bid,
                "status": st,
                "claim": bel.get("claim"),
                "invalidated_supporting_nodes": bad_sup,
            })

        if st == "weakened" or (sup and con and st not in ("refuted", "superseded")):
            contradicted_beliefs.append({
                "belief_id": bid,
                "status": st,
                "claim": bel.get("claim"),
                "supporting_nodes": sup,
                "contradicting_nodes": con,
            })

        if st == "hypothesis":
            done_nodes: list[str] = []
            for b_ref in bel.get("branch_ids") or []:
                br = branch_by_id.get(str(b_ref))
                if not br:
                    continue
                for nid in br.get("node_ids") or []:
                    nd = node_by_id.get(str(nid))
                    if nd and nd.get("status") in ("completed", "done", "failed") and not nd.get("is_graveyard"):
                        done_nodes.append(str(nid))
            if done_nodes or sup or con:
                unresolved_hypotheses.append({
                    "belief_id": bid,
                    "claim": bel.get("claim"),
                    "completed_nodes": sorted(set(done_nodes)),
                })

    # 4. Active branches still linking graveyard nodes
    graveyard_in_active_branches: list[dict[str, Any]] = []
    for br in branches:
        if br.get("status") not in ("running", "planned", "paused"):
            continue
        bad = [str(nid) for nid in (br.get("node_ids") or []) if str(nid) in graveyard_ids]
        if bad:
            graveyard_in_active_branches.append({
                "branch_id": br.get("id"),
                "title": br.get("title"),
                "graveyard_nodes": bad,
            })

    # 5. Small-sample & caveat warnings
    pm = meta.get("primary_metric") if isinstance(meta.get("primary_metric"), dict) else {}
    den_k = str(pm.get("denominator_key") or "total")
    small_thresh = int(meta.get("small_sample_threshold") or 0)
    small_sample_caveats: list[dict[str, Any]] = []
    for nd in nodes:
        if nd.get("is_graveyard"):
            continue
        metrics = nd.get("metrics") if isinstance(nd.get("metrics"), dict) else {}
        den = metrics.get(den_k)
        reasons: list[str] = []
        if small_thresh > 0 and isinstance(den, (int, float)) and 0 < den < small_thresh:
            reasons.append(f"small sample ({int(den)} < {small_thresh})")
        for cav in nd.get("caveats") or []:
            if isinstance(cav, str) and cav.strip():
                reasons.append(cav.strip())
        if reasons:
            small_sample_caveats.append({
                "node_id": nd.get("id"),
                "status": nd.get("status"),
                "reasons": reasons[:3],
            })

    # 6. Ready planned branches (parent already completed)
    ready_planned_branches: list[dict[str, Any]] = []
    for br in branches:
        if br.get("status") != "planned":
            continue
        pid = br.get("parent_id")
        parent = branch_by_id.get(str(pid)) if pid else None
        if parent and parent.get("status") == "completed":
            ready_planned_branches.append({
                "branch_id": br.get("id"),
                "title": br.get("title"),
                "parent_id": pid,
                "decision_gate": br.get("decision_gate") or "",
            })

    # 7. Unpromoted findings (branches with findings but zero structured beliefs)
    unpromoted_findings: list[dict[str, Any]] = []
    for br in branches:
        bid = str(br.get("id") or "")
        findings = br.get("findings") or []
        if findings and bid not in branches_with_beliefs:
            unpromoted_findings.append({
                "branch_id": bid,
                "title": br.get("title"),
                "findings_count": len(findings),
                "sample_finding": finding_to_text(findings[-1])[:140],
            })

    # 8. Stale sessions
    stale_sessions = [
        {
            "session_id": s.get("session_id"),
            "harness": s.get("harness"),
            "intent": s.get("intent") or "",
        }
        for s in sessions
        if s.get("is_stale")
    ]

    # 9. Optimizer-inspired deterministic diagnostics (Muon / Nesterov / AdamW Weight Decay)
    orthogonal_coverage = compute_orthogonal_coverage(state)
    preflight_warnings = compute_preflight_warnings(state, nodes)
    weight_decay_items = compute_weight_decay_items(state, nodes, sessions)

    # Actionable suggested commands
    suggested_actions: list[str] = []
    for item in graveyard_contaminated_beliefs[:3]:
        suggested_actions.append(
            f"Re-evaluate belief `{item['belief_id']}` (cites invalidated node {', '.join(item['invalidated_supporting_nodes'])}): "
            f"`labtree belief upsert --id {item['belief_id']} --status weakened --expected-rev {rev}`"
        )
    for item in contradicted_beliefs[:3]:
        suggested_actions.append(
            f"Resolve tension on belief `{item['belief_id']}` (+{len(item['supporting_nodes'])}/-{len(item['contradicting_nodes'])}) "
            f"by updating status or superseding it (`--expected-rev {rev}`)."
        )
    for d in discovered[:3]:
        b_hint = f" --branch-id {d['suggested_branch_id']}" if d.get("suggested_branch_id") else ""
        suggested_actions.append(
            f"Adopt unadopted run `{d.get('id')}`: `labtree node adopt --id {d.get('id')}{b_hint} --expected-rev {rev}`"
        )
    for item in ready_planned_branches[:2]:
        suggested_actions.append(
            f"Parent `{item['parent_id']}` completed — evaluate Go/No-Go for planned branch `{item['branch_id']}` ({item['title']})."
        )
    for item in unpromoted_findings[:2]:
        suggested_actions.append(
            f"Graduate findings from `{item['branch_id']}` into an evidence-backed belief: "
            f"`labtree belief upsert --branch-id {item['branch_id']} --claim \"...\" --expected-rev {rev}`"
        )

    attention_count = (
        len(graveyard_contaminated_beliefs) * 2
        + len(contradicted_beliefs)
        + len(unresolved_hypotheses)
        + len(graveyard_in_active_branches)
        + len(orphans)
        + len(discovered)
        + len(ghost_queues)
        + len(stale_sessions)
    )

    # Render concise packet
    lines: list[str] = [
        f"[LabTree Reflect · {state.get('project') or 'project'}] rev={rev} | beliefs={len(beliefs)} | branches={len(branches)} | nodes={len(nodes)} | attention={attention_count}",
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

    return {
        "ok": True,
        "rev": rev,
        "project": state.get("project") or "project",
        "attention_count": attention_count,
        "counts": {
            "beliefs": len(beliefs),
            "branches": len(branches),
            "nodes": len(nodes),
            "graveyard_nodes": len(graveyard_ids),
            "discovered_nodes": len(discovered),
            "ghost_queues": len(ghost_queues),
        },
        "graveyard_contaminated_beliefs": graveyard_contaminated_beliefs,
        "contradicted_beliefs": contradicted_beliefs,
        "unresolved_hypotheses": unresolved_hypotheses,
        "graveyard_in_active_branches": graveyard_in_active_branches,
        "small_sample_caveats": small_sample_caveats,
        "orphan_causal_nodes": orphans,
        "unadopted_runs": discovered,
        "ghost_queues": ghost_queues,
        "ready_planned_branches": ready_planned_branches,
        "unpromoted_findings": unpromoted_findings,
        "stale_sessions": stale_sessions,
        "orthogonal_coverage": orthogonal_coverage,
        "preflight_warnings": preflight_warnings,
        "weight_decay_items": weight_decay_items,
        "suggested_actions": suggested_actions,
        "rendered": rendered,
    }
