/* LabTree Web UI Module: js/views/tree.js */
((LT) => {
  "use strict";

  const { $, BRANCH_STATUS_META, L, NODE_STATUS_META, annotateGlossaryTerms, applyTextHighlights, axisLabelById, branchStatusLabel, classifyDeltaTone, computeMomentumChain, computeStepPlanVerdict, esc, findingToText, fmtPrimaryDelta, fmtPrimaryLabel, fmtPrimaryShort, fmtSecondaryLabeled, fmtSecondarySummary, fmtSecondaryVal, formatBranchChanges, formatBranchRationale, getAllPreflightWarnings, getBaselineNode, getBranchBeliefs, getBranchExecutionNotes, getBranchFindings, getBranchMap, getBranchPurpose, getBranchTakeaway, getBranches, getCoverageDiagnostics, getDiscoveredMap, getDiscoveredNodes, getEffectiveDensity, getGlossary, getHygieneItems, getLedgerHints, getMeta, getNodeMap, getNodes, getNorthStar, getOutcomeBadge, getOverview, getRev, getSessionMap, getStory, hasOverview, hlColorOf, isDiagPanelOpen, isGraveNode, isNum, nodeStatusLabel, normBranchStatus, plainName, primaryScore, renderBranchNodePills, renderComparisonTable, renderFindingsList, renderProtocolChips, renderStepPlanGatesHtml, toggleBranchHighlight, ui } = LT;

  function renderTreeDiagPanel(coverage, preflightAll, hygieneAll, nodeMap) {
    if (!isDiagPanelOpen()) return "";
    const branches = getBranches();
    const tabDefs = [
      { key: "axes",     label: L("🧭 覆盖维度", "🧭 Coverage"), cnt: `${coverage.covered}/${coverage.totalAxes}` },
      { key: "purpose",  label: L("🎯 实验目的与结论", "🎯 Purposes & Takeaways"), cnt: branches.length },
      { key: "step",     label: L("📊 成本收益与止损", "📊 Step Plan & Gates"), cnt: branches.filter((b) => { const s = normBranchStatus(b.status); return s === "running" || s === "planned" || Boolean(b.step_plan); }).length },
      { key: "momentum", label: L("🔭 动量与预检避坑", "🔭 Trajectory & Pre-flight"), cnt: preflightAll.length },
      { key: "decay",    label: L("🧹 健康清理", "🧹 Hygiene"), cnt: hygieneAll.length },
    ];

    let bodyHtml = "";
    if (ui.diagTab === "axes") {
      if (!coverage.hasAxes) {
        bodyHtml = `<div class="diag-insight-line">${L("当前项目尚未给分支标注探索维度 (axes)。点击任意分支「编辑」即可打标，自动检测过度集中与未探索空白。", "No branches tagged with exploration axes yet. Edit any branch to tag axes and inspect coverage gaps.")}</div>`;
      } else {
        const colNames = coverage.collinear.map((a) => L(a.label, a.en)).join(" / ");
        const blkNames = coverage.blank.map((a) => L(a.label, a.en)).join(" / ");
        const insight = [
          colNames ? L(`🔴 过度集中：${colNames}（同维多支边际递减或占比 ≥40%）`, `🔴 Over-concentrated: ${colNames}`) : L("✓ 暂无过度集中维度", "✓ No over-concentrated axis"),
          blkNames ? L(`🔵 尚未探索：${blkNames}`, `🔵 Unexplored: ${blkNames}`) : L("✓ 全部维度已有实测覆盖", "✓ All axes covered"),
        ].join(" · ");
        const stBadge = {
          collinear:    { zh: "🔴 过度集中", en: "🔴 Over-concentrated", cls: "pill-failed" },
          breakthrough: { zh: "🟢 已突破",   en: "🟢 Breakthrough", cls: "pill-done" },
          blank:        { zh: "🔵 未探索",   en: "🔵 Unexplored", cls: "pill-planned" },
          balanced:     { zh: "⚪ 均衡推进", en: "⚪ Balanced", cls: "pill-muted" },
        };
        let axisStripHtml = "";
        if (ui.axisFilter) {
          const matched = branches.filter((b) => Array.isArray(b.axes) && b.axes.map((x) => String(x).toLowerCase()).includes(ui.axisFilter));
          const axName = axisLabelById(ui.axisFilter);
          axisStripHtml = `
            <div class="axis-purpose-strip" id="axis-purpose-strip">
              <div class="axis-strip-head">
                <span class="axis-strip-title">🧭 ${L(`当前维度「${axName}」· ${matched.length} 支实验目的速览`, `Axis "${axName}" · ${matched.length} Branch Purpose(s)`)}</span>
                <button type="button" class="btn btn-sm btn-ghost" data-clear-axis-strip="1">${L("清除维度筛选 ×", "Clear ×")}</button>
              </div>
              ${matched.length ? `
                <div class="axis-strip-rows">
                  ${matched.map((b) => {
                    const st = normBranchStatus(b.status);
                    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
                    const purp = getBranchPurpose(b);
                    const tk = getBranchTakeaway(b);
                    return `
                      <button type="button" class="axis-strip-row" data-inspect-branch="${esc(b.id)}">
                        <span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>
                        <span class="axis-strip-name">${esc(b.title || b.id)}</span>
                        <span class="axis-strip-purp">🎯 ${esc(purp || "—")}</span>
                        ${tk ? `<span class="axis-strip-tk">→ 💡 ${esc(tk)}</span>` : ""}
                      </button>`;
                  }).join("")}
                </div>
              ` : `<div class="axis-strip-empty">${L("该维度尚无实测分支（未探索空白）", "No branches tested on this axis yet (unexplored gap).")}</div>`}
            </div>`;
        }
        bodyHtml = `
          <div class="diag-insight-line">${esc(insight)} <span style="color:var(--text-3);">· ${L("点击任意维度卡筛选分支树并预览目的", "Click any axis card to filter the tree & preview branch purposes")}</span></div>
          <div class="axis-grid">
            ${coverage.axes.map((ax) => {
              const sb = stBadge[ax.status] || stBadge.balanced;
              const isAct = ui.axisFilter === ax.id;
              return `
                <button type="button" class="axis-card st-${esc(ax.status)} ${isAct ? "is-active" : ""}" data-axis-filter="${esc(ax.id)}" title="${esc(ax.desc || "")}">
                  <div class="axis-card-top">
                    <span class="axis-card-name">${esc(L(ax.label, ax.en))}</span>
                    <span class="pill ${sb.cls}">${L(sb.zh, sb.en)}</span>
                  </div>
                  <div class="axis-card-meta mono">
                    <span>${ax.total} ${L("支", "br")} · ${ax.completed}${L("完", "d")}/${ax.running}${L("跑", "r")}/${ax.planned}${L("待", "p")}</span>
                    <span>${Math.round((ax.share || 0) * 100)}%</span>
                  </div>
                  <div class="axis-dots">
                    ${ax.dots.length ? ax.dots.map((c) => `<span class="axis-dot" style="background:${c};"></span>`).join("") : `<span style="font-size:10px;color:var(--text-3);">${L("尚未实测", "Untested")}</span>`}
                  </div>
                </button>`;
            }).join("")}
          </div>
          ${axisStripHtml}`;
      }
    } else if (ui.diagTab === "purpose") {
      const stOrder = { running: 0, planned: 1, completed: 2, paused: 3, failed: 4, abandoned: 5 };
      const priOrder = { P0: 0, P1: 1, normal: 2, low: 3 };
      const sortedAll = branches.slice().sort((a, b) => {
        const sa = stOrder[normBranchStatus(a.status)] ?? 9;
        const sb = stOrder[normBranchStatus(b.status)] ?? 9;
        if (sa !== sb) return sa - sb;
        const pa = priOrder[a.priority || "normal"] ?? 2;
        const pb = priOrder[b.priority || "normal"] ?? 2;
        return pa - pb;
      });
      const openCount = sortedAll.filter((b) => {
        const s = normBranchStatus(b.status);
        return s === "running" || s === "planned" || s === "paused";
      }).length;
      const axisMatchedCount = ui.axisFilter
        ? sortedAll.filter((b) => Array.isArray(b.axes) && b.axes.map((x) => String(x).toLowerCase()).includes(ui.axisFilter)).length
        : 0;
      const activeMode = (ui.purposeFilter === "axis" && !ui.axisFilter) ? "all" : ui.purposeFilter;
      const rows = sortedAll.filter((b) => {
        if (activeMode === "axis" && ui.axisFilter) {
          return Array.isArray(b.axes) && b.axes.map((x) => String(x).toLowerCase()).includes(ui.axisFilter);
        }
        if (activeMode === "open") {
          const s = normBranchStatus(b.status);
          return s === "running" || s === "planned" || s === "paused";
        }
        return true;
      });
      bodyHtml = `
        <div class="purpose-toolbar">
          <div class="purpose-filters">
            <button type="button" class="purpose-chip ${activeMode === "all" ? "active" : ""}" data-purpose-filter="all">${L(`全部 (${sortedAll.length})`, `All (${sortedAll.length})`)}</button>
            ${ui.axisFilter ? `<button type="button" class="purpose-chip ${activeMode === "axis" ? "active" : ""}" data-purpose-filter="axis">🧭 ${L(`仅看「${axisLabelById(ui.axisFilter)}」(${axisMatchedCount})`, `Axis: ${axisLabelById(ui.axisFilter)} (${axisMatchedCount})`)}</button>` : ""}
            <button type="button" class="purpose-chip ${activeMode === "open" ? "active" : ""}" data-purpose-filter="open">${L(`仅看未完赛 (${openCount})`, `Open Only (${openCount})`)}</button>
          </div>
          <span class="purpose-hint">${L("每行 1 支实验：一眼看清为什么要做 + 拍板结论（点击分支打开详情）", "One row per branch: purpose + decisive takeaway (click to inspect)")}</span>
        </div>
        <div class="purpose-table-wrap">
          <table class="purpose-table">
            <thead>
              <tr>
                <th class="pt-col-branch">${L("实验分支", "Branch")}</th>
                <th class="pt-col-axes">${L("维度", "Axes")}</th>
                <th class="pt-col-purpose">🎯 ${L("实验目的", "Purpose")}</th>
                <th class="pt-col-takeaway">💡 ${L("核心结论", "Key Takeaway")}</th>
              </tr>
            </thead>
            <tbody>
              ${rows.length ? rows.map((b) => {
                const st = normBranchStatus(b.status);
                const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
                const isP0 = b.priority === "P0" && st !== "abandoned" && st !== "failed";
                const bAxes = Array.isArray(b.axes) ? b.axes : [];
                const axisHit = ui.axisFilter && bAxes.map((x) => String(x).toLowerCase()).includes(ui.axisFilter);
                const purp = getBranchPurpose(b);
                const tk = getBranchTakeaway(b);
                return `
                  <tr class="${axisHit ? "is-axis-hit" : ""} status-${esc(st)}">
                    <td class="pt-col-branch">
                      <button type="button" class="pt-branch-btn" data-inspect-branch="${esc(b.id)}">
                        <span class="pt-badges">
                          <span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>
                          ${isP0 ? `<span class="pill pill-p0">P0</span>` : ""}
                        </span>
                        <span class="pt-branch-title">${esc(b.title || b.id)}</span>
                      </button>
                    </td>
                    <td class="pt-col-axes">
                      <div class="pt-axes-wrap">
                        ${bAxes.length ? bAxes.map((aid) => `<span class="pt-axis-pill ${ui.axisFilter === String(aid).toLowerCase() ? "is-hit" : ""}">${esc(axisLabelById(aid))}</span>`).join("") : `<span style="color:var(--text-3);">—</span>`}
                      </div>
                    </td>
                    <td class="pt-col-purpose">${esc(purp || "—")}</td>
                    <td class="pt-col-takeaway ${tk ? "" : "is-empty"}">${esc(tk || L("待完赛出结论", "Pending result"))}</td>
                  </tr>`;
              }).join("") : `<tr><td colspan="4" style="text-align:center;color:var(--text-3);padding:16px;">${L("当前筛选下暂无分支", "No branches match this filter")}</td></tr>`}
            </tbody>
          </table>
        </div>`;
    } else if (ui.diagTab === "step") {
      const cands = branches
        .filter((b) => {
          const st = normBranchStatus(b.status);
          return st === "running" || st === "planned" || Boolean(b.step_plan);
        })
        .map((b) => ({ b, v: computeStepPlanVerdict(b) }))
        .sort((a, b) => (b.v.score - a.v.score) || (a.b.priority === "P0" ? -1 : 1));
      if (!cands.length) {
        bodyHtml = `<div class="diag-insight-line">${L("暂无进行中或待启动的候选分支。", "No active or planned candidate branches.")}</div>`;
      } else {
        bodyHtml = `
          <div class="diag-insight-line">${L("按预期收益 / 成本 / 风险分档排序，展示实验目的、成本与 4 段式止损回滚门控。", "Candidates grouped by qualitative gain/cost/risk tier with 4-stage warmup → full step → stop-loss → rollback gates.")}</div>
          <div class="step-list">
            ${cands.map(({ b, v }) => {
              const sp = (b.step_plan && typeof b.step_plan === "object") ? b.step_plan : {};
              const riskMap = { low: L("低风险", "Low Risk"), medium: L("中风险", "Med Risk"), high: L("高风险", "High Risk") };
              const riskCls = sp.risk_level === "high" ? "pill-failed" : (sp.risk_level === "medium" ? "pill-queued" : "pill-muted");
              const purp = getBranchPurpose(b);
              return `
                <div class="step-card">
                  <div class="step-card-head">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      <span class="pill ${v.pillCls}">${esc(v.label)}</span>
                      <span class="pill ${(BRANCH_STATUS_META[normBranchStatus(b.status)] || BRANCH_STATUS_META.planned).pill}">${branchStatusLabel(normBranchStatus(b.status))}</span>
                      <span class="step-card-title" data-inspect-branch="${esc(b.id)}">${esc(b.title)}</span>
                    </div>
                    ${sp.risk_level ? `<span class="pill ${riskCls}">${esc(riskMap[sp.risk_level] || sp.risk_level)}</span>` : ""}
                  </div>
                  ${purp ? `<div class="diag-purpose-line">🎯 <b>${L("实验目的：", "Purpose: ")}</b>${esc(purp)}</div>` : ""}
                  <div class="step-meta-row">
                    <span>📈 <b>${L("预期收益：", "Gain: ")}</b>${esc(sp.expected_gain || L("待补录", "TBD"))}</span>
                    <span>·</span>
                    <span>💰 <b>${L("预估成本：", "Cost: ")}</b>${esc(sp.cost_estimate || L("待补录", "TBD"))}</span>
                  </div>
                  ${renderStepPlanGatesHtml(b, nodeMap)}
                </div>`;
            }).join("")}
          </div>`;
      }
    } else if (ui.diagTab === "momentum") {
      const bMapLocal = getBranchMap();
      const focusBranches = branches.filter((b) => {
        const st = normBranchStatus(b.status);
        return st === "running" || st === "planned" || b.priority === "P0";
      }).slice(0, 8);
      const momHtml = focusBranches.map((b) => {
        const mom = computeMomentumChain(b.id);
        const purp = getBranchPurpose(b);
        return `
          <div class="mom-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;">
              <span style="font-size:12px;font-weight:650;color:var(--text-strong);cursor:pointer;" data-inspect-branch="${esc(b.id)}">${esc(b.title)}</span>
              <span class="pill ${mom.tone}">${esc(mom.label)}</span>
            </div>
            ${purp ? `<div class="diag-purpose-line">🎯 <b>${L("目的：", "Purpose: ")}</b>${esc(purp)}</div>` : ""}
            <div class="mom-trail">
              ${mom.hops.map((h, idx) => {
                const hb = bMapLocal.get(h.id);
                const hPurp = hb ? getBranchPurpose(hb) : "";
                const hTk = hb ? getBranchTakeaway(hb) : "";
                const tip = [h.title, hPurp ? `🎯 ${L("目的：", "Goal: ")}${hPurp}` : "", hTk ? `💡 ${L("结论：", "Takeaway: ")}${hTk}` : ""].filter(Boolean).join("\n");
                return `${idx > 0 ? "<span>→</span>" : ""}<button type="button" class="mom-hop" data-inspect-branch="${esc(h.id)}" title="${esc(tip)}">${esc(h.title.length > 20 ? `${h.title.slice(0, 19)}…` : h.title)}</button>`;
              }).join("")}
            </div>
          </div>`;
      }).join("");
      const trapsHtml = preflightAll.length ? `
        <div class="trap-list">
          ${preflightAll.slice(0, 10).map((w) => {
            const sevCls = w.severity === "blocker" ? "pill-failed" : (w.severity === "warn" ? "pill-queued" : "pill-muted");
            const srcLbl = w.source === "explicit" ? L("登记避坑", "Pre-Flight") : (w.source === "lineage" ? L("血缘避坑", "Lineage") : L("自动提示", "Auto Hint"));
            const jumpAttr = (w.ref_kind === "graveyard" || w.ref_kind === "node") && nodeMap.has(w.ref_id)
              ? `data-open-node="${esc(w.ref_id)}"`
              : `data-inspect-branch="${esc(w.branch_id)}"`;
            return `
              <div class="trap-row sev-${esc(w.severity)}">
                <div class="trap-main">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span class="pill ${sevCls}">${w.severity === "blocker" ? L("阻断红线", "Blocker") : L("预检提醒", "Caution")}</span>
                    <span class="pill pill-muted">${srcLbl}</span>
                    <span style="font-weight:600;color:var(--text-strong);">${esc(w.branch_title)}</span>
                    ${w.ref_id ? `<span class="code-tag">${esc(w.ref_id)}</span>` : ""}
                  </div>
                  <div class="trap-note">${esc(L(w.zh_note || w.note, w.note))}</div>
                </div>
                <button type="button" class="btn btn-sm btn-ghost" ${jumpAttr}>${L("定位 →", "Inspect →")}</button>
              </div>`;
          }).join("")}
        </div>` : `<div class="diag-insight-line">✓ ${L("当前进行中与待启动分支暂无未处理的预检避坑预警。", "No open pre-flight trap warnings.")}</div>`;
      bodyHtml = `
        <div class="diag-insight-line">${L("追踪父→子演进方向，并在开跑前拦截历史墓地陷阱与已证伪信念。", "Tracks parent→child trajectory and flags known graveyard traps & refuted beliefs before spending compute.")}</div>
        ${momHtml ? `<div class="mom-grid">${momHtml}</div>` : ""}
        ${trapsHtml}`;
    } else if (ui.diagTab === "decay") {
      if (!hygieneAll.length) {
        bodyHtml = `<div class="diag-insight-line" style="color:var(--pill-done-text);border-color:var(--emerald-border);background:var(--emerald-bg);">✓ ${L("健康清理体检通过：0 墓地污染、0 信念漂移、0 僵尸滞留、0 过期标签、0 死会话归属。", "Hygiene clean: 0 graveyard leaks, 0 belief drift, 0 zombies, 0 stale labels, 0 stale sessions.")}</div>`;
      } else {
        const shown = ui.decayShowAll ? hygieneAll : hygieneAll.slice(0, 6);
        const kindLbl = {
          graveyard_leak:   L("墓地泄漏", "Graveyard Leak"),
          belief_drift:     L("信念漂移", "Belief Drift"),
          zombie_branch:    L("僵尸滞留", "Zombie Branch"),
          stale_node_label: L("过期标签", "Stale Label"),
          stale_session:    L("死会话归属", "Stale Session"),
        };
        bodyHtml = `
          <div class="diag-insight-line">${L(`共检出 ${hygieneAll.length} 条高信噪比健康清理项（由后端统一计算），点击右侧定位核查。`, `${hygieneAll.length} high-SNR hygiene item(s) detected by server diagnostics.`)}</div>
          <div class="decay-list">
            ${shown.map((d) => {
              const sevCls = d.severity === "blocker" ? "pill-failed" : (d.severity === "warn" ? "pill-queued" : "pill-muted");
              let jumpAttr = "";
              if (d.target_kind === "node" && nodeMap.has(d.target_id)) jumpAttr = `data-open-node="${esc(d.target_id)}"`;
              else if (d.branch_id) jumpAttr = `data-inspect-branch="${esc(d.branch_id)}"`;
              else if (d.target_kind === "session") jumpAttr = `data-open-sessions="1"`;
              return `
                <div class="decay-row sev-${esc(d.severity)}">
                  <div class="decay-main">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      <span class="pill ${sevCls}">${esc(kindLbl[d.kind] || d.kind)}</span>
                      <span style="font-weight:600;color:var(--text-strong);">${esc(L(d.zh_title || d.title, d.title))}</span>
                    </div>
                    <div class="decay-act">💡 ${esc(L(d.zh_action || d.action, d.action))}</div>
                  </div>
                  ${jumpAttr ? `<button type="button" class="btn btn-sm btn-ghost" ${jumpAttr}>${L("查看 →", "Open →")}</button>` : ""}
                </div>`;
            }).join("")}
          </div>
          ${hygieneAll.length > 6 ? `<button type="button" class="btn btn-sm btn-ghost" id="btn-decay-more" style="align-self:flex-start;">${ui.decayShowAll ? L("▴ 仅看前 6 条", "▴ Show Top 6") : L(`▾ 展开其余 ${hygieneAll.length - 6} 条`, `▾ Show ${hygieneAll.length - 6} more`)}</button>` : ""}`;
      }
    }

    return `
      <div class="panel diag-panel" id="tree-diag-panel">
        <div class="diag-head">
          <div class="diag-tabs" role="tablist">
            ${tabDefs.map((t) => `
              <button type="button" class="diag-tab ${ui.diagTab === t.key ? "active" : ""}" data-diag-tab="${t.key}">
                <span>${t.label}</span>
                <span class="tab-count mono">${esc(t.cnt)}</span>
              </button>`).join("")}
          </div>
          <button type="button" class="btn btn-sm btn-ghost" id="btn-close-diag" title="${L("隐藏诊断面板 (d)", "Hide diagnostics (d)")}">▴ ${L("隐藏诊断", "Hide Diagnostics")}</button>
        </div>
        <div class="diag-body">${bodyHtml}</div>
      </div>`;
  }

  /* ---------- TAB 1: 实验分支树 ---------- */
  function branchMatchesFilter(b, filterKey) {
    const st = normBranchStatus(b.status);
    if (filterKey === "all") return true;
    if (filterKey === "highlighted") return Boolean(b && b.highlighted);
    if (filterKey === "p0") return b.priority === "P0" && !["abandoned", "failed", "withdrawn", "invalidated"].includes(st);
    if (filterKey === "running") return st === "running";
    if (filterKey === "pending") return st === "planned" || st === "paused";
    if (filterKey === "completed") return st === "completed";
    if (filterKey === "negative") return ["failed", "stopped", "withdrawn", "abandoned", "invalidated"].includes(st);
    return true;
  }

  function resolveSpotlight() {
    const queues = (ui.payload && Array.isArray(ui.payload.queues)) ? ui.payload.queues : [];
    const nodes = getNodes();
    const discovered = getDiscoveredNodes();
    const nodeMap = getNodeMap();
    const discMap = getDiscoveredMap();
    const ns = getNorthStar();
    const story = getStory();

    const runningQueue = queues.find((q) => q.status === "running") || null;
    if (runningQueue) {
      const rawTask = String(runningQueue.current_task || "").trim();
      const token = rawTask ? rawTask.split(/[\s(（]/)[0] : "";
      const linkedFirst = Array.isArray(runningQueue.linked_node_ids) ? runningQueue.linked_node_ids[0] : null;
      const matchedNode = (token && (nodeMap.get(token) || discMap.get(token)))
        || (linkedFirst && (nodeMap.get(linkedFirst) || discMap.get(linkedFirst)))
        || null;
      return { kind: "queue", queue: runningQueue, node: matchedNode, rawTask, isDiscovered: Boolean(matchedNode && !nodeMap.has(matchedNode.id)) };
    }

    const runningNode = nodes.find((n) => n.status === "running") || null;
    if (runningNode) {
      return { kind: "node", node: runningNode, isDiscovered: false };
    }

    const fallbackId = ns.active_node_id || story.active_node_id || "";
    const fallbackNode = fallbackId ? (nodeMap.get(fallbackId) || discMap.get(fallbackId) || null) : null;
    if (fallbackNode) {
      return { kind: "node", node: fallbackNode, isDiscovered: !nodeMap.has(fallbackNode.id) };
    }

    return null;
  }

  function renderSpotlightCard(spot) {
    if (!spot) return "";
    const meta = getMeta();
    const ns = getNorthStar();
    const story = getStory();
    const pm = meta.primary_metric;
    const compKey = pm.completed_key || "completed";
    const totalKey = pm.denominator_key || "total";

    // Build muted secondary context for paused partial runs & queued hints
    const pausedPartial = getNodes()
      .filter((n) => n.status === "paused" && isNum(n.metrics?.[compKey]) && n.metrics[compKey] > 0)
      .slice(0, 2)
      .map((n) => {
        const c = n.metrics[compKey];
        const t = n.metrics[totalKey];
        return `${plainName(n)} ${L("已暂停", "paused")} ${c}${isNum(t) ? `/${t}` : ""}`;
      });
    const queuedHint = ns.queued_hint || story.queued_hint || "";
    const subParts = [...pausedPartial, queuedHint].filter(Boolean);
    const subHint = subParts.join(" · ");

    if (spot.kind === "queue") {
      const q = spot.queue;
      const n = spot.node;
      const m = (n && n.metrics) || {};
      const hasNodeComp = isNum(m[compKey]) && m[compKey] > 0;
      const useQueueProg = !hasNodeComp && isNum(q.progress_done) && q.progress_done > 0;
      const qDone = useQueueProg ? q.progress_done : (isNum(m[compKey]) ? m[compKey] : (isNum(q.progress_done) ? q.progress_done : null));
      const qTotal = useQueueProg && isNum(q.progress_total) ? q.progress_total : (isNum(m[totalKey]) ? m[totalKey] : (isNum(q.progress_total) ? q.progress_total : null));
      const qPct = (qDone !== null && qTotal && qTotal > 0) ? Math.min(100, Math.round((qDone / qTotal) * 100)) : 0;
      const scoreTxt = n && primaryScore(n) !== null
        ? fmtPrimaryLabel(n)
        : (qDone !== null && qTotal ? `${qDone}/${qTotal}` : L("运行中", "Running"));
      const titleTxt = n ? plainName(n) : (spot.rawTask || q.label || q.queue_id);
      const clickAttr = (n && !spot.isDiscovered)
        ? `data-open-node="${esc(n.id)}" title="${L("点击查看实时详情", "Click to inspect live run")}"`
        : `data-jump-tab="ops" title="${L(`点击查看 ${esc(meta.remote_label)} 实时队列`, `Open ${esc(meta.remote_label)} live queues`)}"`;

      return `
        <div class="hero-live" ${clickAttr}>
          <div class="hero-live-top">
            <div class="hero-live-name">
              <span class="dot dot-running"></span>
              <span style="color:var(--pill-run-text);font-size:11.5px;font-weight:600;white-space:nowrap;flex-shrink:0;">${L("队列正在跑", "LIVE QUEUE")}</span>
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(titleTxt)}</span>
            </div>
            <span class="hero-live-score mono">${esc(scoreTxt)}</span>
          </div>
          <div class="hero-live-prog">
            <div class="slim-track"><div class="slim-fill" style="width:${qPct}%;background:var(--sky);"></div></div>
            <span class="mono" style="font-size:11px;color:var(--text-2);white-space:nowrap;">${qTotal ? `${qDone ?? 0}/${qTotal} (${qPct}%)` : L("运行中", "Running")}</span>
          </div>
          ${subHint ? `<div class="hero-live-hint">${esc(subHint)}</div>` : ""}
        </div>`;
    }

    const n = spot.node;
    const am = n.metrics || {};
    const sm = NODE_STATUS_META[n.status] || NODE_STATUS_META.running;
    const smLabel = nodeStatusLabel(n.status || "running");
    const completed = isNum(am[compKey]) ? am[compKey] : null;
    const total = isNum(am[totalKey]) ? am[totalKey] : null;
    const progPct = (completed !== null && total && total > 0) ? Math.min(100, Math.round((completed / total) * 100)) : 0;
    const scoreTxt = primaryScore(n) !== null ? fmtPrimaryLabel(n) : smLabel;
    const progLabel = (completed !== null && total) ? `${L("已跑", "Done")} ${completed}/${total}` : smLabel;
    const clickAttr = !spot.isDiscovered
      ? `data-open-node="${esc(n.id)}" title="${L("点击查看实时详情", "Click to inspect live run")}"`
      : `data-jump-tab="ops"`;

    return `
      <div class="hero-live" ${clickAttr}>
        <div class="hero-live-top">
          <div class="hero-live-name">
            <span class="dot ${sm.dot}"></span>
            <span style="color:var(--pill-run-text);font-size:11.5px;font-weight:600;white-space:nowrap;flex-shrink:0;">${esc(smLabel)}</span>
            <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(plainName(n))}</span>
          </div>
          <span class="hero-live-score mono">${esc(scoreTxt)}</span>
        </div>
        <div class="hero-live-prog">
          <div class="slim-track"><div class="slim-fill" style="width:${progPct}%;background:${sm.color};"></div></div>
          <span class="mono" style="font-size:11px;color:var(--text-2);white-space:nowrap;">${esc(progLabel)}</span>
        </div>
        ${subHint ? `<div class="hero-live-hint">${esc(subHint)}</div>` : ""}
      </div>`;
  }

  function branchMatchesSearch(b, q, nodeMap) {
    if (!q) return true;
    const low = q.toLowerCase();
    const parts = [
      ...LT.getEntityReports(b).flatMap(r => [r.title, r.path, r.summary]),
      b.id,
      b.title,
      b.subtitle,
      getBranchPurpose(b),
      getBranchTakeaway(b),
      formatBranchRationale(b),
      formatBranchChanges(b),
      b.decision_gate,
      ...getBranchFindings(b).map(findingToText),
      ...getBranchExecutionNotes(b),
    ];
    for (const nid of (b.node_ids || [])) {
      const n = nodeMap.get(nid);
      if (n) {
        parts.push(n.id, plainName(n), n.title, n.hypothesis, n.cohort);
        if (Array.isArray(n.failure_modes)) {
          n.failure_modes.forEach((fm) => parts.push(typeof fm === "string" ? fm : `${fm.label || ""} ${fm.detail || ""}`));
        }
      }
    }
    const pushTableText = (tbl) => {
      if (!tbl || typeof tbl !== "object") return;
      parts.push(tbl.title, tbl.subtitle, tbl.stats_note, tbl.note);
      if (Array.isArray(tbl.columns)) parts.push(...tbl.columns);
      if (Array.isArray(tbl.rows)) {
        tbl.rows.forEach((r) => {
          const cells = Array.isArray(r) ? r : (Array.isArray(r && r.cells) ? r.cells : []);
          parts.push(...cells);
        });
      }
    };
    pushTableText(b.comparison_table);
    if (Array.isArray(b.extra_tables)) b.extra_tables.forEach(pushTableText);
    if (b.protocol && typeof b.protocol === "object") {
      Object.entries(b.protocol).forEach(([k, v]) => parts.push(k, v));
    }
    for (const bel of getBranchBeliefs(b.id)) {
      parts.push(bel.id, bel.claim, bel.status, ...(Array.isArray(bel.tags) ? bel.tags : []));
    }
    return parts.some((p) => p && String(p).toLowerCase().includes(low));
  }

  function applyTreeZoom() {
    const forest = document.querySelector("#view-tree .tree-forest");
    const sizer = document.querySelector("#view-tree .tree-zoom-sizer");
    const readout = $("zoom-readout");
    if (readout) readout.textContent = `${Math.round(ui.zoom * 100)}%`;
    if (!forest) return;
    if (Math.abs(ui.zoom - 1) < 0.005) {
      forest.style.transform = "";
      forest.style.transformOrigin = "";
      if (sizer) { sizer.style.width = ""; sizer.style.height = ""; }
      return;
    }
    forest.style.transformOrigin = "top left";
    forest.style.transform = `scale(${ui.zoom})`;
    if (sizer) {
      sizer.style.width = `${Math.ceil(forest.scrollWidth * ui.zoom)}px`;
      sizer.style.height = `${Math.ceil(forest.scrollHeight * ui.zoom)}px`;
    }
  }

  function setTreeZoom(next) {
    ui.zoom = Math.max(0.55, Math.min(1.35, Math.round(next * 20) / 20));
    applyTreeZoom();
  }

  function fitTreeToViewport() {
    const vp = document.querySelector("#view-tree .tree-viewport");
    const forest = document.querySelector("#view-tree .tree-forest");
    if (!vp || !forest) return;
    const prev = ui.zoom;
    ui.zoom = 1;
    applyTreeZoom();
    const natW = forest.scrollWidth;
    const natH = forest.scrollHeight;
    const availW = Math.max(320, vp.clientWidth - 8);
    const vpTop = vp.getBoundingClientRect().top;
    const availH = Math.max(320, window.innerHeight - vpTop - 44);
    const scaleW = natW > availW ? (availW / natW) : 1;
    const scaleH = natH > availH ? (availH / natH) : 1;
    const wFit = scaleW < 0.97 ? Math.max(0.55, Math.min(1, scaleW)) : 1;
    const hFit = scaleH < 0.95 ? Math.max(0.65, Math.min(1, scaleH)) : 1;
    const target = wFit < 1 ? wFit : hFit;
    const roundedTarget = Math.max(0.55, Math.min(1.35, Math.round(target * 20) / 20));
    if (Math.abs(roundedTarget - prev) < 0.01 && prev < 0.99) {
      setTreeZoom(1);
    } else {
      setTreeZoom(roundedTarget);
    }
  }

  let _cleanupCanvasPan = null;

  function wireTreeCanvasInteractions(vp) {
    if (_cleanupCanvasPan) {
      _cleanupCanvasPan();
      _cleanupCanvasPan = null;
    }
    if (!vp) return;
    let dragging = false;
    let startX = 0;
    let startY = 0;
    let startScrollLeft = 0;
    let startWindowY = 0;

    vp.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      if (e.target.closest(".branch-card, button, input, select, textarea, a")) return;
      dragging = true;
      startX = e.clientX;
      startY = e.clientY;
      startScrollLeft = vp.scrollLeft;
      startWindowY = window.scrollY;
      vp.classList.add("panning");
      e.preventDefault();
    });

    const onMove = (e) => {
      if (!dragging) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      vp.scrollLeft = startScrollLeft - dx;
      window.scrollTo(window.scrollX, Math.max(0, startWindowY - dy));
    };

    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      vp.classList.remove("panning");
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    _cleanupCanvasPan = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    vp.addEventListener("wheel", (e) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const delta = e.deltaY < 0 ? 0.05 : -0.05;
      setTreeZoom(ui.zoom + delta);
    }, { passive: false });
  }

  // Only direct links enter a group. A chained run has a different control.
  function getAblationGroups(nodes, nodeMap) {
    const groups = new Map();
    for (const n of nodes) {
      const id = n.control_id;
      if (!id || id === n.id || !nodeMap.has(id)) continue;
      if (!groups.has(id)) groups.set(id, { control: nodeMap.get(id), variants: [] });
      groups.get(id).variants.push(n);
    }
    return [...groups.values()].filter(g => g.variants.length >= 2).sort((a, b) =>
      b.variants.length - a.variants.length ||
      Number(!!b.control.is_baseline) - Number(!!a.control.is_baseline) ||
      String(a.control.id).localeCompare(String(b.control.id), "en"));
  }

  function metricNoiseBand(nodeA, nodeB, pm) {
    const sdA = nodeA?.metrics?.pass_at_1_sd, sdB = nodeB?.metrics?.pass_at_1_sd;
    if (!isNum(sdA) && !isNum(sdB)) return 0;
    const sd = Math.max(isNum(sdA) ? Math.abs(sdA) : 0, isNum(sdB) ? Math.abs(sdB) : 0);
    if (pm.kind === "ratio") {
      const key = pm.denominator_key || "total";
      const den = nodeA?.metrics?.[key];
      if (!isNum(den) || den <= 0 || den !== nodeB?.metrics?.[key]) return 0;
      return (sd / den) * (pm.format === "percent" ? 100 : 1);
    }
    if (pm.kind === "scalar" && (/pass/i.test(pm.key) || /pass/i.test(pm.label))
        && !/pct|percent|rate/i.test(pm.key)) return sd;
    return 0;
  }

  // Scale each view only against the variants it actually shows.
  function ablationComparisons(control, variants) {
    const pm = getMeta().primary_metric;
    const base = primaryScore(control);
    let maxAbsDelta = 0;
    const pairs = new Map();
    for (const n of variants) {
      const pair = LT.checkPairComparability(n, control);
      const score = primaryScore(n);
      pairs.set(n, { pair, score, noiseBand: metricNoiseBand(control, n, pm) });
      if (pair.comparable && isNum(base) && isNum(score)) {
        maxAbsDelta = Math.max(maxAbsDelta, Math.abs(score - base));
      }
    }
    return { base, pairs, maxAbsDelta };
  }

  function renderAblationDelta(value, base, metric, comparable = true, { maxAbsDelta = 0, mini = false, waterfall = false, noiseBand = 0 } = {}) {
    if (!isNum(value) || !isNum(base)) return "—";
    const diff = value - base;
    const rawNum = fmtPrimaryDelta(diff, metric, { unit: "" });
    const zero = Math.abs(diff) < 1e-6 || (rawNum !== "—" && Number(rawNum) === 0);
    const better = metric.higher_is_better === false ? diff < 0 : diff > 0;
    // Subtracting two converted percentages can round an exact 1 SD difference up.
    const roundoff = Number.EPSILON * Math.max(Math.abs(value), Math.abs(base));
    const withinNoise = comparable && !zero && noiseBand > 0 && Math.abs(diff) <= noiseBand + roundoff;
    const tone = !comparable || zero || withinNoise ? "zero" : (better ? "pos" : "neg");
    const label = `${withinNoise ? "≈ " : ""}Δ ${fmtPrimaryDelta(zero ? 0 : diff, metric)}`;
    const title = withinNoise
      ? `${label} · ${L("噪声内 (±1 SD)", "within ±1 SD")} (±${fmtPrimaryDelta(noiseBand, metric, { decimals: 2 }).replace(/^\+/, "")})`
      : label;
    let bar = "";
    if (tone !== "zero" && maxAbsDelta > 0) {
      const width = (Math.abs(diff) / maxAbsDelta) * 100;
      const percent = waterfall ? width / 2 : mini ? Math.max(8, Math.round(width)) : width;
      const barClass = waterfall ? `waterfall-bar ${diff < 0 ? "left" : "right"}` : mini ? "mini-delta-bar" : "ablation-delta-bar";
      bar = `<span aria-hidden="true" class="${barClass} ${tone}" style="width:${esc(percent)}%"></span>`;
    }
    return `<span class="cmp-delta mono ${tone}" title="${esc(title)}">${esc(label)}</span>${bar}`;
  }

  function ablationValues(node, overrides) {
    const dict = v => v && typeof v === "object" && !Array.isArray(v) ? v : {};
    const params = { ...dict(node?.hyperparams), ...dict(node?.params), ...dict(overrides) };
    const values = new Map(Object.entries(params).map(([k, v]) => [k, JSON.stringify(v)]));
    return { params, values };
  }

  function factorText(row, key) {
    const value = row.params[key];
    return typeof value === "string" ? value : row.values.get(key);
  }

  function isShortFactor(row, key) {
    const v = row.params[key];
    return (v === null || typeof v !== "object") && factorText(row, key).length <= 24;
  }

  const REPEAT_KEYS = new Set(["num_runs"]);

  function ablationFactors(entries, { shortOnly = false, factorKeys = null } = {}) {
    // A prose-only row supplies no evidence that a fixed parameter was removed.
    const rows = entries.map(({ node, values, label, note, stat }) => ({
      node, label, note, stat, ...ablationValues(node, values),
    }));
    const structured = rows.filter(row => row.values.size);
    const keys = new Set(structured.flatMap(row => [...row.values.keys()]));
    const changed = [], locked = [];
    for (const key of keys) {
      if (REPEAT_KEYS.has(key)) continue;
      const first = structured[0];
      if (structured.some(row => !row.values.has(key) || row.values.get(key) !== first.values.get(key))) {
        changed.push(key);
      } else if (structured.length >= 2 && factorText(first, key).length <= 24) {
        if (shortOnly && (key.length > 24 || !isShortFactor(first, key))) continue;
        const value = first.params[key];
        locked.push(`${key} = ${typeof value === "boolean" ? (value ? "✓" : "✗") : factorText(first, key)}`);
      }
    }
    const bool = k => structured.every(row => !row.values.has(k) || typeof row.params[k] === "boolean");
    changed.sort((a, b) => Number(bool(b)) - Number(bool(a)) || a.length - b.length || a.localeCompare(b, "en"));
    // Display missing columns, but count only differences observed on both sides.
    const base = rows[0];
    const axes = Array.isArray(factorKeys) && factorKeys.length
      ? [...new Set(factorKeys)].filter(key => !REPEAT_KEYS.has(key)) : changed;
    for (const row of rows) {
      if (row === base || !base.values.size || !row.values.size) {
        row.flipped = row.unrecorded = null;
        continue;
      }
      row.flipped = axes.filter(key => base.values.has(key) && row.values.has(key)
        && row.values.get(key) !== base.values.get(key));
      row.unrecorded = axes.filter(key => base.values.has(key) !== row.values.has(key));
    }
    const compact = [], long = [];
    for (const key of changed) {
      if (shortOnly && key.length > 24) continue;
      const short = structured.every(row => !row.values.has(key) || isShortFactor(row, key));
      (short ? compact : long).push(key);
    }
    return { rows, changed, compact, long, locked, needDiff: structured.length < rows.length };
  }

  function ablationFactorBadge(keys, mini = false, unrecorded = []) {
    if (!keys) return "—";
    const k = keys.length;
    const u = Array.isArray(unrecorded) ? unrecorded.length : 0;
    const label = !k && u ? (mini ? `?${u}` : L(`?${u} 未登记`, `?${u} unrec`))
      : mini ? `${k > 1 ? "⚠" : ""}${k}F`
      : k === 0 ? L("同参", "Same") : k === 1 ? L("🎯 单因子", "🎯 1-factor")
      : k === 2 ? L("⚠ 双因子 (2)", "⚠ 2-factor")
      : L(`⚠ 多因子 (${k})`, `⚠ ${k}-factor`);
    const suffix = !mini && k && u ? `<small> · ?${esc(u)}</small>` : "";
    const title = u ? [
      k ? `${L("已变化", "Flipped")}: ${keys.join(", ")}` : "",
      `${L("未登记", "Unrecorded")}: ${unrecorded.join(", ")}`,
    ].filter(Boolean).join("\n") : keys.join(", ");
    return `<span class="cmp-delta ${k > 1 ? "warn" : "zero"} ablation-factor-badge" title="${esc(title)}">${esc(label)}${suffix}</span>`;
  }

  function ablationLockedBar(locked, limit = 6, coverage = "") {
    if (!locked.length && !coverage) return "";
    const extra = locked.slice(limit);
    return `<div class="ablation-locked-bar">
      ${coverage ? `<span class="ablation-chip ablation-coverage">${L("覆盖", "Coverage")} ${esc(coverage)}</span>` : ""}
      ${locked.length ? `<span>🔒 ${L("已锁定", "Locked")}</span>` : ""}
      ${locked.slice(0, limit).map(text => `<span class="ablation-chip" title="${esc(text)}">${esc(text)}</span>`).join("")}
      ${extra.length ? `<span title="${esc(extra.join("\n"))}">(+${esc(extra.length)})</span>` : ""}
    </div>`;
  }

  function ablationFactorValue(row, key) {
    if (!row.values.has(key)) return "—";
    const v = row.params[key];
    return typeof v === "boolean"
      ? `<span class="ablation-bool ${v ? "on" : "off"}">${v ? "✓" : "✗"}</span>`
      : esc(factorText(row, key));
  }

  function ablationFactorCell(row, key, flipped) {
    if (!row.values.has(key)) return "<td>—</td>";
    const text = factorText(row, key);
    const value = ablationFactorValue(row, key);
    return `<td class="${flipped ? "ablation-change" : ""}" title="${esc(text)}">${value}</td>`;
  }

  function miniDelta(n, anchor, comparisons) {
    if (!anchor) return "";
    const { base, pairs, maxAbsDelta } = comparisons || ablationComparisons(anchor, [n]);
    const { pair, score, noiseBand } = pairs.get(n);
    const delta = renderAblationDelta(score, base, getMeta().primary_metric, pair.comparable,
      { maxAbsDelta: comparisons ? maxAbsDelta : 0, mini: true, noiseBand });
    const warning = pair.comparable ? "" : `<span class="mini-warning" title="${esc(pair.blockers.join("\n"))}">⚠</span>`;
    return `<span class="mini-delta">${warning}${delta}</span>`;
  }

  function renderMiniMatrix2x2(b, nodeMap) {
    const mx = b.matrix;
    if (b.view_kind !== "matrix_2x2" || !Array.isArray(mx?.cells) || !mx.cells.length) return "";
    const anchor = nodeMap.get(mx.cells[0]?.[0]);
    const header = text => `<span class="mini-axis" title="${esc(text)}">${esc(text)}</span>`;
    let html = header(mx.corner_label || getMeta().matrix_default_corner || L("行\\列", "Row\\Col"));
    for (let c = 0; c < 2; c++) html += header(mx.cols?.[c] || L(`列 ${c + 1}`, `Col ${c + 1}`));
    for (let r = 0; r < 2; r++) {
      html += header(mx.rows?.[r] || L(`行 ${r + 1}`, `Row ${r + 1}`));
      for (let c = 0; c < 2; c++) {
        const id = mx.cells[r]?.[c];
        const n = nodeMap.get(id);
        const isAnchor = !r && !c;
        const scored = n && isNum(primaryScore(n));
        const score = scored ? fmtPrimaryShort(n) : "—";
        const hint = !scored && (mx.cell_hints?.[id] || (n && nodeStatusLabel(n.status || "queued")));
        const tip = [plainName(n) || id, score, hint].filter(Boolean).join(" · ");
        html += `<button type="button" class="mini-cell${isAnchor ? " is-anchor" : ""}" title="${esc(tip)}"
                     ${n ? `data-open-node="${esc(n.id)}"` : "disabled"}>
          <strong class="mono">${esc(score)}</strong>
          ${isAnchor ? `<span class="mini-base">${L("锚点", "Anchor")}</span>` : ""}
          ${hint ? `<span class="mini-hint">${esc(hint)}</span>` : ""}
          ${!isAnchor && scored && isNum(primaryScore(anchor)) ? miniDelta(n, anchor) : ""}
        </button>`;
      }
    }
    return `<div class="mini-matrix-2x2">${html}</div>`;
  }

  function renderMiniAblationStrip(b, nodeMap, { excludeRaw = false } = {}) {
    if (b.view_kind === "matrix_2x2" || !Array.isArray(b.node_ids)) return "";
    const nodes = [...new Set(b.node_ids)].map(id => nodeMap.get(id))
      .filter(n => n && (!excludeRaw || n.tier !== "raw"));
    const group = getAblationGroups(nodes, nodeMap).find(g => !excludeRaw || g.control.tier !== "raw");
    if (!group) return "";
    const { control, variants } = group;
    const rank = n => n.id === b.highlight_node_id ? 0 : (["completed", "done"].includes(n.status) ? 1 : 2);
    const shown = [control, ...variants.sort((a, b) => rank(a) - rank(b)).slice(0, 3)];
    const comparisons = ablationComparisons(control, shown.slice(1));
    const more = nodes.filter(n => !shown.includes(n)).length;
    const rows = shown.map(n => {
      const score = fmtPrimaryShort(n);
      const tip = [plainName(n), score, n === control ? "" : `Δ ${L("相对", "vs")} ${plainName(control)}`].filter(Boolean).join(" · ");
      return `<button type="button" class="mini-run" data-open-node="${esc(n.id)}" title="${esc(tip)}">
        <span class="mini-name">${esc(plainName(n))}</span>
        <strong class="mono">${esc(score)}</strong>
        ${n === control ? `<span class="mini-base">${L("基准", "Base")}</span>` : miniDelta(n, control, comparisons)}
      </button>`;
    }).join("");
    return `<div class="mini-ablation-strip">${rows}
      ${more ? `<button type="button" class="mini-more" data-inspect-branch="${esc(b.id)}">+${esc(more)} ${L("更多 / 详情", "more / Details")}</button>` : ""}
    </div>`;
  }

  function resolveAblationRows(b, spec, nodeMap, excludeRaw) {
    const visible = n => n && (!excludeRaw || n.tier !== "raw");
    const requested = nodeMap.get(spec.control_id);
    let rows;
    if (Array.isArray(spec.rows) && spec.rows.length) {
      rows = spec.rows.map(r => ({ ...r, node: nodeMap.get(r?.node_id) }))
        .filter(r => r.node && (r.is_control === true || visible(r.node)));
    } else {
      const nodes = [...new Set(Array.isArray(b.node_ids) ? b.node_ids : [])].map(id => nodeMap.get(id)).filter(visible);
      const group = !visible(requested) && getAblationGroups(nodes, nodeMap).find(g => visible(g.control));
      rows = (group ? [group.control, ...group.variants] : nodes).map(node => ({ node }));
    }
    if (!rows.length) return [];
    const control = rows.find(r => r.is_control === true)
      || (visible(requested) && (rows.find(r => r.node === requested) || { node: requested }))
      || rows[0];
    return [control, ...rows.filter(r => r.node !== control.node)];
  }

  function ablationMore(id, count, label) {
    return count > 0 ? `<button type="button" class="mini-more" data-inspect-branch="${esc(id)}">+${esc(count)} ${esc(label)}</button>` : "";
  }

  function renderMiniAblationMatrix(b, rows, factors, missingCells, coverage) {
    const spec = b.ablation || {};
    const maxRows = typeof spec.card_max_rows === "number" ? spec.card_max_rows : (rows.length === 5 ? 5 : 4);
    const [base, ...variants] = rows;
    const rank = r => r.node.id === b.highlight_node_id ? 0 : (["completed", "done"].includes(r.node.status) ? 1 : 2);
    const shown = base ? [base, ...variants.sort((a, b) => rank(a) - rank(b)).slice(0, maxRows - 1)] : [];
    const comparisons = ablationComparisons(base?.node, shown.slice(1).map(r => r.node));
    const runs = shown.map(row => {
      const name = row.label || plainName(row.node);
      const changed = factors.filter(f => row.flipped?.includes(f.key));
      const chips = !row.values.size ? [] : changed.length ? changed : factors;
      const tip = chips.map(f => `${f.label}: ${factorText(row, f.key) ?? "—"}`).join(" · ");
      return `<button type="button" class="mini-run" data-open-node="${esc(row.node.id)}" title="${esc([name, tip].filter(Boolean).join("\n"))}">
        <span class="mini-name">${esc(name)}</span>
        <strong class="mono">${esc(fmtPrimaryShort(row.node))}</strong>
        ${row === base ? `<span class="mini-base">${L("基准", "Base")}</span>` : miniDelta(row.node, base.node, comparisons)}
        ${chips.length || row.flipped ? `<span class="mini-factors">
          ${row.flipped ? ablationFactorBadge(row.flipped, true, row.unrecorded) : ""}
          ${chips.slice(0, 2).map(({ key, label }) => `<span class="mini-factor${changed.length ? " mini-val-changed" : ""}">
            <span>${esc(label)}</span> <span>${ablationFactorValue(row, key)}</span>
          </span>`).join("")}
          ${chips.length > 2 ? `<span>+${esc(chips.length - 2)}</span>` : ""}
        </span>` : ""}
      </button>`;
    }).join("");
    return `<div class="mini-ablation-matrix">${runs}
      ${ablationMore(b.id, rows.length - shown.length, L("更多 / 详情", "more / Details"))}
      ${missingCells.length ? `<button type="button" class="mini-missing" data-inspect-branch="${esc(b.id)}">◌ ${esc(missingCells.length)} ${L("未测", "untested")} · ${esc(coverage)}</button>` : ""}
    </div>`;
  }

  function renderAblationStats(row, pm) {
    const { params, metrics } = row.node;
    const n = [params?.num_runs, metrics?.num_runs].find(v => isNum(v) && v > 1);
    const stat = typeof row.stat === "string" ? row.stat.trim() : "";
    const chips = [];
    const statedRuns = stat.match(/\bN\s*=\s*(\d+(?:\.\d+)?)/i);
    const passMetric = /pass/i.test(pm.key) || /pass/i.test(pm.label);
    if (n) {
      const count = Number(statedRuns?.[1]) === n ? "" : `N=${n}`;
      const mean = passMetric && isNum(metrics?.pass_at_1_mean) && !/均值|\bmean\b/i.test(stat) ? L("均值", "mean") : "";
      if (count || mean) chips.push(`<span>${esc([count, mean].filter(Boolean).join(" "))}</span>`);
    }
    if (isNum(metrics?.pass_at_1_sd) && passMetric) {
      chips.push(`<span title="pass_at_1_sd">±${esc(metrics.pass_at_1_sd.toFixed(2))}</span>`);
    }
    if (isNum(metrics?.missing_bills) && metrics.missing_bills > 0) {
      chips.push(`<span class="ablation-bills">* ${esc(metrics.missing_bills)} ${L("缺账", "missing bill(s)")}</span>`);
    }
    if (stat) chips.push(`<span>${esc(stat)}</span>`);
    return chips.length ? `<span class="ablation-stats">${chips.join("")}</span>` : "";
  }

  function renderAblationTable(rows, factors, missingCells) {
    const control = rows[0]?.node;
    const { primary_metric: pm, secondary_metrics } = getMeta();
    const secs = secondary_metrics.slice(0, 2);
    const notes = rows.some(r => r.note) || missingCells.some(m => m.reason);
    const { base, pairs, maxAbsDelta } = ablationComparisons(control, rows.slice(1).map(r => r.node));
    const body = rows.map(row => {
      const n = row.node;
      const name = row.label || plainName(n);
      const result = pairs.get(n);
      const blocked = result && !result.pair.comparable;
      const badge = !result ? `<span class="ablation-control">${L("基准", "Control")}</span>` : blocked
        ? `<span class="cmp-delta warn" title="${esc(result.pair.blockers.join("\n"))}">⚠ ${L("不可比", "Incomparable")}</span>` : "";
      const delta = result ? renderAblationDelta(result.score, base, pm, !blocked, { maxAbsDelta, noiseBand: result.noiseBand }) : "—";
      return `<tr data-open-node="${esc(n.id)}">
        <td title="${esc(plainName(n))}">${badge} ${row.flipped ? ablationFactorBadge(row.flipped, false, row.unrecorded) : ""}
          <button type="button" class="ablation-name">${esc(name)}</button>
          ${renderAblationStats(row, pm)}</td>
        ${factors.map(({ key }) => ablationFactorCell(row, key, row.flipped?.includes(key))).join("")}
        <td class="mono" title="${esc(fmtPrimaryLabel(n))}">${esc(fmtPrimaryShort(n))}</td>
        <td><span class="ablation-primary-delta">${delta}</span></td>
        ${secs.map(sec => {
          const v = n.metrics?.[sec.key], ref = control.metrics?.[sec.key];
          const change = result && isNum(v) && isNum(ref) ? renderAblationDelta(v, ref, sec, !blocked) : "";
          return `<td class="mono">${esc(fmtSecondaryVal(n, sec))} ${change}</td>`;
        }).join("")}
        ${notes ? `<td class="ablation-diff" title="${esc(row.note || "")}">${esc(row.note || "")}</td>` : ""}
      </tr>`;
    }).join("");
    const missing = missingCells.map(mc => {
      const row = ablationValues(null, mc.values);
      return `<tr class="ablation-missing-row">
        <td><span class="ablation-missing-pill">◌ ${L("未测", "Not run")}</span> ${esc(mc.label)}</td>
        ${factors.map(({ key }) => ablationFactorCell(row, key)).join("")}
        ${"<td>—</td>".repeat(2 + secs.length)}
        ${notes ? `<td class="ablation-diff">${esc(mc.reason || "")}</td>` : ""}
      </tr>`;
    }).join("");
    return `<div class="ablation-scroll"><table class="cmp-table ablation-table">
      <thead><tr><th>${L("实验", "Run")}</th>
        ${factors.map(f => `<th title="${esc(f.key)}">${esc(f.label)}</th>`).join("")}
        <th>${esc(pm.label || L("主指标", "Primary"))}</th>
        <th>${L("Δ 相对基准", "Δ vs Control")}</th>
        ${secs.map(sec => `<th>${esc(sec.label || sec.key)}</th>`).join("")}
        ${notes ? `<th class="ablation-diff">${L("说明", "Note")}</th>` : ""}
      </tr></thead><tbody>${body}${missing}</tbody>
    </table></div>`;
  }

  function waterfallDiff(fromRow, toRow, labels) {
    const short = text => {
      const chars = Array.from(String(text));
      return chars.length > 24 ? chars.slice(0, 23).join("") + "…" : text;
    };
    const value = (row, key) => typeof row.params[key] === "boolean"
      ? (row.params[key] ? "✓" : "✗") : short(factorText(row, key));
    const changes = toRow.flipped.slice(0, 3).map(key =>
      `${short(labels.get(key) || key)}: ${value(fromRow, key)} → ${value(toRow, key)}`);
    if (toRow.flipped.length > 3) changes.push(`+${toRow.flipped.length - 3}`);
    return `<span class="waterfall-diff">${esc(changes.join(" · "))}</span>`;
  }

  function renderAblationWaterfall(b, nodeMap, control, compact, excludeRaw, rowOverridesMap, factorDefs) {
    const links = b.ablation?.waterfall;
    if (!Array.isArray(links)) return "";
    const visible = n => n && (!excludeRaw || n.tier !== "raw" || n === control);
    const { primary_metric: pm, secondary_metrics } = getMeta();
    const labels = new Map(factorDefs.map(f => [f.key, f.label]));
    const factorKeys = factorDefs.length ? [...labels.keys()] : null;
    const steps = [];
    let maxAbsDelta = 0;
    for (const link of links) {
      const from = nodeMap.get(link?.from), to = nodeMap.get(link?.to);
      if (!visible(from) || !visible(to)) continue;
      const pair = LT.checkPairComparability(to, from);
      const base = primaryScore(from), score = primaryScore(to);
      if (pair.comparable && isNum(score) && isNum(base)) {
        maxAbsDelta = Math.max(maxAbsDelta, Math.abs(score - base));
      }
      const { rows: [fromRow, toRow] } = ablationFactors([
        { node: from, values: rowOverridesMap.get(from.id) },
        { node: to, values: rowOverridesMap.get(to.id) },
      ], { factorKeys });
      steps.push({ link, from, to, pair, base, score, fromRow, toRow });
    }
    if (!steps.length) return "";
    const isChain = steps.length >= 2 && steps.every((s, i) => i === 0 || s.from === steps[i - 1].to);
    const customTitle = b.ablation.waterfall_title;
    const unsupportedClaim = /单因子|单因素|\b(?:single|one|1)[ -]?factor\b/i.test(customTitle)
      && steps.some(({ toRow }) => toRow.flipped?.length !== 1 || toRow.unrecorded.length);
    const title = customTitle && !unsupportedClaim ? customTitle
      : compact ? L("单步增量", "Step Δ") : L("阶梯归因（单步增量）", "Stepwise Attribution (Waterfall)");
    const shown = compact ? steps.slice(0, 3) : steps;
    const body = shown.map(({ link, from, to, pair, base, score, fromRow, toRow }) => {
      const names = `${plainName(from)} → ${plainName(to)}`;
      const scores = `${fmtPrimaryShort(from)} → ${fmtPrimaryShort(to)}`;
      const warning = pair.comparable ? "" : `<span class="mini-warning" title="${esc(pair.blockers.join("\n"))}">⚠</span>`;
      const delta = LT.renderAblationDelta(score, base, pm, pair.comparable,
        { maxAbsDelta, waterfall: true, noiseBand: metricNoiseBand(from, to, pm) });
      const sec = !compact && secondary_metrics.find(m => isNum(to.metrics?.[m.key]) && isNum(from.metrics?.[m.key]));
      return `<button type="button" class="waterfall-step" data-open-node="${esc(to.id)}" title="${esc([link.label, names, scores, link.note].filter(Boolean).join("\n"))}">
        <span class="waterfall-header">
          <span class="waterfall-label">${esc(link.label || names)}</span>
          ${ablationFactorBadge(toRow.flipped, compact, toRow.unrecorded)}
        </span>
        <span class="mini-delta">${warning}${delta}</span>
        ${!compact && toRow.flipped?.length ? waterfallDiff(fromRow, toRow, labels) : ""}
        ${!compact && link.label ? `<span class="waterfall-path">${esc(names)}</span>` : ""}
        ${!compact ? `<span class="waterfall-scores mono">${esc(scores)}</span>` : ""}
        ${sec ? `<span class="waterfall-secondary">${esc(sec.label || sec.key)} ${renderAblationDelta(to.metrics[sec.key], from.metrics[sec.key], sec, pair.comparable)}</span>` : ""}
        ${!compact && link.note ? `<span class="waterfall-note">${esc(link.note)}</span>` : ""}
      </button>`;
    }).join("");
    return `<div class="${compact ? "mini-waterfall" : "ablation-waterfall"}">
      <strong>🌊 ${esc(title)}
        ${steps.length >= 2 ? `<span class="waterfall-kind">${isChain ? L("连续链", "Continuous chain") : L("多起点对比", "Multi-origin deltas")}</span>` : ""}
      </strong>
      ${body}${ablationMore(b.id, steps.length - shown.length, L("步 / 详情", "steps / Details"))}
    </div>`;
  }

  function renderAblationCardView(b, nodeMap, { compact = false, excludeRaw = false } = {}) {
    const spec = b.ablation || {};
    const entries = resolveAblationRows(b, spec, nodeMap, excludeRaw);
    const missingCells = Array.isArray(spec.missing_cells) ? spec.missing_cells : [];
    if (!entries.length && !missingCells.length) return "";
    const declared = Array.isArray(spec.factors) ? spec.factors.filter(f => f?.key) : [];
    const { rows, compact: keys, locked } = ablationFactors(entries,
      { shortOnly: true, factorKeys: declared.map(f => f.key) });
    const factors = declared.length ? declared.map(f => ({ key: f.key, label: f.label || f.key }))
      : keys.map(key => ({ key, label: key }));
    const overrides = new Map(entries.map(r => [r.node.id, r.values]));
    const constants = Array.isArray(spec.locked) && spec.locked.length ? spec.locked : locked;
    const coverage = missingCells.length ? `${rows.length}/${rows.length + missingCells.length}` : "";
    return `<div class="${compact ? "mini-ablation-view" : "ablation-card-view"}">
      ${ablationLockedBar(constants, compact ? 3 : constants.length, coverage)}
      ${compact ? renderMiniAblationMatrix(b, rows, factors, missingCells, coverage) : renderAblationTable(rows, factors, missingCells)}
      ${renderAblationWaterfall(b, nodeMap, rows[0]?.node, compact, excludeRaw, overrides, declared)}
    </div>`;
  }

  function renderBirdKpi(b, nodeMap, { excludeRaw = false } = {}) {
    const ids = Array.isArray(b.node_ids) ? b.node_ids : [];
    const linkedNodesAll = ids.map((nid) => nodeMap.get(nid)).filter(Boolean);
    const branchHasMilestone = linkedNodesAll.some((n) => n.tier !== "raw");
    const hideRaw = excludeRaw && branchHasMilestone;
    const tbl = b && b.comparison_table;
    if (tbl && Array.isArray(tbl.rows) && tbl.rows.length > 0) {
      let tableRows = tbl.rows;
      if (hideRaw) {
        tableRows = tableRows.filter((r) => {
          const nid = r && !Array.isArray(r) ? r.node_id : null;
          if (!nid) return true;
          const nd = nodeMap.get(nid);
          return !nd || nd.tier !== "raw";
        });
      }
      if (tableRows.length > 0) {
        const cols = Array.isArray(tbl.columns) ? tbl.columns : [];
        const deltaCol = typeof tbl.delta_col === "number"
          ? tbl.delta_col
          : cols.findIndex((c) => /Δ|delta|变化|增益|差值|结论/i.test(String(c)));
        const isBaseRow = (r) => {
          const c = (r && !Array.isArray(r)) ? (Array.isArray(r.cells) ? r.cells : []) : (Array.isArray(r) ? r : []);
          const d = (deltaCol > 0 && c[deltaCol] !== undefined) ? String(c[deltaCol]).trim().toLowerCase() : "";
          return d === "base" || d === "基线" || d === "baseline";
        };
        const nonBaseRows = tableRows.filter((r) => !isBaseRow(r));
        const hlRow = tableRows.find((r) => r && !Array.isArray(r) && r.highlight)
          || (nonBaseRows.length ? nonBaseRows[nonBaseRows.length - 1] : tableRows[0]);
        const isObj = hlRow && !Array.isArray(hlRow);
        const cells = isObj ? (Array.isArray(hlRow.cells) ? hlRow.cells : []) : (Array.isArray(hlRow) ? hlRow : []);
        const rowTitle = cells[0] ? String(cells[0]) : "";
        let mainVal = "";
        for (let i = 1; i < cells.length; i++) {
          if (i === deltaCol) continue;
          const v = cells[i] !== undefined && cells[i] !== null ? String(cells[i]).trim() : "";
          if (v && v !== "—") { mainVal = v; break; }
        }
        const deltaVal = (deltaCol > 0 && cells[deltaCol] !== undefined) ? String(cells[deltaCol]).trim() : "";
        const tone = classifyDeltaTone(deltaVal, isObj ? hlRow.tone : null);
        const fullTip = [rowTitle, mainVal, deltaVal].filter(Boolean).join(" · ");
        if (rowTitle || mainVal || deltaVal) {
          return `
            <div class="bird-kpi-line" data-inspect-branch="${esc(b.id)}" title="${esc(fullTip)}">
              <span class="bird-kpi-metric mono">
                ${rowTitle ? `<span class="bird-kpi-label">${esc(rowTitle)}</span>` : ""}
                ${mainVal ? `<span class="bird-kpi-val">${esc(mainVal)}</span>` : ""}
              </span>
              ${deltaVal ? `<span class="cmp-delta ${tone} mono" title="${esc(deltaVal)}">${esc(deltaVal)}</span>` : ""}
            </div>`;
        }
      }
    }
    const candidateNodes = hideRaw ? linkedNodesAll.filter((n) => n.tier !== "raw") : linkedNodesAll;
    const scoredNodes = candidateNodes.filter((n) => fmtPrimaryShort(n) !== "—");
    if (scoredNodes.length) {
      const isExcl = (n) => LT.isExcludedNode ? LT.isExcludedNode(n) : isGraveNode(n);
      const validRuns = scoredNodes.filter((n) => !isExcl(n));
      const exclRuns = scoredNodes.filter((n) => isExcl(n));
      // Prefer non-excluded, non-baseline runs (e.g. valid re-eval over invalidated run!)
      const nonBaseValid = validRuns.filter((n) => !n.is_baseline);
      const pick = nonBaseValid.length
        ? nonBaseValid[nonBaseValid.length - 1]
        : (validRuns.length ? validRuns[validRuns.length - 1] : exclRuns[exclRuns.length - 1]);
      const sc = fmtPrimaryShort(pick);
      const badge = getOutcomeBadge(pick);
      const meta = getMeta();
      const pm = meta.primary_metric;
      let deltaBadge = "";
      if (!isExcl(pick) && !pick.is_baseline) {
        const base = getBaselineNode();
        const refNode = (pick.control_id && nodeMap.has(pick.control_id) && pick.control_id !== pick.id)
          ? nodeMap.get(pick.control_id)
          : (base && base.id !== pick.id ? base : null);
        const pScore = primaryScore(pick);
        const rScore = primaryScore(refNode);
        if (refNode && pScore !== null && rScore !== null) {
          const pairCmp = LT.checkPairComparability ? LT.checkPairComparability(pick, refNode) : { comparable: true };
          if (pairCmp.comparable) {
            const d = pScore - rScore;
            const tone = Math.abs(d) < 1e-6 ? "zero" : ((pm.higher_is_better === false ? d < 0 : d > 0) ? "pos" : "neg");
            deltaBadge = `<span class="cmp-delta ${tone} mono">${esc(fmtPrimaryDelta(d, pm))}</span>`;
          }
        }
      }
      const secTradeoff = fmtSecondarySummary(pick, 1)[0] || "";
      const exclHint = (validRuns.length && exclRuns.length)
        ? `<span class="pill pill-failed" style="font-size:9.5px;padding:1px 5px;" title="${esc(exclRuns.map((e) => `${e.id} (${fmtPrimaryShort(e)} ${e.status})`).join(", "))}">${L(`另含 ${exclRuns.length} 作废/撤回`, `+${exclRuns.length} excl`)}</span>`
        : "";
      return `
        <div class="bird-kpi-line" data-inspect-branch="${esc(b.id)}" title="${esc(`${plainName(pick)} · ${sc}${secTradeoff ? ` · ${secTradeoff}` : ""}`)}">
          <span class="bird-kpi-metric mono">
            <span class="bird-kpi-label">${esc(plainName(pick))}</span>
            <span class="bird-kpi-val">${esc(sc)}</span>
          </span>
          <span style="display:inline-flex;align-items:center;gap:4px;flex-wrap:wrap;justify-content:flex-end;">
            ${deltaBadge || `<span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>`}
            ${exclHint}
          </span>
        </div>`;
    }
    return "";
  }

  function renderCompactTableSummary(b) {
    const tbl = b && b.comparison_table;
    if (!tbl || !Array.isArray(tbl.rows) || !tbl.rows.length) return "";
    const cols = Array.isArray(tbl.columns) ? tbl.columns : [];
    const deltaCol = typeof tbl.delta_col === "number"
      ? tbl.delta_col
      : cols.findIndex((c) => /Δ|delta|变化|增益|差值|结论/i.test(String(c)));
    const isBaseRow = (r) => {
      const c = (r && !Array.isArray(r)) ? (Array.isArray(r.cells) ? r.cells : []) : (Array.isArray(r) ? r : []);
      const d = (deltaCol > 0 && c[deltaCol] !== undefined) ? String(c[deltaCol]).trim().toLowerCase() : "";
      return d === "base" || d === "基线" || d === "baseline";
    };
    const nonBaseRows = tbl.rows.filter((r) => !isBaseRow(r));
    const hlRow = tbl.rows.find((r) => r && !Array.isArray(r) && r.highlight)
      || (nonBaseRows.length ? nonBaseRows[nonBaseRows.length - 1] : tbl.rows[0]);
    const isObj = hlRow && !Array.isArray(hlRow);
    const cells = isObj ? (Array.isArray(hlRow.cells) ? hlRow.cells : []) : (Array.isArray(hlRow) ? hlRow : []);
    const rowTitle = cells[0] || tbl.title || "";
    const deltaVal = (deltaCol > 0 && cells[deltaCol] !== undefined) ? String(cells[deltaCol]) : "";
    const tone = classifyDeltaTone(deltaVal, isObj ? hlRow.tone : null);
    const metricParts = [];
    for (let i = 1; i < cells.length; i++) {
      if (i === deltaCol) continue;
      if (cells[i] !== undefined && cells[i] !== null && String(cells[i]).trim() !== "" && String(cells[i]).trim() !== "—") {
        metricParts.push(`${cols[i] || ""}: ${cells[i]}`);
      }
      if (metricParts.length >= 2) break;
    }
    const cardKey = `card:${b.id}`;
    return `
      <div class="compact-kpi-box">
        <div class="compact-kpi-top">
          <span class="compact-kpi-label">${esc(rowTitle)}</span>
          ${deltaVal ? `<span class="cmp-delta ${tone} mono">${esc(deltaVal)}</span>` : ""}
        </div>
        ${metricParts.length ? `<div class="compact-kpi-val mono">${esc(metricParts.join(" · "))}</div>` : ""}
        ${tbl.stats_note ? `<div class="compact-kpi-sub mono">${esc(tbl.stats_note)}</div>` : ""}
        <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-top:2px;">
          <button type="button" class="cmp-expand-btn" data-toggle-cmp-table="${esc(cardKey)}">
            📊 ${L(`展开本支对照表 (${tbl.rows.length} 行) ▾`, `Expand table (${tbl.rows.length} rows) ▾`)}
          </button>
          <button type="button" class="cmp-expand-btn" data-inspect-branch="${esc(b.id)}">
            ${L("全量明细 →", "Full Details →")}
          </button>
        </div>
      </div>`;
  }

  function renderMergeParentChips(b, branchMap) {
    const pids = Array.isArray(b.parent_ids) ? b.parent_ids : [];
    const extras = pids.slice(1).filter((pid) => pid && pid !== b.parent_id);
    if (!extras.length) return "";
    return `<div class="merge-parent-row">${extras.map((pid) => {
      const pb = branchMap.get(pid);
      const lbl = pb ? (pb.title || pid) : pid;
      return `<button type="button" class="merge-parent-chip" data-inspect-branch="${esc(pid)}" title="${L("额外融合父分支：", "Merged parent branch: ")}${esc(lbl)}">⊕ ${L("融合自", "Merged")}: ${esc(lbl.length > 22 ? `${lbl.slice(0, 21)}…` : lbl)}</button>`;
    }).join("")}</div>`;
  }

  function renderHumanExecutiveStrip() {
    const exec = LT.getExecutiveSummary ? LT.getExecutiveSummary() : null;
    const ns = getNorthStar();
    const story = getStory();
    const meta = getMeta();
    const ov = getOverview() || {};
    const glossary = getGlossary ? getGlossary() : [];
    const nodeMap = getNodeMap();
    const pm = meta.primary_metric || {};
    const secs = Array.isArray(meta.secondary_metrics) ? meta.secondary_metrics : [];
    const heroQ = (exec && exec.p0_question) || ns.p0_question || story.hero_question || ov.headline || meta.title || L("实验决策总览", "Research Decision Board");
    const rawContext = String((ov.charter && ov.charter.motivation && ov.charter.motivation.headline) || ov.summary || "").trim();
    const contextShort = (rawContext && rawContext !== heroQ)
      ? (rawContext.length > 140 ? `${rawContext.slice(0, 139)}…` : rawContext)
      : "";
    const dirHint = pm.higher_is_better === false ? L("↓ 越低越好", "↓ Lower is better") : L("↑ 越高越好", "↑ Higher is better");
    let rawPmDesc = String(pm.description || "").trim();
    if (!rawPmDesc && glossary.length && pm.label) {
      const needle = String(pm.label).trim().toLowerCase();
      const match = glossary.find((g) => {
        if (!g) return false;
        const term = String(g.term || "").trim().toLowerCase();
        if (term === needle || term.startsWith(`${needle} `) || term.startsWith(`${needle}/`) || term.startsWith(`${needle} /`)) return true;
        return Array.isArray(g.aliases) && g.aliases.some((a) => String(a || "").trim().toLowerCase() === needle);
      });
      if (match) rawPmDesc = String(match.short || match.full || "").trim();
    }
    const pmDescShort = rawPmDesc ? (rawPmDesc.length > 220 ? `${rawPmDesc.slice(0, 219)}…` : rawPmDesc) : "";
    const secLabelList = secs.slice(0, 3).map((s) => s.label || s.key).filter(Boolean);

    const champ = exec && exec.champion;
    const candidate = !champ && exec && exec.incomparable_candidate;
    const cardNode = champ || candidate;
    const fullCardNode = cardNode ? nodeMap.get(cardNode.id) : null;
    const cardSecSummary = fullCardNode ? fmtSecondaryLabeled(fullCardNode, 2) : [];
    const base = exec && exec.baseline;
    const running = (exec && exec.running) || { node_count: 0, queue_count: 0 };
    const fullOpenDirs = LT.getOpenDirectives ? [...LT.getOpenDirectives()].reverse() : [];
    const openDirs = fullOpenDirs.length
      ? fullOpenDirs
      : ((exec && Array.isArray(exec.open_directives)) ? exec.open_directives : []);
    const openDirCount = fullOpenDirs.length
      || ((exec && typeof exec.open_directives_count === "number") ? exec.open_directives_count : openDirs.length);
    const graveCnt = (exec && typeof exec.graveyard_count === "number") ? exec.graveyard_count : getNodes().filter(isGraveNode).length;

    let champBadge = "";
    let champSub = "";
    let champCautionNote = "";
    if (cardNode) {
      const st = cardNode.comparability_status || "no_baseline";
      const noteObj = cardNode.comparability_note || {};
      const noteTxt = L(noteObj.zh || noteObj.en || "", noteObj.en || "");
      if (candidate) {
        champBadge = `<span class="pill pill-failed">⛔ ${L("不可直接比", "Incomparable")}</span>`;
      } else if (st === "verified_comparable") {
        champBadge = `<span class="pill pill-done" title="${esc(noteTxt)}">✓ ${L("同口径可信", "Comparable")}</span>`;
      } else if (st === "caution") {
        champBadge = `<span class="pill pill-queued" title="${esc(noteTxt)}">⚠ ${L("需核条件", "Caution")}</span>`;
        if (noteTxt) champCautionNote = noteTxt;
      } else if (st === "baseline_only") {
        champBadge = `<span class="pill pill-muted">${L("仅基线", "Baseline Only")}</span>`;
      } else {
        champBadge = `<span class="pill pill-muted">${L("暂无基线", "No Baseline")}</span>`;
      }
      champSub = champ && base && base.id !== champ.id
        ? `${L("基线", "Baseline")}: ${base.metric_text}${champ.delta_text ? ` (${champ.delta_text})` : ""}`
        : noteTxt;
    }

    const runTotal = (running.queue_count || 0) + (running.node_count || 0);
    let runCardTitle = `⚡ ${L("进行中", "In Flight")}`;
    let runPillHtml = `<span class="pill ${runTotal > 0 ? "pill-running" : "pill-muted"} mono">${runTotal > 0 ? L(`${runTotal} 项运行中`, `${runTotal} active`) : L("空闲", "Idle")}</span>`;
    let runBody = `<div class="exec-empty">${L("当前无运行中实验", "No active runs right now")}</div>`;
    if (running.first_queue) {
      const q = running.first_queue;
      const hasProg = isNum(q.progress_done) && isNum(q.progress_total) && q.progress_total > 0;
      const pct = hasProg ? Math.min(100, Math.round((q.progress_done / q.progress_total) * 100)) : 0;
      runBody = `
        <div class="exec-main-val">${esc(q.current_task || q.queue_id || L("运行中", "Running"))}</div>
        ${hasProg ? `
          <div class="hero-live-prog"><div class="slim-track"><div class="slim-fill" style="width:${pct}%;background:var(--sky);"></div></div><span class="mono" style="font-size:11px;color:var(--text-2);">${esc(q.progress_done)}/${esc(q.progress_total)}</span></div>` : ""}`;
    } else if (running.first_node) {
      const rn = running.first_node;
      runBody = `<div class="exec-main-val" data-open-node="${esc(rn.id)}" style="cursor:pointer;">${esc(rn.title || rn.id)} <span class="mono" style="color:var(--pill-run-text);">${esc(rn.metric_text || "")}</span></div>`;
    } else {
      const isExcl = (n) => LT.isExcludedNode ? LT.isExcludedNode(n) : isGraveNode(n);
      const doneMilestones = getNodes()
        .map((n, idx) => ({ n, idx }))
        .filter(({ n }) => n && !isExcl(n) && n.tier !== "raw" && (n.status === "completed" || n.status === "done") && fmtPrimaryShort(n) !== "—");
      if (doneMilestones.length) {
        doneMilestones.sort((a, b) => {
          const ta = String(a.n.timestamp || a.n.updated_at || "");
          const tb = String(b.n.timestamp || b.n.updated_at || "");
          if (ta !== tb) return tb.localeCompare(ta);
          return b.idx - a.idx;
        });
        const latest = doneMilestones[0].n;
        const latestSecs = fmtSecondaryLabeled(latest, 2);
        runCardTitle = `🆕 ${L("最新产出", "Latest Result")}`;
        runPillHtml = `<span class="pill pill-muted">${L("无运行中任务", "Idle")}</span>`;
        runBody = `
          <div class="exec-main-val" data-open-node="${esc(latest.id)}" style="cursor:pointer;">
            <span class="mono" style="font-weight:700;color:var(--text-strong);">${esc(fmtPrimaryShort(latest))}</span>
            <span class="exec-champ-name">${esc(plainName(latest))}</span>
          </div>
          ${latestSecs.length ? `<div class="exec-sec-row mono">${latestSecs.map((s) => `<span class="exec-sec-chip">${esc(s)}</span>`).join("")}</div>` : ""}`;
      }
    }

    const dirKindIcon = { approve: "👍", park: "⏸", reject: "✕", note: "💬" };
    const renderExecDirRow = (d, fullText = false) => {
      const txt = String(d.text || "");
      const body = fullText || txt.length <= 64 ? txt : `${txt.slice(0, 64)}…`;
      return `
      <div class="exec-dir-row">
        <span class="exec-dir-txt" ${fullText ? 'style="white-space:normal;overflow-wrap:anywhere;"' : ""} title="${esc(txt)}">${dirKindIcon[d.kind] || "💬"} <b>${esc(d.target_id || L("全局", "All"))}</b>: ${esc(body)}</span>
        ${!ui.staticMode ? `<button type="button" class="exec-dir-done" data-resolve-directive="${esc(d.id)}" title="${L("标记已完成", "Mark resolved")}">✓</button>` : ""}
      </div>`;
    };
    const extraOpenDirs = openDirs.slice(2);
    const hasLongVisible = openDirs.slice(0, 2).some((d) => String(d.text || "").length > 64);
    const dirRowsHtml = openDirs.length ? `
      ${openDirs.slice(0, 2).map((d) => renderExecDirRow(d, false)).join("")}
      ${(extraOpenDirs.length || hasLongVisible) ? `
        <details class="exec-dir-more">
          <summary>${extraOpenDirs.length ? L(`展开全部 ${openDirs.length} 条批示`, `Show all ${openDirs.length} directives`) : L("展开批示全文", "Expand full text")}</summary>
          <div class="exec-dir-list" style="margin-top:4px;">
            ${openDirs.map((d) => renderExecDirRow(d, true)).join("")}
          </div>
        </details>` : ""}
    ` : `<div class="exec-empty">${L("暂无未处理批示 — 随时给下一轮 Agent 留决策", "No open directives — leave guidance for the next run")}</div>`;

    return `
      <section class="exec-strip" id="exec-decision-strip">
        <div class="exec-head">
          <div class="exec-head-left">
            <span class="hero-eyebrow">${L("🎯 实验报表速览（零背景导读）", "🎯 RESEARCH BRIEF & DECISION BOARD")}</span>
            <h1 class="exec-question">${esc(heroQ)}</h1>
            <div class="exec-primer">
              ${contextShort ? `<div class="exec-context-line" title="${esc(rawContext)}">${esc(contextShort)}</div>` : ""}
              <div class="exec-metric-primer" ${rawPmDesc ? `title="${esc(rawPmDesc)}"` : ""}>
                <span>📊 <b>${esc(pm.label || L("主指标", "Primary Metric"))}</b> (${esc(dirHint)})</span>
                ${pmDescShort ? `<span class="exec-primer-sep">·</span><span>${esc(pmDescShort)}</span>` : ""}
                ${secLabelList.length ? `<span class="exec-primer-sep">·</span><span class="exec-tradeoff-group">${L("同时看：", "Trade-offs: ")}${secLabelList.map((lbl) => `<span class="exec-primer-chip">${esc(lbl)}</span>`).join("")}</span>` : ""}
              </div>
            </div>
          </div>
          <div class="exec-head-actions">
            ${hasOverview() ? `<button type="button" class="btn btn-sm btn-ghost" data-jump-tab="overview">🧭 ${L("项目背景", "Background")}</button>` : ""}
            ${glossary.length > 0 ? `<button type="button" class="btn btn-sm btn-ghost" data-open-glossary="1">📖 ${L(`术语 (${glossary.length})`, `Glossary (${glossary.length})`)}</button>` : ""}
            ${!ui.staticMode ? `<button type="button" class="btn btn-sm btn-primary" data-directive-open="project" data-directive-target="" data-directive-label="${esc(meta.project || L("项目全局", "Project"))}">💬 ${L("下达批示", "+ Directive")}</button>` : ""}
          </div>
        </div>
        <div class="exec-grid">
          <div class="exec-card ${cardNode ? "is-clickable" : ""}" ${cardNode ? `data-open-node="${esc(cardNode.id)}"` : ""}>
            <div class="exec-card-top">
              <span class="exec-card-k">${candidate ? L("候选实验", "Candidate") : L("🏆 当前最优", "🏆 Current Best")}</span>
              ${champBadge}
            </div>
            ${candidate ? `<div class="exec-main-val">${L("尚无可比胜出者", "No comparable winner yet")}</div>` : ""}
            ${cardNode ? `
              <div class="exec-main-val"><span class="mono exec-big-num">${esc(cardNode.metric_text)}</span> <span class="exec-champ-name">${esc(cardNode.title)}</span></div>
              ${cardSecSummary.length ? `<div class="exec-sec-row mono">${cardSecSummary.map((s) => `<span class="exec-sec-chip">${esc(s)}</span>`).join("")}</div>` : ""}
              <div class="exec-sub">${esc(champSub)}</div>
              ${champCautionNote && champCautionNote !== champSub ? `<div class="exec-caution-note">⚠ ${esc(champCautionNote)}</div>` : ""}
            ` : `<div class="exec-empty">${L("尚无已完成的里程碑实测", "No completed milestone run yet")}</div>`}
          </div>

          <div class="exec-card">
            <div class="exec-card-top">
              <span class="exec-card-k">${runCardTitle}</span>
              ${runPillHtml}
            </div>
            ${runBody}
            <div class="exec-sub">${graveCnt > 0 ? L(`🪦 ${graveCnt} 条已作废/撤回（已隔离）`, `🪦 ${graveCnt} invalidated / isolated`) : L("0 条作废记录", "0 invalidated runs")}</div>
          </div>

          <div class="exec-card">
            <div class="exec-card-top">
              <span class="exec-card-k">🧭 ${L("人工批示", "Human Directives")}</span>
              <span class="pill ${openDirCount > 0 ? "pill-p0" : "pill-muted"} mono">${L(`${openDirCount} 待处理`, `${openDirCount} open`)}</span>
            </div>
            <div class="exec-dir-list">${dirRowsHtml}</div>
          </div>
        </div>
      </section>`;
  }

  function renderHumanBranchCard(b, depth, nodeMap, branchMap, missingParent, isFiltered, childCount, isCollapsed, isSearchHit, isAncestorCtx, rootCount) {
    const st = normBranchStatus(b.status);
    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
    const depthCls = isFiltered ? "is-filtered" : (depth === 0 ? "depth-0" : (depth === 1 ? "depth-1" : "depth-2"));
    const isNegStatus = ["abandoned", "failed", "withdrawn", "invalidated"].includes(st);
    const isActionable = st === "running" || st === "planned" || st === "paused";
    const isP0Main = b.priority === "P0" && !isNegStatus;
    const isIndependentRoot = depth === 0 && !b.parent_id && rootCount > 1;
    const rawCnt = Number(b.raw_node_count || 0);
    const openBranchDirs = LT.getBranchDirectives ? LT.getBranchDirectives(b.id).filter((d) => d.status === "open") : [];
    const reportChips = LT.renderReportChipsHtml(LT.getEntityReports(b), { maxChips: 1, branchId: b.id });
    const kpiHtml = (b.view_kind === "ablation"
      ? renderAblationCardView(b, nodeMap, { compact: true, excludeRaw: true })
      : renderMiniMatrix2x2(b, nodeMap) || renderMiniAblationStrip(b, nodeMap, { excludeRaw: true }))
      || renderBirdKpi(b, nodeMap, { excludeRaw: true });
    const statusPillHtml = LT.renderReconciledBranchStatusPill
      ? LT.renderReconciledBranchStatusPill(b, { short: true })
      : `<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`;
    const changes = formatBranchChanges(b);
    const takeaway = getBranchTakeaway(b);
    const purpose = getBranchPurpose(b);
    const negReason = b.withdrawal_reason || b.stop_reason || "";
    const summaryLine = takeaway ? `💡 ${takeaway}` : (purpose ? `🎯 ${purpose}` : "");
    const mergeHtml = renderMergeParentChips(b, branchMap);
    const subtreeBtn = childCount > 0
      ? `<button type="button" class="subtree-collapse-btn" data-toggle-subtree="${esc(b.id)}" title="${isCollapsed ? L("展开子分支", "Expand child branches") : L("折叠子分支", "Fold child branches")}">${isCollapsed ? L(`▸ 展开 ${childCount} 支`, `▸ +${childCount}`) : L(`▾ ${childCount} 子分支`, `▾ ${childCount} sub`)}</button>`
      : "";
    const quickDirsHtml = (!ui.staticMode && isActionable) ? `
      <div class="human-dir-bar">
        <button type="button" class="hdir-btn" data-directive-quick="approve" data-directive-target="${esc(b.id)}" data-directive-title="${esc(b.title || b.id)}" title="${L("批准该方向继续推进", "Approve this branch")}">👍 ${L("批准", "Approve")}</button>
        <button type="button" class="hdir-btn" data-directive-quick="park" data-directive-target="${esc(b.id)}" data-directive-title="${esc(b.title || b.id)}" title="${L("暂缓该分支", "Park this branch")}">⏸ ${L("暂缓", "Park")}</button>
        <button type="button" class="hdir-btn" data-directive-open="branch" data-directive-target="${esc(b.id)}" data-directive-label="${esc(b.title || b.id)}" title="${L("写一条决策批注给 Agent", "Leave a note for Agent")}">💬 ${L("批注", "Note")}</button>
      </div>` : "";
    const compactNoteBtn = (!ui.staticMode && !isActionable)
      ? `<button type="button" class="bc-act-btn" data-directive-open="branch" data-directive-target="${esc(b.id)}" data-directive-label="${esc(b.title || b.id)}" title="${L("对该分支留一条批注给 Agent", "Leave a note on this branch")}">💬</button>`
      : "";

    return `
      <article class="branch-card is-human status-${esc(st)} ${depthCls} ${isP0Main ? "is-p0-main" : ""} ${isSearchHit ? "search-match" : ""} ${isAncestorCtx ? "is-ancestor-ctx" : ""}" data-branch-id="${esc(b.id)}">
        ${isAncestorCtx ? `<div class="ancestor-ctx-chip">🔗 ${L("上下文祖先", "Ancestor")}</div>` : ""}
        ${isIndependentRoot && !isAncestorCtx ? `<div class="parent-ref-chip is-root-chip">🌱 ${L("独立并行路线", "Parallel Root")}</div>` : ""}
        ${missingParent ? `<div class="parent-ref-chip">↖ ${esc(missingParent.title)}</div>` : ""}
        ${mergeHtml}
        <div class="bc-top-row">
          <div class="bc-badges">
            ${statusPillHtml}
            ${isP0Main ? `<span class="pill pill-p0">P0</span>` : ""}
            ${rawCnt > 0 ? `<span class="pill pill-muted mono" title="${L("过程试验默认在人类视图折叠，切至 Harness 视图可查看全量", "Raw sweep trials collapsed in Human View")}">+${rawCnt} ${L("过程试验", "raw")}</span>` : ""}
            ${openBranchDirs.length > 0 ? `<span class="pill pill-queued mono">💬 ${openBranchDirs.length}</span>` : ""}
          </div>
          <div class="bc-top-actions">
            ${compactNoteBtn}
            <button type="button" class="bc-act-btn" data-inspect-branch="${esc(b.id)}">${L("详情", "Details")}</button>
          </div>
        </div>
        <div class="bc-head-main" data-inspect-branch="${esc(b.id)}">
          <h2 class="bc-title">${esc(b.title || b.id)}</h2>
        </div>
        ${changes ? `<div class="human-changes" title="${esc(changes)}">🔧 ${esc(changes)}</div>` : ""}
        ${reportChips}
        ${kpiHtml}
        ${summaryLine ? `<div class="human-summary">${esc(summaryLine)}</div>` : ""}
        ${(isNegStatus && negReason) ? `<div class="bc-neg-reason">${esc(negReason)}</div>` : ""}
        ${quickDirsHtml}
        ${subtreeBtn}
      </article>`;
  }

  function renderBranchCard(b, depth, nodeMap, sessionMap, missingParent, isFiltered, childCount = 0, isCollapsed = false, isSearchHit = false, density = "detailed", isAncestorCtx = false, branchAlertMap = null, rootCount = 1) {
    if (LT.isHumanMode && LT.isHumanMode()) {
      return renderHumanBranchCard(b, depth, nodeMap, getBranchMap(), missingParent, isFiltered, childCount, isCollapsed, isSearchHit, isAncestorCtx, rootCount);
    }
    const st = normBranchStatus(b.status);
    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
    const depthCls = isFiltered ? "is-filtered" : (depth === 0 ? "depth-0" : (depth === 1 ? "depth-1" : "depth-2"));
    const findings = getBranchFindings(b);
    const viewKind = b.view_kind || "summary";
    const isBirdMode = density === "bird";
    const reportChips = LT.renderReportChipsHtml(LT.getEntityReports(b), { maxChips: 1, branchId: b.id });
    const isCompactMode = density === "compact";
    const isNegStatus = ["abandoned", "failed", "withdrawn", "invalidated"].includes(st);
    const isP0Main = b.priority === "P0" && !isNegStatus;
    const isHlBranch = Boolean(b.highlighted);
    const hlColor = hlColorOf(b.highlight_color);
    const isIndependentRoot = depth === 0 && !b.parent_id && rootCount > 1;
    const negReason = b.withdrawal_reason || b.stop_reason || "";
    const brLims = Array.isArray(b.limitations) ? b.limitations : [];
    const branchMap = getBranchMap();
    const mergeChipsHtml = renderMergeParentChips(b, branchMap);
    const rawCnt = Number(b.raw_node_count || 0);

    if (isBirdMode) {
      const birdBadges = [];
      if (isHlBranch) birdBadges.push(`<span class="pill hl-pill hl-${hlColor}" title="${esc(b.highlight_note || L("重点高亮分支", "Highlighted branch"))}">★</span>`);
      if (LT.renderReconciledBranchStatusPill) {
        birdBadges.push(LT.renderReconciledBranchStatusPill(b, { short: true }));
      } else if (st === "running") {
        birdBadges.push(`<span class="pill pill-running"><span class="dot dot-running" style="width:5.5px;height:5.5px;"></span>${L("进行中", "Run")}</span>`);
      } else {
        birdBadges.push(`<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`);
      }
      if (isP0Main) birdBadges.push(`<span class="pill pill-p0">P0</span>`);
      if (rawCnt > 0) birdBadges.push(`<span class="pill pill-muted mono">+${rawCnt} raw</span>`);
      if (b.period) birdBadges.push(`<span class="period-chip">${esc(b.period)}</span>`);

      const birdActionsHtml = `
        <div class="bc-actions">
          ${LT.canEditUi() ? `<button type="button" class="bc-act-btn hl-star-btn ${isHlBranch ? `is-on hl-${hlColor}` : ""}" data-toggle-branch-hl="${esc(b.id)}" title="${isHlBranch ? L("取消收藏", "Unstar branch") : L("收藏为重点", "Star branch")}">${isHlBranch ? "★" : "☆"}</button>` : ""}
          ${LT.canEditUi() ? `
            <button type="button" class="bc-act-btn fork" data-fork-branch="${esc(b.id)}" title="${L("从此分支分叉新实验", "Fork child branch")}">+</button>
            <button type="button" class="bc-act-btn" data-edit-branch="${esc(b.id)}" title="${L("编辑分支", "Edit branch")}">✎</button>
          ` : ""}
        </div>`;

      const birdKpiHtml = (viewKind === "ablation"
        ? renderAblationCardView(b, nodeMap, { compact: true, excludeRaw: false })
        : renderMiniMatrix2x2(b, nodeMap) || renderMiniAblationStrip(b, nodeMap))
        || renderBirdKpi(b, nodeMap);
      const birdTakeaway = getBranchTakeaway(b);
      const birdPurpose = getBranchPurpose(b);
      const birdSummary = birdTakeaway
        ? `💡 ${birdTakeaway}`
        : (birdPurpose ? `🎯 ${birdPurpose}` : "");
      const birdTip = [
        birdPurpose ? `🎯 ${L("目的：", "Purpose: ")}${birdPurpose}` : "",
        birdTakeaway ? `💡 ${L("结论：", "Takeaway: ")}${birdTakeaway}` : "",
      ].filter(Boolean).join("\n");
      const birdSubtreeBtn = childCount > 0
        ? `<button type="button" class="subtree-collapse-btn" data-toggle-subtree="${esc(b.id)}" title="${isCollapsed ? L("展开子分支", "Expand child branches") : L("折叠子分支", "Fold child branches")}">${isCollapsed ? L(`▸ 展开 ${childCount} 支`, `▸ +${childCount}`) : L(`▾ ${childCount} 子分支`, `▾ ${childCount} sub`)}</button>`
        : "";

      return `
        <article class="branch-card is-bird status-${esc(st)} ${depthCls} ${isP0Main ? "is-p0-main" : ""} ${isHlBranch ? `is-highlighted hl-${hlColor}` : ""} ${isSearchHit ? "search-match" : ""} ${isAncestorCtx ? "is-ancestor-ctx" : ""}" data-branch-id="${esc(b.id)}">
          ${isAncestorCtx ? `<div class="ancestor-ctx-chip">🔗 ${L("祖先上下文", "Ancestor")}</div>` : ""}
          ${isIndependentRoot && !isAncestorCtx ? `<div class="parent-ref-chip is-root-chip">🌱 ${L("独立并行路线", "Independent Root")}</div>` : ""}
          ${missingParent ? `<div class="parent-ref-chip">↖ ${esc(missingParent.title)}</div>` : ""}
          ${mergeChipsHtml}
          <div class="bc-top-row">
            <div class="bc-badges">${birdBadges.join("")}</div>
            ${birdActionsHtml}
          </div>
          <div class="bc-head-main" data-inspect-branch="${esc(b.id)}" title="${esc(birdTip || L("点击打开分支完整详情、数据表与一手证据", "Click to open full branch drawer"))}">
            <h2 class="bc-title">${esc(b.title || b.id)}</h2>
          </div>
          ${reportChips}
          ${birdKpiHtml}
          ${birdSummary ? `<div class="bird-summary" title="${esc(birdTip)}">${esc(birdSummary)}</div>` : ""}
          ${birdSubtreeBtn}
        </article>
      `;
    }

    const badges = [];
    if (isHlBranch) {
      badges.push(`<span class="pill hl-pill hl-${hlColor}" title="${esc(b.highlight_note || L("重点高亮分支", "Highlighted branch"))}">★ ${L("重点", "Focus")}</span>`);
    }
    if (LT.renderReconciledBranchStatusPill) {
      badges.push(LT.renderReconciledBranchStatusPill(b, { short: false }));
    } else if (st === "running") {
      badges.push(`<span class="pill pill-running"><span class="dot dot-running" style="width:6px;height:6px;"></span>${L("进行中", "Running")}</span>`);
    } else {
      badges.push(`<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`);
    }
    if (b.priority === "P0" && !isNegStatus) {
      badges.push(`<span class="pill pill-p0">${L("P0 主线", "P0 Main")}</span>`);
    } else if (b.priority === "P1" && !isNegStatus) {
      badges.push(`<span class="pill pill-muted">P1</span>`);
    }
    if (childCount >= 2) {
      badges.push(`<span class="period-chip" title="${L("由此分叉出多条并行路线", "Forks into parallel routes")}">⑂ ${L(`并行 ×${childCount}`, `Parallel ×${childCount}`)}</span>`);
    }
    if (b.period) {
      badges.push(`<span class="period-chip" title="${L("实验周期", "Experiment period")}">📅 ${esc(b.period)}</span>`);
    }

    if (b.owner_session_id) {
      const sess = sessionMap.get(b.owner_session_id);
      const rawOwner = (sess && sess.label) ? String(sess.label) : String(b.owner_session_id);
      const ownerName = rawOwner.replace(/^([a-z0-9_-]+:[0-9a-f]{8})-[0-9a-f-]{12,}$/i, "$1");
      const staleCls = (sess && sess.is_stale) ? " stale" : "";
      badges.push(`<span class="owner-chip${staleCls}" title="${L("当前认领会话：", "Claimed by: ")}${esc(b.owner_session_id)}">👤 ${esc(ownerName)}</span>`);
    }
    const branchBeliefs = getBranchBeliefs(b.id);
    if (branchBeliefs.length > 0) {
      const hasTension = branchBeliefs.some((bel) => bel.status === "weakened" || bel.status === "refuted");
      badges.push(`<span class="belief-pill-chip${hasTension ? " has-tension" : ""}" title="${L("关联研究信念（点击详情查看证据谱系）", "Linked research beliefs (click Details to inspect)")}">🧠 ${branchBeliefs.length} ${L("信念", branchBeliefs.length === 1 ? "belief" : "beliefs")}</span>`);
    }
    if (Array.isArray(b.axes) && b.axes.length > 0) {
      const primaryAxis = b.axes[0];
      const extraTip = b.axes.length > 1 ? ` (+${b.axes.slice(1).map(axisLabelById).join(", ")})` : "";
      badges.push(`<span class="axis-mini-chip" title="${L("探索维度：", "Exploration axis: ")}${esc(axisLabelById(primaryAxis))}${esc(extraTip)}">🧭 ${esc(axisLabelById(primaryAxis))}</span>`);
    }
    const brAlert = branchAlertMap && branchAlertMap.get(b.id);
    if (brAlert) {
      badges.push(`<span class="warn-dot-chip ${brAlert.severity === "blocker" ? "is-blocker" : "is-warn"}" title="${esc(brAlert.title)}">${esc(brAlert.label)}</span>`);
    }

    if (rawCnt > 0) {
      badges.push(`<span class="pill pill-muted mono">+${rawCnt} raw</span>`);
    }
    const actionsHtml = `
      <div class="bc-actions">
        ${LT.canEditUi() ? `<button type="button" class="bc-act-btn hl-star-btn ${isHlBranch ? `is-on hl-${hlColor}` : ""}" data-toggle-branch-hl="${esc(b.id)}" title="${isHlBranch ? L("取消收藏", "Unstar branch") : L("收藏为重点", "Star branch")}">${isHlBranch ? "★" : "☆"}</button>` : ""}
        ${LT.canEditUi() ? `
          <button type="button" class="bc-act-btn fork" data-fork-branch="${esc(b.id)}" title="${L("从此分支分叉新实验", "Fork child branch")}">${L("+ 分叉", "+ Fork")}</button>
          <button type="button" class="bc-act-btn" data-edit-branch="${esc(b.id)}" title="${L("编辑分支", "Edit branch")}">✎</button>
          <button type="button" class="bc-act-btn del" data-delete-branch="${esc(b.id)}" title="${L("删除分支", "Delete branch")}">×</button>
        ` : `<button type="button" class="bc-act-btn" data-inspect-branch="${esc(b.id)}" title="${L("查看分支详情", "Inspect details")}">${L("详情", "Details")}</button>`}
      </div>`;

    const purpose = getBranchPurpose(b);
    const rationale = formatBranchRationale(b);
    const changes = formatBranchChanges(b);
    const execNotes = getBranchExecutionNotes(b);
    const whyRows = [];
    if (purpose) {
      whyRows.push(`<div class="bc-why-row"><span class="why-k purp">${L("目的", "Goal")}</span><span class="why-v">${esc(purpose)}</span></div>`);
    }
    if (!isCompactMode && rationale && rationale !== purpose) {
      whyRows.push(`<div class="bc-why-row"><span class="why-k trig">${L("背景", "Why")}</span><span class="why-v">${esc(rationale)}</span></div>`);
    }
    if (changes && !isCompactMode) {
      whyRows.push(`<div class="bc-why-row"><span class="why-k chg">${L("改动", "Diff")}</span><span class="why-v">${esc(changes)}</span></div>`);
    }
    const whyHtml = whyRows.length ? `<div class="bc-why-block">${whyRows.join("")}</div>` : "";

    let dataBlockHtml = "";
    let collapsibleDetailsHtml = "";
    const hasCmpTable = !!(b.comparison_table && typeof b.comparison_table === "object" && Array.isArray(b.comparison_table.rows) && b.comparison_table.rows.length > 0);
    const isAutoTable = hasCmpTable && !!b.comparison_table.auto_derived;
    const showInlineAutoFindings = viewKind === "summary" && isAutoTable && findings.length > 0 && !isCompactMode;
    const cardTableOpen = !isCompactMode || ui.expandedTables.has(`card:${b.id}`);
    const protoChipsHtml = isCompactMode ? "" : renderProtocolChips(b.protocol, 4);

    if (viewKind === "ablation") {
      dataBlockHtml = renderAblationCardView(b, nodeMap) + protoChipsHtml;
    } else if (hasCmpTable && !cardTableOpen) {
      dataBlockHtml = [
        renderCompactTableSummary(b),
        renderBranchNodePills(b, nodeMap),
      ].filter(Boolean).join("");
    } else if (viewKind === "comparison_table" && hasCmpTable) {
      const collapseInlineBtn = isCompactMode
        ? `<button type="button" class="cmp-expand-btn" data-toggle-cmp-table="card:${esc(b.id)}">▴ ${L("收起本支对照表", "Collapse table")}</button>`
        : "";
      dataBlockHtml = [
        renderComparisonTable(b.comparison_table, { compact: true, toggleKey: b.id }),
        collapseInlineBtn,
        protoChipsHtml,
        renderBranchNodePills(b, nodeMap),
      ].filter(Boolean).join("");
    } else if (viewKind === "baseline_bars") {
      dataBlockHtml = renderBranchBaselineBars(b, nodeMap) + (hasCmpTable ? renderComparisonTable(b.comparison_table, { compact: true, toggleKey: b.id }) : "") + protoChipsHtml;
    } else if (viewKind === "smoke_list") {
      dataBlockHtml = renderBranchSmokeList(b, nodeMap) + (hasCmpTable ? renderComparisonTable(b.comparison_table, { compact: true, toggleKey: b.id }) : "") + protoChipsHtml;
    } else if (viewKind === "matrix_2x2") {
      dataBlockHtml = renderBranchMatrix2x2(b, nodeMap) + (hasCmpTable ? renderComparisonTable(b.comparison_table, { compact: true, toggleKey: b.id }) : "") + protoChipsHtml;
    } else if (viewKind === "metric_table") {
      dataBlockHtml = renderBranchMetricTable(b, nodeMap) + (hasCmpTable ? renderComparisonTable(b.comparison_table, { compact: true, toggleKey: b.id }) : "") + protoChipsHtml;
    } else if (hasCmpTable) {
      const collapseInlineBtn = isCompactMode
        ? `<button type="button" class="cmp-expand-btn" data-toggle-cmp-table="card:${esc(b.id)}">▴ ${L("收起本支对照表", "Collapse table")}</button>`
        : "";
      dataBlockHtml = [
        renderComparisonTable(b.comparison_table, { compact: true, toggleKey: b.id }),
        collapseInlineBtn,
        showInlineAutoFindings ? renderFindingsList(findings, { compact: true }) : "",
        protoChipsHtml,
        renderBranchNodePills(b, nodeMap),
      ].filter(Boolean).join("");
    } else {
      dataBlockHtml = renderBranchSummary(b, nodeMap, findings) + protoChipsHtml;
    }

    if ((viewKind !== "summary" || (hasCmpTable && !showInlineAutoFindings)) && (findings.length > 0 || execNotes.length > 0) && !isCompactMode) {
      const open = ui.expandedDetails.has(b.id);
      collapsibleDetailsHtml = `
        <div style="display:flex;flex-direction:column;gap:6px;">
          <button type="button" class="details-toggle-btn" data-toggle-details="${esc(b.id)}">
            ${open ? "▾" : "▸"} ${L("关键发现", "Key Findings")} (${findings.length})${execNotes.length ? ` · 📋 ${execNotes.length}` : ""}
          </button>
          ${open ? `
            ${renderFindingsList(findings, { compact: true })}
            ${execNotes.length ? `<button type="button" class="exec-notes-hint-btn" data-inspect-branch="${esc(b.id)}">📋 ${L(`另含 ${execNotes.length} 条过程与执行细节（点详情展开）`, `+${execNotes.length} execution note(s) in Details →`)}</button>` : ""}
          ` : ""}
        </div>`;
    }

    const subtreeBtnHtml = childCount > 0
      ? `<button type="button" class="subtree-collapse-btn" data-toggle-subtree="${esc(b.id)}" title="${isCollapsed ? L("展开子分支", "Expand child branches") : L("折叠子分支", "Fold child branches")}">${isCollapsed ? L(`▸ 展开 ${childCount} 个子分支`, `▸ Expand ${childCount} child(ren)`) : L(`▾ ${childCount} 个子分支`, `▾ ${childCount} child(ren)`)}</button>`
      : "";

    return `
      <article class="branch-card status-${esc(st)} ${depthCls} ${isP0Main ? "is-p0-main" : ""} ${isHlBranch ? `is-highlighted hl-${hlColor}` : ""} ${hasCmpTable ? "has-cmp-table" : ""} ${isSearchHit ? "search-match" : ""} ${isAncestorCtx ? "is-ancestor-ctx" : ""}" data-branch-id="${esc(b.id)}">
        ${isAncestorCtx ? `<div class="ancestor-ctx-chip">🔗 ${L("上下文祖先（保留因果链）", "Ancestor Context")}</div>` : ""}
        ${isIndependentRoot && !isAncestorCtx ? `<div class="parent-ref-chip is-root-chip">🌱 ${L("独立并行起点（无上游父分支）", "Independent Parallel Root")}</div>` : ""}
        ${missingParent ? `<div class="parent-ref-chip">↖ ${L("承自：", "From: ")}${esc(missingParent.title)}</div>` : ""}
        ${mergeChipsHtml}
        <div class="bc-head">
          <div class="bc-top-row">
            <div class="bc-badges">${badges.join("")}</div>
            ${actionsHtml}
          </div>
          <div class="bc-head-main" data-inspect-branch="${esc(b.id)}" title="${L("点击打开分支详情抽屉", "Inspect branch details")}">
            <h2 class="bc-title">${esc(b.title || b.id)}</h2>
            ${b.subtitle ? `<div class="bc-sub">${esc(b.subtitle)}</div>` : ""}
          </div>
        </div>
        ${isHlBranch && b.highlight_note ? `<div class="hl-card-note hl-${hlColor}">★ ${esc(b.highlight_note)}</div>` : ""}
        ${reportChips}
        ${whyHtml}
        ${negReason ? `<div class="bc-neg-reason">${st === "withdrawn" ? "↩️ " : "⏹️ "}${esc(negReason)}</div>` : ""}
        ${dataBlockHtml}
        ${collapsibleDetailsHtml}
        ${brLims.length && !isCompactMode ? `<div class="bc-lim-foot">⚠️ <b>${L("局限：", "Limits: ")}</b>${esc(brLims[0])}${brLims.length > 1 ? ` (+${brLims.length - 1})` : ""}</div>` : ""}
        ${b.decision_gate && !isCompactMode ? `<div class="gate-foot">${esc(b.decision_gate)}</div>` : ""}
        ${subtreeBtnHtml}
      </article>
    `;
  }

  function renderBranchBaselineBars(b, nodeMap) {
    const meta = getMeta();
    const ids = Array.isArray(b.node_ids) ? b.node_ids : [];
    const scores = ids.map((id) => primaryScore(nodeMap.get(id))).filter(isNum);
    const maxScore = meta.primary_metric.format === "percent" ? 100 : Math.max(1, ...scores);

    const rows = ids.map((id) => {
      const n = nodeMap.get(id);
      if (!n) return "";
      const score = primaryScore(n);
      const pct = score !== null ? Math.min(100, Math.max(0, (score / maxScore) * 100)) : 0;
      const isHi = b.highlight_node_id === id;
      const barColor = isHi ? "var(--rose)" : (n.is_baseline ? "var(--emerald)" : "var(--sky)");
      const scoreTxt = fmtPrimaryShort(n);
      const secTags = fmtSecondarySummary(n, 2);

      return `
        <div class="bar-row ${isHi ? "is-highlight" : ""}" data-open-node="${esc(n.id)}">
          <div class="bar-row-top">
            <div class="bar-row-name">
              <span class="plain-title">${esc(plainName(n))}</span>
              ${n.is_baseline ? `<span title="${esc(meta.baseline_label)}">👑</span>` : ""}
              ${isHi && b.highlight_note ? `<span class="pill pill-invalidated" style="font-size:9.5px;padding:1px 5px;">${esc(b.highlight_note)}</span>` : ""}
            </div>
            <div class="bar-row-nums mono">
              <span class="bar-score" style="${isHi ? "color:var(--pill-fail-text);" : ""}">${esc(scoreTxt)}</span>
              ${secTags.map((t) => `<span class="bar-meta">${esc(t)}</span>`).join("")}
            </div>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${pct.toFixed(1)}%;background:${barColor};"></div>
          </div>
        </div>
      `;
    }).join("");
    return `<div class="bar-list">${rows}</div>`;
  }

  function renderBranchSmokeList(b, nodeMap) {
    const ids = Array.isArray(b.node_ids) ? b.node_ids : [];
    const rows = ids.map((id) => {
      const n = nodeMap.get(id);
      if (!n) return "";
      const scoreTxt = fmtPrimaryShort(n);
      const secTags = fmtSecondarySummary(n, 2);
      const badge = getOutcomeBadge(n);

      return `
        <div class="smoke-row" data-open-node="${esc(n.id)}">
          <div class="smoke-left">
            <span class="plain-title">${esc(plainName(n))}</span>
          </div>
          <div class="smoke-right">
            <span class="mono" style="font-size:12.5px;font-weight:700;color:var(--text);">${esc(scoreTxt)}</span>
            ${secTags.map((t) => `<span class="mono bar-meta">${esc(t)}</span>`).join("")}
            <span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>
          </div>
        </div>
      `;
    }).join("");
    return `<div class="smoke-list">${rows}</div>`;
  }

  function renderBranchMetricTable(b, nodeMap) {
    const meta = getMeta();
    const ids = Array.isArray(b.node_ids) ? b.node_ids : [];
    const secs = meta.secondary_metrics.slice(0, 2);
    const rowsHtml = ids.map((id) => {
      const n = nodeMap.get(id);
      if (!n) return "";
      const badge = getOutcomeBadge(n);
      return `
        <tr data-open-node="${esc(n.id)}">
          <td><span class="plain-title">${esc(plainName(n))}</span></td>
          <td class="mono" style="font-weight:700;color:var(--text-strong);">${esc(fmtPrimaryShort(n))}</td>
          ${secs.map((s) => `<td class="mono" style="color:var(--text-2);">${esc(fmtSecondaryVal(n, s))}</td>`).join("")}
          <td><span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span></td>
        </tr>
      `;
    }).join("");
    if (!rowsHtml) return "";
    return `
      <div class="card-metric-table-wrap">
        <table class="card-metric-table">
          <thead>
            <tr>
              <th>${L("方案", "Run")}</th>
              <th>${esc(meta.primary_metric.label)}</th>
              ${secs.map((s) => `<th>${esc(s.label)}</th>`).join("")}
              <th>${L("状态", "Status")}</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>`;
  }

  function renderBranchMatrix2x2(b, nodeMap) {
    const meta = getMeta();
    const pm = meta.primary_metric;
    const compKey = pm.completed_key || "completed";
    const totalKey = pm.denominator_key || "total";

    const mx = b.matrix || {};
    const rows = Array.isArray(mx.rows) ? mx.rows : [L("行 1", "Row 1"), L("行 2", "Row 2")];
    const cols = Array.isArray(mx.cols) ? mx.cols : [L("列 1", "Col 1"), L("列 2", "Col 2")];
    const cells = Array.isArray(mx.cells) ? mx.cells : [];
    const cellHints = (mx.cell_hints && typeof mx.cell_hints === "object") ? mx.cell_hints : {};
    const cornerLabel = mx.corner_label || meta.matrix_default_corner || L("行\\列", "Row\\Col");

    const anchorId = cells[0] && cells[0][0];
    const anchorNode = anchorId ? nodeMap.get(anchorId) : null;
    const anchorScore = primaryScore(anchorNode);

    const renderCell = (nodeId, rIdx, cIdx) => {
      const n = nodeMap.get(nodeId);
      if (!n) {
        return `<div class="mx-cell state-queued"><span style="color:var(--text-3)">${esc(nodeId || "—")}</span></div>`;
      }
      const m = n.metrics || {};
      const score = primaryScore(n);
      const scoreShort = fmtPrimaryShort(n);
      const isAnchor = rIdx === 0 && cIdx === 0;
      const completed = isNum(m[compKey]) ? m[compKey] : 0;
      const total = isNum(m[totalKey]) ? m[totalKey] : 0;
      const secSummary = fmtSecondarySummary(n, 2).join(" · ");
      const badge = getOutcomeBadge(n);
      const cellTitle = plainName(n);

      if (n.status === "running") {
        const pct = total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : 0;
        const pctTxt = score !== null && pm.format === "percent" ? `${score.toFixed(total >= 100 ? 1 : 0)}%` : "";
        return `
          <div class="mx-cell state-running" data-open-node="${esc(n.id)}">
            <div class="mx-cell-top">
              <span class="mx-cell-status" style="color:var(--pill-run-text);"><span class="dot dot-running"></span>${esc(badge.text)}</span>
              <span class="mx-cell-name">${esc(cellTitle)}</span>
            </div>
            <div>
              <div class="mx-big mono">${esc(scoreShort !== "—" ? scoreShort : `${completed}/${total}`)}${pctTxt ? `<span class="mx-big-sub">${esc(pctTxt)}</span>` : ""}</div>
              <div class="slim-track" style="margin-top:5px;"><div class="slim-fill" style="width:${pct}%;"></div></div>
            </div>
            <div class="mx-cell-foot mono" style="color:var(--pill-run-text);">${total > 0 ? L(`已跑 ${completed}/${total}`, `${completed}/${total} run`) : L("运行中", "Running")}${secSummary ? ` · ${esc(secSummary)}` : ""}</div>
          </div>`;
      }

      if (n.status === "done" || n.status === "completed") {
        const pctTxt = score !== null && pm.format === "percent" ? `${score.toFixed(total >= 100 ? 1 : 0)}%` : "";
        let foot = secSummary || badge.text;
        if (isAnchor) {
          foot = `${L("对照锚点", "Anchor")}${secSummary ? ` · ${secSummary}` : ""}`;
        } else if (score !== null && anchorScore !== null) {
          const diff = score - anchorScore;
          const unit = pm.format === "percent" ? "%" : (pm.unit || "");
          foot = `${L("较锚点", "vs anchor")} ${fmtPrimaryDelta(diff, pm, { unit })}${secSummary ? ` · ${secSummary}` : ""}`;
        }
        return `
          <div class="mx-cell state-completed ${!isAnchor ? "is-new-result" : ""}" data-open-node="${esc(n.id)}">
            <div class="mx-cell-top">
              <span class="mx-cell-status" style="color:${isAnchor ? "var(--text-2)" : "var(--emerald)"};">${isAnchor ? L("对照锚点", "Anchor") : esc(badge.text)}</span>
              <span class="mx-cell-name">${esc(cellTitle)}</span>
            </div>
            <div class="mx-big mono">${esc(scoreShort)}${pctTxt ? `<span class="mx-big-sub">${esc(pctTxt)}</span>` : ""}</div>
            <div class="mx-cell-foot mono">${esc(foot)}</div>
          </div>`;
      }

      const sm = NODE_STATUS_META[n.status] || NODE_STATUS_META.queued;
      if (completed > 0 && total > 0) {
        const pct = Math.min(100, Math.round((completed / total) * 100));
        const pctTxt = score !== null && pm.format === "percent" ? `${score.toFixed(total >= 100 ? 1 : 0)}%` : "";
        return `
          <div class="mx-cell state-${esc(n.status)}" data-open-node="${esc(n.id)}">
            <div class="mx-cell-top">
              <span class="mx-cell-status" style="color:${sm.color};">${esc(badge.text)}</span>
              <span class="mx-cell-name">${esc(cellTitle)}</span>
            </div>
            <div>
              <div class="mx-big mono">${esc(scoreShort !== "—" ? scoreShort : `${completed}/${total}`)}${pctTxt ? `<span class="mx-big-sub">${esc(pctTxt)}</span>` : ""}</div>
              <div class="slim-track" style="margin-top:5px;"><div class="slim-fill" style="width:${pct}%;background:${sm.color};"></div></div>
            </div>
            <div class="mx-cell-foot mono" style="color:var(--text-2);">${L(`已跑 ${completed}/${total}`, `${completed}/${total} run`)}${secSummary ? ` · ${esc(secSummary)}` : ""}</div>
          </div>`;
      }

      const hint = cellHints[nodeId] || cellHints[n.id] || n.confidence_label || "";
      return `
        <div class="mx-cell state-${esc(n.status || "queued")}" data-open-node="${esc(n.id)}">
          <div class="mx-cell-top">
            <span class="mx-cell-status" style="color:${sm.color};">${esc(badge.text)}</span>
          </div>
          <div style="font-size:12.5px;font-weight:600;color:var(--text-2);">${esc(cellTitle)}</div>
          <div class="mx-cell-foot">${esc([hint, secSummary].filter(Boolean).join(" · ") || nodeStatusLabel(n.status || "queued"))}</div>
        </div>`;
    };

    let html = `<div class="mx-corner">${esc(cornerLabel)}</div>`;
    cols.forEach((c) => { html += `<div class="mx-col-head">${esc(c)}</div>`; });
    rows.forEach((rLabel, rIdx) => {
      html += `<div class="mx-row-head ${rIdx === 1 ? "is-unlocked" : ""}"><span>${esc(rLabel)}</span></div>`;
      cols.forEach((_, cIdx) => {
        const nid = (cells[rIdx] && cells[rIdx][cIdx]) || "";
        html += renderCell(nid, rIdx, cIdx);
      });
    });
    return `<div class="matrix-grid">${html}</div>`;
  }

  function renderBranchSummary(b, nodeMap, findings) {
    const pm = getMeta().primary_metric;
    const compKey = pm.completed_key || "completed";
    const totalKey = pm.denominator_key || "total";
    const linkedIds = Array.isArray(b.node_ids) ? b.node_ids : [];

    const linkedHtml = linkedIds.length ? `
      <div class="linked-node-strip">
        ${linkedIds.map((id) => {
          const n = nodeMap.get(id);
          if (!n) return "";
          const sm = NODE_STATUS_META[n.status] || NODE_STATUS_META.paused;
          const badge = getOutcomeBadge(n);
          const m = n.metrics || {};
          const score = primaryScore(n);
          const prog = score !== null
            ? fmtPrimaryShort(n)
            : ((isNum(m[compKey]) && isNum(m[totalKey])) ? `${m[compKey]}/${m[totalKey]}` : sm.label);
          return `
            <div class="smoke-row" data-open-node="${esc(n.id)}">
              <div class="smoke-left">
                <span class="dot ${sm.dot}"></span>
                <span class="plain-title">${esc(plainName(n))}</span>
              </div>
              <div class="smoke-right">
                <span class="mono bar-meta">${esc(prog)}</span>
                <span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>
              </div>
            </div>`;
        }).join("")}
      </div>` : "";

    const findingsHtml = findings.length
      ? renderFindingsList(findings, { compact: true })
      : "";
    const execNotes = getBranchExecutionNotes(b);
    const execHintHtml = execNotes.length
      ? `<button type="button" class="exec-notes-hint-btn" data-inspect-branch="${esc(b.id)}">📋 ${L(`另含 ${execNotes.length} 条过程与执行细节（点详情展开）`, `+${execNotes.length} execution note(s) in Details →`)}</button>`
      : "";

    return `${linkedHtml}${findingsHtml}${execHintHtml}`;
  }

  function renderTreeTab() {
    const container = $("view-tree");
    const heroSlot = $("tree-hero-slot");
    const filterSlot = $("tree-filter-slot");
    const ctrlLeft = $("tree-controls-left");
    const ctrlRight = $("tree-controls-right");
    const diagSlot = $("tree-diag-slot");
    const syncSlot = $("tree-sync-slot");
    const canvasSlot = $("tree-canvas-slot");
    if (!container || !canvasSlot) return;

    const meta = getMeta();
    const story = getStory();
    const ns = getNorthStar();
    const branches = getBranches();
    const branchMap = getBranchMap();
    const nodeMap = getNodeMap();
    const sessionMap = getSessionMap();
    const discovered = getDiscoveredNodes();
    const hints = getLedgerHints();
    const density = getEffectiveDensity();

    // Server-computed research diagnostics (single source of truth in labtree/memory.py)
    const coverage = getCoverageDiagnostics();
    const preflightAll = getAllPreflightWarnings();
    const hygieneAll = getHygieneItems();
    const branchAlertMap = new Map();
    for (const w of preflightAll) {
      if (!w.branch_id) continue;
      const cur = branchAlertMap.get(w.branch_id);
      if (!cur || (cur.severity !== "blocker" && w.severity === "blocker")) {
        branchAlertMap.set(w.branch_id, {
          severity: w.severity || "warn",
          title: L(w.zh_note || w.note, w.note) || "",
          label: w.severity === "blocker" ? L("⚠️ 阻断", "⚠️ Blocker") : L("⚠️ 预检", "⚠️ Caution"),
        });
      }
    }
    for (const d of hygieneAll) {
      if (!d.branch_id) continue;
      const cur = branchAlertMap.get(d.branch_id);
      if (!cur || (cur.severity !== "blocker" && d.severity === "blocker")) {
        branchAlertMap.set(d.branch_id, {
          severity: d.severity || "warn",
          title: L(d.zh_title || d.title, d.title) || "",
          label: L("🧹 待清理", "🧹 Hygiene"),
        });
      }
    }
    const freshnessAudit = LT.getFreshnessAudit ? LT.getFreshnessAudit() : null;
    for (const c of (freshnessAudit && Array.isArray(freshnessAudit.conflicts) ? freshnessAudit.conflicts : [])) {
      if (c.target_kind !== "branch" || !c.target_id) continue;
      const cur = branchAlertMap.get(c.target_id);
      if (!cur || (cur.severity !== "blocker" && c.severity === "blocker")) {
        branchAlertMap.set(c.target_id, {
          severity: c.severity || "warn",
          title: L(c.zh_title || c.title, c.title) || "",
          label: c.severity === "blocker" ? L("🚨 状态冲突", "🚨 Conflict") : L("⚠️ 待复核", "⚠️ Review"),
        });
      }
    }
    const diagAlertCnt = preflightAll.length + hygieneAll.length;
    const diagOpenNow = isDiagPanelOpen();

    const heroQuestion = ns.p0_question || story.hero_question || meta.title || L("实验分支总览", "Experiment Branch Tree");
    const heroSub = ns.hero_sub || story.hero_sub || (story.hero_question && ns.p0_question && ns.p0_question !== story.hero_question ? story.hero_question : "");
    const liveSpotlightHtml = renderSpotlightCard(resolveSpotlight());

    const treeFreshnessHtml = LT.renderFreshnessBanner ? LT.renderFreshnessBanner({ compact: true }) : "";
    const noOverviewHandoffHtml = (!hasOverview() && LT.renderHandoffActionPanel) ? (() => {
      const ho = LT.getHandoffPackage ? LT.getHandoffPackage() : null;
      const gapCnt = ho ? Number(ho.missing_gap_count || 0) : 0;
      const openByDef = branches.length === 0;
      return `
        <details class="tree-handoff-fold" ${openByDef ? "open" : ""}>
          <summary class="tree-handoff-sum">
            <span>🚀 ${L("接手执行指南 · 下一步动作 / 复现入口 / 停止条件与信息缺口", "Handoff Guide · Next Actions, Repro Entrypoints & Missing Gaps")}</span>
            <span class="pill ${gapCnt > 0 ? "pill-queued" : "pill-done"} mono">${gapCnt > 0 ? L(`${gapCnt} 项信息缺口`, `${gapCnt} gaps`) : L("信息齐备", "Complete")} ▾</span>
          </summary>
          <div class="tree-handoff-body">
            ${LT.renderLatestVsRecommendedStrip ? LT.renderLatestVsRecommendedStrip() : ""}
            ${LT.renderHandoffActionPanel({ compact: true })}
            ${LT.renderMissingGapsPanel ? LT.renderMissingGapsPanel({ compact: true }) : ""}
          </div>
        </details>`;
    })() : "";

    const humanMode = LT.isHumanMode && LT.isHumanMode();
    if (heroSlot) {
      if (humanMode) {
        heroSlot.innerHTML = renderHumanExecutiveStrip();
      } else {
        heroSlot.innerHTML = `
          <div class="hero-strip">
            <div class="hero-left">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <span class="hero-eyebrow">${L("🔥 当前核心问题", "🔥 P0 RESEARCH QUESTION")}</span>
                ${hasOverview() ? `<button type="button" class="btn btn-sm btn-ghost" data-jump-tab="overview" style="padding:2px 8px;font-size:11px;">🧭 ${L("接手必读（背景 / 架构 / 口径 / 术语）→", "Onboarding Brief (Charter / Architecture / Terms) →")}</button>` : ""}
              </div>
              <h1 class="hero-question">${esc(heroQuestion)}</h1>
              ${heroSub ? `<div class="hero-sub">${esc(heroSub)}</div>` : ""}
            </div>
            ${liveSpotlightHtml}
          </div>
          ${treeFreshnessHtml}
          ${noOverviewHandoffHtml}
        `;
        if (LT.wireHandoffInteractions) LT.wireHandoffInteractions(heroSlot);
      }
    }

    // Branch Filter, Search (persistent DOM input!), Density, Zoom & Action Toolbar
    const p0Count = branches.filter((b) => branchMatchesFilter(b, "p0")).length;
    const hlBranchCount = branches.filter((b) => branchMatchesFilter(b, "highlighted")).length;
    if (ui.branchFilter === "highlighted" && hlBranchCount === 0) {
      ui.branchFilter = "all";
    }
    const filterDefs = [
      { key: "all",       label: L("全部分支", "All"),                       cnt: branches.length },
      ...(hlBranchCount > 0 ? [{ key: "highlighted", label: L("⭐ 重点", "⭐ Starred"), cnt: hlBranchCount }] : []),
      ...(p0Count > 0 ? [{ key: "p0", label: L("🔥 P0 主线", "🔥 P0"), cnt: p0Count }] : []),
      { key: "running",   label: L("进行中", "Running"),                     cnt: branches.filter((b) => branchMatchesFilter(b, "running")).length },
      { key: "pending",   label: L("📋 待启动 / 暂停", "📋 Planned / Paused"), cnt: branches.filter((b) => branchMatchesFilter(b, "pending")).length },
      { key: "completed", label: L("✅ 已完赛", "✅ Done"),                   cnt: branches.filter((b) => branchMatchesFilter(b, "completed")).length },
      { key: "negative",  label: L("🚫 失败 / 停止 / 撤回", "🚫 Failed / Stopped / Withdrawn"), cnt: branches.filter((b) => branchMatchesFilter(b, "negative")).length },
    ];

    const qTrim = (ui.searchQuery || "").trim();
    const hintsPillInToolbar = (discovered.length === 0 && hints.length > 0)
      ? `<button type="button" class="btn btn-sm hints-toolbar-pill" data-jump-tab="ops" title="${L(`查看并转换 ${hints.length} 条外部记录线索`, `Inspect ${hints.length} external ledger hints`)}">📜 ${hints.length} ${L("线索", "hints")}</button>`
      : "";

    if (filterSlot) {
      filterSlot.innerHTML = `
        ${filterDefs.map((f) => `
          <button type="button" class="filter-pill ${ui.branchFilter === f.key ? "active" : ""}" data-bfilter="${f.key}">
            <span>${f.label}</span>
            <span class="cnt mono">${f.cnt}</span>
          </button>
        `).join("")}
        ${ui.axisFilter ? `<button type="button" class="axis-active-pill" id="btn-clear-axis-filter" title="${L("点击清除探索维度筛选", "Clear axis filter")}">🧭 ${esc(axisLabelById(ui.axisFilter))} ×</button>` : ""}
      `;
    }

    if (ctrlLeft) {
      ctrlLeft.innerHTML = humanMode ? "" : `
        ${branches.length >= 2 ? `
          <div class="density-seg" title="${L("切换视图密度：鸟瞰一屏看拓扑，紧凑看主结论，完整展开内联表", "Switch density: Bird's-eye, Compact, or Detailed")}">
            <button type="button" data-density="bird" class="${density === "bird" ? "active" : ""}">${L("🔭 鸟瞰", "🔭 Bird")}</button>
            <button type="button" data-density="compact" class="${density === "compact" ? "active" : ""}">${L("紧凑", "Compact")}</button>
            <button type="button" data-density="detailed" class="${density === "detailed" ? "active" : ""}">${L("完整", "Detailed")}</button>
          </div>` : ""}
        <button type="button" class="btn btn-sm diag-toggle-btn ${diagOpenNow ? "active" : ""}" id="btn-toggle-diag" title="${L("展开/隐藏探索诊断面板：覆盖维度 / 止损门控 / 预检避坑 / 健康清理 (d)", "Toggle Diagnostics panel (d)")}">
          🧭 ${L("诊断", "Diagnostics")}${diagAlertCnt > 0 ? `<span class="diag-badge mono">${diagAlertCnt}</span>` : ""}
        </button>
        ${hintsPillInToolbar}
      `;
    }

    // Keep persistent search input synced without replacing DOM node (IME-safe!)
    const searchInput = $("branch-search-input");
    if (searchInput && !ui.imeComposing && searchInput.value !== ui.searchQuery) {
      searchInput.value = ui.searchQuery;
    }
    const clearSearchBtn = $("btn-search-clear");
    const kbdHintEl = $("search-kbd-hint");
    if (clearSearchBtn) clearSearchBtn.style.display = qTrim ? "inline-flex" : "none";
    if (kbdHintEl) kbdHintEl.style.display = qTrim ? "none" : "inline-flex";

    const hasSubtrees = branches.some((b) => branches.some((c) => c.parent_id === b.id));
    if (ctrlRight) {
      ctrlRight.innerHTML = `
        <div class="zoom-group" title="${L("画布缩放（- / + / 0，支持 ⌘/Ctrl+滚轮）", "Canvas zoom (- / + / 0, or Cmd/Ctrl + wheel)")}">
          <button type="button" class="zoom-btn" id="btn-zoom-out" title="${L("缩小 (-)", "Zoom out (-)")}">−</button>
          <button type="button" class="zoom-btn zoom-readout" id="zoom-readout" title="${L("重置为 100% (0)", "Reset 100% (0)")}">${Math.round(ui.zoom * 100)}%</button>
          <button type="button" class="zoom-btn" id="btn-zoom-in" title="${L("放大 (+)", "Zoom in (+)")}">+</button>
          <button type="button" class="zoom-btn" id="btn-zoom-fit" title="${L("自动适应视口宽度", "Fit tree to viewport")}">${L("适应", "Fit")}</button>
          ${hasSubtrees ? `
            <button type="button" class="zoom-btn" id="btn-toggle-all-subtrees" title="${ui.collapsedBranches.size > 0 ? L("展开所有子分支", "Expand all subtrees") : L("折叠所有子分支", "Fold all subtrees")}">${ui.collapsedBranches.size > 0 ? L("展开子树", "Expand All") : L("折叠子树", "Fold All")}</button>
          ` : ""}
        </div>
      `;
    }

    if (diagSlot) {
      diagSlot.innerHTML = humanMode ? "" : renderTreeDiagPanel(coverage, preflightAll, hygieneAll, nodeMap);
    }

    // Active unadopted discovered runs banner (Harness Mode only)
    let syncBannerHtml = "";
    if (!humanMode && discovered.length > 0) {
      const discItems = discovered.slice(0, 6).map((d) => {
        const targetBr = d.suggested_branch_id && branchMap.get(d.suggested_branch_id);
        const prog = fmtPrimaryShort(d);
        return `
          <div class="sync-chip">
            <span class="dot dot-${esc(d.status || "running")}"></span>
            <span class="sync-chip-text" title="${esc(d.title || d.plain_name || d.id)}">
              <b>${esc(plainName(d))}</b>${prog !== "—" ? ` · ${esc(prog)}` : ""}${targetBr ? ` → ${esc(targetBr.title)}` : ""}
            </span>
            ${LT.canEditUi() ? `<button type="button" class="btn btn-sm btn-amber" data-adopt-discovered="${esc(d.id)}">${L("纳入", "Adopt")}</button>` : ""}
          </div>`;
      }).join("");

      const hintsPill = hints.length > 0
        ? `<button type="button" class="btn btn-sm btn-ghost" data-jump-tab="ops" title="${L("在集群与墓地页查看外部记录线索", "Inspect external ledger hints in Ops tab")}">📜 ${L(`${hints.length} 线索`, `${hints.length} hints`)} →</button>`
        : "";

      syncBannerHtml = `
        <div class="sync-strip" id="sync-banner">
          <div class="sync-strip-left">
            <span class="sync-strip-label">${L(`⚡ 发现 ${discovered.length} 项未纳管实验`, `⚡ ${discovered.length} unadopted run(s) found`)}</span>
            ${discItems}
          </div>
          <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
            ${LT.canEditUi() && discovered.length > 1 ? `<button type="button" class="btn btn-sm btn-amber" id="btn-tree-adopt-all">${L(`一键全部纳入 (${discovered.length})`, `Adopt All (${discovered.length})`)}</button>` : ""}
            ${hintsPill}
            <button type="button" class="btn btn-sm btn-ghost" data-jump-tab="ops">${L("管理", "Manage")} →</button>
          </div>
        </div>
      `;
    }
    if (syncSlot) syncSlot.innerHTML = syncBannerHtml;

    // Divergent Recursive Branch Tree (Filter + Axis + Search + Subtree Collapse)
    const directMatched = branches.filter(
      (b) => branchMatchesFilter(b, ui.branchFilter)
        && (!ui.axisFilter || (Array.isArray(b.axes) && b.axes.map((x) => String(x).toLowerCase()).includes(ui.axisFilter)))
        && branchMatchesSearch(b, qTrim, nodeMap)
    );
    const directMatchedIds = new Set(directMatched.map((b) => b.id));
    const ancestorCtxIds = new Set();
    if ((ui.branchFilter !== "all" || ui.axisFilter) && !qTrim) {
      for (const b of directMatched) {
        let curPid = b.parent_id;
        const guard = new Set();
        while (curPid && !guard.has(curPid)) {
          guard.add(curPid);
          if (!directMatchedIds.has(curPid) && branchMap.has(curPid)) {
            ancestorCtxIds.add(curPid);
          }
          const parentObj = branchMap.get(curPid);
          curPid = parentObj ? parentObj.parent_id : null;
        }
      }
    }
    const visibleBranches = branches.filter((b) => directMatchedIds.has(b.id) || ancestorCtxIds.has(b.id));
    const visibleIds = new Set(visibleBranches.map((b) => b.id));
    const childrenMap = new Map();
    const roots = [];

    for (const b of visibleBranches) {
      if (b.parent_id && visibleIds.has(b.parent_id)) {
        if (!childrenMap.has(b.parent_id)) childrenMap.set(b.parent_id, []);
        childrenMap.get(b.parent_id).push(b);
      } else {
        roots.push(b);
      }
    }

    const visitedInTree = new Set();
    const isFiltered = ui.branchFilter !== "all" || Boolean(ui.axisFilter) || Boolean(qTrim);

    function renderTreeNode(branch, depth) {
      if (visitedInTree.has(branch.id)) return "";
      visitedInTree.add(branch.id);
      const kids = childrenMap.get(branch.id) || [];
      const isCollapsed = !qTrim && ui.collapsedBranches.has(branch.id);
      const showKids = kids.length > 0 && !isCollapsed;
      const missingParent = isFiltered && branch.parent_id && !visibleIds.has(branch.parent_id)
        ? branchMap.get(branch.parent_id) : null;
      const isAncestorCtx = ancestorCtxIds.has(branch.id);

      return `
        <div class="tree-node ${showKids ? "has-children" : ""}">
          <div class="branch-card-wrap">
            ${renderBranchCard(branch, depth, nodeMap, sessionMap, missingParent, isFiltered, kids.length, isCollapsed, Boolean(qTrim), density, isAncestorCtx, branchAlertMap, roots.length)}
          </div>
          ${showKids ? `
            <div class="tree-children">
              ${kids.map((child) => {
                const cst = normBranchStatus(child.status);
                const isChildP0 = child.priority === "P0" && cst !== "abandoned" && cst !== "failed";
                return `
                <div class="tree-child child-${esc(cst)} ${isChildP0 ? "child-p0" : ""}">
                  ${renderTreeNode(child, depth + 1)}
                </div>`;
              }).join("")}
            </div>` : ""}
        </div>
      `;
    }

    let treeBodyHtml = "";
    if (!directMatched.length) {
      const canShowNewHint = !humanMode && LT.canEditUi();
      treeBodyHtml = `
        <div class="panel" style="padding:36px 20px;text-align:center;color:var(--text-3);">
          ${qTrim
            ? L(`未找到匹配「${esc(qTrim)}」的实验分支`, `No branches match "${esc(qTrim)}"`)
            : (branches.length === 0
              ? (humanMode
                ? L("当前为空白项目，尚未登记任何实验分支或运行记录 — 可切至 Harness 视图查看完整调试面板", "Blank project — no branches or runs recorded yet")
                : L(`当前为空白项目，尚未登记任何实验分支或运行记录${canShowNewHint ? " — 点击右上角「+ 新建」记下首条假设" : " — 可展开上方接手指南查看待补录信息"}`, `Blank project — no branches or runs recorded yet${canShowNewHint ? " — click + New to add your first hypothesis" : ""}`))
              : L(`当前筛选条件下暂无实验分支${canShowNewHint ? " — 点击右上角「+ 新建」记下新假设" : ""}`, `No branches match this filter${canShowNewHint ? " — click + New to add a hypothesis" : ""}`))}
        </div>`;
    } else {
      treeBodyHtml = `
        <div class="tree-viewport">
          <div class="tree-zoom-sizer">
            <div class="tree-forest ${humanMode ? "is-human-forest" : (density === "bird" ? "is-bird" : (density === "compact" ? "is-compact" : ""))}">
              ${roots.map((r) => renderTreeNode(r, 0)).join("")}
            </div>
          </div>
        </div>`;
    }

    const filterCountNote = ((ui.branchFilter !== "all" || ui.axisFilter) && !qTrim && ancestorCtxIds.size > 0)
      ? `<span class="mono" style="color:var(--pill-run-text);">${L(`命中 ${directMatched.length} 支（含 ${ancestorCtxIds.size} 支上下文祖先）`, `${directMatched.length} matched (+${ancestorCtxIds.size} ancestor context)`)}</span>`
      : (humanMode
        ? `<span>${L("👤 人类决策视图：仅保留核心指标与结论 · 按 v 切至 Harness 完整视图", "👤 Human Decision View: key metrics & takeaways only · press v for Harness View")}</span>`
        : `<span>${density === "bird" ? L("🔭 鸟瞰模式：一屏看清全局发散拓扑与核心指标 · 点任意卡片看全量对照表与证据", "🔭 Bird's-eye mode: full tree at a glance · click any card to inspect details") : (density === "compact" ? L("紧凑模式：展示主指标与实验节点，可切「完整」展开所有内联表", "Compact mode: KPIs & runs inline · switch to Detailed for full tables") : L("完整模式：已展开全部内联对照表，可切「🔭 鸟瞰」一屏俯瞰拓扑", "Detailed mode: full tables inline · switch to Bird for 1-screen overview"))}</span>`);

    const legendStripHtml = `
      <div class="tree-legend-strip">
        <div class="tree-legend-items">
          <span class="tl-item"><span class="tl-swatch s-done"></span>${L("已完赛", "Done")}</span>
          <span class="tl-item"><span class="tl-swatch s-run"></span>${L("进行中", "Running")}</span>
          <span class="tl-item"><span class="tl-swatch s-plan"></span>${L("待启动 / 暂停（虚线）", "Planned / Paused")}</span>
          <span class="tl-item"><span class="tl-swatch s-fail"></span>${L("失败 / 止损", "Failed / Stopped")}</span>
        </div>
        <div>${filterCountNote}</div>
      </div>`;

    const ghosts = (ui.payload && ui.payload.ghost_queues) || [];
    const graveCount = getNodes().filter(isGraveNode).length;
    const footHtml = humanMode ? `
      <div class="story-foot">
        <span>${L("点击任意分支查看摘要与主报告 · 按 ", "Click any branch for concise summary & reports · press ")}<kbd class="kbd-key" style="padding:0 4px;font-size:10px;">v</kbd>${L(" 切换 Harness 调试视图", " for Harness View")}</span>
        <span>·</span>
        <button type="button" class="foot-link" data-jump-tab="compare">${esc(meta.tab_labels.compare)} →</button>
        <span>·</span>
        <button type="button" class="foot-link" data-switch-harness="1">🤖 ${L("切换至 Harness 完整视图", "Switch to Harness View")} →</button>
      </div>
    ` : `
      <div class="story-foot">
        <span>${LT.canEditUi()
          ? L(`点击分支卡片查看详情与记录实验 · 按 <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">m</kbd> 开记忆体检 · 按 <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">?</kbd> 看快捷键`, `Click any branch card to inspect or log runs · press <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">m</kbd> for Memory & Reflect · <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">?</kbd> for shortcuts`)
          : L(`点击分支卡片查看详情与报告 · 按 <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">m</kbd> 开记忆体检 · 按 <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">?</kbd> 看快捷键`, `Click any branch card to inspect details & reports · press <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">m</kbd> for Memory & Reflect · <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">?</kbd> for shortcuts`)}</span>
        <span>·</span>
        <button type="button" class="foot-link" data-jump-tab="compare">${esc(meta.tab_labels.compare)} →</button>
        <span>·</span>
        <button type="button" class="foot-link" data-jump-tab="ops">
          ${esc(meta.tab_labels.ops)}${ghosts.length + discovered.length ? L(`（⚠️ ${ghosts.length + discovered.length} 待纳管）`, ` (⚠️ ${ghosts.length + discovered.length} new)`) : ""} · ${L("墓地", "Graveyard")} ${graveCount} →
        </button>
      </div>
    `;

    canvasSlot.innerHTML = `${treeBodyHtml}${legendStripHtml}${footHtml}`;
    applyTreeZoom();
    wireTreeCanvasInteractions(canvasSlot.querySelector(".tree-viewport"));

    // Wire events across tree slots (never touching #branch-search-input listeners which are bound once at startup!)
    const diagToggleBtn = $("btn-toggle-diag");
    if (diagToggleBtn) {
      diagToggleBtn.addEventListener("click", () => {
        ui.diagOpen = !diagOpenNow;
        renderTreeTab();
      });
    }
    const diagCloseBtn = $("btn-close-diag");
    if (diagCloseBtn) {
      diagCloseBtn.addEventListener("click", () => {
        ui.diagOpen = false;
        renderTreeTab();
      });
    }
    const clearAxisBtn = $("btn-clear-axis-filter");
    if (clearAxisBtn) {
      clearAxisBtn.addEventListener("click", () => {
        ui.axisFilter = null;
        renderTreeTab();
      });
    }
    container.querySelectorAll("[data-diag-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ui.diagTab = btn.dataset.diagTab;
        renderTreeTab();
      });
    });
    container.querySelectorAll("[data-axis-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const aid = btn.dataset.axisFilter;
        ui.axisFilter = (ui.axisFilter === aid) ? null : aid;
        renderTreeTab();
      });
    });
    container.querySelectorAll("[data-clear-axis-strip]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ui.axisFilter = null;
        if (ui.purposeFilter === "axis") ui.purposeFilter = "all";
        renderTreeTab();
      });
    });
    container.querySelectorAll("[data-purpose-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ui.purposeFilter = btn.dataset.purposeFilter || "all";
        renderTreeTab();
      });
    });
    const decayMoreBtn = $("btn-decay-more");
    if (decayMoreBtn) {
      decayMoreBtn.addEventListener("click", () => {
        ui.decayShowAll = !ui.decayShowAll;
        renderTreeTab();
      });
    }
    container.querySelectorAll("[data-open-sessions]").forEach((btn) => {
      btn.addEventListener("click", () => LT.openSessionsDrawer());
    });
    container.querySelectorAll("[data-density]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ui.cardDensity = btn.dataset.density;
        renderTreeTab();
      });
    });
    container.querySelectorAll("[data-bfilter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ui.branchFilter = btn.dataset.bfilter;
        renderTreeTab();
      });
    });
    const zOut = $("btn-zoom-out");
    const zIn = $("btn-zoom-in");
    const zReset = $("zoom-readout");
    const zFit = $("btn-zoom-fit");
    if (zOut) zOut.addEventListener("click", () => setTreeZoom(ui.zoom - 0.1));
    if (zIn) zIn.addEventListener("click", () => setTreeZoom(ui.zoom + 0.1));
    if (zReset) zReset.addEventListener("click", () => setTreeZoom(1));
    if (zFit) zFit.addEventListener("click", fitTreeToViewport);
    const toggleAllBtn = $("btn-toggle-all-subtrees");
    if (toggleAllBtn) {
      toggleAllBtn.addEventListener("click", () => {
        if (ui.collapsedBranches.size > 0) {
          ui.collapsedBranches.clear();
        } else {
          const parentIds = new Set(branches.map((b) => b.parent_id).filter(Boolean));
          parentIds.forEach((pid) => ui.collapsedBranches.add(pid));
        }
        renderTreeTab();
      });
    }
    const adoptAllTreeBtn = $("btn-tree-adopt-all");
    if (adoptAllTreeBtn) {
      adoptAllTreeBtn.addEventListener("click", async () => {
        await LT.postJson(
          "/api/node/adopt-all",
          { expected_rev: getRev() },
          { okMsg: L(`已一键纳入全部未纳管实验`, `Batch-adopted all discovered runs`) }
        );
      });
    }

    container.querySelectorAll("[data-directive-quick]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const kind = btn.dataset.directiveQuick;
        const tid = btn.dataset.directiveTarget || "";
        const title = btn.dataset.directiveTitle || tid;
        const msg = kind === "approve"
          ? L(`批准推进：${title}`, `Approved to proceed: ${title}`)
          : L(`暂缓搁置：${title}`, `Parked for now: ${title}`);
        await LT.submitDirective({ kind, target_kind: "branch", target_id: tid, text: msg });
      });
    });
    container.querySelectorAll("[data-directive-open]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openDirectiveModal({
          kind: "note",
          target_kind: btn.dataset.directiveOpen || "project",
          target_id: btn.dataset.directiveTarget || "",
          target_label: btn.dataset.directiveLabel || "",
        });
      });
    });
    container.querySelectorAll("[data-resolve-directive]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await LT.resolveDirectiveById(btn.dataset.resolveDirective);
      });
    });
    container.querySelectorAll("[data-switch-harness]").forEach((btn) => {
      btn.addEventListener("click", () => LT.applyViewMode("harness", { toast: true }));
    });
    container.querySelectorAll("[data-toggle-subtree]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const bid = btn.dataset.toggleSubtree;
        if (ui.collapsedBranches.has(bid)) ui.collapsedBranches.delete(bid);
        else ui.collapsedBranches.add(bid);
        renderTreeTab();
      });
    });

    container.querySelectorAll("[data-open-node]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openNodeDrawer(el.dataset.openNode);
      });
    });
    container.querySelectorAll(".report-chip").forEach(el => el.addEventListener("click", e => e.stopPropagation()));
    container.querySelectorAll("[data-inspect-branch]").forEach((el) => {
      if (!el.matches("button, a")) {
        el.tabIndex = 0;
        el.setAttribute("role", "button");
        el.onkeydown = e => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            el.click();
          }
        };
      }
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openBranchDrawer(el.dataset.inspectBranch);
      });
    });
    container.querySelectorAll("[data-fork-branch]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openBranchFormDrawer({ mode: "create", defaultParentId: btn.dataset.forkBranch });
      });
    });
    container.querySelectorAll("[data-edit-branch]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openBranchFormDrawer({ mode: "edit", branchId: btn.dataset.editBranch });
      });
    });
    container.querySelectorAll("[data-delete-branch]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openBranchDeleteDrawer(btn.dataset.deleteBranch);
      });
    });
    container.querySelectorAll("[data-toggle-details]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const bid = btn.dataset.toggleDetails;
        if (ui.expandedDetails.has(bid)) ui.expandedDetails.delete(bid);
        else ui.expandedDetails.add(bid);
        renderTreeTab();
      });
    });
    container.querySelectorAll("[data-toggle-cmp-table]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const key = btn.dataset.toggleCmpTable;
        if (ui.expandedTables.has(key)) ui.expandedTables.delete(key);
        else ui.expandedTables.add(key);
        renderTreeTab();
      });
    });
    container.querySelectorAll("[data-adopt-discovered]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const did = btn.dataset.adoptDiscovered;
        const item = getDiscoveredMap().get(did);
        if (!item) return;
        await LT.postJson(
          "/api/node/update",
          {
            action: "adopt_discovered",
            id: item.id,
            branch_id: item.suggested_branch_id || null,
            expected_rev: getRev(),
          },
          { okMsg: L(`已将 ${plainName(item)} 纳入分支`, `Adopted ${plainName(item)}`) }
        );
      });
    });
    container.querySelectorAll("[data-jump-tab]").forEach((btn) => {
      btn.addEventListener("click", () => LT.switchTab(btn.dataset.jumpTab));
    });
    container.querySelectorAll("[data-open-glossary]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (LT.openGlossaryModal) LT.openGlossaryModal(true);
      });
    });
    container.querySelectorAll("[data-toggle-branch-hl]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await toggleBranchHighlight(btn.dataset.toggleBranchHl);
      });
    });
    if (heroSlot) annotateGlossaryTerms(heroSlot);
    annotateGlossaryTerms(canvasSlot);
    applyTextHighlights(canvasSlot, { tab: "tree", scope_kind: "tab", scope_id: "" });
  }

  Object.assign(LT, {
    renderTreeDiagPanel,
    branchMatchesFilter,
    resolveSpotlight,
    renderSpotlightCard,
    branchMatchesSearch,
    applyTreeZoom,
    setTreeZoom,
    fitTreeToViewport,
    wireTreeCanvasInteractions,
    getAblationGroups,
    ablationComparisons,
    ablationFactors,
    ablationFactorCell,
    ablationFactorBadge,
    ablationLockedBar,
    renderAblationCardView,
    renderAblationDelta,
    renderAblationStats,
    renderBirdKpi,
    renderCompactTableSummary,
    renderBranchCard,
    renderBranchBaselineBars,
    renderBranchSmokeList,
    renderBranchMetricTable,
    renderBranchMatrix2x2,
    renderBranchSummary,
    renderTreeTab,
  });
})(window.LT);
