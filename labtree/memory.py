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
from collections import Counter
from typing import Any

from .memory_diagnostics import (
    _branch_ancestors, compute_branch_completeness, compute_diagnostics, compute_north_star_drift,
    compute_orthogonal_coverage, compute_preflight_warnings,
    compute_weight_decay_items, resolve_exploration_axes, tokenize,
)
from .memory_renderers import render_recall_text, render_reflect_text
from .redact import scan_shell_corruption
from .schema import branch_parents, finding_to_text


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


def _branch_children(branches: list[dict[str, Any]], branch_id: str) -> list[str]:
    return [
        str(b.get("id"))
        for b in branches
        if isinstance(b, dict) and b.get("id") and branch_id in branch_parents(b)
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
    ns = state.get("north_star") or {}
    branches = [b for b in (state.get("branches") or []) if isinstance(b, dict)]
    nodes = [n for n in (payload.get("nodes") or []) if isinstance(n, dict)]
    beliefs = [b for b in (state.get("beliefs") or []) if isinstance(b, dict)]
    events = [e for e in (payload.get("recent_events") or []) if isinstance(e, dict)]

    branch_by_id = {str(b.get("id")): b for b in branches if b.get("id")}
    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}

    q_clean = str(query or "").strip()
    q_tokens = tokenize(q_clean)
    target_bid = str(branch_id).strip() if isinstance(branch_id, str) and branch_id.strip() else None

    # Build unified searchable corpus.
    docs: list[dict[str, Any]] = []

    directives = state.get("directives", [])
    for d in directives:
        text = " ".join(str(d.get(k) or "") for k in ("id", "kind", "target_id", "text", "author", "resolution_note"))
        docs.append({"kind": "directive", "id": d["id"], "item": d, "tokens": tokenize(text),
                     "prior": 1.45 if d["status"] == "open" else 0.7})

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
        elif kind == "directive":
            if item["target_kind"] == "branch":
                gboost = graph_branches.get(item["target_id"], 0.0)
            elif item["target_kind"] == "node":
                gboost = graph_nodes.get(item["target_id"], 0.0)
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

    result = {
        "ok": True,
        "query": q_clean,
        "open_directives": [d for d in directives if d["status"] == "open"],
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
    }
    result["rendered"] = render_recall_text(payload, result, [h["item"] for h in sel_highlights], max_chars)
    return result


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

    # 8. Text integrity (shell `$` expansion corruption), P0 branch completeness, and north-star drift
    shell_corruptions = scan_shell_corruption(state, prefix="state", limit=20)
    if len(shell_corruptions) < 20:
        shell_corruptions.extend(scan_shell_corruption(nodes, prefix="nodes", limit=20 - len(shell_corruptions)))
    if len(shell_corruptions) < 20:
        shell_corruptions.extend(scan_shell_corruption(sessions, prefix="sessions", limit=20 - len(shell_corruptions)))
    incomplete_p0_branches = compute_branch_completeness(state, nodes)
    stale_north_star = compute_north_star_drift(state, nodes)

    diagnostics = payload.get("diagnostics")
    if not isinstance(diagnostics, dict):
        diagnostics = {}
    orthogonal_coverage = diagnostics.get("coverage")
    if orthogonal_coverage is None:
        orthogonal_coverage = compute_orthogonal_coverage(state)
    preflight_warnings = diagnostics.get("preflight")
    if preflight_warnings is None:
        preflight_warnings = compute_preflight_warnings(state, nodes)
    weight_decay_items = diagnostics.get("hygiene")
    if weight_decay_items is None:
        weight_decay_items = compute_weight_decay_items(state, nodes, sessions)
    freshness_obj = diagnostics.get("freshness") if isinstance(diagnostics.get("freshness"), dict) else None
    handoff_obj = diagnostics.get("handoff") if isinstance(diagnostics.get("handoff"), dict) else None
    if freshness_obj is None or handoff_obj is None:
        from .handoff_audit import compute_handoff_audit
        audit_fb = compute_handoff_audit(state, nodes, meta)
        if freshness_obj is None:
            freshness_obj = audit_fb["freshness"]
        if handoff_obj is None:
            handoff_obj = audit_fb["handoff"]
    freshness_conflicts = list(freshness_obj.get("conflicts") or [])
    handoff_gaps = list(handoff_obj.get("missing_gaps") or [])

    # Older snapshots may omit session flags. Use the matching hygiene result in that case.
    stale_ids = {
        item.get("target_id") for item in weight_decay_items
        if item.get("kind") == "stale_session" and item.get("target_kind") == "session"
    }
    stale_sessions = [
        {
            "session_id": s.get("session_id"),
            "harness": s.get("harness"),
            "intent": s.get("intent") or "",
        }
        for s in sessions
        if s.get("is_stale", s.get("session_id") in stale_ids)
    ]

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
    if shell_corruptions:
        sample_p = shell_corruptions[0]["path"]
        sample_s = shell_corruptions[0]["snippet"]
        suggested_actions.append(
            f"Fix shell `$` expansion corruption at `{sample_p}` ({sample_s!r}); pass JSON via `--from-file -` (single-quoted heredoc) or MCP."
        )
    for item in incomplete_p0_branches[:2]:
        miss = ", ".join(item["missing"])
        suggested_actions.append(
            f"Complete structured records for P0 branch `{item['branch_id']}` (missing {miss}): "
            f"`labtree log --branch-id {item['branch_id']} --from-file -` / `labtree branch update --id {item['branch_id']} --from-file -`"
        )
    for item in stale_north_star[:2]:
        suggested_actions.append(
            f"Refresh `{item['field']}` ({item['detail']}): `labtree cockpit update --from-file - --expected-rev {rev}`"
        )

    open_directives = [d for d in state.get("directives", []) if d["status"] == "open"]
    fact_mutated_nodes = [n for n in nodes if n.get("fact_mutated")]
    attention_count = (
        len(open_directives) + len(fact_mutated_nodes)
        + len(graveyard_contaminated_beliefs) * 2
        + len(contradicted_beliefs)
        + len(unresolved_hypotheses)
        + len(graveyard_in_active_branches)
        + len(orphans)
        + len(discovered)
        + len(ghost_queues)
        + len(stale_sessions)
        + len(shell_corruptions)
        + len(incomplete_p0_branches)
        + len(stale_north_star)
        + len(freshness_conflicts)
    )

    # Render concise packet
    result = {
        "ok": True,
        "rev": rev,
        "project": state.get("project") or "project",
        "attention_count": attention_count,
        "open_directives": open_directives,
        "fact_mutated_nodes": fact_mutated_nodes,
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
        "shell_corruptions": shell_corruptions,
        "incomplete_p0_branches": incomplete_p0_branches,
        "stale_north_star": stale_north_star,
        "freshness_conflicts": freshness_conflicts,
        "handoff_gaps": handoff_gaps,
        "stale_sessions": stale_sessions,
        "orthogonal_coverage": orthogonal_coverage,
        "preflight_warnings": preflight_warnings,
        "weight_decay_items": weight_decay_items,
        "suggested_actions": suggested_actions,
    }
    result["rendered"] = render_reflect_text(result, max_chars)
    return result
