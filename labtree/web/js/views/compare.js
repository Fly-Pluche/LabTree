/* LabTree Web UI Module: js/views/compare.js */
((LT) => {
  "use strict";

  const { $, HL_COLOR_META, L, NODE_STATUS_META, activeCaveats, annotateGlossaryTerms, applyTextHighlights, effectiveDenom, esc, fmtPrimaryDelta, fmtPrimaryLabel, fmtPrimaryShort, fmtScalarNumber, fmtSecondaryVal, formatConfigDiff, getBaselineNode, getComparisonMatrices, getMeta, getMethodologyWarnings, getNodeMap, getNodes, getOutcomeBadge, hlColorOf, isGraveNode, isNum, isPartialNode, isSmallSampleNode, nodeStatusLabel, plainName, primaryScore, renderComparisonTable, renderSignalPill, ui } = LT;

  /* ---------- TAB 2: 指标对比（Master Matrices + Cohort Filter + Scatter & Scorecard） ---------- */
  let pairedDiffSeq = 0;

  function getVisibleNodes(all = getNodes()) {
    if (LT.isHumanMode && LT.isHumanMode() && !ui.showRawRuns) {
      const milestones = all.filter((n) => n && n.tier !== "raw");
      if (milestones.length > 0) return milestones;
    }
    return all;
  }

  function getCohortEntries() {
    const counts = new Map();
    for (const n of getVisibleNodes()) {
      const c = typeof n.cohort === "string" ? n.cohort.trim() : "";
      if (!c) continue;
      counts.set(c, (counts.get(c) || 0) + 1);
    }
    return Array.from(counts.entries()).map(([name, count]) => ({ name, count }));
  }

  function activeSecondary() {
    const secs = getMeta().secondary_metrics;
    return secs.find(s => s.key === ui.scatterX) || secs[0];
  }

  function resolveSmartDefaultCohort() {
    const entries = getCohortEntries();
    if (entries.length < 2) return "all";
    const axis = activeSecondary();
    const activeId = LT.getNorthStar().active_node_id;
    const stats = new Map(entries.map(({ name }, index) => [name, {
      name, index, full: 0, total: 0, active: false, running: false, priority: false,
    }]));
    const branches = LT.getBranchMap();
    const membership = new Map();
    for (const b of branches.values()) {
      for (const id of b.node_ids || []) {
        if (!membership.has(id)) membership.set(id, []);
        membership.get(id).push(b);
      }
    }
    for (const n of getVisibleNodes()) {
      if (isGraveNode(n)) continue;
      const c = stats.get(String(n.cohort || "").trim());
      if (!c) continue;
      if (n.id === activeId) c.active = true;
      for (const b of [branches.get(n.branch_id), ...(membership.get(n.id) || [])]) {
        if (b?.priority !== "P0") continue;
        const status = LT.normBranchStatus(b.status);
        if (status === "running") c.running = true;
        if (!["abandoned", "failed"].includes(status)) c.priority = true;
      }
      if (primaryScore(n) === null || (axis && !isNum(n.metrics?.[axis.key]))) continue;
      c.total++;
      if (!isSmallSampleNode(n) && !isPartialNode(n)) c.full++;
    }
    const eligible = [...stats.values()].filter(c => c.total >= 2);
    const running = eligible.filter(c => c.running).sort((a, b) =>
      b.full - a.full || b.total - a.total || b.active - a.active || b.index - a.index);
    const priority = eligible.filter(c => c.priority).sort((a, b) => b.full - a.full || b.index - a.index);
    return (running[0] || eligible.find(c => c.active) || priority[0] || eligible.at(-1))?.name || "all";
  }

  function ensureCohortSelection() {
    const names = new Set(getCohortEntries().map(c => c.name));
    const selected = ui.compareCohorts.filter(name => names.has(name));
    if (ui.compareCohorts.length && !selected.length) ui.cohortUserExplicit = false;
    const smart = resolveSmartDefaultCohort();
    LT.setCompareCohorts(names.size < 2 ? [] : ui.cohortUserExplicit ? selected : smart === "all" ? [] : [smart]);
  }

  function filterNodesByCohort(nodes) {
    const list = getVisibleNodes(nodes);
    if (!ui.compareCohorts.length) return list;
    return list.filter(n => ui.compareCohorts.includes(String(n.cohort || "").trim()));
  }

  function resolveCohortBaseline(nodes) {
    const globalBase = getBaselineNode();
    if (!ui.compareCohorts.length || nodes.some(n => n.id === globalBase?.id)) return globalBase;
    const explicit = nodes.find((n) => n.is_baseline);
    if (explicit) return explicit;
    const nodeMap = new Map(nodes.map((n) => [n.id, n]));
    const refCounts = new Map();
    for (const n of nodes) {
      if (n.control_id && nodeMap.has(n.control_id)) {
        refCounts.set(n.control_id, (refCounts.get(n.control_id) || 0) + 1);
      }
    }
    let bestId = null;
    let bestCnt = 0;
    for (const [cid, cnt] of refCounts.entries()) {
      if (cnt > bestCnt) { bestCnt = cnt; bestId = cid; }
    }
    return bestId ? nodeMap.get(bestId) : null;
  }

  function renderComparisonGuide() {
    const guide = ui.payload && ui.payload.state && ui.payload.state.comparison_guide;
    if (!guide || typeof guide !== "object") return "";
    const cards = Array.isArray(guide.cards) ? guide.cards : [];
    if (!cards.length) return "";
    const isOpen = guide.default_open === true;
    return `
      <details class="cmp-guide-panel" ${isOpen ? "open" : ""}>
        <summary class="cmp-guide-summary">
          <div class="cmp-guide-head">
            <span class="cmp-guide-title">${esc(guide.title || L("💡 30 秒看懂表里的方案 / 策略 / 选题", "💡 30-Second Plain-Language Guide"))}</span>
            ${guide.subtitle ? `<span class="cmp-guide-sub">${esc(guide.subtitle)}</span>` : ""}
          </div>
          <span class="cmp-guide-toggle-hint">${L("点击收起 / 展开", "Toggle")}</span>
        </summary>
        <div class="cmp-guide-grid">
          ${cards.map((c) => `
            <div class="cmp-guide-card">
              <div class="cmp-guide-card-head">
                ${c.icon ? `<span class="cmp-guide-icon">${esc(c.icon)}</span>` : ""}
                <span class="cmp-guide-card-title">${esc(c.title || "")}</span>
              </div>
              ${c.summary ? `<div class="cmp-guide-card-summary">${esc(c.summary)}</div>` : ""}
              ${Array.isArray(c.items) && c.items.length ? `
                <ul class="cmp-guide-list">
                  ${c.items.map((it) => `
                    <li><b>${esc(it.label || "")}</b>：${esc(it.desc || "")}</li>
                  `).join("")}
                </ul>` : ""}
            </div>
          `).join("")}
        </div>
      </details>`;
  }

  function renderCompareMatrices() {
    const slot = $("compare-matrices-slot");
    if (!slot) return;
    const contractHtml = LT.renderMetricContractPanel ? LT.renderMetricContractPanel() : "";
    const matrices = getComparisonMatrices();
    const guideHtml = renderComparisonGuide();
    if (!contractHtml && !matrices.length && !guideHtml) {
      slot.innerHTML = "";
      return;
    }
    slot.innerHTML = `
      <div class="compare-matrices">
        ${contractHtml}
        ${guideHtml}
        ${matrices.map((mx) => `
          <div class="panel">
            <div class="panel-head">
              <div class="panel-title">
                <span>${esc(mx.title || L("跨阶段总对比矩阵", "Cross-Milestone Comparison"))}</span>
                ${mx.subtitle ? `<span class="panel-hint">${esc(mx.subtitle)}</span>` : ""}
              </div>
              ${mx.badge ? `<span class="pill pill-muted">${esc(mx.badge)}</span>` : ""}
            </div>
            <div class="compare-matrix-body">
              ${mx.guide_note ? `<div class="cmp-matrix-intro">${esc(mx.guide_note)}</div>` : ""}
              ${renderComparisonTable(mx, { wide: true, hideTitle: true })}
            </div>
          </div>
        `).join("")}
      </div>`;
    slot.querySelectorAll("[data-open-node]").forEach((el) => {
      el.addEventListener("click", () => LT.openNodeDrawer(el.dataset.openNode));
    });
    if (LT.wireHandoffInteractions) LT.wireHandoffInteractions(slot);
    annotateGlossaryTerms(slot);
    applyTextHighlights($("view-compare"), { tab: "compare", scope_kind: "tab", scope_id: "" });
  }

  let selectedControl = null;
  let factorView = {};
  let pendingSlice = false;

  function ablationParams(node) {
    const dict = v => v && typeof v === "object" && !Array.isArray(v) ? v : {};
    return { ...dict(node.hyperparams), ...dict(node.params) };
  }

  function factorText(row, key) {
    const value = row.params[key];
    return typeof value === "string" ? value : row.values.get(key);
  }

  function ablationFactors(nodes) {
    // A prose-only row supplies no evidence that a fixed parameter was removed.
    const rows = nodes.map(node => {
      const params = ablationParams(node);
      const values = new Map(Object.entries(params).map(([k, v]) => [k, JSON.stringify(v)]));
      return { node, params, values };
    });
    const structured = rows.filter(row => row.values.size);
    const keys = new Set(structured.flatMap(row => [...row.values.keys()]));
    const changed = [], locked = [];
    for (const key of keys) {
      const first = structured[0];
      if (structured.some(row => row.values.get(key) !== first.values.get(key))) {
        changed.push(key);
      } else if (structured.length >= 2 && factorText(first, key).length <= 24) {
        const value = first.params[key];
        locked.push(`${key} = ${typeof value === "boolean" ? (value ? "✓" : "✗") : factorText(first, key)}`);
      }
    }
    const bool = k => structured.every(row => !row.values.has(k) || typeof row.params[k] === "boolean");
    changed.sort((a, b) => Number(bool(b)) - Number(bool(a)) || a.length - b.length || a.localeCompare(b, "en"));
    const compact = [], long = [];
    for (const key of changed) {
      const short = structured.every(row => !row.values.has(key) ||
        ((row.params[key] === null || typeof row.params[key] !== "object") && factorText(row, key).length <= 24));
      (short ? compact : long).push(key);
    }
    return { rows, changed, compact, long, locked, needDiff: structured.length < rows.length };
  }

  function lockedBar(locked) {
    if (!locked.length) return "";
    const extra = locked.slice(6);
    return `<div class="ablation-locked-bar">
      <span>🔒 ${L("已锁定", "Locked")}</span>
      ${locked.slice(0, 6).map(text => `<span class="ablation-chip" title="${esc(text)}">${esc(text)}</span>`).join("")}
      ${extra.length ? `<span title="${esc(extra.join("\n"))}">(+${esc(extra.length)})</span>` : ""}
    </div>`;
  }

  function factorBadge(keys) {
    if (!keys) return "—";
    const k = keys.length;
    const label = k === 0 ? L("同参", "Same") : k === 1 ? L("🎯 单因子", "🎯 1-factor")
      : L(`⚠ 多因子 (${k})`, `⚠ ${k}-factor`);
    return `<span class="cmp-delta ${k > 1 ? "warn" : "zero"}" title="${esc(keys.join(", "))}">${esc(label)}</span>`;
  }

  function factorCell(row, key, flipped) {
    if (!row.values.has(key)) return "<td>—</td>";
    const v = row.params[key];
    const text = factorText(row, key);
    const value = typeof v === "boolean"
      ? `<span class="ablation-bool ${v ? "on" : "off"}">${v ? "✓" : "✗"}</span>`
      : esc(text);
    return `<td class="${flipped ? "ablation-change" : ""}" title="${esc(text)}">${value}</td>`;
  }

  function renderAblationSlice(nodes, nodeMap) {
    const slot = $("compare-ablation-slot");
    if (!slot) return;
    if (factorView.epoch !== ui.projectEpoch) {
      factorView = { epoch: ui.projectEpoch, expanded: false, showLong: false };
    }
    const groups = LT.getAblationGroups(nodes, nodeMap);
    if (!groups.length) {
      selectedControl = null;
      slot.innerHTML = "";
      return;
    }
    const chosen = groups.find(g => selectedControl?.epoch === ui.projectEpoch && selectedControl.id === g.control.id);
    if (!chosen) selectedControl = null;
    const { control, variants } = chosen || groups[0];
    const meta = getMeta();
    const pm = meta.primary_metric;
    const secs = meta.secondary_metrics.slice(0, 2);
    const { base: controlScore, pairs, maxAbsDelta } = LT.ablationComparisons(control, variants);
    const ordered = [...variants].sort((a, b) => {
      const x = pairs.get(a), y = pairs.get(b);
      return Number(y.pair.comparable) - Number(x.pair.comparable) ||
        Number(isNum(y.score)) - Number(isNum(x.score)) ||
        (pm.higher_is_better === false ? x.score - y.score : y.score - x.score) ||
        String(a.id).localeCompare(String(b.id), "en");
    });
    const { rows, changed, compact, long, locked, needDiff } = ablationFactors([control, ...ordered]);
    const columns = factorView.expanded ? compact.slice() : compact.slice(0, 5);
    if (factorView.showLong) columns.push(...long);
    const more = compact.length - 5;
    const toggle = (key, label) => `<button type="button" class="ablation-toggle" data-factor-toggle="${esc(key)}"
      aria-expanded="${esc(factorView[key])}">${esc(label)}</button>`;
    const compactToggle = more > 0 ? toggle("expanded", factorView.expanded
      ? L("收起其余因子", "Show fewer factors") : L(`展开其余 ${more} 个因子`, `Show ${more} more factors`)) : "";
    const longToggle = long.length ? toggle("showLong", factorView.showLong
      ? L(`隐藏长描述键 (${long.length})`, `Hide long keys (${long.length})`)
      : L(`显示长描述键 (${long.length})`, `Show long keys (${long.length})`)) : "";
    const controlLabel = L("基准", "Control");
    const picker = groups.length > 1 ? `<select aria-label="${esc(controlLabel)}">
      ${groups.map(g => `<option value="${esc(g.control.id)}" ${g.control === control ? "selected" : ""}>${esc(plainName(g.control))} (${esc(g.variants.length)})</option>`).join("")}
    </select>` : "";
    const body = rows.map(row => {
      const n = row.node;
      const base = n === control;
      const pair = pairs.get(n)?.pair;
      const blocked = pair && !pair.comparable;
      const badge = base ? `<span class="ablation-control">${controlLabel}</span>` : blocked
        ? `<span class="cmp-delta warn" title="${esc(pair.blockers.join("\n"))}">⚠ ${L("不可比", "Incomparable")}</span>` : "";
      const flipped = !base && rows[0].values.size && row.values.size
        ? changed.filter(k => row.values.get(k) !== rows[0].values.get(k)) : null;
      const diff = (!row.values.size || !rows[0].values.size) && n.config_diff
        ? (typeof n.config_diff === "string" ? n.config_diff : JSON.stringify(n.config_diff)) : "—";
      const delta = base ? "—" : LT.renderAblationDelta(pairs.get(n).score, controlScore, pm, !blocked, { maxAbsDelta });
      return `<tr data-open-node="${esc(n.id)}" tabindex="0">
        <td title="${esc(plainName(n))}">${badge} ${esc(plainName(n))}</td>
        <td>${factorBadge(flipped)}</td>
        <td class="mono" title="${esc(fmtPrimaryLabel(n))}">${esc(fmtPrimaryShort(n))}</td>
        <td><span class="ablation-primary-delta">${delta}</span></td>
        ${secs.map(sec => {
          const v = n.metrics?.[sec.key], ref = control.metrics?.[sec.key];
          const change = !base && isNum(v) && isNum(ref) ? LT.renderAblationDelta(v, ref, sec, !blocked) : "";
          return `<td class="mono">${esc(fmtSecondaryVal(n, sec))} ${change}</td>`;
        }).join("")}
        ${columns.map(k => factorCell(row, k, flipped?.includes(k))).join("")}
        ${needDiff ? `<td class="ablation-diff" title="${esc(diff)}">${esc(diff)}</td>` : ""}
      </tr>`;
    }).join("");
    slot.innerHTML = `<section class="panel">
      <div class="panel-head">
        <div class="panel-title">🧪 ${L("消融对照切片", "Ablation Slice")}
          <span class="panel-hint">${controlLabel} · ${esc(plainName(control))} · ${esc(variants.length)} ${L("个变体", "variants")}</span>
        </div>
        <div class="panel-controls">${compactToggle}${longToggle}${picker}</div>
      </div>
      ${lockedBar(locked)}
      <div class="ablation-scroll">
        <table class="cmp-table is-wide ablation-table">
          <thead><tr>
            <th>${L("实验", "Run")}</th>
            <th>${L("因子变化", "Factors")}</th>
            <th>${esc(pm.label || L("主指标", "Primary"))}</th>
            <th>${L("Δ 相对基准", "Δ vs Control")}</th>
            ${secs.map(sec => `<th>${esc(sec.label || sec.key)}</th>`).join("")}
            ${columns.map(k => `<th title="${esc(k)}">${esc(k)}</th>`).join("")}
            ${needDiff ? `<th>${L("改动", "Diff")}</th>` : ""}
          </tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>
    </section>`;
    slot.querySelectorAll("[data-factor-toggle]").forEach(button => {
      button.onclick = () => {
        const key = button.dataset.factorToggle;
        factorView[key] = !factorView[key];
        renderAblationSlice(nodes, nodeMap);
        slot.querySelector(`[data-factor-toggle="${key}"]`)?.focus({ preventScroll: true });
      };
    });
    const select = slot.querySelector("select");
    if (select) select.onchange = () => {
      selectedControl = { epoch: ui.projectEpoch, id: select.value };
      renderAblationSlice(nodes, nodeMap);
      slot.querySelector("select")?.focus({ preventScroll: true });
    };
    slot.querySelectorAll("[data-open-node]").forEach(tr => {
      tr.onclick = () => LT.openNodeDrawer(tr.dataset.openNode);
      tr.onkeydown = e => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          tr.click();
        }
      };
    });
  }

  function renderCohortBar() {
    // A scorecard refresh normally follows in the same turn. Avoid building the table twice.
    pendingSlice = true;
    queueMicrotask(() => {
      if (!pendingSlice) return;
      pendingSlice = false;
      renderAblationSlice(filterNodesByCohort(getNodes()), getNodeMap());
    });
    const bar = $("compare-cohort-bar");
    if (!bar) return;
    const allNodes = getNodes();
    const visibleNodes = getVisibleNodes();
    const cohorts = getCohortEntries();
    const rawCount = allNodes.filter((n) => n && n.tier === "raw").length;
    const milestoneCount = allNodes.length - rawCount;
    const showRawToggle = rawCount > 0 && milestoneCount > 0 && LT.isHumanMode && LT.isHumanMode();
    if (cohorts.length < 2 && !showRawToggle) {
      bar.style.display = "none";
      bar.innerHTML = "";
      return;
    }
    bar.style.display = "flex";
    const totalN = visibleNodes.length;
    bar.innerHTML = `
      ${cohorts.length >= 2 ? `
        <span class="cohort-bar-label">🧪 ${L("评测口径切片（同口径对齐）", "Benchmark Cohort")}</span>
        <button type="button" class="cohort-pill ${ui.compareCohort === "all" ? "active" : ""}" data-cohort="all">
          <span>${L("全部口径", "All Cohorts")}</span>
          <span class="cnt mono">${totalN}</span>
        </button>
        ${cohorts.map((c) => `
          <button type="button" class="cohort-pill ${ui.compareCohorts.includes(c.name) ? "active" : ""}" data-cohort="${esc(c.name)}">
            <span>${ui.cohortMultiMode ? (ui.compareCohorts.includes(c.name) ? "☑ " : "☐ ") : ""}${esc(c.name)}</span>
            <span class="cnt mono">${c.count}</span>
          </button>
        `).join("")}
        <button type="button" class="cohort-pill ${ui.cohortMultiMode ? "active" : ""}" id="btn-cohort-multi" aria-pressed="${ui.cohortMultiMode}">${L("多选口径", "Multi-Select")}</button>
      ` : ""}
      ${showRawToggle ? `<button type="button" class="cohort-pill ${ui.showRawRuns ? "active" : ""}" id="btn-toggle-raw-runs" aria-pressed="${Boolean(ui.showRawRuns)}">${ui.showRawRuns ? L(`隐藏过程试验 (${rawCount})`, `Hide Raw (${rawCount})`) : L(`显示过程试验 (+${rawCount})`, `Show Raw (+${rawCount})`)}</button>` : ""}
    `;
    bar.querySelectorAll("button").forEach((btn, i) => {
      btn.setAttribute("aria-pressed", btn.classList.contains("active"));
      btn.onclick = () => {
        if (btn.id === "btn-toggle-raw-runs") {
          ui.showRawRuns = !ui.showRawRuns;
          ensureCohortSelection();
          renderCohortBar();
          renderScatter();
          renderScorecard();
          return;
        }
        const name = btn.dataset.cohort;
        if (!name) ui.cohortMultiMode = !ui.cohortMultiMode;
        else {
          const next = name === "all" ? [] : ui.cohortMultiMode ? toggled(ui.compareCohorts, name) : [name];
          const smart = resolveSmartDefaultCohort();
          const matchesSmart = !ui.cohortMultiMode && (
            (smart === "all" && next.length === 0) ||
            (smart !== "all" && next.length === 1 && next[0] === smart)
          );
          ui.cohortUserExplicit = !matchesSmart;
          LT.setCompareCohorts(next);
        }
        LT.saveScatterPrefsForActiveProject();
        renderCohortBar();
        renderScatter();
        renderScorecard();
        bar.querySelectorAll("button")[i]?.focus({ preventScroll: true });
      };
    });
  }

  function renderCompareWarnings() {
    const slot = $("compare-warnings-slot");
    if (!slot) return;
    const warns = getMethodologyWarnings();
    if (!warns.length) {
      slot.innerHTML = "";
      return;
    }
    slot.innerHTML = `
      <div class="method-warn-panel">
        <div class="method-warn-head">⚠️ ${L("统计学与实验口径关键提醒（读表必看）", "Statistical & Methodology Advisories")}</div>
        <div class="method-warn-list">
          ${warns.map((w) => {
            if (typeof w === "string") return `<div class="method-warn-item">${esc(w)}</div>`;
            return `<div class="method-warn-item">${w.title ? `<b>${esc(w.title)}：</b>` : ""}${esc(w.detail || "")}</div>`;
          }).join("")}
        </div>
      </div>`;
    annotateGlossaryTerms(slot);
    applyTextHighlights($("view-compare"), { tab: "compare", scope_kind: "tab", scope_id: "" });
  }

  function renderCompareViewBar() {
    const bar = $("compare-view-bar");
    const sec = $("view-compare");
    if (!bar || !sec) return;
    const hasMatrices = getComparisonMatrices().length > 0;
    const hasWarnings = getMethodologyWarnings().length > 0;
    sec.classList.toggle("charts-first", ui.compareOrder === "charts");
    if (!hasMatrices && !hasWarnings) {
      bar.style.display = "none";
      bar.innerHTML = "";
      return;
    }
    bar.style.display = "flex";
    bar.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <span class="cohort-bar-label">👁️ ${L("对比视图顺序", "View Order")}</span>
        <div class="seg" id="compare-order-seg">
          <button type="button" data-cmp-order="tables" class="${ui.compareOrder === "tables" ? "active" : ""}">📋 ${L("先看全景对照表", "Tables First")}</button>
          <button type="button" data-cmp-order="charts" class="${ui.compareOrder === "charts" ? "active" : ""}">📊 ${L("先看散点图与记分卡", "Charts First")}</button>
        </div>
      </div>
      <div class="compare-jump-links">
        ${hasMatrices ? `<button type="button" class="btn btn-sm btn-ghost" data-cmp-jump="compare-matrices-slot">↓ ${L("全景对照表", "Tables")}</button>` : ""}
        <button type="button" class="btn btn-sm btn-ghost" data-cmp-jump="compare-charts-group">↓ ${L("帕累托散点 & 记分卡", "Scatter & Scorecard")}</button>
        ${hasWarnings ? `<button type="button" class="btn btn-sm btn-ghost" data-cmp-jump="compare-warnings-slot">↓ ${L("口径提醒", "Caveats")}</button>` : ""}
      </div>
    `;
    bar.querySelectorAll("[data-cmp-order]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ui.compareOrder = btn.dataset.cmpOrder;
        renderCompareViewBar();
      });
    });
    bar.querySelectorAll("[data-cmp-jump]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = document.getElementById(btn.dataset.cmpJump);
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
  }

  function renderCompareControls() {
    ensureCohortSelection();
    renderCompareViewBar();
    renderCompareMatrices();
    renderCompareWarnings();
    renderCohortBar();
    const meta = getMeta();
    const secs = meta.secondary_metrics || [];
    if (secs.length && !secs.some((s) => s.key === ui.scatterX)) {
      ui.scatterX = secs[0].key;
    } else if (!secs.length) {
      ui.scatterX = null;
    }

    const xToggle = $("scatter-x-toggle");
    xToggle.innerHTML = secs.map((s) => `
      <button type="button" data-x="${esc(s.key)}" class="${ui.scatterX === s.key ? "active" : ""}">${esc(s.label)}</button>
    `).join("");
    xToggle.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        ui.scatterX = b.dataset.x;
        renderCompareControls();
        renderScorecard();
        renderScatter();
      });
    });

    const hasThreshold = Number(meta.small_sample_threshold || 0) > 0;
    const smallLabel = meta.small_sample_label || L("小样本", "Small n");
    if (!hasThreshold && ui.scFilter === "small") ui.scFilter = "valid";

    const scFilterEl = $("sc-filter");
    const filterOpts = [
      { key: "valid", label: L("有效", "Valid") },
      ...(hasThreshold ? [{ key: "small", label: L(`含${smallLabel}`, `+${smallLabel}`) }] : []),
      { key: "all", label: L("全部", "All") },
    ];
    scFilterEl.innerHTML = filterOpts.map((f) => `
      <button type="button" data-filter="${f.key}" class="${ui.scFilter === f.key ? "active" : ""}">${esc(f.label)}</button>
    `).join("");
    scFilterEl.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        ui.scFilter = b.dataset.filter;
        renderCompareControls();
        renderScorecard();
      });
    });

    const sortOpts = [
      { key: "primary", label: meta.primary_metric.label || L("主指标", "Primary") },
      ...secs.map((s) => ({ key: s.key, label: s.label })),
    ];
    if (!sortOpts.some((s) => s.key === ui.scSort)) ui.scSort = "primary";

    const scSortEl = $("sc-sort");
    scSortEl.innerHTML = sortOpts.map((s) => `
      <button type="button" data-sort="${esc(s.key)}" class="${ui.scSort === s.key ? "active" : ""}">${esc(s.label)}</button>
    `).join("");
    scSortEl.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        ui.scSort = b.dataset.sort;
        renderCompareControls();
        renderScorecard();
      });
    });

    const secHeader = secs.length ? secs.slice(0, 2).map((s) => s.label).join(" / ") : L("补充指标", "Secondary");
    $("scorecard-head").innerHTML = `
      <tr>
        <th class="sc-diff-col" title="${L("勾选 2 个实验做并排对比", "Select 2 runs to diff side-by-side")}">⇄</th>
        <th>${L("实验方案", "Experiment")}</th>
        <th>${esc(meta.primary_metric.label)} ${L(`对比${meta.baseline_label}`, `vs ${meta.baseline_label}`)}</th>
        <th>${esc(secHeader)}</th>
        <th>${L("状态与口径", "Status & Notes")}</th>
      </tr>`;

    syncYScaleButton(hasActiveScatterPins());

    const groupBtn = $("btn-sc-group-seeds");
    if (groupBtn) {
      const grpCounts = new Map();
      for (const n of getNodes()) {
        if (n.group && !isGraveNode(n)) grpCounts.set(n.group, (grpCounts.get(n.group) || 0) + 1);
      }
      const multiGroups = [...grpCounts.values()].filter((c) => c >= 2).length;
      groupBtn.style.display = multiGroups > 0 ? "inline-flex" : "none";
      groupBtn.textContent = ui.scGroupSeeds
        ? L(`✓ 已聚合多种子 (${multiGroups})`, `✓ Seeds Grouped (${multiGroups})`)
        : L(`聚合多种子 (${multiGroups})`, `Group Seeds (${multiGroups})`);
      groupBtn.classList.toggle("btn-primary", ui.scGroupSeeds);
      groupBtn.classList.toggle("btn-ghost", !ui.scGroupSeeds);
    }
    renderCompareDiffPanel();
  }

  function renderCompareDiffPanel() {
    const slot = $("compare-diff-slot");
    if (!slot) return;
    const nodeMap = getNodeMap();
    ui.diffIds = (ui.diffIds || []).filter((id) => nodeMap.has(id)).slice(0, 2);
    if (ui.diffIds.length === 0) {
      slot.innerHTML = "";
      return;
    }
    if (ui.diffIds.length === 1) {
      const a = nodeMap.get(ui.diffIds[0]);
      slot.innerHTML = `
        <div class="panel diff-panel">
          <div class="panel-head">
            <div class="panel-title">
              <span>⇄ ${L("并排 Run Diff", "2-Run Side-by-Side Diff")}</span>
              <span class="panel-hint">${L(`已选 ${plainName(a)} (${a.id}) — 请在记分卡再勾选 1 个实验进行对比`, `Selected ${plainName(a)} (${a.id}) — check 1 more run in Scorecard to compare`)}</span>
            </div>
            <button type="button" class="btn btn-sm btn-ghost" id="btn-diff-clear">${L("取消", "Clear")}</button>
          </div>
        </div>`;
      if ($("btn-diff-clear")) $("btn-diff-clear").onclick = () => { ui.diffIds = []; renderCompareDiffPanel(); renderScorecard(); };
      return;
    }

    const a = nodeMap.get(ui.diffIds[0]);
    const b = nodeMap.get(ui.diffIds[1]);
    const meta = getMeta();
    const pm = meta.primary_metric;

    // Metrics diff
    const mA = a.metrics || {};
    const mB = b.metrics || {};
    const metricKeys = [...new Set([...Object.keys(mA), ...Object.keys(mB)])].filter((k) => isNum(mA[k]) || isNum(mB[k]));
    const scA = primaryScore(a);
    const scB = primaryScore(b);
    const primDelta = (scA !== null && scB !== null) ? (scB - scA) : null;
    const primUnit = pm.format === "percent" ? "pp" : (pm.unit || "");
    const primGood = primDelta === null ? null : (pm.higher_is_better === false ? primDelta < 0 : primDelta > 0);
    const primCls = primDelta === null || Math.abs(primDelta) < 1e-6 ? "zero" : (primGood ? "pos" : "neg");

    // Params diff
    const pA = { ...(a.hyperparams || {}), ...(a.params || {}) };
    const pB = { ...(b.hyperparams || {}), ...(b.params || {}) };
    if (a.seed !== undefined || b.seed !== undefined) { pA.seed = a.seed ?? "—"; pB.seed = b.seed ?? "—"; }
    if (a.git_commit || b.git_commit) { pA.git_commit = a.git_commit || "—"; pB.git_commit = b.git_commit || "—"; }
    const paramKeys = [...new Set([...Object.keys(pA), ...Object.keys(pB)])];

    // Failure modes
    const fmA = (Array.isArray(a.failure_modes) ? a.failure_modes : []).map((x) => typeof x === "string" ? x : `${x.label || ""}${x.count ? ` (${x.count})` : ""}`);
    const fmB = (Array.isArray(b.failure_modes) ? b.failure_modes : []).map((x) => typeof x === "string" ? x : `${x.label || ""}${x.count ? ` (${x.count})` : ""}`);

    // Pairwise Comparability Gate (never declare a winner across incomparable or missing protocols!)
    const pairCmp = LT.checkPairComparability ? LT.checkPairComparability(a, b) : { comparable: true, verdict: "comparable", blockers: [], cautions: [] };
    const compA = LT.getNodeComparability ? (LT.getNodeComparability(a) || {}) : {};
    const compB = LT.getNodeComparability ? (LT.getNodeComparability(b) || {}) : {};
    const cmpBannerCls = pairCmp.verdict === "incomparable" ? "is-blocker" : (pairCmp.verdict === "caution" ? "is-caution" : "is-ok");
    const cmpHeadline = pairCmp.verdict === "incomparable"
      ? `⛔ ${L("不可直接比较（禁止据此宣布胜负）", "Not Directly Comparable — Do NOT Declare a Winner")}`
      : (pairCmp.verdict === "caution"
        ? `⚠️ ${L("同口径但存在注意事项，请结合条件解读差异", "Comparable with Cautions — Verify Conditions")}`
        : `✓ ${L("同口径可比（评测集、范围、环境与预算一致）", "Directly Comparable (Aligned Protocol)")}`);
    const cmpReasons = [...(pairCmp.blockers || []), ...(pairCmp.cautions || [])];
    const diffComparabilityHtml = `
      <div class="diff-comp-banner ${cmpBannerCls}">
        <div class="diff-comp-head">${cmpHeadline}</div>
        ${cmpReasons.length ? `<ul class="ho-mini-list">${cmpReasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
      </div>`;
    const primaryDeltaCell = !pairCmp.comparable
      ? `<span class="cmp-delta warn" title="${esc((pairCmp.blockers || []).join("; "))}">${L("不可直接判胜负", "Incomparable")}</span>`
      : (primDelta !== null ? `<span class="cmp-delta ${primCls}">${esc(fmtPrimaryDelta(primDelta, pm, { unit: primUnit, decimals: 2 }))}</span>` : "—");

    const isScalarPm = pm.kind === "scalar";
    const emA = LT.formatEvalMethodDisplay ? LT.formatEvalMethodDisplay(compA) : { text: compA.eval_method || L("未登记", "Missing") };
    const emB = LT.formatEvalMethodDisplay ? LT.formatEvalMethodDisplay(compB) : { text: compB.eval_method || L("未登记", "Missing") };
    const protoRows = [
      [L("评测口径 (cohort)", "Cohort"), compA.cohort || L("未登记", "Missing"), compB.cohort || L("未登记", "Missing")],
      [L("评测范围 (整体/局部)", "Scope (Full/Local)"), compA.eval_scope || "unknown", compB.eval_scope || "unknown"],
      [L("运行环境 (实际/模拟)", "Mode (Real/Sim)"), compA.eval_mode || "unknown", compB.eval_mode || "unknown"],
      [isScalarPm ? L("评测样本覆盖 (n)", "Eval Coverage (n)") : L("分母 / 样本量 (n)", "Denominator / n"), compA.sample_size != null ? String(compA.sample_size) : L("未登记", "Missing"), compB.sample_size != null ? String(compB.sample_size) : L("未登记", "Missing")],
      [L("预算约束 (budget)", "Budget"), compA.budget || L("未登记", "Missing"), compB.budget || L("未登记", "Missing")],
      [L("评测方式", "Eval Method"), emA.text, emB.text],
      ...(compA.dataset_hash || compB.dataset_hash ? [[L("数据集指纹", "Dataset Hash"), compA.dataset_hash || "—", compB.dataset_hash || "—"]] : []),
      ...(compA.git_diff_hash || compB.git_diff_hash || compA.git_diff_status || compB.git_diff_status
        ? [[L("代码工作区指纹", "Git Diff"),
            compA.git_diff_hash ? (compA.git_diff_status ? `${compA.git_diff_status} · ${compA.git_diff_hash}` : compA.git_diff_hash) : (compA.git_diff_status || "—"),
            compB.git_diff_hash ? (compB.git_diff_status ? `${compB.git_diff_status} · ${compB.git_diff_hash}` : compB.git_diff_hash) : (compB.git_diff_status || "—")]]
        : []),
      ...(compA.fact_mutated || compB.fact_mutated || compA.fact_sealed || compB.fact_sealed
        ? [[L("事实封存审计", "Fact Seal"),
            compA.fact_mutated ? L("封存后曾改写", "Mutated") : (compA.fact_sealed ? L("已封存完整", "Sealed") : L("未封存", "Unsealed")),
            compB.fact_mutated ? L("封存后曾改写", "Mutated") : (compB.fact_sealed ? L("已封存完整", "Sealed") : L("未封存", "Unsealed"))]]
        : []),
      [L("配对对照", "Paired Control"), a.control_id || (a.is_baseline ? L("自身为基线", "Baseline") : "—"), b.control_id || (b.is_baseline ? L("自身为基线", "Baseline") : "—")],
      [L("状态", "Status"), nodeStatusLabel(a.status), nodeStatusLabel(b.status)],
    ];

    slot.innerHTML = `
      <div class="panel diff-panel" id="compare-diff-panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>⇄ ${L("并排实验 Diff", "2-Run Side-by-Side Diff")}</span>
            <span class="panel-hint mono">${esc(a.id)} vs ${esc(b.id)}</span>
          </div>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn btn-sm btn-ghost" id="btn-diff-swap">⇄ ${L("互换 A/B", "Swap")}</button>
            <button type="button" class="btn btn-sm btn-ghost" id="btn-diff-clear">× ${L("关闭", "Close")}</button>
          </div>
        </div>
        ${diffComparabilityHtml}
        ${(!ui.staticMode && a.item_results_path && b.item_results_path) ? `<div id="paired-diff-slot" class="paired-diff-box"><span style="color:var(--text-3);font-size:12px;">⏳ ${L("正在加载逐样本配对差异…", "Loading paired item diff…")}</span></div>` : ""}
        <div class="diff-grid">
          <div>
            <div class="diff-sec-label">📊 ${L("指标对比", "Metrics Diff")}</div>
            <table class="diff-table">
              <thead>
                <tr>
                  <th>${L("指标", "Metric")}</th>
                  <th>A · ${esc(plainName(a))} <span class="code-tag">${esc(a.id)}</span></th>
                  <th>B · ${esc(plainName(b))} <span class="code-tag">${esc(b.id)}</span></th>
                  <th>Δ (B − A)</th>
                </tr>
              </thead>
              <tbody>
                <tr class="${primDelta !== null && Math.abs(primDelta) >= 1e-6 ? "is-changed" : ""}">
                  <td><b>${esc(pm.label)}</b></td>
                  <td class="mono">${esc(fmtPrimaryLabel(a))}</td>
                  <td class="mono">${esc(fmtPrimaryLabel(b))}</td>
                  <td class="mono">${primaryDeltaCell}</td>
                </tr>
                ${metricKeys.map((k) => {
                  const va = mA[k], vb = mB[k];
                  const d = (isNum(va) && isNum(vb)) ? (vb - va) : null;
                  const changed = JSON.stringify(va) !== JSON.stringify(vb);
                  return `
                    <tr class="${changed ? "is-changed" : ""}">
                      <td class="mono">${esc(k)}</td>
                      <td class="mono">${va !== undefined && va !== null ? esc(va) : "—"}</td>
                      <td class="mono">${vb !== undefined && vb !== null ? esc(vb) : "—"}</td>
                      <td class="mono">${!pairCmp.comparable ? "—" : (d !== null ? `${d > 0 ? "+" : ""}${Number.isInteger(d) ? d : d.toFixed(3)}` : "—")}</td>
                    </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>

          <div>
            <div class="diff-sec-label">🧪 ${L("评测口径与可比条件对比", "Protocol & Comparability Check")}</div>
            <table class="diff-table">
              <thead>
                <tr><th>${L("条件", "Dimension")}</th><th>A · ${esc(a.id)}</th><th>B · ${esc(b.id)}</th></tr>
              </thead>
              <tbody>
                ${protoRows.map(([lbl, va, vb]) => `
                  <tr class="${va !== vb ? "is-changed" : ""}">
                    <td>${esc(lbl)}</td>
                    <td class="mono">${esc(va)}</td>
                    <td class="mono">${esc(vb)}</td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>

          ${paramKeys.length || a.config_diff || b.config_diff ? `
            <div>
              <div class="diff-sec-label">⚙️ ${L("超参与配置差异", "Parameters & Config Diff")}</div>
              <table class="diff-table">
                <thead>
                  <tr><th>${L("参数", "Param")}</th><th>A · ${esc(a.id)}</th><th>B · ${esc(b.id)}</th></tr>
                </thead>
                <tbody>
                  ${paramKeys.map((k) => {
                    const va = pA[k] !== undefined ? String(pA[k]) : "—";
                    const vb = pB[k] !== undefined ? String(pB[k]) : "—";
                    return `
                      <tr class="${va !== vb ? "is-changed" : ""}">
                        <td class="mono">${esc(k)}</td>
                        <td class="mono">${esc(va)}</td>
                        <td class="mono">${esc(vb)}</td>
                      </tr>`;
                  }).join("")}
                  ${(a.config_diff || b.config_diff) ? `
                    <tr class="${String(a.config_diff || "") !== String(b.config_diff || "") ? "is-changed" : ""}">
                      <td>config_diff</td>
                      <td>${formatConfigDiff(a.config_diff)}</td>
                      <td>${formatConfigDiff(b.config_diff)}</td>
                    </tr>` : ""}
                </tbody>
              </table>
            </div>` : ""}

          ${(fmA.length || fmB.length) ? `
            <div>
              <div class="diff-sec-label">🔍 ${L("失败模式对比", "Failure Modes")}</div>
              <table class="diff-table">
                <thead><tr><th>A · ${esc(a.id)}</th><th>B · ${esc(b.id)}</th></tr></thead>
                <tbody>
                  <tr>
                    <td>${fmA.length ? fmA.map((s) => `<div>• ${esc(s)}</div>`).join("") : `<span style="color:var(--text-3);">—</span>`}</td>
                    <td>${fmB.length ? fmB.map((s) => `<div>• ${esc(s)}</div>`).join("") : `<span style="color:var(--text-3);">—</span>`}</td>
                  </tr>
                </tbody>
              </table>
            </div>` : ""}
        </div>
      </div>`;
    if ($("btn-diff-swap")) {
      $("btn-diff-swap").onclick = () => { ui.diffIds = [ui.diffIds[1], ui.diffIds[0]]; renderCompareDiffPanel(); };
    }
    if ($("btn-diff-clear")) {
      $("btn-diff-clear").onclick = () => { pairedDiffSeq++; ui.diffIds = []; renderCompareDiffPanel(); renderScorecard(); };
    }
    const reqSeq = ++pairedDiffSeq;
    if (!ui.staticMode && a.item_results_path && b.item_results_path) {
      const epoch = ui.projectEpoch;
      const pairKey = `${a.id}::${b.id}`;
      fetch(LT.apiUrl(`/api/diff/paired?a=${encodeURIComponent(a.id)}&b=${encodeURIComponent(b.id)}`), { cache: "no-store" })
        .then((r) => r.json())
        .then((pd) => {
          if (reqSeq !== pairedDiffSeq || epoch !== ui.projectEpoch || `${(ui.diffIds || [])[0]}::${(ui.diffIds || [])[1]}` !== pairKey) return;
          const pSlot = $("paired-diff-slot");
          if (!pSlot) return;
          if (!pd || !pd.ok) {
            pSlot.innerHTML = `<span style="color:var(--pill-fail-text);font-size:12px;">⚠️ ${esc((pd && pd.error) || L("逐样本配对加载失败", "Failed to load paired diff"))}</span>`;
            return;
          }
          const testLbl = pd.test_kind === "mcnemar_exact" ? "McNemar exact" : (pd.test_kind === "mcnemar_chi2_cc" ? "McNemar χ²-cc" : "");
          const pTxt = isNum(pd.p_value) ? `${testLbl} p=${pd.p_value < 0.001 ? pd.p_value.toExponential(2) : pd.p_value.toFixed(4)}` : "";
          const deltaTxt = isNum(pd.delta) ? `${pd.delta >= 0 ? "+" : ""}${(pd.delta * 100).toFixed(2)} pp` : "";
          pSlot.innerHTML = `
            <div class="paired-diff-head">
              <b>🔬 ${L("逐样本配对差异 (Paired Item Diff)", "Paired Item Diff")}</b>
              <span class="pill pill-muted mono">n=${esc(pd.shared_items)}</span>
              ${pd.comparability_blocked ? `<span class="pill pill-failed">⛔ ${L("不可比·禁判胜", "Incomparable")}</span>` : (deltaTxt ? `<span class="pill ${pd.delta > 0 ? "pill-done" : (pd.delta < 0 ? "pill-failed" : "pill-muted")} mono">${esc(deltaTxt)}</span>` : "")}
              ${pTxt ? `<span class="pill pill-muted mono">${esc(pTxt)}</span>` : ""}
              ${pd.file_drifted ? `<span class="pill pill-queued">⚠️ ${L("结果文件已漂移", "File Drifted")}</span>` : ""}
            </div>
            <div class="paired-diff-stats mono">
              <span class="pd-fixed">✅ ${L("B 新增通过", "Fixed (B)")}: +${esc(pd.b_only_pass)}</span>
              <span class="pd-reg">❌ ${L("B 新增回退", "Regressed")}: -${esc(pd.a_only_pass)}</span>
              <span>${L("均通过", "Both Pass")}: ${esc(pd.both_pass)}</span>
              <span>${L("均失败", "Both Fail")}: ${esc(pd.both_fail)}</span>
            </div>
            ${(Array.isArray(pd.fixed_ids) && pd.fixed_ids.length) ? `<div class="paired-id-row"><b>+${L("修复", "Fixed")}:</b> ${pd.fixed_ids.slice(0, 8).map((x) => `<span class="code-tag">${esc(x)}</span>`).join(" ")}</div>` : ""}
            ${(Array.isArray(pd.regressed_ids) && pd.regressed_ids.length) ? `<div class="paired-id-row"><b>-${L("回退", "Regressed")}:</b> ${pd.regressed_ids.slice(0, 8).map((x) => `<span class="code-tag">${esc(x)}</span>`).join(" ")}</div>` : ""}
          `;
        })
        .catch(() => {
          if (reqSeq !== pairedDiffSeq || epoch !== ui.projectEpoch || `${(ui.diffIds || [])[0]}::${(ui.diffIds || [])[1]}` !== pairKey) return;
          const pSlot = $("paired-diff-slot");
          if (pSlot) pSlot.innerHTML = `<span style="color:var(--pill-fail-text);font-size:12px;">⚠️ ${L("逐样本配对请求失败，请重试", "Paired item diff request failed")}</span>`;
        });
    }
  }

  function toggled(ids, id) {
    return ids.includes(id) ? ids.filter(x => x !== id) : [...ids, id];
  }

  function scatterCandidates(secDef = activeSecondary()) {
    if (!secDef) return [];
    const xKey = secDef.key;
    const out = [];
    for (const n of filterNodesByCohort(getNodes())) {
      const excl = LT.isExcludedNode ? LT.isExcludedNode(n) : isGraveNode(n);
      if (excl && !ui.scatterShowGrave) continue;
      const y = primaryScore(n);
      const x = n.metrics ? n.metrics[xKey] : null;
      if (y === null || !isNum(x)) continue;
      const nc = LT.getNodeComparability ? LT.getNodeComparability(n) : null;
      const missingCoreProto = Boolean(
        nc && Array.isArray(nc.missing_fields) && (
          nc.missing_fields.includes("cohort")
          || (nc.missing_fields.includes("sample_size") && getNodes().some((x) => {
            const xc = LT.getNodeComparability && LT.getNodeComparability(x);
            return xc && xc.sample_size != null;
          }))
        )
      );
      out.push({ node: n, x, y, smoke: isSmallSampleNode(n) || isPartialNode(n) || missingCoreProto, grave: excl, unverified: missingCoreProto });
    }
    return out;
  }

  function activePinsFor(candidates) {
    if (!ui.scatterPinnedIds.length) return [];
    const ids = new Set(candidates.map(p => p.node.id));
    return ui.scatterPinnedIds.filter(id => ids.has(id));
  }

  function hasActiveScatterPins() {
    return activePinsFor(scatterCandidates()).length > 0;
  }

  function syncYScaleButton(pinned = false) {
    const yScaleBtn = $("btn-scatter-yscale");
    if (!yScaleBtn) return;
    const pm = getMeta().primary_metric;
    const isPct = pm.kind === "ratio" && pm.format === "percent";
    yScaleBtn.style.display = isPct ? "inline-flex" : "none";
    const auto = ui.scatterYAuto === null ? Boolean(pinned) : Boolean(ui.scatterYAuto);
    yScaleBtn.textContent = auto ? L("Y轴: 自适应", "Y: Auto") : "Y: 0–100%";
    yScaleBtn.classList.toggle("active", auto);
    yScaleBtn.setAttribute("aria-pressed", String(auto));
  }

  function frontierPool(points) {
    const full = points.filter(p => !p.grave && !p.smoke);
    return full.length ? full : points.filter(p => !p.grave);
  }

  function frontierFor(points, sec, pm) {
    const pool = frontierPool(points);
    const dx = sec.higher_is_better === false ? 1 : -1;
    const dy = pm.higher_is_better === false ? -1 : 1;
    pool.sort((a, b) => dx * (a.x - b.x) || dy * (b.y - a.y));
    const frontier = [];
    for (const p of pool) {
      const last = frontier.at(-1);
      if (!last || dy * (p.y - last.y) > 0 || (p.x === last.x && p.y === last.y)) frontier.push(p);
    }
    return frontier;
  }

  function refreshFocus() {
    LT.saveScatterPrefsForActiveProject();
    renderScatter();
    document.querySelectorAll(".sc-pin-btn").forEach(updatePinButton);
  }

  function updatePinButton(btn) {
    const pinned = ui.scatterPinnedIds.includes(btn.dataset.pinNode);
    btn.classList.toggle("active", pinned);
    btn.setAttribute("aria-pressed", pinned);
    btn.title = pinned ? L("取消自选", "Unpin") : L("自选", "Pin");
    btn.setAttribute("aria-label", btn.title + " " + btn.dataset.pinNode);
  }

  function togglePin(id) {
    const adding = !ui.scatterPinnedIds.includes(id);
    if (adding && isGraveNode(getNodeMap().get(id)) && !ui.scatterShowGrave) {
      ui.scatterShowGrave = true;
    }
    ui.scatterPinnedIds = toggled(ui.scatterPinnedIds, id);
    refreshFocus();
  }

  function closeScatterPicker() {
    ui.scatterPickerOpen = false;
    ui.scatterPickerQuery = "";
    $("scatter-picker-popover").hidden = true;
    $("btn-scatter-picker").setAttribute("aria-expanded", "false");
    $("scatter-picker-search").value = "";
  }

  document.addEventListener("click", e => {
    if (ui.scatterPickerOpen && !e.target.closest("#scatter-picker-wrap")) closeScatterPicker();
    if (!e.target.closest(".sc-pt, #scatter-tooltip")) dismissScatterTip();
  }, true);

  function renderFocus(points, sec, pm, activePins = activePinsFor(points)) {
    const picker = $("btn-scatter-picker");
    picker.closest(".scatter-focus-bar").hidden = !sec;
    const slot = $("scatter-hidden-slot");
    slot.replaceChildren();
    if (!sec) { closeScatterPicker(); return; }
    const count = activePins.length;
    const totalPins = ui.scatterPinnedIds.length;
    const hidden = ui.scatterHiddenIds.length;
    const pareto = $("btn-scatter-pareto-only");
    pareto.classList.toggle("active", ui.scatterParetoOnly);
    pareto.setAttribute("aria-pressed", ui.scatterParetoOnly);
    pareto.onclick = () => { ui.scatterParetoOnly = !ui.scatterParetoOnly; refreshFocus(); };
    picker.textContent = count ? L(`🎯 自选 (${count})`, `🎯 Pinned (${count})`) : L("🎯 自选点位", "🎯 Pick Points");
    picker.classList.toggle("active", count > 0);
    const reset = $("btn-scatter-reset");
    reset.hidden = !(totalPins || hidden || ui.scatterParetoOnly || ui.cohortMultiMode || ui.cohortUserExplicit || ui.compareCohort !== resolveSmartDefaultCohort());
    reset.onclick = () => {
      closeScatterPicker();
      Object.assign(ui, LT.scatterDefaults());
      LT.clearScatterPrefsForActiveProject();
      ensureCohortSelection();
      renderCohortBar();
      renderScatter();
      renderScorecard();
      pareto.focus({ preventScroll: true });
    };
    if (hidden) {
      slot.innerHTML = `<button type="button" id="btn-scatter-restore-hidden" class="cohort-pill">${L(`已隐藏 ${hidden} 点 · 恢复`, `Hidden ${hidden} · Restore`)}</button>`;
      slot.firstElementChild.onclick = () => {
        const hadFocus = document.activeElement === slot.firstElementChild;
        ui.scatterHiddenIds = [];
        refreshFocus();
        if (hadFocus) ($("scatter-svg")?.querySelector(".sc-pt") || pareto)?.focus({ preventScroll: true });
      };
    }

    const pop = $("scatter-picker-popover");
    const search = $("scatter-picker-search");
    const list = pop.querySelector(".scatter-picker-list");
    picker.onclick = () => {
      if (ui.scatterPickerOpen) return closeScatterPicker();
      ui.scatterPickerOpen = true;
      pop.hidden = false;
      picker.setAttribute("aria-expanded", "true");
      renderScatter();
      search.focus();
      pop.scrollIntoView({ block: "nearest" });
    };
    if (!ui.scatterPickerOpen) return;
    const frontier = new Set(frontierFor(points.filter(p => !ui.scatterHiddenIds.includes(p.node.id)), sec, pm));
    function drawList() {
      const query = ui.scatterPickerQuery.trim().toLowerCase();
      const matches = points.filter(({ node: n }) => [n.id, plainName(n), n.cohort].some(v => String(v || "").toLowerCase().includes(query)));
      const focused = document.activeElement?.dataset?.pickId;
      const scroll = list.scrollTop;
      list.innerHTML = matches.map(p => {
        const n = p.node;
        return `<label><input type="checkbox" data-pick-id="${esc(n.id)}" ${ui.scatterPinnedIds.includes(n.id) ? "checked" : ""}>
          <span><span class="code-tag">${esc(n.id)}</span> ${esc(plainName(n))}
          ${frontier.has(p) ? `<span class="picker-star" title="${L("帕累托前沿", "Pareto frontier")}">★</span>` : ""}
          ${ui.scatterHiddenIds.includes(n.id) ? `<span class="pill pill-muted">${L("已隐藏", "Hidden")}</span>` : ""}
          ${ui.compareCohorts.length !== 1 && n.cohort ? `<span class="cohort-tag">${esc(n.cohort)}</span>` : ""}
          <small class="mono">${esc(pm.label)} ${esc(fmtPrimaryLabel(n))} · ${esc(sec.label)} ${esc(fmtSecondaryVal(n, sec))}</small></span></label>`;
      }).join("") || `<p class="panel-hint">${L("暂无匹配的点位", "No matching points")}</p>`;
      list.scrollTop = scroll;
      list.querySelectorAll("input").forEach(input => {
        input.onchange = () => togglePin(input.dataset.pickId);
        if (input.dataset.pickId === focused) input.focus({ preventScroll: true });
      });
    }
    search.oninput = () => { ui.scatterPickerQuery = search.value; drawList(); };
    pop.querySelectorAll("[data-picker-act]").forEach(btn => {
      btn.onclick = () => {
        const action = btn.dataset.pickerAct;
        const selected = action === "clear" ? [] : action === "all" ? points : [...frontier];
        ui.scatterPinnedIds = selected.map(p => p.node.id);
        refreshFocus();
      };
    });
    drawList();
  }

  function moveTooltip(e) {
    const tip = $("scatter-tooltip");
    const rect = e.currentTarget?.getBoundingClientRect?.();
    const x = e.clientX ?? rect.left + rect.width / 2;
    const y = e.clientY ?? rect.top;
    const rightFits = x + 12 + tip.offsetWidth < innerWidth;
    const leftFits = x - tip.offsetWidth > 12;
    const left = rightFits ? x + 12 : leftFits ? x - tip.offsetWidth - 12 : (innerWidth - tip.offsetWidth) / 2;
    const top = rightFits || leftFits ? y - 12 : y > tip.offsetHeight + 12 ? y - tip.offsetHeight - 12 : y + 12;
    tip.style.left = `${Math.max(6, left)}px`;
    tip.style.top = `${Math.max(6, Math.min(innerHeight - tip.offsetHeight - 6, top))}px`;
  }

  let tipTimer;
  function dismissScatterTip() {
    clearTimeout(tipTimer);
    const tip = $("scatter-tooltip");
    if (tip.contains(document.activeElement)) document.querySelector(".sc-pt[aria-expanded=true]")?.focus({ preventScroll: true });
    tip.classList.remove("show");
    document.querySelector(".sc-pt[aria-expanded=true]")?.setAttribute("aria-expanded", "false");
  }

  function renderScatter() {
    dismissScatterTip();
    const svg = $("scatter-svg");
    const meta = getMeta();
    const pm = meta.primary_metric;
    const secs = meta.secondary_metrics || [];
    const secDef = secs.find((s) => s.key === ui.scatterX) || secs[0] || null;
    const allNodes = filterNodesByCohort(getNodes());
    const base = resolveCohortBaseline(allNodes);

    $("btn-scatter-grave").classList.toggle("btn-rose", ui.scatterShowGrave);
    $("btn-scatter-grave").classList.toggle("btn-ghost", !ui.scatterShowGrave);

    const smallLabel = meta.small_sample_label || L("小样本", "Smoke");
    $("scatter-legend-items").innerHTML = `
      <span class="legend-item"><span style="color:var(--emerald)">●</span> ${L("完整样本", "Full Eval")}</span>
      <span class="legend-item"><span style="color:var(--sky)">○</span> ${esc(smallLabel)} / ${L("进行中", "Live")}</span>
      <span class="legend-item"><span style="color:var(--rose)">✕</span> ${L("已作废", "Graveyard")}</span>
      <span class="legend-item"><span class="legend-dash"></span> ${L("帕累托前沿", "Pareto")} / ${esc(meta.baseline_label)}</span>
    `;

    const W = 560, H = 320;
    const pad = { l: 50, r: 26, t: 22, b: 38 };
    const pw = W - pad.l - pad.r;
    const ph = H - pad.t - pad.b;

    if (!secDef) {
      syncYScaleButton(false);
      renderFocus([], null, pm, []);
      $("scatter-count").textContent = L("0 个实测点", "0 runs plotted");
      svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="var(--text-2)" font-size="12">${L("当前项目未配置次级指标轴（secondary_metrics）", "No secondary metric axis configured (secondary_metrics)")}</text>`;
      return;
    }

    const xKey = secDef.key;
    const candidates = scatterCandidates(secDef);
    const activePins = activePinsFor(candidates);
    const pinned = activePins.length > 0;
    const yAuto = ui.scatterYAuto === null ? pinned : Boolean(ui.scatterYAuto);
    syncYScaleButton(pinned);
    renderFocus(candidates, secDef, pm, activePins);
    const visible = candidates.filter(p => !ui.scatterHiddenIds.includes(p.node.id) &&
      (!pinned || activePins.includes(p.node.id)));
    const frontier = frontierFor(visible, secDef, pm);
    const pts = ui.scatterParetoOnly ? visible.filter(p => frontier.includes(p) || p.node === base || p.node.is_baseline) : visible;
    $("scatter-count").textContent = L(
      `${pts.length} 个实测点（口径内共 ${allNodes.length} 节点）`,
      `${pts.length}/${allNodes.length} runs plotted`
    );

    if (!pts.length) {
      svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="var(--text-2)" font-size="12">${candidates.length ? L("当前筛选无点位，请调整筛选或重置", "No visible points. Adjust filters or reset.") : L(`暂无同时含${esc(pm.label)}与${esc(secDef.label)}的实测点`, `No runs with both ${esc(pm.label)} and ${esc(secDef.label)}`)}</text>`;
      return;
    }

    const xs = pts.map((p) => p.x);
    const rawMinX = Math.min(...xs);
    const rawMaxX = Math.max(...xs);
    let domMinX, domMaxX;
    if (pinned || ui.scatterParetoOnly || rawMinX < 0) {
      const margin = (rawMaxX - rawMinX || Math.abs(rawMaxX) || 1) * 0.12;
      domMinX = rawMinX >= 0 ? Math.max(0, rawMinX - margin) : rawMinX - margin;
      domMaxX = rawMaxX + margin;
    } else if (pts.length >= 2 && rawMinX > 0 && rawMinX > rawMaxX * 0.4) {
      const dataSpan = Math.max(rawMaxX - rawMinX, rawMaxX * 0.08, 1);
      domMinX = Math.max(0, rawMinX - dataSpan * 0.25);
      domMaxX = rawMaxX + dataSpan * 0.25;
    } else {
      const maxX = Math.max(rawMaxX, 1);
      const minX = Math.min(0, rawMinX);
      const spanX = (maxX - minX) || 1;
      domMaxX = maxX + spanX * 0.12;
      domMinX = Math.max(0, minX - spanX * 0.04);
    }

    const ys = pts.map((p) => p.y);
    const isPercentY = pm.kind === "ratio" && pm.format === "percent";
    let domMinY, domMaxY;
    if (isPercentY && !yAuto) {
      domMinY = 0;
      domMaxY = 100;
    } else {
      const rawMinY = Math.min(...ys);
      const rawMaxY = Math.max(...ys);
      const spanY = pinned && rawMaxY > rawMinY ? rawMaxY - rawMinY : Math.max(rawMaxY - rawMinY, Math.abs(rawMaxY) * 0.12, isPercentY ? 5 : 0.05);
      domMinY = isPercentY ? Math.max(0, rawMinY - spanY * 0.18) : (rawMinY >= 0 ? Math.max(0, rawMinY - spanY * 0.18) : rawMinY - spanY * 0.18);
      domMaxY = isPercentY ? Math.min(100, rawMaxY + spanY * 0.18) : (rawMaxY + spanY * 0.18);
      if (domMaxY <= domMinY) domMaxY = domMinY + 1;
    }

    const sx = (v) => pad.l + ((v - domMinX) / ((domMaxX - domMinX) || 1)) * pw;
    const sy = (v) => pad.t + ph - ((v - domMinY) / ((domMaxY - domMinY) || 1)) * ph;

    let gridHtml = "";
    const tickPrecision = step => Math.min(6, Math.max(0, Math.ceil(-Math.log10(step))));
    const yTickCount = 4;
    const yDecimals = tickPrecision((domMaxY - domMinY) / yTickCount);
    for (let i = 0; i <= yTickCount; i++) {
      const yv = domMinY + ((domMaxY - domMinY) * i) / yTickCount;
      const yy = sy(yv);
      const yLbl = isPercentY ? `${yv.toFixed(yDecimals)}%` : `${yDecimals > 2 ? yv.toFixed(yDecimals) : fmtScalarNumber(yv)}${pm.unit || ""}`;
      gridHtml += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="var(--scatter-grid)" />`;
      gridHtml += `<text x="${pad.l - 8}" y="${yy + 3.5}" text-anchor="end" fill="var(--text-3)" font-size="10" class="mono">${esc(yLbl)}</text>`;
    }

    const xTicks = 5;
    const xDec = typeof secDef.decimals === "number" ? (secDef.decimals > 0 ? 1 : 0) : 1;
    const tightX = (domMaxX - domMinX) < 12;
    for (let i = 0; i <= xTicks; i++) {
      const xv = domMinX + ((domMaxX - domMinX) * i) / xTicks;
      const xx = sx(xv);
      gridHtml += `<line x1="${xx}" y1="${pad.t}" x2="${xx}" y2="${H - pad.b}" stroke="var(--scatter-grid-x)" />`;
      const decUse = tightX ? Math.max(1, xDec, tickPrecision((domMaxX - domMinX) / xTicks)) : (xv < 10 ? xDec : 0);
      const lbl = `${secDef.prefix || ""}${xv.toFixed(decUse)}${secDef.suffix || ""}`;
      gridHtml += `<text x="${xx}" y="${H - pad.b + 17}" text-anchor="middle" fill="var(--text-3)" font-size="10" class="mono">${esc(lbl)}</text>`;
    }
    gridHtml += `<text x="${pad.l + pw / 2}" y="${H - 4}" text-anchor="middle" fill="var(--text-2)" font-size="10.5">${esc(secDef.axis_label || secDef.label)}</text>`;

    let baseHtml = "";
    const placedBoxes = [];
    const boxFromLabel = (lx, ly, anchor, w, h) => {
      const left = anchor === "start" ? lx : (anchor === "end" ? lx - w : lx - w / 2);
      return { left, right: left + w, top: ly - h + 2, bottom: ly + 3 };
    };
    const estTextW = (str, ascPx = 6.8) => {
      let w = 10;
      for (const ch of String(str || "")) w += ch.charCodeAt(0) > 127 ? 11.2 : ascPx;
      return Math.max(28, w);
    };
    if (base) {
      const by = primaryScore(base);
      const bx = base.metrics ? base.metrics[xKey] : null;
      if (by !== null && by >= domMinY && by <= domMaxY) {
        const yy = sy(by);
        const byStr = isPercentY ? `${by.toFixed(0)}%` : `${fmtScalarNumber(by)}${pm.unit || ""}`;
        const bName = plainName(base);
        const bText = (meta.baseline_label && bName.toLowerCase() !== String(meta.baseline_label).trim().toLowerCase())
          ? `${meta.baseline_label} ${bName} ${byStr}`
          : `${bName} ${byStr}`;
        const bw = estTextW(bText, 6.4);
        const bh = 14;
        const labelOnLeft = !isNum(bx) || sx(bx) > pad.l + pw * 0.45;
        const tyAbove = Math.max(pad.t + 11, yy - 6);
        const tyBelow = Math.min(H - pad.b - 5, yy + 15);
        const tyBelowFar = Math.min(H - pad.b - 5, yy + 26);
        const baseCands = [
          { tx: labelOnLeft ? (pad.l + 6) : (W - pad.r - 6), ty: tyAbove, anchor: labelOnLeft ? "start" : "end", pen: 0 },
          { tx: labelOnLeft ? (pad.l + 6) : (W - pad.r - 6), ty: tyBelow, anchor: labelOnLeft ? "start" : "end", pen: 1 },
          { tx: labelOnLeft ? (W - pad.r - 6) : (pad.l + 6), ty: tyBelow, anchor: labelOnLeft ? "end" : "start", pen: 2 },
          { tx: labelOnLeft ? (W - pad.r - 6) : (pad.l + 6), ty: tyAbove, anchor: labelOnLeft ? "end" : "start", pen: 3 },
          { tx: labelOnLeft ? (pad.l + 6) : (W - pad.r - 6), ty: tyBelowFar, anchor: labelOnLeft ? "start" : "end", pen: 4 },
          { tx: labelOnLeft ? (W - pad.r - 6) : (pad.l + 6), ty: tyBelowFar, anchor: labelOnLeft ? "end" : "start", pen: 5 },
        ];
        let chosen = baseCands[0], bestS = Infinity;
        for (const c of baseCands) {
          const box = boxFromLabel(c.tx, c.ty, c.anchor, bw, bh);
          let sc = c.pen;
          for (const p of pts) {
            const px = sx(p.x), py = sy(p.y);
            if (px + 11 > box.left && px - 11 < box.right && py + 11 > box.top && py - 11 < box.bottom) sc += 1000;
          }
          if (sc < bestS) { bestS = sc; chosen = c; }
        }
        baseHtml += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="var(--emerald)" stroke-opacity="0.45" stroke-dasharray="4 4" stroke-width="1.2" />`;
        baseHtml += `<text x="${chosen.tx}" y="${chosen.ty}" text-anchor="${chosen.anchor}" fill="var(--emerald)" font-size="10" font-weight="600" class="mono">${esc(bText)}</text>`;
        placedBoxes.push(boxFromLabel(chosen.tx, chosen.ty, chosen.anchor, bw, bh));
      }
      if (isNum(bx) && bx >= domMinX && bx <= domMaxX) {
        const xx = sx(bx);
        baseHtml += `<line x1="${xx}" y1="${pad.t}" x2="${xx}" y2="${H - pad.b}" stroke="var(--emerald)" stroke-opacity="0.24" stroke-dasharray="3 4" />`;
      }
    }

    const fp = frontierPool(visible);
    const mixedCohorts = new Set(fp.map(p => String(p.node.cohort || "").trim()).filter(Boolean)).size > 1;
    const mixedModes = LT.getNodeComparability
      ? new Set(fp.map(p => (LT.getNodeComparability(p.node) || {}).eval_mode).filter(m => m && m !== "unknown")).size > 1
      : false;
    const mixedScopes = LT.getNodeComparability
      ? new Set(fp.map(p => (LT.getNodeComparability(p.node) || {}).eval_scope).filter(s => s && s !== "unknown")).size > 1
      : false;
    const mixed = mixedCohorts || mixedModes || mixedScopes;
    let frontierHtml = "";
    if ((!mixed || ui.scatterParetoOnly) && frontier.length >= 2) {
      const poly = frontier.map(p => `${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(" ");
      frontierHtml = `<polyline points="${poly}" fill="none" stroke="var(--emerald)" stroke-opacity="0.65" stroke-width="1.6" stroke-dasharray="5 3" />`;
    }
    if (mixed) {
      const mixReasons = [
        mixedCohorts ? L("多口径", "mixed cohorts") : null,
        mixedModes ? L("模拟+实际混合", "simulated + real") : null,
        mixedScopes ? L("局部+整体混合", "local + overall") : null,
      ].filter(Boolean).join(" / ");
      const note = ui.scatterParetoOnly
        ? L(`跨条件前沿（${mixReasons}），仅供参考`, `Combined frontier (${mixReasons}), reference only`)
        : L(`${mixReasons}已隐藏帕累托连线 · 选单一可比口径显示`, `${mixReasons}: select a single comparable scope to draw Pareto frontier`);
      $("scatter-legend-items").insertAdjacentHTML("beforeend", `<span class="legend-item" style="color:var(--pill-p0-text)">⚠ ${esc(note)}</span>`);
    }

    const renderedPts = pts.map((p) => ({
      ...p, rawX: sx(p.x), rawY: sy(p.y), px: sx(p.x), py: sy(p.y),
    })).sort((a, b) => a.rawX - b.rawX || a.rawY - b.rawY || a.node.id.localeCompare(b.node.id));

    // Strictly preserve true (rawX, rawY) scientific coordinates: NEVER alter Y (prevents inverting
    // primary-metric rank). Only nudge X by <=2px when two points are literally coincident (<1.5px).
    const visited = new Array(renderedPts.length).fill(false);
    for (let i = 0; i < renderedPts.length; i++) {
      if (visited[i]) continue;
      const exactGroup = [renderedPts[i]];
      visited[i] = true;
      for (let j = i + 1; j < renderedPts.length; j++) {
        if (visited[j]) continue;
        if (Math.hypot(renderedPts[j].rawX - renderedPts[i].rawX, renderedPts[j].rawY - renderedPts[i].rawY) < 1.5) {
          exactGroup.push(renderedPts[j]);
          visited[j] = true;
        }
      }
      if (exactGroup.length > 1) {
        const half = (exactGroup.length - 1) / 2;
        exactGroup.forEach((pt, idx) => {
          pt.px = Math.max(pad.l + 4, Math.min(W - pad.r - 4, pt.rawX + (idx - half) * 2.2));
        });
      }
    }

    const overlapArea = (a, b, margin = 5) => {
      const ox = Math.min(a.right + margin, b.right + margin) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom + margin, b.bottom + margin) - Math.max(a.top, b.top);
      return (ox > 0 && oy > 0) ? (ox * oy) : 0;
    };
    const pointHitsBox = (pt, box, r = 9) => (
      pt.px + r > box.left && pt.px - r < box.right &&
      pt.py + r > box.top && pt.py - r < box.bottom
    );

    const pointsHtml = renderedPts.map((p) => {
      const cx = p.px, cy = p.py;
      const sm = NODE_STATUS_META[p.node.status] || NODE_STATUS_META.completed;
      const color = p.grave ? "#fb7185" : (p.node.is_baseline ? "#34d399" : sm.color);
      const lbl = p.node.id;
      const estW = estTextW(lbl, 7.2);
      const estH = 15;

      const candidates = [
        { lx: cx + 11, ly: cy + 3.5, anchor: "start",  pen: 0 },
        { lx: cx,      ly: cy - 13,  anchor: "middle", pen: 1 },
        { lx: cx,      ly: cy + 19,  anchor: "middle", pen: 1.5 },
        { lx: cx - 11, ly: cy + 3.5, anchor: "end",    pen: 2 },
      ];
      const dyOffsets = [0, -17, 19, -34, 36, -52, 54, -70, 72, 92, 112, 132, 152];
      const dxSpecs = [
        { dx: 13, anchor: "start" },
        { dx: -13, anchor: "end" },
        { dx: 0, anchor: "middle" },
        { dx: 36, anchor: "start" },
        { dx: -36, anchor: "end" },
        { dx: 72, anchor: "start" },
        { dx: -72, anchor: "end" },
        { dx: -116, anchor: "end" },
        { dx: 116, anchor: "start" },
      ];
      for (const dy of dyOffsets) {
        for (const sp of dxSpecs) {
          const lx = cx + sp.dx;
          const ly = cy + dy + 3.5;
          const dist = Math.hypot(sp.dx, dy);
          candidates.push({ lx, ly, anchor: sp.anchor, pen: 2.5 + dist * 0.14 });
        }
      }
      // Guaranteed fallback vertical rail along right/left edges so dense clusters always find a 0-overlap slot
      for (let ry = pad.t + 16; ry <= H - pad.b - 8; ry += 18) {
        const rxEnd = W - pad.r - 4;
        candidates.push({ lx: rxEnd, ly: ry, anchor: "end", pen: 8 + Math.hypot(rxEnd - cx, ry - cy) * 0.15 });
        const rxMid = Math.max(pad.l + estW + 6, Math.min(W - pad.r - 4, cx - 12));
        candidates.push({ lx: rxMid, ly: ry, anchor: "end", pen: 6 + Math.hypot(rxMid - cx, ry - cy) * 0.15 });
        const lxStart = pad.l + 6;
        candidates.push({ lx: lxStart, ly: ry, anchor: "start", pen: 10 + Math.hypot(lxStart - cx, ry - cy) * 0.15 });
      }

      let best = candidates[0], bestScore = Infinity;
      for (const cand of candidates) {
        const box = boxFromLabel(cand.lx, cand.ly, cand.anchor, estW, estH);
        let score = cand.pen;
        if (box.left < pad.l + 2 || box.right > W - pad.r - 2 || box.top < pad.t + 2 || box.bottom > H - pad.b - 2) {
          score += 50000;
        }
        for (const prev of placedBoxes) {
          const area = overlapArea(box, prev, 5);
          if (area > 0) score += 8000 + area * 12;
        }
        for (const other of renderedPts) {
          if (pointHitsBox(other, box, other.node.id === p.node.id ? 7 : 10)) score += 600;
        }
        if (score < bestScore) { bestScore = score; best = cand; }
      }
      placedBoxes.push(boxFromLabel(best.lx, best.ly, best.anchor, estW, estH));

      const dist = Math.hypot(best.lx - cx, best.ly - cy);
      const leaderEndX = best.anchor === "start" ? best.lx - 3 : (best.anchor === "end" ? best.lx + 3 : best.lx);
      const leader = dist > 14
        ? `<line x1="${cx.toFixed(1)}" y1="${cy.toFixed(1)}" x2="${leaderEndX.toFixed(1)}" y2="${(best.ly - 3.5).toFixed(1)}" stroke="rgba(148,163,184,0.52)" stroke-width="1" stroke-dasharray="2.5 2" />` : "";

      let marker = "";
      if (p.grave) {
        marker = `
          <line x1="${(cx - 4.5).toFixed(1)}" y1="${(cy - 4.5).toFixed(1)}" x2="${(cx + 4.5).toFixed(1)}" y2="${(cy + 4.5).toFixed(1)}" stroke="${color}" stroke-width="2" />
          <line x1="${(cx + 4.5).toFixed(1)}" y1="${(cy - 4.5).toFixed(1)}" x2="${(cx - 4.5).toFixed(1)}" y2="${(cy + 4.5).toFixed(1)}" stroke="${color}" stroke-width="2" />`;
      } else if (p.smoke) {
        marker = `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="5.5" fill="var(--scatter-stroke)" stroke="${color}" stroke-width="2" />`;
      } else {
        marker = `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${p.node.is_baseline ? 7.5 : 6.5}" fill="${color}" fill-opacity="0.88" stroke="var(--scatter-stroke)" stroke-width="1.6" />`;
      }

      const hlRing = p.node.highlighted
        ? `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${p.node.is_baseline ? 11.5 : 10.5}" fill="none" stroke="${HL_COLOR_META[hlColorOf(p.node.highlight_color)].stroke}" stroke-width="2" stroke-dasharray="3 2" />`
        : "";
      return `
        <g class="sc-pt" tabindex="0" role="button" aria-expanded="false" aria-label="${esc(plainName(p.node))}" data-node-id="${esc(p.node.id)}" style="cursor:pointer;">
          <circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="13" fill="transparent" />
          ${leader}
          ${hlRing}
          ${marker}
          <text x="${best.lx.toFixed(1)}" y="${best.ly.toFixed(1)}" text-anchor="${best.anchor}" fill="${p.grave ? "var(--rose)" : "var(--scatter-label)"}" font-size="10.5" font-weight="600" class="mono">${esc(p.node.highlighted ? `★${lbl}` : lbl)}</text>
        </g>
      `;
    }).join("");

    svg.innerHTML = gridHtml + baseHtml + frontierHtml + pointsHtml;

    const tip = $("scatter-tooltip");
    const nodeMap = getNodeMap();
    svg.querySelectorAll(".sc-pt").forEach((g) => {
      const id = g.dataset.nodeId;
      const n = nodeMap.get(id);
      function showTip(e) {
        if (!n || ui.scatterPickerOpen) return;
        dismissScatterTip();
        g.setAttribute("aria-expanded", "true");
        const pinned = ui.scatterPinnedIds.includes(id);
        const secLines = secs.map((s) => `${s.label}: ${fmtSecondaryVal(n, s)}`).join(" · ");
        tip.innerHTML = `
          <div style="font-weight:700;margin-bottom:4px;display:flex;align-items:center;gap:5px;flex-wrap:wrap;">${n.highlighted ? `<span class="pill hl-pill hl-${hlColorOf(n.highlight_color)}">★</span>` : ""}${esc(plainName(n))} <span class="code-tag">${esc(n.id)}</span> ${renderSignalPill(n, { compact: true })}</div>
          ${n.highlighted && n.highlight_note ? `<div style="margin-bottom:4px;font-size:10.5px;color:var(--pill-p0-text);">★ ${esc(n.highlight_note)}</div>` : ""}
          <div style="color:var(--text-2);" class="mono">
            ${esc(pm.label)}: <b style="color:var(--text)">${esc(fmtPrimaryLabel(n))}</b>
            ${secLines ? `<br/>${esc(secLines)}` : ""}
          </div>
          ${n.confidence_label ? `<div style="margin-top:4px;font-size:10.5px;color:var(--text-body);">${esc(n.confidence_label)}</div>` : ""}
          ${(() => {
            const nc = LT.getNodeComparability ? LT.getNodeComparability(n) : null;
            if (!nc) return "";
            const parts = [
              nc.cohort ? `${L("口径", "Cohort")}: ${nc.cohort}` : L("缺口径", "No cohort"),
              nc.eval_scope && nc.eval_scope !== "unknown" ? `${L("范围", "Scope")}: ${nc.eval_scope}` : "",
              nc.eval_mode && nc.eval_mode !== "unknown" ? `${L("环境", "Env")}: ${nc.eval_mode}` : "",
              nc.sample_size != null ? `n=${nc.sample_size}` : L("缺n", "No n"),
              nc.budget ? `${L("预算", "Budget")}: ${nc.budget}` : "",
            ].filter(Boolean);
            return `<div class="mono" style="margin-top:3px;font-size:10px;color:var(--text-3);">${esc(parts.join(" · "))}</div>`;
          })()}
          ${(isGraveNode(n) || (LT.isWithdrawnNode && LT.isWithdrawnNode(n))) && (n.withdrawal_reason || n.graveyard_reason) ? `<div style="margin-top:3px;font-size:10.5px;color:var(--pill-fail-text);">🪦 ${esc(n.withdrawal_reason || n.graveyard_reason)}</div>` : ""}
          <div class="picker-actions">
            <button type="button" class="btn btn-sm btn-ghost" data-scatter-tip-inspect>🔍 ${L("详情", "Inspect")}</button>
            <button type="button" class="btn btn-sm btn-ghost" data-scatter-tip-pin>🎯 ${pinned ? L("取消自选", "Unpin") : L("自选", "Pin")}</button>
            <button type="button" class="btn btn-sm btn-ghost" data-scatter-tip-hide>× ${L("隐藏", "Hide")}</button>
          </div>
        `;
        tip.classList.add("show");
        tip.querySelector("[data-scatter-tip-inspect]").onclick = () => { dismissScatterTip(); LT.openNodeDrawer(id); };
        tip.querySelector("[data-scatter-tip-pin]").onclick = () => {
          const hadFocus = tip.contains(document.activeElement);
          togglePin(id);
          if (hadFocus) ($("scatter-svg")?.querySelector(`.sc-pt[data-node-id="${CSS.escape(id)}"]`) || $("btn-scatter-picker"))?.focus({ preventScroll: true });
        };
        tip.querySelector("[data-scatter-tip-hide]").onclick = () => {
          const hadFocus = tip.contains(document.activeElement);
          if (!ui.scatterHiddenIds.includes(id)) ui.scatterHiddenIds.push(id);
          refreshFocus();
          if (hadFocus) ($("btn-scatter-restore-hidden") || $("btn-scatter-pareto-only"))?.focus({ preventScroll: true });
        };
        moveTooltip(e);
      }
      g.onmouseenter = showTip;
      g.onmouseleave = scheduleDismiss;
      g.onclick = e => {
        if (e.pointerType === "touch") showTip(e);
        else { dismissScatterTip(); LT.openNodeDrawer(id); }
      };
      g.onkeydown = e => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          showTip(e);
          tip.querySelector("button")?.focus();
        }
      };
    });
    function scheduleDismiss() {
      clearTimeout(tipTimer);
      tipTimer = setTimeout(() => {
        if (!tip.contains(document.activeElement)) dismissScatterTip();
      }, 180);
    }
    tip.onmouseenter = () => clearTimeout(tipTimer);
    tip.onmouseleave = scheduleDismiss;
    tip.onfocusout = scheduleDismiss;
  }

  function renderScorecard() {
    const secDef = activeSecondary();
    const meta = getMeta();
    const pm = meta.primary_metric;
    const secs = meta.secondary_metrics || [];
    const compKey = pm.completed_key || "completed";
    const totalKey = pm.denominator_key || "total";
    const nodeMap = getNodeMap();
    const cohortNodes = filterNodesByCohort(getNodes());
    pendingSlice = false;
    renderAblationSlice(cohortNodes, nodeMap);
    const cardHint = $("scorecard-hint");
    if (cardHint) {
      const hasItemDiff = cohortNodes.some((n) => n && n.item_results_path);
      cardHint.textContent = hasItemDiff
        ? L("勾选 2 行看参数差异与逐题修好 (+X) / 回退 (-Y) · 点击行看切片拆解", "Check 2 runs for parameter diff & per-item fixed (+X) / regressed (-Y) · click row for slices")
        : L("勾选 2 行做并排 Diff · 点击行看切片拆解与详情", "Check 2 runs to diff · click row for slices & details");
    }
    const base = resolveCohortBaseline(cohortNodes);
    const baseScore = primaryScore(base);

    const isEmptyPlaceholder = (n) => {
      if (primaryScore(n) !== null) return false;
      const st = String(n.status || "");
      if (st !== "paused" && st !== "planned" && st !== "queued") return false;
      const comp = n.metrics?.[compKey];
      return !isNum(comp) || comp <= 0;
    };

    const isExcluded = (n) => LT.isExcludedNode ? LT.isExcludedNode(n) : isGraveNode(n);
    const anyNodeHasN = getNodes().some((x) => {
      const xc = LT.getNodeComparability && LT.getNodeComparability(x);
      return xc && xc.sample_size != null;
    });
    const isMissingCoreProto = (n) => {
      const nc = LT.getNodeComparability ? LT.getNodeComparability(n) : null;
      if (!nc || !Array.isArray(nc.missing_fields)) return false;
      return nc.missing_fields.includes("cohort") || (nc.missing_fields.includes("sample_size") && anyNodeHasN);
    };
    const isRankableValid = (n) => {
      if (isExcluded(n) || isSmallSampleNode(n) || isPartialNode(n) || isEmptyPlaceholder(n) || isMissingCoreProto(n)) {
        return false;
      }
      if (base && n.id !== base.id && LT.checkPairComparability) {
        return LT.checkPairComparability(n, base).comparable;
      }
      return true;
    };
    const comparabilityTier = (n) => {
      if (isExcluded(n)) return 2;
      if (!isRankableValid(n)) return 1;
      return 0;
    };

    let list = cohortNodes.filter((n) => {
      if (ui.scFilter === "valid") return isRankableValid(n);
      if (ui.scFilter === "small") return !isExcluded(n);
      return true;
    });
    if (!list.length && ui.scFilter === "valid") {
      list = cohortNodes.filter((n) => !isExcluded(n) && !isEmptyPlaceholder(n));
    }

    const sortSec = secs.find((s) => s.key === ui.scSort);
    const allScores = list.map((n) => primaryScore(n)).filter(isNum);
    const maxScore = (pm.kind === "ratio" && pm.format === "percent") ? 100 : Math.max(1, ...allScores, baseScore || 0);

    const isAuxDomain = (n) => Boolean(n && typeof n.metric_kind === "string" && n.metric_kind.trim());

    list.sort((a, b) => {
      const ta = comparabilityTier(a), tb = comparabilityTier(b);
      if (ta !== tb) return ta - tb;
      if (ui.compareCohort === "all" && isAuxDomain(a) !== isAuxDomain(b)) {
        return isAuxDomain(a) ? 1 : -1;
      }
      if (sortSec) {
        const va = isNum(a.metrics?.[sortSec.key]) ? a.metrics[sortSec.key] : (sortSec.higher_is_better === false ? Infinity : -Infinity);
        const vb = isNum(b.metrics?.[sortSec.key]) ? b.metrics[sortSec.key] : (sortSec.higher_is_better === false ? Infinity : -Infinity);
        return sortSec.higher_is_better === false ? (va - vb) : (vb - va);
      }
      const ra = primaryScore(a), rb = primaryScore(b);
      if (ra === null && rb === null) return 0;
      if (ra === null) return 1;
      if (rb === null) return -1;
      return pm.higher_is_better === false ? (ra - rb) : (rb - ra);
    });

    const tbody = $("scorecard-body");
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--text-3);padding:26px;">${L("当前筛选下暂无实验记录", "No runs match this filter")}</td></tr>`;
      return;
    }

    const renderSingleRow = (n, isSeedChild = false) => {
      const sm = NODE_STATUS_META[n.status] || NODE_STATUS_META.paused;
      const m = n.metrics || {};
      const denom = effectiveDenom(n);
      const score = primaryScore(n);
      const grave = isExcluded(n);
      const small = isSmallSampleNode(n);
      const partial = isPartialNode(n);
      const badge = getOutcomeBadge(n);
      const nc = LT.getNodeComparability ? LT.getNodeComparability(n) : null;

      let refNode = null;
      if (n.control_id && nodeMap.has(n.control_id) && n.control_id !== n.id) {
        refNode = nodeMap.get(n.control_id);
      } else if (base && n.id !== base.id) {
        refNode = base;
      }
      const refScore = primaryScore(refNode);
      const pairCmp = (refNode && LT.checkPairComparability) ? LT.checkPairComparability(n, refNode) : { comparable: true, blockers: [], cautions: [] };

      const hasExplicitCtrl = Boolean(n.control_id && refNode && refNode.id === n.control_id);
      let deltaStr = "";
      if (score !== null && refNode && refScore !== null && !grave && (!small || hasExplicitCtrl) && !partial) {
        if (pairCmp.comparable) {
          const d = score - refScore;
          const good = pm.higher_is_better === false ? (d < 0) : (d > 0);
          const cls = Math.abs(d) < 1e-6 ? "zero" : (good ? "pos" : "neg");
          const ctrlShort = (refNode && (refNode.short_label || refNode.name)) ? plainName(refNode) : n.control_id;
          const refTag = (n.control_id && (!base || n.control_id !== base.id))
            ? `<span class="sc-delta-ref" title="${L("对照基准：", "vs ")}${esc(n.control_id)}">vs ${esc(ctrlShort.length > 16 ? n.control_id : ctrlShort)}</span>` : "";
          deltaStr = `<span class="sc-delta-wrap"><span class="metric-delta mono ${cls}">${esc(fmtPrimaryDelta(d, pm))}</span>${refTag}</span>`;
        } else {
          const reasonTip = (pairCmp.blockers || []).join("; ");
          deltaStr = `<span class="sc-incomp-pill" title="${esc(reasonTip)}">⛔ ${L("不可直接比", "Incomp.")}</span>`;
        }
      } else if (partial) {
        const progTxt = (denom && isNum(m[totalKey]) && denom < m[totalKey])
          ? `${denom}/${m[totalKey]}`
          : (nc && nc.sample_size != null ? `n=${nc.sample_size}` : "");
        deltaStr = `<span class="sc-incomp-pill" title="${L("运行中/部分样本，暂不可与全量样本判胜负", "In-flight / partial run; cannot declare win/loss yet")}">⏳ ${L("进行中·不可判", "In-flight")}${progTxt ? ` (${esc(progTxt)})` : ""}</span>`;
      } else if (score !== null && !n.is_baseline && !grave && !refNode) {
        deltaStr = `<span class="sc-incomp-pill is-muted" title="${L("未指定参照基线或配对对照，不直接判胜负", "No baseline or paired control declared")}">${L("无参照", "No ref")}</span>`;
      }

      const barColor = grave ? "rgba(251,113,133,0.65)" : (n.is_baseline ? "var(--emerald)" : sm.color);
      const pct = score !== null ? Math.min(100, Math.max(0, (score / maxScore) * 100)) : 0;
      const sameCohortAsBase = !n.cohort || !base || !base.cohort || n.cohort === base.cohort;
      const tickScore = refScore !== null ? refScore : (sameCohortAsBase ? baseScore : null);
      const basePct = tickScore !== null ? Math.min(100, Math.max(0, (tickScore / maxScore) * 100)) : null;

      const scoreMain = fmtPrimaryShort(n);
      const scoreSub = (pm.kind === "ratio" && pm.format === "percent" && score !== null) ? `${score.toFixed(1)}%` : "";

      const barHtml = score !== null
        ? `
          <div class="sc-bar-wrap">
            <div class="sc-bar-top mono">
              <span><b>${esc(scoreMain)}</b> ${scoreSub ? `<span style="color:var(--text-2);font-size:11px;">${esc(scoreSub)}</span>` : ""}</span>
              ${deltaStr}
            </div>
            <div class="sc-track">
              <div class="sc-fill" style="width:${pct.toFixed(1)}%;background:${barColor};"></div>
              ${basePct !== null ? `<div class="sc-base-tick" style="left:${basePct.toFixed(1)}%;" title="${esc(refNode ? `vs ${refNode.id}` : meta.baseline_label)} ${tickScore.toFixed(2)}"></div>` : ""}
            </div>
          </div>`
        : `<span style="color:var(--text-3);font-size:11.5px;">${esc(nodeStatusLabel(n.status || "paused"))}${isNum(m[compKey]) && isNum(m[totalKey]) ? ` (${m[compKey]}/${m[totalKey]})` : ""}</span>`;

      const secSummary = secs.slice(0, 2).map((s) => fmtSecondaryVal(n, s)).join(" · ") || "—";

      const badges = [];
      if (isAuxDomain(n)) {
        badges.push(`<span class="pill pill-planned" title="${L("非主解题榜口径", "Auxiliary pipeline metric")}">🏷️ ${esc(n.metric_kind)}</span>`);
      }
      const snrHtml = renderSignalPill(n);
      if (snrHtml) badges.push(snrHtml);
      badges.push(`<span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>`);
      if (nc && !grave) {
        if (LT.fmtScopeChip && nc.eval_scope && nc.eval_scope !== "unknown") badges.push(LT.fmtScopeChip(nc.eval_scope));
        if (LT.fmtModeChip && nc.eval_mode && nc.eval_mode !== "unknown") badges.push(LT.fmtModeChip(nc.eval_mode));
        if (nc.sample_size != null && !snrHtml.includes("n=")) {
          badges.push(`<span class="comp-chip mono">n=${esc(nc.sample_size)}</span>`);
        } else if (nc.has_score && nc.sample_size == null) {
          badges.push(`<span class="comp-chip is-missing">${L("缺样本量", "No n")}</span>`);
        }
        if (nc.budget) {
          badges.push(`<span class="comp-chip mono" title="${L("预算约束", "Budget")}">${L("预算", "Budget")}: ${esc(String(nc.budget).slice(0, 22))}</span>`);
        }
      }
      if (n.seed !== undefined && n.seed !== null && n.seed !== "") {
        badges.push(`<span class="pill pill-muted mono">seed=${esc(n.seed)}</span>`);
      }
      const nodeCaveats = activeCaveats(n);
      const confLabel = n.confidence_label || "";
      if (!grave && confLabel && confLabel !== badge.text) {
        badges.push(`<span class="pill pill-muted">${esc(confLabel)}</span>`);
      }
      if (!grave && nodeCaveats.length && !confLabel.includes("口径注意") && !confLabel.includes("Caveat")) {
        badges.push(`<span class="pill pill-queued" title="${esc(nodeCaveats.join("; "))}">⚠️ ${L("口径注意", "Caveat")}</span>`);
      }

      const isHlNode = Boolean(n.highlighted);
      const nHlColor = hlColorOf(n.highlight_color);
      const isDiffChecked = (ui.diffIds || []).includes(n.id);
      return `
        <tr class="sc-row ${isSeedChild ? "sc-seed-child" : ""} ${grave ? "is-grave" : ""} ${isHlNode ? `is-highlighted hl-${nHlColor}` : ""} ${ui.selectedNodeId === n.id ? "is-selected" : ""}" data-node-id="${esc(n.id)}">
          <td class="sc-diff-col">
            <input type="checkbox" class="sc-diff-cb" data-diff-node="${esc(n.id)}" ${isDiffChecked ? "checked" : ""} aria-label="Diff ${esc(n.id)}" />
          </td>
          <td>
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="dot ${sm.dot}"></span>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                ${isHlNode ? `<span class="pill hl-pill hl-${nHlColor}" title="${esc(n.highlight_note || L("重点高亮节点", "Highlighted node"))}">★</span>` : ""}
                <span style="font-weight:600;${grave ? "text-decoration:line-through;" : ""}">${esc(plainName(n))}</span>
                <span class="code-tag">${esc(n.id)}</span>
                ${secDef && (!grave || ui.scatterShowGrave) && primaryScore(n) !== null && isNum(n.metrics?.[secDef.key]) ? `<button type="button" class="sc-pin-btn" data-pin-node="${esc(n.id)}">🎯</button>` : ""}
                ${n.is_baseline ? `<span title="${esc(meta.baseline_label)}">👑</span>` : ""}
                ${n.priority === "P0" && !grave ? `<span class="pill pill-p0">P0</span>` : ""}
                ${ui.compareCohorts.length !== 1 && n.cohort ? `<span class="cohort-tag">${esc(n.cohort)}</span>` : ""}
              </div>
            </div>
          </td>
          <td>${barHtml}</td>
          <td class="mono" style="color:var(--text-2);white-space:nowrap;">${esc(secSummary)}</td>
          <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${badges.join("")}</div></td>
        </tr>
      `;
    };

    if (ui.scGroupSeeds) {
      const groupBuckets = new Map();
      const ungrouped = [];
      for (const n of list) {
        if (n.group && !isGraveNode(n)) {
          if (!groupBuckets.has(n.group)) groupBuckets.set(n.group, []);
          groupBuckets.get(n.group).push(n);
        } else {
          ungrouped.push(n);
        }
      }
      const rowsHtml = [];
      for (const [grpName, grpNodes] of groupBuckets.entries()) {
        if (grpNodes.length < 2) {
          rowsHtml.push(renderSingleRow(grpNodes[0], false));
          continue;
        }
        const vals = grpNodes.map((x) => primaryScore(x)).filter(isNum);
        const mean = vals.length ? (vals.reduce((s, v) => s + v, 0) / vals.length) : null;
        const std = vals.length >= 2
          ? Math.sqrt(vals.reduce((s, v) => s + Math.pow(v - mean, 2), 0) / (vals.length - 1))
          : 0;
        const dec = pm.format === "percent" ? 1 : 3;
        const unit = pm.format === "percent" ? "%" : (pm.unit || "");
        const meanStr = mean !== null ? `${mean.toFixed(dec)} ± ${std.toFixed(dec)}${unit} (n=${vals.length})` : "—";
        const expanded = ui.expandedSeedGroups.has(grpName);
        const pct = mean !== null ? Math.min(100, Math.max(0, (mean / maxScore) * 100)) : 0;
        rowsHtml.push(`
          <tr class="sc-group-row" data-seed-group="${esc(grpName)}">
            <td class="sc-diff-col">${expanded ? "▾" : "▸"}</td>
            <td>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="pill pill-planned mono">group</span>
                <span>${esc(grpName)}</span>
                <span class="pill pill-muted mono">${grpNodes.length} seeds</span>
              </div>
            </td>
            <td>
              <div class="sc-bar-wrap">
                <div class="sc-bar-top mono"><b>${esc(meanStr)}</b></div>
                <div class="sc-track"><div class="sc-fill" style="width:${pct.toFixed(1)}%;background:var(--indigo);"></div></div>
              </div>
            </td>
            <td class="mono" style="color:var(--text-3);">${L("点击展开各 seed", "Click to expand")}</td>
            <td><span class="pill pill-done">${L("多种子均值±标准差", "Multi-seed mean±std")}</span></td>
          </tr>
        `);
        if (expanded) {
          for (const sn of grpNodes) rowsHtml.push(renderSingleRow(sn, true));
        }
      }
      for (const n of ungrouped) rowsHtml.push(renderSingleRow(n, false));
      tbody.innerHTML = rowsHtml.join("");
    } else {
      const hasTier0 = list.some((n) => comparabilityTier(n) === 0);
      const renderedRows = [];
      let prevTier = -1;
      for (const n of list) {
        const t = comparabilityTier(n);
        if (hasTier0 && t !== prevTier) {
          if (t === 1) {
            renderedRows.push(`<tr class="sc-tier-divider"><td colspan="5" style="font-size:11px;color:var(--pill-queue-text);background:var(--amber-bg);padding:6px 10px;font-weight:600;">⚠️ ${L("以下为进行中 / 跨口径 / 局部或缺失口径记录 — 仅展示事实，不与上方同口径有效结果混排优胜", "In-flight, cross-protocol, local, or missing-metadata runs — facts only, not ranked against comparable full runs above")}</td></tr>`);
          } else if (t === 2) {
            renderedRows.push(`<tr class="sc-tier-divider"><td colspan="5" style="font-size:11px;color:var(--pill-fail-text);background:var(--rose-bg);padding:6px 10px;font-weight:600;">🪦 ${L("以下为已作废 / 已撤回记录 — 严禁引用或判胜负", "Invalidated / Withdrawn runs — excluded from comparisons")}</td></tr>`);
          }
        }
        prevTier = t;
        renderedRows.push(renderSingleRow(n, false));
      }
      tbody.innerHTML = renderedRows.join("");
    }

    tbody.querySelectorAll(".sc-pin-btn").forEach(btn => {
      updatePinButton(btn);
      btn.onclick = e => { e.stopPropagation(); togglePin(btn.dataset.pinNode); };
    });
    tbody.querySelectorAll(".sc-diff-cb").forEach((cb) => {
      cb.addEventListener("click", (e) => e.stopPropagation());
      cb.addEventListener("change", () => {
        const nid = cb.dataset.diffNode;
        if (cb.checked) {
          const next = (ui.diffIds || []).filter((x) => x !== nid);
          next.push(nid);
          ui.diffIds = next.slice(-2);
        } else {
          ui.diffIds = (ui.diffIds || []).filter((x) => x !== nid);
        }
        renderCompareDiffPanel();
        renderScorecard();
        if (ui.diffIds.length === 2) {
          const diffEl = $("compare-diff-panel") || $("compare-diff-slot");
          if (diffEl && typeof diffEl.scrollIntoView === "function") {
            diffEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
          }
        }
      });
    });
    tbody.querySelectorAll(".sc-group-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        const g = tr.dataset.seedGroup;
        if (ui.expandedSeedGroups.has(g)) ui.expandedSeedGroups.delete(g);
        else ui.expandedSeedGroups.add(g);
        renderScorecard();
      });
    });
    tbody.querySelectorAll(".sc-row").forEach((tr) => {
      tr.addEventListener("click", () => LT.openNodeDrawer(tr.dataset.nodeId));
    });
    applyTextHighlights($("view-compare"), { tab: "compare", scope_kind: "tab", scope_id: "" });
  }

  Object.assign(LT, {
    getCohortEntries, resolveSmartDefaultCohort, ensureCohortSelection, hasActiveScatterPins, closeScatterPicker, dismissScatterTip,
    filterNodesByCohort,
    resolveCohortBaseline,
    renderComparisonGuide,
    renderCompareMatrices,
    renderCohortBar,
    renderCompareWarnings,
    renderCompareViewBar,
    renderCompareControls,
    renderCompareDiffPanel,
    renderScatter,
    moveTooltip,
    renderScorecard,
  });
})(window.LT);
