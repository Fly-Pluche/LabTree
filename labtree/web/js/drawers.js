/* LabTree Web UI Module: js/drawers.js */
((LT) => {
  "use strict";

  const { $, BRANCH_STATUS_META, L, activeCaveats, annotateGlossaryTerms, applyTextHighlights, axisLabelById, beliefStatusBadge, branchMatchesFilter, branchStatusLabel, buildContextCopyText, classifyDeltaTone, collectBranchDescendants, computeMomentumChain, computeStepPlanVerdict, copyText, esc, findingToText, fmtClock, fmtPrimaryDelta, fmtPrimaryLabel, fmtPrimaryShort, fmtRelative, fmtSecondaryVal, fmtVerifiedTime, formatBranchChanges, formatBranchRationale, formatConfigDiff, getAllPreflightWarnings, getBaselineNode, getBeliefs, getBranchBeliefs, getBranchExecutionNotes, getBranchFindings, getBranchMap, getBranchPreflightWarnings, getBranchPurpose, getBranchTakeaway, getBranches, getEvents, getExplorationAxes, getHygieneItems, getMeta, getNodeMap, getNodes, getOutcomeBadge, getOverview, getRev, getSessionMap, getSessions, getStages, hlColorOf, isGraveNode, isNum, isPartialNode, isSmallSampleNode, nodeStatusLabel, normBranchStatus, parseFindingLineInput, plainName, primaryMetricKey, primaryScore, renderComparisonTable, renderEntityHighlightBar, renderFindingsList, renderProtocolGrid, renderSignalPill, renderStepPlanGatesHtml, resolveNodeSignal, showToast, stripLeadingLabel, toggleBranchHighlight, toggleNodeHighlight, ui, wireEntityHighlightBar } = LT;

  let nodePairedDiffSeq = 0;

  function renderBranchDynamicsSection(b) {
    if (!Array.isArray(b.dynamics) || !b.dynamics.length) return "";
    return `
      <div class="d-section" data-toc-label="${L("步级演化", "Dynamics")}">
        <div class="d-sec-title">${LT.ico("trend")} ${L("训练与验证步级演化", "Training & Stage Dynamics")}</div>
        ${b.dynamics.map((dyn) => {
          const values = Array.isArray(dyn.spark_values) ? dyn.spark_values : [];
          const labels = Array.isArray(dyn.spark_labels) ? dyn.spark_labels : [];
          const series = values.map((v, i) => ({v, i, label: labels[i] ?? `#${i}`})).filter(p => isNum(p.v));
          let sparkHtml = "";
          if (series.length >= 2) {
            const W = 420, H = 88, pad = 8;
            const min = Math.min(...series.map(p => p.v)), max = Math.max(...series.map(p => p.v));
            const pts = series.map(({v, i, label}) => ({
              x: pad + (W - 2 * pad) * i / (values.length - 1),
              y: min === max ? 40 : 23 + 35 * (max - v) / (max - min),
              value: `${v}${dyn.spark_unit || ""}`, label, i,
            }));
            const path = pts.map((p, i) => `${pts[i-1]?.i === p.i - 1 ? "L" : "M"}${p.x} ${p.y}`).join(" ");
            const unitWidth = text => Array.from(String(text)).reduce((w,c) => w + (c.charCodeAt(0) > 127 ? 13 : 8), 0);
            let lastRight = -Infinity;
            const last = pts.at(-1);
            const lastWidth = Math.min(180, Math.max(unitWidth(last.value), unitWidth(last.label)));
            sparkHtml = `
              <svg class="dyn-spark-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(pts.map(p => p.label + ' ' + p.value).join(', '))}">
                <path d="M8 60H412 M8 40H412 M8 20H412" stroke="var(--border)" fill="none" />
                <path d="${path}" fill="none" stroke="var(--sky)" stroke-width="2" />
                ${pts.map((p, index) => {
                  const width = Math.max(unitWidth(p.value), unitWidth(p.label));
                  const anchor = index === 0 ? "start" : p === last ? "end" : "middle";
                  const left = index === 0 ? p.x : p === last ? p.x - width : p.x - width/2;
                  const show = width <= 180 && left >= lastRight + 10 && (p === last || left + width < last.x - lastWidth - 10);
                  if (show) lastRight = left + width;
                  return `<circle cx="${p.x}" cy="${p.y}" r="3" fill="var(--sky)"><title>${esc(p.label)} · ${esc(p.value)}</title></circle>
                    ${show ? `<text x="${p.x}" y="${p.y-9}" text-anchor="${anchor}" fill="var(--text-strong)">${esc(p.value)}</text>
                      <text x="${p.x}" y="81" text-anchor="${anchor}" fill="var(--text-2)">${esc(p.label)}</text>` : ""}`;
                }).join("")}
              </svg>`;
          }
          return `
            <div class="dyn-card">
              <div class="dyn-head">
                <span style="font-size:12px;font-weight:650;color:var(--text);">${esc(dyn.title || L("步级演化", "Step Dynamics"))}</span>
                ${dyn.subtitle ? `<span style="font-size:10.5px;color:var(--text-3);">${esc(dyn.subtitle)}</span>` : ""}
              </div>
              ${sparkHtml}
              ${renderComparisonTable(dyn, { compact: false, hideTitle: true })}
            </div>`;
        }).join("")}
      </div>`;
  }

  function renderBranchCasesSection(b) {
    if (!Array.isArray(b.case_studies) || !b.case_studies.length) return "";
    return `
      <div class="d-section" data-toc-label="${L("典型案例", "Cases")}">
        <div class="d-sec-title">${LT.ico("search")} ${L("典型案例归因与一手原始证据", "Representative Cases & Firsthand Evidence")}</div>
        <div class="case-list">
          ${b.case_studies.map((cs) => `
            <div class="case-card">
              <div class="case-head">
                <span class="case-id">${esc(cs.id || cs.title || "")}</span>
                ${cs.tag ? `<span class="pill ${cs.tone === "pos" ? "pill-done" : (cs.tone === "neg" ? "pill-failed" : "pill-queued")}">${esc(cs.tag)}</span>` : ""}
              </div>
              ${cs.summary ? `<div class="case-summary">${esc(cs.summary)}</div>` : ""}
              ${cs.takeaway ? `<div class="case-takeaway"><b>${L("工程启示：", "Takeaway: ")}</b>${esc(cs.takeaway)}</div>` : ""}
              ${cs.evidence_code ? `
                <details class="case-evidence-fold">
                  <summary class="case-evidence-sum">
                    <span>${LT.ico("file-text")} ${esc(cs.evidence_title || L("查看一手原始证据（Diff / 日志切片）", "View Firsthand Raw Evidence"))}</span>
                    ${LT.ico("chevron-right","drawer-chevron")}
                  </summary>
                  <pre class="case-evidence-pre mono">${esc(cs.evidence_code)}</pre>
                  ${cs.evidence_note ? `<div class="case-evidence-note">${esc(cs.evidence_note)}</div>` : ""}
                </details>
              ` : ""}
            </div>
          `).join("")}
        </div>
      </div>`;
  }

  function renderNodeStatsGrid(n) {
    if (!n.stats || typeof n.stats !== "object" || !Object.keys(n.stats).length) return "";
    return `
      <div class="stat-grid">
        ${Object.entries(n.stats).map(([k, v]) => `
          <div class="stat-tile">
            <span class="stat-k">${esc(k)}</span>
            <span class="stat-v mono">${esc(v)}</span>
          </div>
        `).join("")}
      </div>`;
  }

  function renderNodeBreakdownsSection(n) {
    if (!Array.isArray(n.breakdowns) || !n.breakdowns.length) return "";
    return `
      <div class="d-section" data-toc-label="${L("切片拆解", "Slices")}">
        <div class="d-sec-title">${LT.ico("chart")} ${L("分榜单 / 分语言 / 切片拆解", "Per-Suite & Slice Breakdown")}</div>
        ${n.breakdowns.map((grp) => {
          const rows = Array.isArray(grp.rows) ? grp.rows : [];
          if (!rows.length) return "";
          return `
            <div class="bd-group">
              ${grp.title ? `<div class="bd-title">${esc(grp.title)}</div>` : ""}
              ${rows.map((r) => {
                const pct = typeof r.pct === "number" ? Math.max(0, Math.min(100, r.pct)) : null;
                const basePct = typeof r.baseline_pct === "number" ? Math.max(0, Math.min(100, r.baseline_pct)) : null;
                const tone = classifyDeltaTone(r.delta, r.tone);
                return `
                  <div class="bd-row">
                    <div class="bd-top">
                      <span class="bd-label">${esc(r.label || "")}</span>
                      <span class="bd-nums mono">
                        <b>${esc(r.value || "")}</b>
                        ${r.delta ? `<span class="cmp-delta ${tone}">${esc(r.delta)}</span>` : ""}
                      </span>
                    </div>
                    ${r.detail ? `<div class="bd-detail mono">${esc(r.detail)}</div>` : ""}
                    ${pct !== null ? `
                      <div class="bd-track">
                        <div class="bd-fill ${tone === "pos" ? "pos" : (tone === "neg" ? "neg" : "")}" style="width:${pct.toFixed(1)}%;"></div>
                        ${basePct !== null ? `<div class="bd-base-tick" style="left:${basePct.toFixed(1)}%;" title="${L("基线", "Baseline")} ${basePct.toFixed(1)}%"></div>` : ""}
                      </div>` : ""}
                  </div>`;
              }).join("")}
            </div>`;
        }).join("")}
      </div>`;
  }

  function renderNodeFailureModesSection(n) {
    if (!Array.isArray(n.failure_modes) || !n.failure_modes.length) return "";
    return `
      <div class="d-section" data-toc-label="${L("失败模式", "Failures")}">
        <div class="d-sec-title">${LT.ico("search")} ${L("典型失败模式与误差诊断", "Failure Modes & Diagnostics")}</div>
        <div class="fm-list">
          ${n.failure_modes.map((fm) => {
            if (typeof fm === "string") return `<div class="fm-item">${esc(fm)}</div>`;
            return `<div class="fm-item"><b>${esc(fm.label || "")}</b>${fm.count ? ` <span class="mono">(${esc(fm.count)})</span>` : ""}${fm.detail ? `${L("：", ": ")}${esc(fm.detail)}` : ""}</div>`;
          }).join("")}
        </div>
      </div>`;
  }

  function resolveNodePairedRef(n, nodeMap) {
    if (n.control_id && nodeMap.has(n.control_id) && n.control_id !== n.id) {
      return { node: nodeMap.get(n.control_id), isControl: true };
    }
    const base = getBaselineNode();
    if (base && base.id !== n.id) return { node: base, isControl: false };
    return null;
  }

  function renderPairedControlRow(n, refInfo, pm) {
    if (!refInfo || !refInfo.node) return "";
    const ctrl = refInfo.node;
    const sc = primaryScore(n);
    const cs = primaryScore(ctrl);
    const pairCmp = LT.checkPairComparability ? LT.checkPairComparability(n, ctrl) : { comparable: true, blockers: [] };
    const changed = n.fact_mutated || ctrl.fact_mutated;
    const caution = changed || [n, ctrl].some(node => isSmallSampleNode(node) || LT.getNodeComparability(node)?.is_small_sample);
    let diffBadge = "";
    if (sc !== null && cs !== null) {
      if (!pairCmp.comparable) {
        diffBadge = `<span class="sc-incomp-pill" title="${esc((pairCmp.blockers || []).join("; "))}">${LT.ico("ban")} ${L("不可直接判胜负", "Incomparable")}</span>`;
      } else {
        const d = sc - cs;
        const tone = Math.abs(d) < 1e-6 ? "zero" : ((pm.higher_is_better === false ? d < 0 : d > 0) ? "pos" : "neg");
        diffBadge = `<span class="cmp-delta ${caution ? "zero" : tone} mono">${esc(fmtPrimaryDelta(d, pm, { decimals: 2 }))}${caution ? " *" : ""}</span>`;
      }
    }
    const prefix = refInfo.isControl ? L("配对对照基线：", "Paired Control: ") : L("相对项目基线：", "vs Project Baseline: ");
    return `<div class="drawer-pair">
      <span>${prefix}</span>
      <button type="button" class="parent-link-chip" data-jump-parent="${esc(ctrl.id)}">${esc(plainName(ctrl))} (${esc(ctrl.id)}: ${esc(fmtPrimaryShort(ctrl))})</button>
      ${diffBadge}
      ${diffBadge && pairCmp.comparable && caution ?
        `<small>${changed ? L("* 封存后有改动，仅显示记录差值", "* Modified after sealing. Recorded difference only.") : L("* 小样本，仅供参考", "* Small sample. Directional only.")}</small>` : ""}
    </div>`;
  }

  function loadNodePairedDiff(slotId, refNode, targetNode) {
    const reqSeq = ++nodePairedDiffSeq;
    if (ui.staticMode || !refNode || !targetNode || refNode.id === targetNode.id) return;
    if (!refNode.item_results_path || !targetNode.item_results_path) return;
    const epoch = ui.projectEpoch;
    const targetId = targetNode.id;
    fetch(LT.apiUrl(`/api/diff/paired?a=${encodeURIComponent(refNode.id)}&b=${encodeURIComponent(targetId)}`), { cache: "no-store" })
      .then((r) => r.json())
      .then((pd) => {
        if (reqSeq !== nodePairedDiffSeq || epoch !== ui.projectEpoch || ui.drawerMode !== "node" || ui.selectedNodeId !== targetId) return;
        const slot = $(slotId);
        if (!slot) return;
        if (!pd || !pd.ok) {
          slot.innerHTML = `<span style="color:var(--pill-fail-text);font-size:12px;">${LT.ico("alert")} ${esc((pd && pd.error) || L("逐题净变化加载失败", "Failed to load paired item diff"))}</span>`;
          return;
        }
        const testLbl = pd.test_kind === "mcnemar_exact" ? "McNemar exact" : (pd.test_kind === "mcnemar_chi2_cc" ? "McNemar χ²-cc" : "");
        const pTxt = isNum(pd.p_value) ? `${testLbl} p=${pd.p_value < 0.001 ? pd.p_value.toExponential(2) : pd.p_value.toFixed(4)}` : "";
        const deltaTxt = isNum(pd.delta) ? `${pd.delta >= 0 ? "+" : ""}${(pd.delta * 100).toFixed(2)} pp` : "";
        slot.innerHTML = `
          <div class="paired-diff-head">
            <b>${LT.ico("flask")} ${L(`逐题净变化（相对 ${esc(plainName(refNode))}）`, `Per-Item Net Diff (vs ${esc(plainName(refNode))})`)}</b>
            <span class="pill pill-muted mono">n=${esc(pd.shared_items)}</span>
            ${pd.comparability_blocked ? `<span class="pill pill-failed">${LT.ico("ban")} ${L("不可比·禁判胜", "Incomparable")}</span>` : (deltaTxt ? `<span class="pill ${pd.delta > 0 ? "pill-done" : (pd.delta < 0 ? "pill-failed" : "pill-muted")} mono">${esc(deltaTxt)}</span>` : "")}
            ${pTxt ? `<span class="pill pill-muted mono">${esc(pTxt)}</span>` : ""}
            ${pd.file_drifted ? `<span class="pill pill-queued">${LT.ico("alert")} ${L("结果文件已漂移", "File Drifted")}</span>` : ""}
          </div>
          <div class="paired-diff-stats mono">
            <span class="pd-fixed">${LT.ico("check")} ${L("新修好", "Fixed")}: +${esc(pd.b_only_pass)}</span>
            <span class="pd-reg">${LT.ico("close")} ${L("新回退", "Regressed")}: -${esc(pd.a_only_pass)}</span>
            <span>${L("均通过", "Both Pass")}: ${esc(pd.both_pass)}</span>
            <span>${L("均失败", "Both Fail")}: ${esc(pd.both_fail)}</span>
          </div>
          ${(Array.isArray(pd.fixed_ids) && pd.fixed_ids.length) ? `<div class="paired-id-row"><b>+${L("修好样本", "Fixed")}:</b> ${pd.fixed_ids.slice(0, 8).map((x) => `<span class="code-tag">${esc(x)}</span>`).join(" ")}</div>` : ""}
          ${(Array.isArray(pd.regressed_ids) && pd.regressed_ids.length) ? `<div class="paired-id-row"><b>-${L("回退样本", "Regressed")}:</b> ${pd.regressed_ids.slice(0, 8).map((x) => `<span class="code-tag">${esc(x)}</span>`).join(" ")}</div>` : ""}
        `;
      })
      .catch(() => {
        if (reqSeq !== nodePairedDiffSeq || epoch !== ui.projectEpoch || ui.drawerMode !== "node" || ui.selectedNodeId !== targetId) return;
        const slot = $(slotId);
        if (slot) slot.innerHTML = `<span style="color:var(--pill-fail-text);font-size:12px;">${LT.ico("alert")} ${L("逐题净变化请求失败", "Paired item diff request failed")}</span>`;
      });
  }

  // Adapt labels inserted by shared handoff and highlight renderers here only.
  // Never scan experiment text, code samples, or the ablation symbols.
  function syncDrawerIcons() {
    const labels = {
      ".pill-reconcile, .rc-section .ho-missing-tag, .rc-section .ov-callout b": "alert",
      ".rc-section .d-sec-title": "compass",
      ".rc-section .rc-root-note, .rc-section .rc-branch-link": "git-branch",
      ".rc-section .ev-jump-chip": "flag",
      ".rc-section .rc-step-v > b": "info",
      ".rc-section [data-ho-copy-val]": "copy",
      ".hl-inline-bar .hl-pill": "star",
    };
    for (const [selector, icon] of Object.entries(labels)) {
      $("drawer").querySelectorAll(selector).forEach(el => {
        const node = el.firstChild;
        if (node?.nodeType !== Node.TEXT_NODE || !/^[\p{Extended_Pictographic}★]/u.test(node.data)) return;
        node.data = node.data.replace(/^[\p{Extended_Pictographic}★]\uFE0F?/u, "");
        el.insertAdjacentHTML("afterbegin", LT.ico(icon));
      });
    }
  }

  function buildDrawerToc(drawerEl) {
    if (!drawerEl) return;
    drawerEl.onscroll = null;
    const targets = [...drawerEl.querySelectorAll("[data-toc-label]")];
    if (targets.length < 2) return;
    targets.forEach((el, idx) => {
      if (!el.id) el.id = `dsec-${idx}`;
    });
    const nav = document.createElement("nav");
    nav.className = "drawer-toc";
    nav.setAttribute("aria-label", L("抽屉章节导航", "Drawer section navigation"));
    nav.innerHTML = targets.map(el => `
      <button type="button" class="drawer-toc-btn" aria-controls="${esc(el.id)}" data-toc-target="${esc(el.id)}">${esc(el.dataset.tocLabel)}</button>
    `).join("");
    drawerEl.prepend(nav);
    const buttons = [...nav.querySelectorAll("[data-toc-target]")];
    const behavior = matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
    let active = -1;
    function select(index) {
      if (active === index) return;
      buttons[active]?.removeAttribute("aria-current");
      active = index;
      const button = buttons[index];
      button.setAttribute("aria-current", "location");
      const edge = button.offsetLeft - nav.scrollLeft;
      if (edge < 0 || edge + button.offsetWidth > nav.clientWidth) {
        nav.scrollTo({left: button.offsetLeft - (nav.clientWidth - button.offsetWidth) / 2, behavior});
      }
    }
    select(0);
    let requested = null;
    buttons.forEach((btn, index) => {
      btn.addEventListener("click", () => {
        const target = targets[index];
        if (target.tagName === "DETAILS") target.open = true;
        const dy = target.getBoundingClientRect().top - nav.getBoundingClientRect().bottom - 10;
        requested = { index, top: Math.max(0, Math.min(drawerEl.scrollHeight - drawerEl.clientHeight, drawerEl.scrollTop + dy)) };
        select(index);
        drawerEl.scrollTo({top: requested.top, behavior});
      });
    });
    drawerEl.onscroll = () => {
      if (!nav.isConnected) return;
      if (requested && Math.abs(requested.top - drawerEl.scrollTop) <= 1) {
        select(requested.index);
        requested = null;
        return;
      }
      const boundary = nav.getBoundingClientRect().bottom + 12;
      const index = targets.findLastIndex(el => el.getBoundingClientRect().top <= boundary);
      select(Math.max(0, index));
    };
  }

  /* ---------- Drawer Shell & CAS Conflict Recovery Banner ---------- */
  function openDrawerShell({ hasAblation = false } = {}) {
    syncDrawerIcons();
    $("drawer-backdrop").classList.add("open");
    $("drawer").classList.toggle("has-ablation", hasAblation);
    $("drawer").classList.add("open");
    $("drawer").inert = false;
    $("drawer").setAttribute("aria-hidden", "false");
    const sc = $("drawer-content");
    if (sc) {
      sc.scrollTop = 0;
      requestAnimationFrame(() => {
        if ($("drawer-content")) $("drawer-content").scrollTop = 0;
      });
    }
  }

  function closeDrawer() {
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = null;
    $("drawer-backdrop").classList.remove("open");
    $("drawer").classList.remove("open", "has-ablation");
    $("drawer").inert = true;
    $("drawer").setAttribute("aria-hidden", "true");
    document.querySelectorAll(".sc-row.is-selected").forEach((r) => r.classList.remove("is-selected"));
    if (ui.pendingExternalSync && !ui.staticMode) {
      LT.syncLatestState({ silent: true, reason: "post_edit" });
    }
  }

  function showDrawerConflictBanner(conflictRes, onRetry, onReload) {
    const content = $("drawer-content");
    if (!content) return;
    let banner = $("drawer-conflict-banner");
    if (!banner) {
      banner = document.createElement("div");
      banner.id = "drawer-conflict-banner";
      banner.className = "conflict-banner";
      content.prepend(banner);
    }
    const newRev = conflictRes.current_rev || getRev();
    banner.innerHTML = `
      <div>
        <b>${LT.ico("alert")} ${L(`并发版本冲突（当前最新 rev=${esc(newRev)}）`, `Revision Conflict (latest rev=${esc(newRev)})`)}</b>
        <div style="font-size:11.5px;margin-top:2px;color:var(--pill-p0-text);">
          ${L("其他会话已更新状态。你的表单修改已完整保留在下方，可基于最新 rev 直接重试保存，或放弃修改载入最新数据。", "Another session updated state.json. Your edits are preserved below — retry with the latest rev or discard & reload.")}
        </div>
      </div>
      <div class="conflict-banner-actions">
        <button type="button" class="btn btn-sm btn-amber" id="btn-conflict-retry">${L(`按最新 rev (${esc(newRev)}) 重试保存`, `Retry Save (rev ${esc(newRev)})`)}</button>
        <button type="button" class="btn btn-sm btn-ghost" id="btn-conflict-reload">${L("放弃修改并载入最新", "Discard & Reload")}</button>
      </div>
    `;
    $("btn-conflict-retry").onclick = () => {
      banner.remove();
      if (onRetry) onRetry(newRev);
    };
    $("btn-conflict-reload").onclick = () => {
      banner.remove();
      if (onReload) onReload();
    };
    content.scrollTop = 0;
  }

  /* ---------- Drawer Mode: Branch Inspector ---------- */
  function renderBeliefCard(bel, opts = {}) {
    const bdg = beliefStatusBadge(bel.status);
    const supNodes = Array.isArray(bel.supporting_nodes) ? bel.supporting_nodes : [];
    const conNodes = Array.isArray(bel.contradicting_nodes) ? bel.contradicting_nodes : [];
    const proofN = typeof bel.proof_count === "number" ? bel.proof_count : supNodes.length;
    const nodeAttr = opts.nodeAttr || "data-branch-open-node";
    const controlsHtml = opts.editable && LT.canEditUi()
      ? `
        <select class="btn btn-sm btn-ghost" data-belief-status="${esc(bel.id)}" aria-label="${L("修改信念状态", "Change belief status")}" style="height:22px;padding:0 5px;font-size:10.5px;">
          ${["hypothesis", "supported", "weakened", "refuted", "superseded"].map((stOpt) => `<option value="${stOpt}" ${bel.status === stOpt ? "selected" : ""}>${esc(stOpt)}</option>`).join("")}
        </select>
        <button type="button" class="btn btn-sm btn-ghost" data-belief-delete="${esc(bel.id)}" title="${L("删除此信念", "Delete belief")}" style="height:22px;padding:0 6px;font-size:10.5px;color:var(--pill-fail-text);">${LT.ico("close")}</button>
      `
      : "";
    return `
      <div class="belief-card status-${esc(bel.status || "hypothesis")}">
        <div class="belief-head">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="pill ${bdg.cls}">${bdg.label}</span>
            <span class="code-tag mono">proof ×${esc(proofN)}</span>
            <span class="code-tag mono">${esc(bel.id)}</span>
          </div>
          <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
            ${typeof bel.confidence === "number" ? `<span class="mono" style="font-size:10.5px;color:var(--text-3);">conf ${Math.round(bel.confidence * 100)}%</span>` : ""}
            ${controlsHtml}
          </div>
        </div>
        <div class="belief-claim">${esc(bel.claim)}</div>
        ${(supNodes.length || conNodes.length) ? `
          <div class="belief-evidence-row">
            ${supNodes.map((nid) => `<button type="button" class="belief-node-chip is-sup" ${nodeAttr}="${esc(nid)}" title="${L("支持证据节点", "Supporting evidence node")}">+ ${esc(nid)}</button>`).join("")}
            ${conNodes.map((nid) => `<button type="button" class="belief-node-chip is-con" ${nodeAttr}="${esc(nid)}" title="${L("反驳证据节点", "Contradicting evidence node")}">− ${esc(nid)}</button>`).join("")}
          </div>
        ` : ""}
      </div>`;
  }

  function drawerReports(entity, includeArtifacts = false) {
    const reports = LT.getEntityReports(entity, { includeArtifacts });
    const primary = LT.sortReportsByPriority(reports.filter(r => r.role !== "secondary"));
    const secondary = reports.filter(r => r.role === "secondary");
    return reports.length ? `<section class="d-section" data-toc-label="${L("报告", "Reports")}">
      <div class="d-sec-title">${LT.ico("file-text")} ${L("实验报告与产物", "Experiment Reports & Artifacts")}</div>
      ${primary.length && secondary.length ? `<div class="report-group-label">${L("核心报告", "Primary Reports")} <span class="mono">(${primary.length})</span></div>` : ""}
      ${LT.renderReportsSectionHtml(primary)}
      ${secondary.length ? `<div class="report-group-label is-secondary">${LT.ico("paperclip")} ${L("次级附件与过程文档", "Secondary Attachments")} <span class="mono">(${secondary.length})</span></div>
        ${LT.renderReportsSectionHtml(secondary, { muted: true })}` : ""}
    </section>` : "";
  }

  function renderEntityDirectivesSection(targetKind, targetId, targetLabel) {
    const list = targetKind === "branch"
      ? (LT.getBranchDirectives ? LT.getBranchDirectives(targetId) : [])
      : (LT.getNodeDirectives ? LT.getNodeDirectives(targetId) : []);
    const ordered = [...list].sort((a, b) => {
      const aOpen = a.status === "open" ? 0 : 1;
      const bOpen = b.status === "open" ? 0 : 1;
      return aOpen - bOpen;
    });
    const kindIcon = { approve: "check", park: "pause", reject: "ban", note: "message" };
    const kindLabel = {
      approve: L("批准", "Approve"),
      park: L("暂缓", "Park"),
      reject: L("拒绝", "Reject"),
      note: L("批注", "Note"),
    };
    const openCount = ordered.filter((d) => d.status === "open").length;
    return `
      <div class="d-section" data-toc-label="${L("人工批示", "Directives")}">
        <div class="d-sec-title" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <span>${LT.ico("message")} ${L("人工批示", "Human Directives")} ${openCount > 0 ? `<span class="pill pill-p0 mono" style="margin-left:4px;">${openCount} ${L("待处理", "open")}</span>` : ""}</span>
          ${!ui.staticMode ? `<button type="button" class="btn btn-sm btn-primary" data-directive-open="${esc(targetKind)}" data-directive-target="${esc(targetId)}" data-directive-label="${esc(targetLabel || targetId)}">${LT.ico("message")} ${L("下达批示", "+ Directive")}</button>` : ""}
        </div>
        ${ordered.length ? `
          <div class="directive-list">
            ${ordered.map((d) => {
              const isRes = d.status !== "open";
              return `
                <div class="directive-row ${isRes ? "is-resolved" : ""}">
                  <div class="directive-main">
                    <div class="directive-meta">
                      <span class="pill ${isRes ? "pill-muted" : (d.kind === "reject" ? "pill-failed" : (d.kind === "approve" ? "pill-done" : "pill-queued"))}">${LT.ico(kindIcon[d.kind] || "message")} ${esc(kindLabel[d.kind] || d.kind)}</span>
                      <span class="mono" style="font-size:10.5px;color:var(--text-3);">${esc(d.author || "human")} · ${esc(fmtClock(d.created_at))}</span>
                      ${isRes ? `<span class="pill pill-muted">${L("已处理", "Resolved")}</span>` : ""}
                    </div>
                    <div class="directive-text">${esc(d.text || "")}</div>
                    ${d.resolution_note ? `<div class="directive-res">${L("处理说明：", "Resolution: ")}${esc(d.resolution_note)}</div>` : ""}
                  </div>
                  ${(!isRes && !ui.staticMode) ? `<button type="button" class="btn btn-sm btn-ghost" data-resolve-directive="${esc(d.id)}">✓ ${L("完成", "Resolve")}</button>` : ""}
                </div>`;
            }).join("")}
          </div>
        ` : `<div style="font-size:12px;color:var(--text-3);">${L("暂无人工批示（留下的批示将在下轮 Agent 会话启动时置顶注入）", "No human directives yet (directives are injected at the top of the next Agent brief)")}</div>`}
      </div>`;
  }

  function wireDrawerDirectives(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll("[data-directive-open]").forEach((btn) => {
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
    rootEl.querySelectorAll("[data-resolve-directive]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await LT.resolveDirectiveById(btn.dataset.resolveDirective);
      });
    });
    rootEl.querySelectorAll("[data-switch-harness]").forEach((btn) => {
      btn.addEventListener("click", () => LT.applyViewMode("harness", { toast: true }));
    });
  }

  function openBranchDrawer(branchId) {
    const bMap = getBranchMap();
    const b = bMap.get(branchId);
    if (!b) return;

    ui.selectedNodeId = null;
    ui.selectedBranchId = branchId;
    ui.drawerMode = "branch";

    const meta = getMeta();
    const nodeMap = getNodeMap();
    const sessionMap = getSessionMap();
    const st = normBranchStatus(b.status);
    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
    const findings = getBranchFindings(b);
    const execNotes = getBranchExecutionNotes(b);
    const purpose = getBranchPurpose(b);
    const takeaway = String(b.takeaway || "").trim();
    const rationale = formatBranchRationale(b);
    const changes = formatBranchChanges(b);
    const base = getBaselineNode();
    const baseScore = primaryScore(base);
    const pm = meta.primary_metric;
    const secs = meta.secondary_metrics || [];

    const ownerSess = b.owner_session_id ? sessionMap.get(b.owner_session_id) : null;
    const ownerLabel = b.owner_session_id
      ? ((ownerSess && ownerSess.label) ? `${ownerSess.label} (${b.owner_session_id})` : b.owner_session_id)
      : L("未认领", "Unclaimed");

    const branchAxesChips = (Array.isArray(b.axes) ? b.axes.slice(0, 2) : [])
      .map((aid) => `<span class="axis-mini-chip">${LT.ico("compass")} ${esc(axisLabelById(aid))}</span>`)
      .join("");
    const branchMom = computeMomentumChain(b.id);
    const branchPreflight = getBranchPreflightWarnings(b);
    const isTerminalBranch = st === "completed" || st === "abandoned" || st === "failed";
    const showOptSection = Boolean(b.step_plan || (!isTerminalBranch && (b.preflight || branchPreflight.length)) || branchMom.hops.length >= 2 || st === "running" || st === "planned");
    const stepVerdict = computeStepPlanVerdict(b);
    const spObj = (b.step_plan && typeof b.step_plan === "object") ? b.step_plan : null;

    const isHlBranch = Boolean(b.highlighted);
    const bHlColor = hlColorOf(b.highlight_color);
    const bConflict = LT.getBranchConflictInfo ? LT.getBranchConflictInfo(b.id) : null;
    $("drawer-title-row").innerHTML = `
      ${isHlBranch ? `<span class="pill hl-pill hl-${bHlColor}">${LT.ico("star")} ${L("重点", "Focus")}</span>` : ""}
      ${LT.renderReconciledBranchStatusPill ? LT.renderReconciledBranchStatusPill(b, { short: false }) : `<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`}
      ${b.priority === "P0" ? `<span class="pill pill-p0">${L("P0 主线", "P0 Main")}</span>` : ""}
      ${b.period ? `<span class="period-chip">${LT.ico("calendar")} ${esc(b.period)}</span>` : ""}
      ${branchAxesChips}
      <span class="drawer-entity-title">${esc(b.title || b.id)}</span>
      <span class="code-tag">${esc(b.id)}</span>
    `;
    $("drawer-subtitle").textContent = (bConflict && bConflict.has_status_conflict)
      ? L(bConflict.note_zh || bConflict.note_en, bConflict.note_en)
      : (b.subtitle || `${L("视图", "View")}: ${b.view_kind || "summary"}`);

    const humanMode = LT.isHumanMode && LT.isHumanMode();
    const linkedIds = Array.isArray(b.node_ids) ? b.node_ids : [];
    const linkedNodesAll = linkedIds.map((nid) => nodeMap.get(nid)).filter(Boolean);
    const milestoneLinked = linkedNodesAll.filter((n) => n.tier !== "raw");
    const hiddenRawCount = (humanMode && milestoneLinked.length > 0) ? (linkedNodesAll.length - milestoneLinked.length) : 0;
    const displayLinkedNodes = (humanMode && milestoneLinked.length > 0) ? milestoneLinked : linkedNodesAll;
    const linkedRowsHtml = displayLinkedNodes.map((n) => {
      const badge = getOutcomeBadge(n);
      const sc = primaryScore(n);
      let deltaTxt = "—";
      const refNode = (n.control_id && nodeMap.has(n.control_id) && n.control_id !== n.id)
        ? nodeMap.get(n.control_id)
        : (base && n.id !== base.id ? base : null);
      const refScore = primaryScore(refNode);
      const pairCmp = (refNode && LT.checkPairComparability) ? LT.checkPairComparability(n, refNode) : { comparable: true, blockers: [] };
      const isExcl = LT.isExcludedNode ? LT.isExcludedNode(n) : isGraveNode(n);
      if (n.is_baseline) {
        deltaTxt = meta.baseline_label;
      } else if (isExcl) {
        deltaTxt = L("已排除", "Excluded");
      } else if (isPartialNode(n)) {
        deltaTxt = L("进行中·不可判", "In-flight");
      } else if (sc !== null && refNode && refScore !== null) {
        if (pairCmp.comparable) {
          const d = sc - refScore;
          const vsHint = (n.control_id && (!base || n.control_id !== base.id)) ? ` (${n.control_id})` : "";
          deltaTxt = `${fmtPrimaryDelta(d, pm)}${vsHint}`;
        } else {
          deltaTxt = L("不可直接比", "Incomp.");
        }
      }
      const secStr = secs.slice(0, 2)
        .map((s) => {
          const val = fmtSecondaryVal(n, s);
          if (val === "—") return null;
          const shortLbl = String(s.label || "").replace(/\s*(USD|min|s|ms|tokens)$/i, "").trim();
          return shortLbl ? `${shortLbl} ${val}` : val;
        })
        .filter(Boolean)
        .join(" · ");
      const rawTag = (!humanMode && n.tier === "raw") ? `<span class="pill pill-muted mono" style="margin-left:4px;">raw</span>` : "";
      return `
        <tr data-branch-open-node="${esc(n.id)}" tabindex="0">
          <td>${n.highlighted ? `<span class="pill hl-pill hl-${hlColorOf(n.highlight_color)}" style="margin-right:4px;">${LT.ico("star")}</span>` : ""}<span style="font-weight:600;">${esc(plainName(n))}</span> <span class="code-tag">${esc(n.id)}</span>${rawTag}</td>
          <td class="mono" style="font-weight:700;">${esc(fmtPrimaryShort(n))}</td>
          <td class="mono" style="color:var(--text-2);">${esc(deltaTxt)}</td>
          <td><span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span></td>
        </tr>
        ${secStr ? `<tr data-branch-open-node="${esc(n.id)}" style="cursor:pointer;"><td colspan="4" class="mono" style="font-size:10.5px;color:var(--text-3);padding-top:0;">${esc(secStr)}</td></tr>` : ""}
      `;
    }).join("");

    const parentIds = Array.isArray(b.parent_ids) ? b.parent_ids : (b.parent_id ? [b.parent_id] : []);
    const extraParents = parentIds.slice(1).filter((pid) => pid && pid !== b.parent_id);
    const mergeParentsHtml = extraParents.length ? `
      <div class="merge-parent-row">
        ${extraParents.map((pid) => {
          const pb = bMap.get(pid);
          const lbl = pb ? (pb.title || pid) : pid;
          return `<button type="button" class="merge-parent-chip" data-drawer-inspect-branch="${esc(pid)}">⊕ ${L("融合父分支", "Merged Parent")}: ${esc(lbl)}</button>`;
        }).join("")}
      </div>` : "";
    const branchDirsHtml = renderEntityDirectivesSection("branch", b.id, b.title || b.id);

    const branchBeliefs = getBranchBeliefs(b.id);
    const beliefsHtml = branchBeliefs.length
      ? `<div class="belief-list">${branchBeliefs.map((bel) => renderBeliefCard(bel, { nodeAttr: "data-branch-open-node" })).join("")}</div>`
      : `<div style="font-size:12px;color:var(--text-3);">${L("暂无结构化研究信念（可通过下方快速记录或 CLI/MCP 沉淀）", "No structured research beliefs yet")}</div>`;

    const relatedTargets = new Set([b.id, ...linkedIds, ...branchBeliefs.map((bel) => bel.id)]);
    const branchEvents = getEvents()
      .filter((ev) => relatedTargets.has(ev.target_id) || ev.branch_id === b.id)
      .slice(-15)
      .reverse();

    let expectedRev = getRev();

    const hasAblation = b.view_kind === "ablation" ||
      [b.ablation?.rows, b.ablation?.waterfall, b.ablation?.missing_cells].some(items => Array.isArray(items) && items.length);
    const ablation = hasAblation ? LT.renderAblationCardView(b, nodeMap, { compact: false, excludeRaw: humanMode }) : "";
    const ablationSection = ablation ? `
      <div class="d-section" data-toc-label="${L("消融", "Ablation")}">
        <div class="d-sec-title">${LT.ico("flask")} ${L("消融矩阵", "Ablation Matrix")}</div>
        ${ablation}
      </div>` : "";

    if (humanMode) {
      const hasTables = Boolean(b.comparison_table || (Array.isArray(b.extra_tables) && b.extra_tables.length));
      const hasTechDetails = Boolean(b.decision_gate || (b.protocol && typeof b.protocol === "object" && Object.keys(b.protocol).length));
      $("drawer-content").innerHTML = `
        ${mergeParentsHtml}
        ${takeaway ? `
          <div class="drawer-takeaway-card status-${esc(st)}" data-toc-label="${L("核心结论", "Takeaway")}">
            <div class="drawer-takeaway-k">${LT.ico("lightbulb")} ${L("一句话核心结论", "Decisive Takeaway")}</div>
            <div class="drawer-takeaway-v">${esc(takeaway)}</div>
          </div>` : ""}
        ${(purpose || changes) ? `
          <div class="d-section" data-toc-label="${L("背景改动", "Context")}">
            <div class="d-sec-title">${LT.ico("target")} ${L("这个分支在测什么（零背景速览）", "What This Branch Tests")}</div>
            <div class="kv-grid">
              ${purpose ? `<span class="kv-k">${L("实验目的", "Goal")}</span><div class="kv-v" style="font-weight:600;color:var(--text-strong);">${esc(purpose)}</div>` : ""}
              ${changes ? `<span class="kv-k">${L("核心改动", "What Changed")}</span><div class="kv-v">${esc(changes)}</div>` : ""}
            </div>
          </div>` : ""}
        ${drawerReports(b)}
        ${ablationSection}
        ${hasTables ? `
          <div class="d-section" data-toc-label="${L("数据对照", "Tables")}">
            <div class="d-sec-title">${LT.ico("chart")} ${L("实验数据对照表", "Controlled Experimental Results")}</div>
            ${b.comparison_table ? renderComparisonTable(b.comparison_table, { compact: false }) : ""}
            ${Array.isArray(b.extra_tables) ? b.extra_tables.map((t) => renderComparisonTable(t, { compact: false })).join("") : ""}
          </div>` : ""}
        ${renderBranchDynamicsSection(b)}
        <div class="d-section" data-toc-label="${L("里程碑", "Runs")}">
          <div class="d-sec-title" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <span>${LT.ico("chart")} ${L("里程碑结果（点击任意实验看切片拆解与逐题净变化）", "Milestone Results (click any run for slices & item diff)")}</span>
            ${hiddenRawCount > 0 ? `<span class="pill pill-muted mono">+${hiddenRawCount} ${L("条过程试验已折叠", "raw hidden")}</span>` : ""}
          </div>
          ${linkedRowsHtml ? `
            <div class="card-metric-table-wrap">
              <table class="card-metric-table">
                <thead>
                  <tr>
                    <th>${L("实验节点", "Run")}</th>
                    <th>${esc(pm.label)}</th>
                    <th>${L(`相对${esc(meta.baseline_label)}`, `vs ${esc(meta.baseline_label)}`)}</th>
                    <th>${L("结果", "Outcome")}</th>
                  </tr>
                </thead>
                <tbody>${linkedRowsHtml}</tbody>
              </table>
            </div>
          ` : `<div style="font-size:12px;color:var(--text-3);">${L("该分支暂未关联里程碑实验节点", "No milestone runs logged yet")}</div>`}
        </div>
        ${renderBranchCasesSection(b)}
        ${findings.length ? `
          <div class="d-section" data-toc-label="${L("关键发现", "Findings")}">
            <div class="d-sec-title">${LT.ico("pin")} ${L(`关键发现（${findings.length}）`, `Key Findings (${findings.length})`)}</div>
            ${renderFindingsList(findings)}
          </div>` : ""}
        ${branchDirsHtml}
        ${hasTechDetails ? `
          <details class="d-section drawer-fold">
            <summary class="drawer-fold-sum">
              <span>${LT.ico("sliders")} ${L("展开实验协议与判定门槛", "Protocol & Decision Gate")}</span>
              ${LT.ico("chevron-right","drawer-chevron")}
            </summary>
            <div class="drawer-fold-body">
              ${b.decision_gate ? `<div class="kv-grid"><span class="kv-k">${L("判定门槛", "Decision Gate")}</span><div class="kv-v">${esc(stripLeadingLabel(b.decision_gate, "判定门槛"))}</div></div>` : ""}
              ${b.protocol && typeof b.protocol === "object" && Object.keys(b.protocol).length ? renderProtocolGrid(b.protocol) : ""}
            </div>
          </details>` : ""}
        <div class="d-section" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <span style="font-size:11.5px;color:var(--text-3);">${L("需要查看 Agent 推理链、研究信念、过程日志或编辑分支？", "Need Agent reasoning chain, beliefs, audit log, or edit tools?")}</span>
          <button type="button" class="btn btn-sm btn-ghost" data-switch-harness="1">${LT.ico("cpu")} ${L("切至 Harness 视图", "Switch to Harness View")}</button>
        </div>
      `;
    } else {
      $("drawer-content").innerHTML = `
      ${LT.canEditUi() ? `
        <div class="drawer-actions">
          <button type="button" class="btn btn-sm ${isHlBranch ? "btn-amber" : "btn-ghost"}" id="btn-bi-highlight">${isHlBranch ? `${LT.ico("star")} ${L("已高亮", "Highlighted")}` : `${LT.ico("star")} ${L("重点高亮", "Highlight")}`}</button>
          <button type="button" class="btn btn-primary btn-sm" id="btn-bi-edit">${LT.ico("edit")} ${L("编辑分支", "Edit Branch")}</button>
          <button type="button" class="btn btn-sm" id="btn-bi-fork">${LT.ico("git-branch")} ${L("分叉子分支", "Fork Child")}</button>
          <button type="button" class="btn btn-indigo btn-sm" id="btn-bi-session">${LT.ico("users")} ${L("认领 / 交接", "Claim / Handoff")}</button>
          <button type="button" class="btn btn-rose btn-sm" id="btn-bi-delete">${LT.ico("trash")} ${L("删除", "Delete")}</button>
        </div>` : ""}
      ${mergeParentsHtml}
      ${renderEntityHighlightBar("branch", b)}
      ${drawerReports(b)}
      ${branchDirsHtml}

      ${takeaway ? `
        <div class="drawer-takeaway-card status-${esc(st)}" data-toc-label="${L("核心结论", "Takeaway")}">
          <div class="drawer-takeaway-k">${LT.ico("lightbulb")} ${L("一句话核心结论", "Decisive Takeaway")}</div>
          <div class="drawer-takeaway-v">${esc(takeaway)}</div>
        </div>` : ""}

      ${LT.renderBranchReasoningChain ? LT.renderBranchReasoningChain(b, nodeMap, bMap) : ""}

      <div class="d-section" data-toc-label="${L("目的", "Purpose")}">
        <div class="d-sec-title">${LT.ico("target")} ${L("实验目的、改动与判定门槛", "Purpose, Changes & Decision Gate")}</div>
        <div class="kv-grid">
          <span class="kv-k">${LT.ico("target")} ${L("实验目的", "Purpose")}</span><div class="kv-v" style="font-weight:600;color:var(--text-strong);">${purpose ? esc(purpose) : `<span style="color:var(--text-3)">—</span>`}</div>
          ${(rationale && rationale !== purpose) ? `<span class="kv-k">${L("触发背景", "Rationale")}</span><div class="kv-v">${esc(rationale)}</div>` : ""}
          <span class="kv-k">${L("核心改动", "Key Changes")}</span><div class="kv-v">${changes ? esc(changes) : `<span style="color:var(--text-3)">—</span>`}</div>
          <span class="kv-k">${L("判定门槛", "Decision Gate")}</span><div class="kv-v">${b.decision_gate ? esc(stripLeadingLabel(b.decision_gate, "判定门槛")) : `<span style="color:var(--text-3)">—</span>`}</div>
          ${b.hygiene_status === "parked_intentional" ? `<span class="kv-k">${L("状态说明", "Hygiene")}</span><div class="kv-v"><span class="pill pill-muted">${LT.ico("pause")} ${L("有意暂缓（已豁免僵尸衰减误报）", "Intentionally Parked (Decay Exempt)")}</span></div>` : ""}
        </div>
      </div>

      ${showOptSection ? `
        <div class="d-section" data-toc-label="${L("门控避坑", "Gates & Traps")}">
          <div class="d-sec-title">${LT.ico("compass")} ${L("动量脉络、止损门控与前瞻避坑", "Momentum, Step Gates & Pre-Flight")}</div>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="pill ${branchMom.tone}">${esc(branchMom.label)}</span>
            <div class="mom-trail">
              ${branchMom.hops.map((h, idx) => `${idx > 0 ? "<span>→</span>" : ""}<button type="button" class="mom-hop" data-drawer-inspect-branch="${esc(h.id)}">${esc(h.title.length > 22 ? `${h.title.slice(0, 21)}…` : h.title)}</button>`).join("")}
            </div>
          </div>
          ${(spObj || st === "running" || st === "planned") ? `
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11.5px;color:var(--text-2);">
              <span class="pill ${stepVerdict.pillCls}">${esc(stepVerdict.label)}</span>
              <span>${LT.ico("target")} ${esc((spObj && spObj.expected_gain) || L("待补录", "TBD"))}</span>
              <span>·</span>
              <span>${LT.ico("layers")} ${esc((spObj && spObj.cost_estimate) || L("待补录", "TBD"))}</span>
            </div>
            ${renderStepPlanGatesHtml(b, nodeMap)}
          ` : ""}
          ${branchPreflight.length ? `
            <div class="trap-list">
              ${branchPreflight.map((w) => {
                const sevCls = w.severity === "blocker" ? "pill-failed" : (w.severity === "warn" ? "pill-queued" : "pill-muted");
                const srcLbl = w.source === "explicit" ? L("登记避坑", "Pre-Flight") : (w.source === "lineage" ? L("血缘避坑", "Lineage") : L("自动提示", "Auto Hint"));
                const jumpAttr = (w.ref_kind === "graveyard" || w.ref_kind === "node") && nodeMap.has(w.ref_id)
                  ? `data-open-node="${esc(w.ref_id)}"` : "";
                return `
                  <div class="trap-row sev-${esc(w.severity)}">
                    <div class="trap-main">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <span class="pill ${sevCls}">${w.severity === "blocker" ? L("阻断红线", "Blocker") : L("前瞻预警", "Caution")}</span>
                        <span class="pill pill-muted">${srcLbl}</span>
                        ${w.ref_id ? `<span class="code-tag">${esc(w.ref_id)}</span>` : ""}
                      </div>
                      <div class="trap-note">${esc(L(w.zh_note || w.note, w.note))}</div>
                    </div>
                    ${jumpAttr ? `<button type="button" class="btn btn-sm btn-ghost" ${jumpAttr}>${L("定位 →", "Inspect →")}</button>` : ""}
                  </div>`;
              }).join("")}
            </div>
          ` : ""}
        </div>` : ""}

      ${ablationSection}
      ${(b.comparison_table || (Array.isArray(b.extra_tables) && b.extra_tables.length)) ? `
        <div class="d-section" data-toc-label="${L("数据对照", "Tables")}">
          <div class="d-sec-title">${LT.ico("chart")} ${L("实验数据对照表（完整明细）", "Controlled Experimental Results")}</div>
          ${b.comparison_table ? renderComparisonTable(b.comparison_table, { compact: false }) : ""}
          ${Array.isArray(b.extra_tables) ? b.extra_tables.map((t) => renderComparisonTable(t, { compact: false })).join("") : ""}
        </div>` : ""}

      ${renderBranchDynamicsSection(b)}

      ${renderBranchCasesSection(b)}

      ${b.protocol && typeof b.protocol === "object" && Object.keys(b.protocol).length ? `
        <div class="d-section" data-toc-label="${L("协议超参", "Protocol")}">
          <div class="d-sec-title">${LT.ico("sliders")} ${L("实验协议、超参与算力成本", "Experimental Protocol & Cost")}</div>
          ${renderProtocolGrid(b.protocol)}
        </div>` : ""}

      <div class="d-section" data-toc-label="${L("关联节点", "Runs")}">
        <div class="d-sec-title" style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <span>${LT.ico("chart")} ${L("关联实验对比（同口径配对对照）", "Linked Experiment Runs")}</span>
        </div>
        ${linkedRowsHtml ? `
          <div class="card-metric-table-wrap">
            <table class="card-metric-table">
              <thead>
                <tr>
                  <th>${L("实验节点", "Run")}</th>
                  <th>${esc(pm.label)}</th>
                  <th>${L(`相对${esc(meta.baseline_label)}`, `vs ${esc(meta.baseline_label)}`)}</th>
                  <th>${L("结果", "Outcome")}</th>
                </tr>
              </thead>
              <tbody>${linkedRowsHtml}</tbody>
            </table>
          </div>
        ` : `<div style="font-size:12px;color:var(--text-3);">${L("该分支暂未关联实验节点", "No runs logged to this branch yet")}</div>`}
        ${LT.canEditUi() ? `
          <details class="form-adv-fold" id="branch-log-run-fold" style="margin-top:6px;">
            <summary><span>${LT.ico("plus")} ${L("快速记录一次实验运行 (+ Log Run)", "+ Log Run to This Branch")}</span>${LT.ico("chevron-right","drawer-chevron")}</summary>
            <form id="branch-log-run-form" class="form-adv-body">
              <div class="field">
                <label>${L("运行 ID", "Run ID")}</label>
                <input name="id" placeholder="e.g. run_lr1e4_s42" />
              </div>
              <div class="field">
                <label>${L("状态", "Status")}</label>
                <select name="status">
                  <option value="completed">${L("已完成", "Completed")}</option>
                  <option value="running">${L("运行中", "Running")}</option>
                  <option value="queued">${L("排队中", "Queued")}</option>
                  <option value="failed">${L("失败", "Failed")}</option>
                </select>
              </div>
              ${pm.kind === "scalar" ? `
                <div class="field">
                  <label>${esc(pm.label)} (${esc(primaryMetricKey(pm))})</label>
                  <input name="primary_scalar" type="number" step="any" placeholder="0.42" />
                </div>
              ` : `
                <div class="field">
                  <label>${esc(pm.numerator_key || "passed")}</label>
                  <input name="primary_num" type="number" step="any" placeholder="32" />
                </div>
                <div class="field">
                  <label>${esc(pm.denominator_key || "total")}</label>
                  <input name="primary_den" type="number" step="any" placeholder="50" />
                </div>
              `}
              <div class="field">
                <label>${L("额外指标 (k=v, 逗号分隔)", "Extra Metrics (k=v)")}</label>
                <input name="extra_metrics" placeholder="loss=0.39, latency=12.4" />
              </div>
              <div class="field">
                <label>${L("超参 (k=v, 逗号分隔)", "Params (k=v)")}</label>
                <input name="params_kv" placeholder="lr=1e-4, batch=32" />
              </div>
              <div class="field">
                <label>${L("随机种子 / 分组", "Seed / Group")}</label>
                <div style="display:flex;gap:5px;">
                  <input name="seed" placeholder="seed: 42" style="width:45%;" />
                  <input name="group" placeholder="group: lr_1e4" style="width:55%;" />
                </div>
              </div>
              <div class="field full">
                <label>${L("外部看板链接（可选 W&B / MLflow / TensorBoard）", "External URL (optional W&B / MLflow)")}</label>
                <input name="external_url" type="url" placeholder="https://wandb.ai/..." />
              </div>
              <div class="field full">
                <label>${L("备注", "Notes")}</label>
                <input name="notes" placeholder="${L("关键观察或异常说明", "Key observation or caveat")}" />
              </div>
              <div class="field full">
                <button type="submit" class="btn btn-sm btn-primary">${LT.ico("check")} ${L("记录并关联到本分支", "Log Run")}</button>
              </div>
            </form>
          </details>
        ` : ""}
      </div>

      <div class="d-section" data-toc-label="${L("研究信念", "Beliefs")}">
        <div class="d-sec-title">${LT.ico("brain")} ${L(`研究信念 / 演化观察 (${branchBeliefs.length})`, `Research Beliefs (${branchBeliefs.length})`)}</div>
        ${beliefsHtml}
        ${LT.canEditUi() ? `
          <form id="branch-quick-belief-form" style="display:flex;gap:7px;margin-top:4px;">
            <input name="claim" placeholder="${L("沉淀一条带证据谱系的研究信念...", "Record an evidence-backed research belief...")}" style="flex:1;background:var(--input-bg);color:var(--text);border:1px solid var(--border-strong);border-radius:var(--radius-sm);padding:6px 9px;font-size:12px;" />
            <select name="status" style="background:var(--input-bg);color:var(--text);border:1px solid var(--border-strong);border-radius:var(--radius-sm);padding:6px 7px;font-size:11.5px;">
              <option value="hypothesis">${L("待验证", "Hypothesis")}</option>
              <option value="supported">${L("已支持", "Supported")}</option>
              <option value="weakened">${L("证据动摇", "Weakened")}</option>
              <option value="refuted">${L("已证伪", "Refuted")}</option>
            </select>
            <button type="submit" class="btn btn-sm btn-primary">${L("+ 记录信念", "+ Belief")}</button>
          </form>
        ` : ""}
      </div>

      <div class="d-section" data-toc-label="${L("关键发现", "Findings")}">
        <div class="d-sec-title">${LT.ico("pin")} ${L(`关键发现（只记改变决策的结论 · ${findings.length}）`, `Key Findings — Decision-Changing Only (${findings.length})`)}</div>
        ${findings.length ? renderFindingsList(findings) : `<div style="font-size:12px;color:var(--text-3);">${L("暂无关键发现", "No key findings yet")}</div>`}
        ${LT.canEditUi() ? `
          <form id="branch-quick-finding-form" class="quick-finding-form">
            <select name="tag" aria-label="${L("发现标签", "Finding Tag")}">
              <option value="${L("结论", "Conclusion")}">${L("结论", "Conclusion")}</option>
              <option value="${L("根因", "Root Cause")}">${L("根因", "Root Cause")}</option>
              <option value="${L("证伪", "Falsified")}">${L("证伪", "Falsified")}</option>
              <option value="${L("决策", "Decision")}">${L("决策", "Decision")}</option>
              <option value="${L("边界", "Boundary")}">${L("边界", "Boundary")}</option>
              <option value="${L("机制", "Mechanism")}">${L("机制", "Mechanism")}</option>
              <option value="${L("风险", "Risk")}">${L("风险", "Risk")}</option>
            </select>
            <input name="finding" placeholder="${L("加粗主旨：精炼硬数据（如：学习率降至 1e-4：验证损失下降 0.08）", "Headline: concise hard evidence...")}" />
            <button type="submit" class="btn btn-sm btn-primary">+ ${L("添加", "Add")}</button>
          </form>
        ` : ""}
      </div>

      ${execNotes.length ? `
        <details class="d-section drawer-fold" data-toc-label="${L("过程记录", "Exec Notes")}">
          <summary class="drawer-fold-sum">
            <span>${LT.ico("file-text")} ${L("过程记录与执行细节", "Execution Notes & Audit Details")}</span>
            <span class="pill pill-muted mono">${execNotes.length} ${L("条 ▾", "notes ▾")}</span>
          </summary>
          <div class="drawer-fold-body">
            <ul class="exec-notes-list">${execNotes.map((note) => `<li>${esc(note)}</li>`).join("")}</ul>
          </div>
        </details>` : ""}

      <details class="d-section drawer-fold" data-toc-label="${L("归属日志", "Audit")}">
        <summary class="drawer-fold-sum">
          <span>${L("会话归属与分支变更记录", "Session Ownership & Audit Log")}</span>
          <span class="pill pill-muted mono">${esc(ownerLabel)} · ${branchEvents.length} ${L("条 ▾", "events ▾")}</span>
        </summary>
        <div class="drawer-fold-body">
          <div class="kv-grid">
            <span class="kv-k">${L("当前负责", "Owner")}</span>
            <div class="kv-v">
              ${esc(ownerLabel)}
              ${ownerSess && ownerSess.is_stale ? `<span class="pill pill-queued" style="margin-left:6px;">${L("心跳超期", "Stale Heartbeat")}</span>` : ""}
            </div>
            ${ownerSess && ownerSess.intent ? `<span class="kv-k">${L("会话意图", "Intent")}</span><div class="kv-v">${esc(ownerSess.intent)}</div>` : ""}
          </div>
          ${branchEvents.length ? `
            <div class="event-timeline">
              ${branchEvents.map((ev) => `
                <div class="event-item">
                  <div class="event-item-meta mono">
                    <span>r${esc(ev.rev)} · ${esc(ev.action)} · ${esc(ev.session_id || "ui")}</span>
                    <span>${esc(fmtClock(ev.ts))}</span>
                  </div>
                  <div>${esc(ev.summary || ev.target_id)}</div>
                </div>
              `).join("")}
            </div>
          ` : `<div style="font-size:11.5px;color:var(--text-3);">${L("暂无相关变更记录", "No recent audit events")}</div>`}
        </div>
      </details>
    `;
    }

    wireDrawerDirectives($("drawer-content"));
    $("drawer-content").querySelectorAll("[data-branch-open-node]").forEach((row) => {
      row.addEventListener("click", () => openNodeDrawer(row.dataset.branchOpenNode));
      if (row.matches("tr[tabindex]")) row.addEventListener("keydown", e => {
        if (e.target === row && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          row.click();
        }
      });
    });
    $("drawer-content").querySelectorAll("[data-open-node]").forEach((row) => {
      row.addEventListener("click", () => openNodeDrawer(row.dataset.openNode));
    });
    $("drawer-content").querySelectorAll("[data-drawer-inspect-branch]").forEach((btn) => {
      btn.addEventListener("click", () => openBranchDrawer(btn.dataset.drawerInspectBranch));
    });
    if (LT.wireHandoffInteractions) LT.wireHandoffInteractions($("drawer-content"));

    if (!humanMode && LT.canEditUi()) {
      const biHlBtn = $("btn-bi-highlight");
      if (biHlBtn) biHlBtn.onclick = () => toggleBranchHighlight(b.id);
      wireEntityHighlightBar("branch", b);
      $("btn-bi-edit").onclick = () => openBranchFormDrawer({ mode: "edit", branchId: b.id });
      $("btn-bi-fork").onclick = () => openBranchFormDrawer({ mode: "create", defaultParentId: b.id });
      $("btn-bi-session").onclick = () => openSessionsDrawer({ defaultBranchId: b.id });
      $("btn-bi-delete").onclick = () => openBranchDeleteDrawer(b.id);

      const logRunForm = $("branch-log-run-form");
      if (logRunForm) {
        logRunForm.onsubmit = async (e) => {
          e.preventDefault();
          const fd = new FormData(logRunForm);
          const parseKv = (str) => {
            const out = {};
            for (const part of String(str || "").split(/[,;\n]+/)) {
              const seg = part.trim();
              if (!seg || !seg.includes("=")) continue;
              const idx = seg.indexOf("=");
              const k = seg.slice(0, idx).trim();
              const rawV = seg.slice(idx + 1).trim();
              if (!k) continue;
              const num = Number(rawV);
              out[k] = rawV !== "" && Number.isFinite(num) ? num : (rawV === "true" ? true : (rawV === "false" ? false : rawV));
            }
            return out;
          };
          const metrics = parseKv(fd.get("extra_metrics"));
          if (pm.kind === "scalar") {
            const sv = String(fd.get("primary_scalar") || "").trim();
            if (sv !== "" && Number.isFinite(Number(sv))) metrics[primaryMetricKey(pm)] = Number(sv);
          } else {
            const nv = String(fd.get("primary_num") || "").trim();
            const dv = String(fd.get("primary_den") || "").trim();
            if (nv !== "" && Number.isFinite(Number(nv))) metrics[pm.numerator_key || "passed"] = Number(nv);
            if (dv !== "" && Number.isFinite(Number(dv))) {
              metrics[pm.denominator_key || "total"] = Number(dv);
              metrics[pm.completed_key || "completed"] = Number(dv);
            }
          }
          const params = parseKv(fd.get("params_kv"));
          const body = {
            id: String(fd.get("id") || "").trim() || undefined,
            branch_id: b.id,
            status: String(fd.get("status") || "completed"),
            metrics,
            params,
            seed: String(fd.get("seed") || "").trim() || undefined,
            group: String(fd.get("group") || "").trim() || undefined,
            external_url: String(fd.get("external_url") || "").trim() || undefined,
            notes: String(fd.get("notes") || "").trim() || undefined,
            expected_rev: expectedRev,
          };
          await LT.postJson("/api/run/log", body, {
            okMsg: L("已记录实验运行并关联到分支", "Run logged to branch"),
          });
        };
      }

      const qfForm = $("branch-quick-finding-form");
      if (qfForm) {
        qfForm.onsubmit = async (e) => {
          e.preventDefault();
          const input = qfForm.querySelector('input[name="finding"]');
          const tagSel = qfForm.querySelector('select[name="tag"]');
          const txt = (input.value || "").trim();
          if (!txt) return;
          const tag = (tagSel && tagSel.value) ? tagSel.value.trim() : "";
          let payloadFinding = txt;
          if (tag) {
            const sepIdx = txt.search(/[：:]/);
            if (sepIdx > 0 && sepIdx <= 48) {
              payloadFinding = {
                tag,
                headline: txt.slice(0, sepIdx).trim(),
                detail: txt.slice(sepIdx + 1).trim(),
              };
            } else {
              payloadFinding = { tag, headline: txt };
            }
          }
          const submitFinding = async (revToUse) => {
            await LT.postJson(
              "/api/branch/update",
              { id: b.id, append_finding: payloadFinding, expected_rev: revToUse },
              {
                okMsg: L("已追加关键发现", "Finding added"),
                onConflict: (cRes) => {
                  showDrawerConflictBanner(
                    cRes,
                    (newRev) => { expectedRev = newRev; submitFinding(newRev); },
                    () => openBranchDrawer(b.id)
                  );
                },
              }
            );
          };
          await submitFinding(expectedRev);
        };
      }

      const qbForm = $("branch-quick-belief-form");
      if (qbForm) {
        qbForm.onsubmit = async (e) => {
          e.preventDefault();
          const claimInput = qbForm.querySelector('input[name="claim"]');
          const statusSel = qbForm.querySelector('select[name="status"]');
          const claim = (claimInput.value || "").trim();
          if (!claim) return;
          const status = (statusSel && statusSel.value) || "hypothesis";
          const submitBelief = async (revToUse) => {
            await LT.postJson(
              "/api/belief/upsert",
              { claim, status, branch_ids: [b.id], expected_rev: revToUse },
              {
                okMsg: L("已记录研究信念", "Research belief recorded"),
                onConflict: (cRes) => {
                  showDrawerConflictBanner(
                    cRes,
                    (newRev) => { expectedRev = newRev; submitBelief(newRev); },
                    () => openBranchDrawer(b.id)
                  );
                },
              }
            );
          };
          await submitBelief(expectedRev);
        };
      }
    }

    buildDrawerToc($("drawer-content"));
    annotateGlossaryTerms($("drawer-content"));
    applyTextHighlights($("drawer-content"), { tab: ui.activeTab, scope_kind: "branch_drawer", scope_id: b.id });
    openDrawerShell({ hasAblation: Boolean(ablationSection) });
  }

  /* ---------- Drawer Mode: Sessions & Handoffs ---------- */
  async function openSessionsDrawer({ defaultBranchId = null } = {}) {
    const epoch = ui.projectEpoch;
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "sessions";

    // Open drawer shell IMMEDIATELY so user sees instant feedback before network fetch completes!
    $("drawer-title-row").innerHTML = `
      <span class="pill pill-planned">${LT.ico("users")} ${L("多会话协作与交接", "Sessions & Handoffs")}</span>
    `;
    $("drawer-subtitle").textContent = L("正在拉取最新会话与审计事件...", "Loading active sessions & audit events...");
    $("drawer-content").innerHTML = `<div class="d-section" style="padding:20px;text-align:center;color:var(--text-3);">${L("加载中...", "Loading...")}</div>`;
    openDrawerShell();
    if (!ui.staticMode) {
      try {
        const resp = await fetch(LT.apiUrl("/api/sessions?limit=50"), { cache: "no-store" });
        if (resp.ok) {
          const sRes = await resp.json();
          if (epoch !== ui.projectEpoch) return;
          if (ui.payload && Array.isArray(sRes.sessions)) {
            ui.payload.sessions = sRes.sessions;
            ui.payload.recent_events = sRes.recent_events || [];
            if (typeof sRes.rev === "number") ui.payload.rev = sRes.rev;
            LT.renderHeader();
          }
        }
      } catch {
        // Fallback to cached payload sessions
      }
    }
    if (ui.drawerMode !== "sessions") return;

    const sessions = getSessions();
    const events = getEvents().slice().reverse();
    const branches = getBranches();
    const activeSessions = sessions.filter((s) => s.status === "active");

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-planned">${LT.ico("users")} ${L("多会话协作与交接", "Sessions & Handoffs")}</span>
      <span style="font-size:15px;font-weight:700;">${L(`${activeSessions.length} 个活跃会话`, `${activeSessions.length} Active`)}</span>
    `;
    $("drawer-subtitle").textContent = L("跨 Agent / 人工会话认领分支、结构化交接与事件审计（写入 runtime.json，不污染 Git diff）", "Claim branches, record handoffs & audit events across agent/human sessions (stored in runtime.json)");

    const sessionsHtml = sessions.length ? sessions.map((s) => {
      const isAct = s.status === "active";
      const statusCls = isAct ? "pill-running" : (s.status === "handed_off" ? "pill-planned" : "pill-muted");
      const brLabels = (s.branch_ids || []).join(", ");
      return `
        <div class="session-card ${isAct ? "is-active" : ""}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <span style="font-weight:650;">${esc(s.label || s.session_id)}</span>
              <span class="code-tag">${esc(s.session_id)}</span>
              <span class="pill pill-muted">${esc(s.harness || "cli")}</span>
              <span class="pill ${statusCls}">${esc(s.status)}${s.is_stale ? L(" · 超期", " · Stale") : ""}</span>
            </div>
            ${LT.canEditUi() && isAct ? `
              <button type="button" class="btn btn-sm btn-ghost" data-release-session="${esc(s.session_id)}">${L("释放", "Release")}</button>
            ` : ""}
          </div>
          ${s.intent ? `<div style="font-size:12px;color:var(--text-body);">${L("意图：", "Intent: ")}${esc(s.intent)}</div>` : ""}
          ${s.handoff_note ? `<div style="font-size:11.5px;color:var(--pill-queue-text);">${L("交接：", "Handoff: ")}${esc(s.handoff_note)}</div>` : ""}
          <div class="mono" style="font-size:10.5px;color:var(--text-3);">
            ${brLabels ? `${L("分支", "Branches")}: ${esc(brLabels)} · ` : ""}${L("心跳", "Heartbeat")}: ${esc(fmtRelative(s.last_heartbeat_at || s.claimed_at))}
          </div>
        </div>
      `;
    }).join("") : `<div style="font-size:12px;color:var(--text-3);">${L("暂无已注册会话", "No registered sessions yet")}</div>`;

    const branchOptionsHtml = branches.map((b) => `
      <option value="${esc(b.id)}" ${defaultBranchId === b.id ? "selected" : ""}>${esc(b.title)} (${esc(b.id)})</option>
    `).join("");

    const activeOptsHtml = activeSessions.map((s) => `
      <option value="${esc(s.session_id)}">${esc(s.label || s.session_id)} (${esc(s.session_id)})</option>
    `).join("");

    $("drawer-content").innerHTML = `
      <div class="d-section">
        <div class="d-sec-title">${LT.ico("users")} ${L(`会话列表 (${sessions.length})`, `Sessions (${sessions.length})`)}</div>
        <div style="display:flex;flex-direction:column;gap:8px;">${sessionsHtml}</div>
      </div>

      ${LT.canEditUi() ? `
        <div class="d-section">
          <div class="d-sec-title">${LT.ico("user")} ${L("认领 / 续约会话", "Claim / Renew Session")}</div>
          <form id="session-claim-form" class="form-grid">
            <div class="field">
              <label>${L("会话 ID *", "Session ID *")}</label>
              <input name="session_id" required placeholder="e.g. researcher-1 or codex:01a2" />
            </div>
            <div class="field">
              <label>${L("来源 (Harness)", "Harness")}</label>
              <select name="harness">
                <option value="antigravity">antigravity</option>
                <option value="codex">codex</option>
                <option value="claude_code">claude_code</option>
                <option value="cursor">cursor</option>
                <option value="human">human</option>
                <option value="cli">cli</option>
                <option value="mcp">mcp</option>
                <option value="sdk">sdk</option>
              </select>
            </div>
            <div class="field">
              <label>${L("显示名称", "Display Label")}</label>
              <input name="label" placeholder="${L("例：主控制台 / 探索分支", "e.g. Main Worker / Sweep Runner")}" />
            </div>
            <div class="field">
              <label>${L("认领分支（可选）", "Branch (optional)")}</label>
              <select name="branch_id">
                <option value="">${L("（不绑定分支）", "(None)")}</option>
                ${branchOptionsHtml}
              </select>
            </div>
            <div class="field full">
              <label>${L("意图说明", "Intent")}</label>
              <input name="intent" placeholder="${L("当前正在推进什么实验或验证？", "What experiment or check are you working on?")}" />
            </div>
            <div class="field full">
              <button type="submit" class="btn btn-primary btn-sm">${LT.ico("user")} ${L("认领 / 心跳续约", "Claim / Heartbeat")}</button>
            </div>
          </form>
        </div>

        <div class="d-section">
          <div class="d-sec-title">${LT.ico("message")} ${L("结构化交接", "Structured Handoff")}</div>
          <form id="session-handoff-form" class="form-grid">
            <div class="field">
              <label>${L("交出方会话 ID *", "From Session ID *")}</label>
              ${activeSessions.length ? `
                <select name="session_id" required>${activeOptsHtml}</select>
              ` : `<input name="session_id" required placeholder="${L("输入要交接的 session_id", "Enter session_id to hand off")}" />`}
            </div>
            <div class="field">
              <label>${L("接棒会话 ID（可选）", "To Session ID (optional)")}</label>
              <input name="to_session_id" placeholder="${L("留空则标记挂起/关闭", "Leave blank to pause/close")}" />
            </div>
            <div class="field full">
              <label>${L("关联分支（可选）", "Linked Branch (optional)")}</label>
              <select name="branch_id">
                <option value="">${L("（不指定分支）", "(None)")}</option>
                ${branchOptionsHtml}
              </select>
            </div>
            <div class="field full">
              <label>${L("交接摘要", "Handoff Summary")}</label>
              <input name="summary" placeholder="${L("已完成什么结论？", "What was verified or concluded?")}" />
            </div>
            <div class="field full">
              <label>${L("建议下一步", "Recommended Next Step")}</label>
              <input name="next_step" placeholder="${L("接棒者接下来优先看什么？", "What should the next agent/human do first?")}" />
            </div>
            <div class="field full" style="flex-direction:row;align-items:center;gap:14px;">
              <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
                <input type="checkbox" name="append_finding" /> ${L("同时记入分支关键发现", "Also append to branch findings")}
              </label>
              <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
                <input type="checkbox" name="close_session" /> ${L("交接后关闭原会话", "Close source session")}
              </label>
            </div>
            <div class="field full">
              <button type="submit" class="btn btn-indigo btn-sm">${LT.ico("users")} ${L("提交结构化交接", "Submit Handoff")}</button>
            </div>
          </form>
        </div>
      ` : ""}

      <div class="d-section">
        <div class="d-sec-title">${LT.ico("history")} ${L("变更时间线 (session_events.jsonl)", "Audit Timeline (session_events.jsonl)")}</div>
        ${events.length ? `
          <div class="event-timeline">
            ${events.map((ev) => `
              <div class="event-item">
                <div class="event-item-meta mono">
                  <span>r${esc(ev.rev)} · ${esc(ev.action)}${ev.session_id ? ` · ${esc(ev.session_id)}` : ""}</span>
                  <span>${esc(fmtClock(ev.ts))}</span>
                </div>
                <div>${esc(ev.summary || ev.target_id)}</div>
              </div>
            `).join("")}
          </div>
        ` : `<div style="font-size:12px;color:var(--text-3);">${L("暂无会话事件日志", "No session events recorded yet")}</div>`}
      </div>
    `;

    if (LT.canEditUi()) {
      $("drawer-content").querySelectorAll("[data-release-session]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sid = btn.dataset.releaseSession;
          const res = await LT.postJson(
            "/api/session/release",
            { session_id: sid },
            { okMsg: L(`已释放会话 ${sid}`, `Released session ${sid}`) }
          );
          if (res && res.ok) openSessionsDrawer({ defaultBranchId });
        });
      });

      $("session-claim-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const bid = String(fd.get("branch_id") || "").trim();
        const sid = String(fd.get("session_id") || "").trim();
        const res = await LT.postJson(
          "/api/session/claim",
          {
            session_id: sid,
            harness: fd.get("harness"),
            label: String(fd.get("label") || "").trim() || sid,
            intent: String(fd.get("intent") || "").trim(),
            branch_ids: bid ? [bid] : [],
          },
          { okMsg: L(`已认领会话 ${sid}`, `Claimed session ${sid}`) }
        );
        if (res && res.ok) openSessionsDrawer({ defaultBranchId });
      };

      $("session-handoff-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const sid = String(fd.get("session_id") || "").trim();
        if (!sid) return;
        const res = await LT.postJson(
          "/api/session/handoff",
          {
            session_id: sid,
            to_session_id: String(fd.get("to_session_id") || "").trim() || null,
            branch_id: String(fd.get("branch_id") || "").trim() || null,
            summary: String(fd.get("summary") || "").trim(),
            next_step: String(fd.get("next_step") || "").trim(),
            append_finding: Boolean(fd.get("append_finding")),
            close_session: Boolean(fd.get("close_session")),
          },
          { okMsg: L(`已提交交接：${sid}`, `Submitted handoff: ${sid}`) }
        );
        if (res && res.ok) openSessionsDrawer({ defaultBranchId });
      };
    }

    openDrawerShell();
  }

  /* ---------- Drawer Mode: Project Charter Editor (CAS Conflict-Safe) ---------- */
  function openCharterFormDrawer() {
    if (LT.isReadOnlyUi()) return;
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "charter_form";

    const ov = getOverview() || {};
    const ch = (ov.charter && typeof ov.charter === "object") ? ov.charter : {};
    const mot = (ch.motivation && typeof ch.motivation === "object") ? ch.motivation : {};
    const sur = (ch.survey && typeof ch.survey === "object") ? ch.survey : {};
    const con = (ch.consensus && typeof ch.consensus === "object") ? ch.consensus : {};
    const goals = (ch.goals && typeof ch.goals === "object") ? ch.goals : {};

    const motPtsTxt = (Array.isArray(mot.points) ? mot.points : []).join("\n");
    const surItemsTxt = (Array.isArray(sur.items) ? sur.items : [])
      .map((it) => [it.topic || "", it.finding || "", it.takeaway || ""].join(" | "))
      .join("\n");
    const conRulesTxt = (Array.isArray(con.rules) ? con.rules : [])
      .map((r) => [r.status || "locked", r.title || "", r.detail || ""].join(" | "))
      .join("\n");
    const msTxt = (Array.isArray(goals.milestones) ? goals.milestones : [])
      .map((m) => [m.horizon || "", m.status || "planned", m.target || "", m.metric || ""].join(" | "))
      .join("\n");
    const ngTxt = (Array.isArray(goals.non_goals) ? goals.non_goals : []).join("\n");

    let formExpectedRev = getRev();

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-planned">${LT.ico("pin")} ${L("编辑立项前置", "Edit Project Charter")}</span>
      <span style="font-size:15px;font-weight:700;">${L("动机 / 调研 / 共识 / 目标", "Motivation / Survey / Consensus / Goals")}</span>
      <span class="code-tag">rev ${esc(formExpectedRev)}</span>
    `;
    $("drawer-subtitle").textContent = L(
      "沉淀所有实验开始前的立项上下文（带 expected_rev 并发校验与自动密钥脱敏，写入 state.json）",
      "Edit pre-experiment charter context (CAS rev protected & auto-redacted)"
    );

    $("drawer-content").innerHTML = `
      <div class="d-section">
        <form id="charter-edit-form" class="form-grid">
          <div class="field full">
            <label>${LT.ico("target")} ${L("立项动机一句话（Motivation Headline）", "Motivation Headline")}</label>
            <input name="mot_headline" value="${esc(mot.headline || "")}" placeholder="${L("为什么立项？要解决什么核心业务或工程痛点？", "Why this project? What core pain point does it solve?")}" />
          </div>
          <div class="field full">
            <label>${L("立项痛点要点（每行一条）", "Motivation Points (one per line)")}</label>
            <textarea name="mot_points" style="min-height:66px;" placeholder="${L("痛点 1\n痛点 2", "Pain point 1\nPain point 2")}">${esc(motPtsTxt)}</textarea>
          </div>
          <div class="field full">
            <label>${L("动机实证来源（无则标「待负责人补充」）", "Evidence Source")}</label>
            <input name="mot_source" value="${esc(mot.source || "")}" placeholder="${L("例：业务调研 / 基线实测 / 待负责人补充", "e.g. Baseline audit / Customer benchmark")}" />
          </div>

          <div class="field full">
            <label>${LT.ico("search")} ${L("前期调研结论摘要（Survey Headline）", "Prior Survey Headline")}</label>
            <input name="sur_headline" value="${esc(sur.headline || "")}" placeholder="${L("前期业界或内部调研的核心判断", "Core takeaway from literature or prior runs")}" />
          </div>
          <div class="field full">
            <label>${L("调研条目（每行一条，格式：调研对象 | 关键发现 | 对本项目的启发）", "Survey Items (one per line: Topic | Finding | Takeaway)")}</label>
            <textarea name="sur_items" style="min-height:82px;" placeholder="${L("调研对象 | 关键事实 | 启发", "Topic | Key fact | Takeaway")}">${esc(surItemsTxt)}</textarea>
          </div>

          <div class="field full">
            <label>${LT.ico("users")} ${L("团队共识与铁律摘要（Consensus Headline）", "Team Consensus & Rules Headline")}</label>
            <input name="con_headline" value="${esc(con.headline || "")}" placeholder="${L("已拍板的团队约定与不可突破红线", "Locked evaluation protocols and non-negotiable rules")}" />
          </div>
          <div class="field full">
            <label>${L("共识条款（每行一条，格式：locked 或 evolving | 共识短标题 | 一句话说明）", "Consensus Rules (locked|evolving | Title | Detail)")}</label>
            <textarea name="con_rules" style="min-height:86px;" placeholder="${L("locked | 严禁联网评测 | 全程 --network=none 防泄漏", "locked | Offline eval only | Enforce --network=none")}">${esc(conRulesTxt)}</textarea>
          </div>

          <div class="field full">
            <label>${LT.ico("flag")} ${L("终局北极星目标（North-Star Goal）", "North-Star Goal")}</label>
            <input name="goal_north_star" value="${esc(goals.north_star || "")}" placeholder="${L("一句话定义终局交付形态", "One-line definition of target deliverable")}" />
          </div>
          <div class="field full">
            <label>${L("阶段里程碑（每行一条，格式：短期/中期/终局 | achieved/active/planned | 目标 | 量化验收标准）", "Milestones (Horizon | achieved/active/planned | Target | Metric)")}</label>
            <textarea name="goal_milestones" style="min-height:76px;" placeholder="${L("短期 | active | 完成首轮烟测 | 达标门控", "Short-term | active | Finish pilot sweep | Gate metric")}">${esc(msTxt)}</textarea>
          </div>
          <div class="field full">
            <label>${LT.ico("ban")} ${L("明确非目标（Non-Goals，每行一条）", "Explicit Non-Goals (one per line)")}</label>
            <textarea name="goal_non_goals" style="min-height:60px;" placeholder="${L("明确暂不做的边界项", "Out-of-scope items for this phase")}">${esc(ngTxt)}</textarea>
          </div>

          <div class="field full" style="margin-top:4px;">
            ${LT.renderRecorderChecklistHint ? LT.renderRecorderChecklistHint("branch") : ""}
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:8px;">
              <button type="submit" class="btn btn-primary">${LT.ico("check")} ${L("保存立项前置", "Save Project Charter")}</button>
              <button type="button" class="btn btn-ghost" id="btn-cancel-charter-form">${L("取消", "Cancel")}</button>
            </div>
            <div class="safety-note" style="margin-top:6px;">${LT.ico("shield")} ${L("仅更新本地 state.json (overview.charter) 并记录审计日志，绝不触碰远端机器", "Updates local state.json (overview.charter) & audit log only; never touches remote hosts")}</div>
          </div>
        </form>
      </div>
    `;

    $("btn-cancel-charter-form").onclick = closeDrawer;

    async function submitCharterForm(revToUse) {
      const form = $("charter-edit-form");
      if (!form) return;
      const fd = new FormData(form);
      const splitLines = (k) => String(fd.get(k) || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);

      const surItems = splitLines("sur_items").map((ln) => {
        const parts = ln.split("|").map((s) => s.trim());
        return { topic: parts[0] || "", finding: parts[1] || "", takeaway: parts.slice(2).join(" | ") };
      });
      const conRules = splitLines("con_rules").map((ln) => {
        const parts = ln.split("|").map((s) => s.trim());
        const firstLow = (parts[0] || "").toLowerCase();
        if (firstLow === "locked" || firstLow === "evolving") {
          return { status: firstLow, title: parts[1] || "", detail: parts.slice(2).join(" | ") };
        }
        return { status: "locked", title: parts[0] || "", detail: parts.slice(1).join(" | ") };
      });
      const milestones = splitLines("goal_milestones").map((ln) => {
        const parts = ln.split("|").map((s) => s.trim());
        const stLow = (parts[1] || "").toLowerCase();
        if (stLow === "achieved" || stLow === "active" || stLow === "planned") {
          return { horizon: parts[0] || "", status: stLow, target: parts[2] || "", metric: parts.slice(3).join(" | ") };
        }
        return { horizon: parts[0] || "", status: "planned", target: parts[1] || "", metric: parts.slice(2).join(" | ") };
      });

      const charter = {
        motivation: {
          headline: String(fd.get("mot_headline") || "").trim(),
          points: splitLines("mot_points"),
          source: String(fd.get("mot_source") || "").trim(),
        },
        survey: {
          headline: String(fd.get("sur_headline") || "").trim(),
          items: surItems,
        },
        consensus: {
          headline: String(fd.get("con_headline") || "").trim(),
          rules: conRules,
        },
        goals: {
          north_star: String(fd.get("goal_north_star") || "").trim(),
          milestones,
          non_goals: splitLines("goal_non_goals"),
        },
      };

      const res = await LT.postJson(
        "/api/charter",
        { expected_rev: revToUse, charter },
        {
          method: "PUT",
          okMsg: L("已保存项目立项前置", "Project Charter saved"),
          onConflict: (cRes) => {
            showDrawerConflictBanner(
              cRes,
              (newRev) => {
                formExpectedRev = newRev;
                submitCharterForm(newRev);
              },
              () => openCharterFormDrawer()
            );
          },
        }
      );
      if (res && res.ok) {
        closeDrawer();
        LT.renderAll();
      }
    }

    $("charter-edit-form").onsubmit = async (e) => {
      e.preventDefault();
      await submitCharterForm(formExpectedRev);
    };

    openDrawerShell();
  }

  /* ---------- Drawer Mode: Branch Create / Edit Form (CAS Conflict-Safe) ---------- */
  function openBranchFormDrawer({ mode, branchId = null, defaultParentId = null, prefill = null }) {
    if (LT.isReadOnlyUi()) return;
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "branch_form";

    const branches = getBranches();
    const bMap = getBranchMap();
    const editing = mode === "edit" ? bMap.get(branchId) : null;
    if (mode === "edit" && !editing) return;

    const forbiddenParents = new Set();
    if (editing) {
      forbiddenParents.add(editing.id);
      for (const d of collectBranchDescendants(editing.id)) forbiddenParents.add(d);
    }

    const parentOptions = branches.filter((b) => !forbiddenParents.has(b.id));
    const curParent = editing ? (editing.parent_id || "") : (defaultParentId || "");
    const curStatus = editing ? normBranchStatus(editing.status) : "planned";
    const curPriority = editing ? (editing.priority || "normal") : "normal";
    const curViewKind = editing ? (editing.view_kind || "summary") : "summary";
    const curFindings = editing
      ? getBranchFindings(editing).map(findingToText).join("\n")
      : (prefill && Array.isArray(prefill.findings) ? prefill.findings.map(findingToText).join("\n") : "");
    const curExecNotes = editing ? getBranchExecutionNotes(editing).join("\n") : "";
    const curNodeIds = new Set(editing && Array.isArray(editing.node_ids) ? editing.node_ids : []);
    const curAxes = new Set(editing && Array.isArray(editing.axes) ? editing.axes.map((x) => String(x).toLowerCase()) : []);
    const curHygiene = editing ? (editing.hygiene_status || "") : "";
    const allAxesDefs = getExplorationAxes();
    const allNodes = getNodes();

    const parentLabel = curParent && bMap.get(curParent) ? bMap.get(curParent).title : "";

    let formExpectedRev = getRev();

    $("drawer-title-row").innerHTML = `
      <span class="pill ${editing ? "pill-running" : "pill-planned"}">${editing ? L("编辑分支", "Edit Branch") : L("新建实验分支", "New Branch")}</span>
      <span style="font-size:15px;font-weight:700;">${esc(editing ? editing.title : (parentLabel ? L(`从「${parentLabel}」分叉`, `Fork from "${parentLabel}"`) : L("添加发散分支", "Create Branch")))}</span>
      <span class="code-tag">rev ${esc(formExpectedRev)}</span>
    `;
    $("drawer-subtitle").textContent = editing
      ? L("修改实验目的、核心结论、分支状态与高级配置（CAS 并发保护）", "Update hypothesis purpose, takeaway, status, or advanced options (CAS rev protected)")
      : L("填 4 项核心字段即可创建；更多细节可展开下方高级选项", "Fill the 4 core fields to branch immediately; expand Advanced Options for more");

    const initTitle = editing ? editing.title : ((prefill && prefill.title) || "");
    const initSub = editing ? (editing.subtitle || "") : "";
    const initPurpose = editing ? (editing.purpose || "") : ((prefill && prefill.purpose) || "");
    const initTakeaway = editing ? (editing.takeaway || "") : ((prefill && prefill.takeaway) || "");
    const initRationale = editing ? formatBranchRationale(editing) : ((prefill && prefill.rationale) || "");
    const initChanges = editing ? formatBranchChanges(editing) : ((prefill && prefill.changes) || "");
    const initGate = editing ? (editing.decision_gate || "") : "";

    $("drawer-content").innerHTML = `
      <div class="d-section">
        <form id="branch-crud-form" class="form-grid">
          <div class="field full">
            <label>${L("分支标题 *", "Branch Title *")}</label>
            <input name="title" required value="${esc(initTitle)}" placeholder="${L("例：Cosine LR 调度器消融", "e.g. Cosine LR schedule ablation")}" />
          </div>
          <div class="field full">
            <label>${L("父分支（自动防环）", "Parent Branch (cycle-safe)")}</label>
            <select name="parent_id">
              <option value="" ${!curParent ? "selected" : ""}>${L("（作为顶层根分支）", "(Top-level root branch)")}</option>
              ${parentOptions.map((p) => `
                <option value="${esc(p.id)}" ${curParent === p.id ? "selected" : ""}>${esc(p.title)} (${esc(p.id)})</option>
              `).join("")}
            </select>
          </div>
          <div class="field">
            <label>${L("分支状态", "Status")}</label>
            <select name="status">
              ${["running", "planned", "paused", "completed", "failed", "stopped", "withdrawn", "abandoned", "invalidated"].map(k => `
                <option value="${k}" ${curStatus === k ? "selected" : ""}>${esc(branchStatusLabel(k))}</option>
              `).join("")}
            </select>
          </div>
          <div class="field">
            <label>${L("优先级", "Priority")}</label>
            <select name="priority">
              ${[["P0", L("P0 主线", "P0 Main")], ["P1", L("P1 次优", "P1 High")], ["normal", L("普通", "Normal")], ["low", L("低 / 暂缓", "Low / Parked")]].map(([k, lbl]) => `
                <option value="${k}" ${curPriority === k ? "selected" : ""}>${lbl}</option>
              `).join("")}
            </select>
          </div>
          <div class="field full">
            <label>${LT.ico("target")} ${L("实验目的与关键改动（为什么要做 + 改了什么？）", "Purpose & Key Changes (Why + What changed?)")}</label>
            <input name="purpose" value="${esc(initPurpose)}" placeholder="${L("例：验证降低学习率至 1e-4 能否缓解后期过拟合", "e.g. Test if lr=1e-4 reduces late-epoch overfitting")}" />
            <input name="changes" value="${esc(initChanges)}" style="margin-top:6px;" placeholder="${L("关键变量改动（例：lr 3e-4 → 1e-4，其余超参固定）", "Key variable diff (e.g. lr 3e-4 -> 1e-4, all else fixed)")}" />
          </div>

          <details class="field full form-adv-fold" ${editing ? "open" : ""}>
            <summary>
              <span>${LT.ico("sliders")} ${L("高级选项（结论 / 发现 / 维度 / 视图 / 关联节点）", "Advanced Options (Takeaway / Findings / Axes / View / Runs)")}</span>
              ${LT.ico("chevron-right","drawer-chevron")}
            </summary>
            <div class="form-adv-body">
              <div class="field full">
                <label>${L("副标题（样本量 / 定位）", "Subtitle (sample size / scope)")}</label>
                <input name="subtitle" value="${esc(initSub)}" placeholder="${L("例：3 seeds · 50 epochs", "e.g. 3 seeds · 50 epochs")}" />
              </div>
              <div class="field full">
                <label>${LT.ico("lightbulb")} ${L("一句话核心结论 (takeaway)", "One-Line Decisive Takeaway")}</label>
                <input name="takeaway" value="${esc(initTakeaway)}" placeholder="${L("例：验证损失降至 0.38 (-0.06)，设为新默认配置", "e.g. Val loss improved to 0.38 (-0.06); promote to default")}" />
              </div>
              <div class="field full">
                <label>${L("触发背景 / 依据 (rationale)", "Trigger / Rationale (optional)")}</label>
                <input name="rationale" value="${esc(initRationale)}" placeholder="${L("例：上游基线在 epoch 15 后出现验证集震荡", "e.g. Upstream baseline oscillated after epoch 15")}" />
              </div>
              <div class="field full">
                <label>${L("关键发现（每行一条，支持「【标签】主旨：数据」）", "Key Findings (one per line, supports [Tag] Headline: detail)")}</label>
                <textarea name="findings" style="min-height:76px;" placeholder="${L("【结论】主旨：关键实测数据&#10;【根因】主旨：核心归因", "[Result] Headline: key measured delta&#10;[Root Cause] Headline: underlying reason")}">${esc(curFindings)}</textarea>
              </div>
              <div class="field full">
                <label>${LT.ico("file-text")} ${L("过程记录与执行细节（默认折叠）", "Execution Notes & Audit Details (folded)")}</label>
                <textarea name="execution_notes" style="min-height:56px;" placeholder="${L("例：commit SHA / 集群队列 / 核验记录", "e.g. commit SHA / queue logs / audit checks")}">${esc(curExecNotes)}</textarea>
              </div>
              <div class="field full">
                <label>${L("判定门槛 (decision_gate)", "Decision Gate (Go / No-Go criteria)")}</label>
                <input name="decision_gate" value="${esc(initGate)}" placeholder="${L("例：若优于基线 ≥2% 则全量验证，否则止损", "e.g. Scale up if beats baseline by >=2%, else stop")}" />
              </div>
              <div class="field">
                <label>${L("卡片视图 (view_kind)", "Card View Style")}</label>
                <select name="view_kind">
                  ${[["summary", L("摘要 + 关键发现", "Summary + Findings")], ["comparison_table", L("对照数据表", "Comparison Table")], ["ablation", L("消融矩阵 + 瀑布", "Ablation Matrix + Waterfall")], ["baseline_bars", L("横向柱状对比", "Baseline Bars")], ["smoke_list", L("紧凑清单", "Smoke List")], ["matrix_2x2", L("2×2 因子矩阵", "2×2 Matrix")], ["metric_table", L("多指标表", "Metric Table")]].map(([k, lbl]) => `
                    <option value="${k}" ${curViewKind === k ? "selected" : ""}>${lbl}</option>
                  `).join("")}
                </select>
              </div>
              <div class="field">
                <label>${L("清理策略 (hygiene_status)", "Hygiene Policy")}</label>
                <select name="hygiene_status">
                  <option value="" ${curHygiene !== "parked_intentional" ? "selected" : ""}>${L("常规活跃", "Active (Normal)")}</option>
                  <option value="parked_intentional" ${curHygiene === "parked_intentional" ? "selected" : ""}>${L("有意暂缓（免僵尸提醒）", "Intentionally Parked")}</option>
                </select>
              </div>
              <div class="field full">
                <label>${L("探索维度 / 轴标签（点击多选）", "Exploration Axes (multi-select)")}</label>
                <div class="parent-picker" id="branch-axes-picker">
                  ${allAxesDefs.map((ax) => `
                    <span class="pp-chip ${curAxes.has(ax.id) ? "selected" : ""}" data-aid="${esc(ax.id)}" title="${esc(ax.desc || "")}">${LT.ico("compass")} ${esc(L(ax.label, ax.en))}</span>
                  `).join("")}
                </div>
              </div>
              ${allNodes.length ? `
                <div class="field full">
                  <label>${L("关联实验节点（点击切换）", "Linked Runs (click to toggle)")}</label>
                  <div class="parent-picker" id="branch-node-picker">
                    ${allNodes.map((n) => `
                      <span class="pp-chip mono ${curNodeIds.has(n.id) ? "selected" : ""}" data-nid="${esc(n.id)}" title="${esc(plainName(n))}">${esc(n.id)}</span>
                    `).join("")}
                  </div>
                </div>
              ` : ""}
            </div>
          </details>

          <div class="field full" style="margin-top:4px;">
            ${LT.renderRecorderChecklistHint ? LT.renderRecorderChecklistHint("branch") : ""}
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:8px;">
              <button type="submit" class="btn btn-primary">${LT.ico(editing ? "check" : "plus")} ${editing ? L("保存分支修改", "Save Changes") : L("创建分支", "Create Branch")}</button>
              <button type="button" class="btn btn-ghost" id="btn-cancel-branch-form">${L("取消", "Cancel")}</button>
            </div>
            <div class="safety-note" style="margin-top:6px;">${LT.ico("shield")} ${L("仅更新本地 state.json（CAS 并发校验），绝不影响远端运行进程", "Updates local state.json only (CAS rev checked); never touches remote jobs")}</div>
          </div>
        </form>
      </div>
    `;

    const axesPicker = $("branch-axes-picker");
    if (axesPicker) {
      axesPicker.querySelectorAll(".pp-chip").forEach((c) => {
        c.onclick = () => c.classList.toggle("selected");
      });
    }
    const nodePicker = $("branch-node-picker");
    if (nodePicker) {
      nodePicker.querySelectorAll(".pp-chip").forEach((c) => {
        c.onclick = () => c.classList.toggle("selected");
      });
    }

    $("btn-cancel-branch-form").onclick = closeDrawer;

    async function submitBranchForm(revToUse) {
      const form = $("branch-crud-form");
      if (!form) return;
      const fd = new FormData(form);
      const rawFindings = String(fd.get("findings") || "");
      const findingsList = rawFindings.split(/\r?\n/).map(parseFindingLineInput).filter(Boolean);
      const rawExecNotes = String(fd.get("execution_notes") || "");
      const execNotesList = rawExecNotes.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
      const rawParent = String(fd.get("parent_id") || "").trim();
      const nextStatus = String(fd.get("status") || "planned");
      const pickedAxes = axesPicker
        ? [...axesPicker.querySelectorAll(".pp-chip.selected")].map((c) => c.dataset.aid)
        : [];
      const pickedNodes = nodePicker
        ? [...nodePicker.querySelectorAll(".pp-chip.selected")].map((c) => c.dataset.nid)
        : [];

      const body = {
        expected_rev: revToUse,
        title: String(fd.get("title") || "").trim(),
        subtitle: String(fd.get("subtitle") || "").trim(),
        parent_id: rawParent || null,
        status: nextStatus,
        priority: String(fd.get("priority") || "normal"),
        view_kind: String(fd.get("view_kind") || "summary"),
        purpose: String(fd.get("purpose") || "").trim(),
        takeaway: String(fd.get("takeaway") || "").trim(),
        rationale: String(fd.get("rationale") || "").trim(),
        changes: String(fd.get("changes") || "").trim(),
        findings: findingsList,
        execution_notes: execNotesList,
        decision_gate: String(fd.get("decision_gate") || "").trim(),
        axes: pickedAxes,
        hygiene_status: String(fd.get("hygiene_status") || "").trim(),
        node_ids: pickedNodes,
      };

      const endpoint = editing ? "/api/branch/update" : "/api/branch/create";
      if (editing) body.id = editing.id;
      const okMsg = editing ? L(`已更新分支：${body.title}`, `Updated branch: ${body.title}`) : L(`已新建分支：${body.title}`, `Created branch: ${body.title}`);

      const res = await LT.postJson(endpoint, body, {
        okMsg,
        onConflict: (cRes) => {
          showDrawerConflictBanner(
            cRes,
            (newRev) => {
              formExpectedRev = newRev;
              submitBranchForm(newRev);
            },
            () => {
              if (editing && !getBranchMap().has(editing.id)) {
                closeDrawer();
              } else {
                openBranchFormDrawer({ mode, branchId, defaultParentId, prefill });
              }
            }
          );
        },
      });

      if (res && res.ok) {
        if (!editing && ui.branchFilter !== "all" && !branchMatchesFilter({ status: nextStatus }, ui.branchFilter)) {
          ui.branchFilter = "all";
        }
        closeDrawer();
        LT.renderAll();
      }
    }

    $("branch-crud-form").onsubmit = async (e) => {
      e.preventDefault();
      await submitBranchForm(formExpectedRev);
    };

    openDrawerShell();
  }

  /* ---------- Drawer Mode: Branch Delete Confirm (CAS Conflict-Safe) ---------- */
  function openBranchDeleteDrawer(branchId) {
    if (LT.isReadOnlyUi()) return;
    const bMap = getBranchMap();
    const target = bMap.get(branchId);
    if (!target) return;

    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "branch_delete";

    const branches = getBranches();
    const branchParents = (b) => [...new Set(b.parent_ids?.length ? b.parent_ids : (b.parent_id ? [b.parent_id] : []))];
    const directKids = branches.filter((b) => branchParents(b).includes(branchId));
    const cascadeRemoved = new Set([branchId]);
    let previousSize;
    do {
      previousSize = cascadeRemoved.size;
      for (const b of branches) {
        if (cascadeRemoved.has(b.id)) continue;
        const parents = branchParents(b);
        if (parents.length && parents.every((id) => cascadeRemoved.has(id))) cascadeRemoved.add(b.id);
      }
    } while (cascadeRemoved.size !== previousSize);
    const cascadeCount = cascadeRemoved.size - 1;
    const preservedKids = directKids.filter((b) => !cascadeRemoved.has(b.id));
    const st = normBranchStatus(target.status);
    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
    let formExpectedRev = getRev();

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-invalidated">${LT.ico("trash")} ${L("删除实验分支", "Delete Branch")}</span>
      <span style="font-size:15px;font-weight:700;">${esc(target.title)}</span>
    `;
    $("drawer-subtitle").textContent = L("确认移除方式（仅操作本地看板，不触碰远端实验）", "Choose how to remove this branch (local cockpit state only; never affects remote runs)");

    $("drawer-content").innerHTML = `
      <div class="d-section">
        <div class="d-sec-title">${LT.ico("trash")} ${L("待删除分支", "Target Branch")}</div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>
          <span style="font-weight:600;">${esc(target.title)}</span>
          <span class="code-tag">${esc(target.id)}</span>
        </div>
        ${target.subtitle ? `<div style="font-size:12px;color:var(--text-2);">${esc(target.subtitle)}</div>` : ""}
      </div>

      <form id="branch-delete-form" class="d-section">
        ${directKids.length > 0 ? `
          <div class="d-sec-title">${LT.ico("git-branch")} ${L(`该分支下有 ${directKids.length} 个直接子分支`, `${directKids.length} direct child branch(es)`)}</div>
          <label class="radio-option">
            <input type="radio" name="del_mode" value="reparent" checked />
            <div>
              <div style="font-weight:600;color:var(--text);">${L("仅删此分支，子分支安全上挂（推荐）", "Delete this branch only & reparent children (Recommended)")}</div>
              <div style="font-size:11.5px;color:var(--text-2);">
                ${L(
                  "子分支保留其他父分支，并继承此分支的父分支。没有父分支时成为根分支。",
                  "Children keep their other parents and inherit this branch’s parents. Children without parents become roots."
                )}
              </div>
            </div>
          </label>
          <label class="radio-option">
            <input type="radio" name="del_mode" value="cascade" />
            <div>
              <div style="font-weight:600;color:var(--pill-fail-text);">${L("级联删除", "Cascade delete")}</div>
              <div style="font-size:11.5px;color:var(--text-2);">
                ${L(
                  `移除此分支及 ${cascadeCount} 个后代分支（共删除 ${cascadeRemoved.size} 条）。`,
                  `Remove this branch and ${cascadeCount} descendant(s) (${cascadeRemoved.size} total).`
                )}
                ${preservedKids.map((kid) => {
                  const remaining = branchParents(kid).filter((id) => !cascadeRemoved.has(id)).map(esc).join(", ");
                  return `<div>${L(`保留 ${esc(kid.id)}，仍有父分支 ${remaining}。`, `Keep ${esc(kid.id)} (remaining parent(s): ${remaining}).`)}</div>`;
                }).join("")}
              </div>
            </div>
          </label>
        ` : `
          <div style="font-size:12.5px;color:var(--text-2);">${L("该分支无子分支，可直接移除。", "This branch has no child branches and can be removed directly.")}</div>
          <input type="hidden" name="del_mode" value="reparent" />
        `}

        <div class="safety-note" style="margin-top:4px;">
          ${LT.ico("shield")} ${L("仅从本地看板 <code>state.json</code> 移除分支记录，绝不影响远端进程或原始数据文件。", "Removes branch record from local <code>state.json</code> only; never touches remote jobs or raw files.")}
        </div>

        <div style="display:flex;align-items:center;gap:8px;margin-top:6px;">
          <button type="submit" class="btn btn-rose">${LT.ico("trash")} ${L("确认删除", "Confirm Delete")}</button>
          <button type="button" class="btn btn-ghost" id="btn-cancel-del">${L("取消", "Cancel")}</button>
        </div>
      </form>
    `;

    $("btn-cancel-del").onclick = closeDrawer;

    async function submitDelete(revToUse) {
      const form = $("branch-delete-form");
      if (!form) return;
      const fd = new FormData(form);
      const mode = String(fd.get("del_mode") || "reparent");
      const res = await LT.postJson(
        "/api/branch/delete",
        { id: target.id, mode, expected_rev: revToUse },
        {
          okMsg: L(`已删除分支：${target.title}`, `Deleted branch: ${target.title}`),
          onConflict: (cRes) => {
            showDrawerConflictBanner(
              cRes,
              (newRev) => { formExpectedRev = newRev; submitDelete(newRev); },
              () => {
                if (!getBranchMap().has(target.id)) closeDrawer();
                else openBranchDeleteDrawer(target.id);
              }
            );
          },
        }
      );
      if (res && res.ok) {
        closeDrawer();
        LT.renderAll();
      }
    }

    $("branch-delete-form").onsubmit = async (e) => {
      e.preventDefault();
      await submitDelete(formExpectedRev);
    };

    openDrawerShell();
  }

  function openNodeDrawer(nodeId) {
    const nodeMap = getNodeMap();
    const n = nodeMap.get(nodeId);
    if (!n) return;

    ui.selectedNodeId = nodeId;
    ui.selectedBranchId = null;
    ui.drawerMode = "node";
    document.querySelectorAll(".sc-row").forEach((r) => r.classList.toggle("is-selected", r.dataset.nodeId === nodeId));

    const meta = getMeta();
    const pm = meta.primary_metric;
    const secs = meta.secondary_metrics || [];
    const compKey = pm.completed_key || "completed";
    const totalKey = pm.denominator_key || "total";

    const badge = getOutcomeBadge(n);
    const m = n.metrics || {};
    const rem = n.remote || {};
    const grave = isGraveNode(n);
    const stages = getStages();
    const otherNodes = getNodes().filter((x) => x.id !== n.id);
    const selectedParents = new Set(Array.isArray(n.parents) ? n.parents : []);
    let formExpectedRev = getRev();

    const isHlNode = Boolean(n.highlighted);
    const nHlColor = hlColorOf(n.highlight_color);
    $("drawer-title-row").innerHTML = `
      ${isHlNode ? `<span class="pill hl-pill hl-${nHlColor}">${LT.ico("star")} ${L("重点", "Focus")}</span>` : ""}
      <span class="drawer-entity-title">${esc(plainName(n))}</span>
      <span class="code-tag">${esc(n.id)}</span>
      <span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>
      ${n.is_baseline ? `<span class="pill pill-base">${LT.ico("flag")} ${esc(meta.baseline_label)}</span>` : ""}
      ${n.priority === "P0" && !grave ? `<span class="pill pill-p0">${LT.ico("flag")} P0</span>` : ""}
      ${n.cohort ? `<span class="cohort-tag">${esc(n.cohort)}</span>` : ""}
    `;
    $("drawer-subtitle").textContent = n.title || n.id;

    const parentChips = (n.parents || []).length
      ? (n.parents || []).map((pid) => {
          const pn = nodeMap.get(pid);
          return `<button type="button" class="parent-link-chip" data-jump-parent="${esc(pid)}">${LT.ico("git-branch")} ${esc(pn ? plainName(pn) : pid)} <span class="mono">(${esc(pid)})</span></button>`;
        }).join(" ")
      : (n.is_baseline
        ? `<span style="color:var(--text-3)">${L("基线起点 / 无上游", "Baseline root / No parent")}</span>`
        : `<span class="ho-missing-tag">${LT.ico("alert")} ${L("未声明上游因果节点（不按记录先后推断父子关系）", "No parent run declared (order does not imply causality)")}</span>`);

    // Render recorded metrics only. The same values and units are used in both modes.
    const metrics = [[pm.label, fmtPrimaryLabel(n)]];
    if (isNum(m[compKey]) && isNum(m[totalKey])) metrics.push([L("进度", "Progress"), `${m[compKey]}/${m[totalKey]}`]);
    for (const s of secs) {
      if (isNum(m[s.key])) metrics.push([s.label || s.key, fmtSecondaryVal(n, s)]);
    }
    if (isNum(m.passed_raw) && m.passed_raw !== m[pm.numerator_key]) {
      metrics.push([L("含快照", "Raw"), `${m.passed_raw}/${isNum(m[totalKey]) ? m[totalKey] : "—"}`]);
    }
    const metricsSummary = `<dl class="drawer-metrics">${metrics.map(([label, value]) =>
      `<div class="drawer-metric"><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`
    ).join("")}</dl>${m.extra ? `<div class="drawer-extra">${L("补充", "Extra")} · ${esc(m.extra)}</div>` : ""}`;

    const humanMode = LT.isHumanMode && LT.isHumanMode();
    const fpChips = [];
    if (n.tier === "raw") fpChips.push(`<span class="fp-chip mono">tier=raw</span>`);
    if (n.git_diff_hash) {
      const shortHash = String(n.git_diff_hash).slice(0, 10);
      const diffLbl = n.git_diff_status ? `diff:${esc(n.git_diff_status)} · ${esc(shortHash)}` : `diff:${esc(shortHash)}`;
      fpChips.push(`<span class="fp-chip mono" title="${L("工作区代码 Diff 哈希", "Working tree git diff hash")}">${diffLbl}</span>`);
    } else if (n.git_diff_status === "clean") {
      fpChips.push(`<span class="fp-chip is-ok mono" title="${L("工作区干净（无未提交代码改动）", "Clean working tree")}">diff:clean</span>`);
    } else if (n.git_diff_status) {
      fpChips.push(`<span class="fp-chip is-warn mono">diff:${esc(n.git_diff_status)}</span>`);
    }
    if (n.dataset_hash) fpChips.push(`<span class="fp-chip mono" title="${L("评测集文件哈希", "Dataset fingerprint")}">data:${esc(String(n.dataset_hash).slice(0, 10))}</span>`);
    if (n.params_hash) fpChips.push(`<span class="fp-chip mono" title="${L("合并超参哈希", "Merged params fingerprint")}">params:${esc(String(n.params_hash).slice(0, 10))}</span>`);
    if (n.item_results_path) fpChips.push(`<span class="fp-chip is-ok mono" title="${esc(n.item_results_path)}">✓ ${L("支持逐题对比", "Item Diff Ready")}</span>`);
    if (n.fact_mutated) {
      const mcnt = Number(n.fact_mutation_count || 1);
      fpChips.push(`<span class="fp-chip is-warn mono" title="${L("终态实测指标封存后曾被修改", "Sealed terminal metrics were modified after sealing")}">${LT.ico("alert")} ${L(`事实改写 ×${mcnt}`, `Fact Mutated ×${mcnt}`)}</span>`);
    } else if (n.fact_sealed) {
      fpChips.push(`<span class="fp-chip is-ok mono" title="${L("终态实测指标已封存且完整", "Terminal measured metrics sealed & intact")}">${LT.ico("lock")} ${L("事实已封存", "Fact Sealed")}</span>`);
    }
    const fpHtml = fpChips.length ? `<div class="meta-chip-row" style="margin-top:6px;">${fpChips.join("")}</div>` : "";
    const nodeDirsHtml = renderEntityDirectivesSection("node", n.id, plainName(n));
    const pairedRef = resolveNodePairedRef(n, nodeMap);
    const canInlinePaired = Boolean(!ui.staticMode && n.item_results_path && pairedRef && pairedRef.node && pairedRef.node.item_results_path && pairedRef.node.id !== n.id);
    const nodePairedSlotHtml = canInlinePaired
      ? `<div id="node-paired-diff-slot" class="paired-diff-box" style="margin:6px 0 0;"><span style="color:var(--text-3);font-size:12px;">${LT.ico("clock")} ${L("正在加载相对基线的逐题净变化…", "Loading per-item net diff vs baseline…")}</span></div>`
      : "";

    if (humanMode) {
      const filteredCavs = activeCaveats(n);
      $("drawer-content").innerHTML = `
        <div class="d-section" data-toc-label="${L("实测结果", "Result")}">
          <div class="d-sec-title">${LT.ico("chart")} ${L("实测结果与配对增量", "Measured Result & Paired Delta")}</div>
          ${metricsSummary}
          ${renderPairedControlRow(n, pairedRef, pm)}
          ${renderNodeStatsGrid(n)}
          ${n.confidence_label ? `<div style="font-size:11.5px;color:var(--text-2);margin-top:4px;">${L("可信度说明：", "Confidence: ")}<span style="color:var(--text)">${esc(n.confidence_label)}</span></div>` : ""}
          ${nodePairedSlotHtml}
          ${n.fact_mutated ? `<div class="card-grave-reason" style="margin-top:6px;">${LT.ico("alert")} ${L(`注意：该终态节点指标在封存后曾被修改（×${Number(n.fact_mutation_count || 1)}），建议切至 Harness 视图核对审计日志。`, `Warning: Sealed terminal metrics were mutated (×${Number(n.fact_mutation_count || 1)}). Check Harness View for audit details.`)}</div>` : ""}
          ${grave && n.graveyard_reason ? `<div class="card-grave-reason" style="margin-top:6px;">${LT.ico("archive")} ${L("作废原因：", "Invalidation Reason: ")}${esc(n.graveyard_reason)}</div>` : ""}
          ${n.withdrawal_reason ? `<div class="card-grave-reason" style="margin-top:6px;">${LT.ico("history")} ${L("撤回原因：", "Withdrawal Reason: ")}${esc(n.withdrawal_reason)}</div>` : ""}
          ${n.stop_reason ? `<div class="card-grave-reason" style="margin-top:6px;">${LT.ico("stop")} ${L("停止/失败原因：", "Stop / Failure Reason: ")}${esc(n.stop_reason)}</div>` : ""}
          ${filteredCavs.length ? `<div style="display:flex;flex-direction:column;gap:4px;margin-top:6px;">${filteredCavs.map((c) => `<div style="font-size:11.5px;color:var(--pill-queue-text);background:var(--amber-bg);border:1px solid var(--amber-border);border-radius:5px;padding:4px 8px;">• ${esc(c)}</div>`).join("")}</div>` : ""}
        </div>
        ${renderNodeBreakdownsSection(n)}
        ${renderNodeFailureModesSection(n)}
        ${drawerReports(n, false)}
        ${nodeDirsHtml}
        <details class="d-section drawer-fold">
          <summary class="drawer-fold-sum">
            <span>${LT.ico("sliders")} ${L("展开技术细节（假设 / 配置 / 物理指纹 / 路径）", "Technical Details (Hypothesis / Diff / Fingerprints / Path)")}</span>
            ${LT.ico("chevron-right","drawer-chevron")}
          </summary>
          <div class="drawer-fold-body">
            ${fpHtml}
            <div class="kv-grid" style="margin-top:6px;">
              ${n.hypothesis ? `<span class="kv-k">${L("假设", "Hypothesis")}</span><div class="kv-v">${esc(n.hypothesis)}</div>` : ""}
              ${n.config_diff ? `<span class="kv-k">${L("配置差异", "Config Diff")}</span><div class="kv-v">${formatConfigDiff(n.config_diff)}</div>` : ""}
              ${n.git_commit ? `<span class="kv-k">Git</span><div class="kv-v mono">${esc(n.git_commit)}${n.git_dirty ? " · dirty" : ""}</div>` : ""}
              ${(rem.path || rem.queue_dir) ? `<span class="kv-k">${L("路径", "Path")}</span><div class="kv-v mono" style="font-size:11px;word-break:break-all;">${esc(rem.path || rem.queue_dir)}</div>` : ""}
            </div>
          </div>
        </details>
        <div class="d-section" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <span style="font-size:11.5px;color:var(--text-3);">${L("查看完整可比性审计、物理指纹或本地编辑控件？", "Need full comparability audit, raw metadata, or local edit controls?")}</span>
          <button type="button" class="btn btn-sm btn-ghost" data-switch-harness="1">${LT.ico("cpu")} ${L("切至 Harness 视图", "Switch to Harness View")}</button>
        </div>
      `;
    } else {
      $("drawer-content").innerHTML = `
      <div class="drawer-actions">
        ${LT.canEditUi() ? `<button type="button" class="btn btn-sm ${isHlNode ? "btn-amber" : "btn-ghost"}" id="btn-node-highlight">${isHlNode ? `${LT.ico("star")} ${L("已高亮", "Highlighted")}` : `${LT.ico("star")} ${L("重点高亮", "Highlight")}`}</button>` : ""}
        <button type="button" class="btn btn-primary" id="btn-copy-ctx">${LT.ico("copy")} ${L("复制对齐上下文", "Copy Run Context")}</button>
        ${LT.canEditUi() && !grave ? `
          <button type="button" class="btn btn-amber btn-sm" id="btn-quick-p0">${n.priority === "P0" ? L("取消 P0", "Unset P0") : L("设为 P0", "Set P0")}</button>
          <button type="button" class="btn btn-emerald btn-sm" id="btn-quick-base">${n.is_baseline ? L(`已是${esc(meta.baseline_label)}`, `Current ${esc(meta.baseline_label)}`) : L(`设为${esc(meta.baseline_label)}`, `Set ${esc(meta.baseline_label)}`)}</button>
        ` : ""}
      </div>
      ${renderEntityHighlightBar("node", n)}
      ${drawerReports(n, true)}
      ${nodeDirsHtml}

      <div class="d-section" data-toc-label="${L("因果假设", "Hypothesis")}">
        <div class="d-sec-title">${LT.ico("git-branch")} ${L("因果与假设", "Lineage & Hypothesis")}</div>
        <div class="kv-grid">
          <span class="kv-k">${L("上游来源", "Parent(s)")}</span><div class="kv-v">${parentChips}</div>
          <span class="kv-k">${L("变轨触发", "Trigger")}</span><div class="kv-v">${n.pivot_badge ? esc(n.pivot_badge) : `<span style="color:var(--text-3)">—</span>`}</div>
          <span class="kv-k">${L("研究假设", "Hypothesis")}</span><div class="kv-v">${n.hypothesis ? esc(n.hypothesis) : `<span style="color:var(--text-3)">—</span>`}</div>
          <span class="kv-k">${L("配置差异", "Config Diff")}</span><div class="kv-v">${formatConfigDiff(n.config_diff)}</div>
        </div>
      </div>

      <div class="d-section" data-toc-label="${L("实测指标", "Metrics")}">
        <div class="d-sec-title">${LT.ico("chart")} ${L("实测指标与统计口径", "Measured Metrics & Protocol")}</div>
        ${metricsSummary}
        ${fpHtml}
        ${(() => {
          const sig = resolveNodeSignal(n);
          const snrHtml = renderSignalPill(n);
          if (!snrHtml) return "";
          return `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">${snrHtml}${sig && sig.verdict ? `<span style="font-size:11.5px;color:var(--text-body);">${esc(sig.verdict)}</span>` : ""}</div>`;
        })()}
        ${(() => {
          const nc = LT.getNodeComparability ? LT.getNodeComparability(n) : null;
          if (!nc) return "";
          const dirTxt = pm.higher_is_better === false ? L("↓ 越低越好", "↓ Lower is better") : L("↑ 越高越好", "↑ Higher is better");
          const isScalarPm = pm.kind === "scalar";
          const sampleLbl = isScalarPm ? L("评测样本覆盖", "Eval Coverage") : L("样本量/分母", "Denom/n");
          const emInfo = LT.formatEvalMethodDisplay ? LT.formatEvalMethodDisplay(nc) : { text: nc.eval_method || "", isDefault: false, isMissing: !nc.eval_method };
          const miss = Array.isArray(nc.missing_fields) ? nc.missing_fields : [];
          return `
            <div class="node-comp-box">
              <div class="node-comp-chips">
                ${LT.fmtScopeChip ? LT.fmtScopeChip(nc.eval_scope) : ""}
                ${LT.fmtModeChip ? LT.fmtModeChip(nc.eval_mode) : ""}
                <span class="comp-chip mono">${L("口径", "Cohort")}: ${esc(nc.cohort || L("未登记", "Missing"))}</span>
                <span class="comp-chip mono">${esc(sampleLbl)}: ${nc.sample_size != null ? esc(nc.sample_size) : L("未登记", "Missing")}${nc.denominator_label ? ` (${esc(nc.denominator_label)})` : ""}</span>
                <span class="comp-chip mono">${L("方向", "Dir")}: ${esc(dirTxt)}</span>
                ${nc.budget ? `<span class="comp-chip mono">${L("预算", "Budget")}: ${esc(nc.budget)}</span>` : `<span class="comp-chip is-missing">${L("预算未标", "Budget ?")}</span>`}
              </div>
              ${emInfo.text ? `<div class="${emInfo.isDefault ? "comp-default-note" : ""}" style="font-size:11px;color:${emInfo.isDefault ? "var(--pill-queue-text)" : "var(--text-2)"};margin-top:4px;"><b>${L("评测方式：", "Eval Method: ")}</b>${esc(emInfo.text)}</div>` : ""}
              ${miss.length ? `<div style="font-size:11px;color:var(--pill-queue-text);margin-top:4px;overflow-wrap:anywhere;">${LT.ico("alert")} ${L("缺少可比元数据：", "Missing comparability metadata: ")}<span class="mono">${esc(miss.join(", "))}</span></div>` : ""}
            </div>`;
        })()}
        ${renderPairedControlRow(n, pairedRef, pm)}
        ${nodePairedSlotHtml}
        ${renderNodeStatsGrid(n)}
        ${n.confidence_label ? `<div style="font-size:11.5px;color:var(--text-2);">${L("可信度：", "Confidence: ")}<span style="color:var(--text)">${esc(n.confidence_label)}</span></div>` : ""}
        ${grave && n.graveyard_reason ? `<div class="card-grave-reason">${LT.ico("archive")} ${L("作废原因：", "Invalidation Reason: ")}${esc(n.graveyard_reason)}</div>` : ""}
        ${n.withdrawal_reason ? `<div class="card-grave-reason">${LT.ico("history")} ${L("撤回原因：", "Withdrawal Reason: ")}${esc(n.withdrawal_reason)}</div>` : ""}
        ${n.stop_reason ? `<div class="card-grave-reason">${LT.ico("stop")} ${L("停止/失败原因：", "Stop / Failure Reason: ")}${esc(n.stop_reason)}</div>` : ""}
        ${(() => {
          const filteredCavs = activeCaveats(n);
          return filteredCavs.length ? `
          <div style="display:flex;flex-direction:column;gap:4px;">
            ${filteredCavs.map((c) => `<div style="font-size:11.5px;color:var(--pill-queue-text);background:var(--amber-bg);border:1px solid var(--amber-border);border-radius:5px;padding:4px 8px;">• ${esc(c)}</div>`).join("")}
          </div>` : "";
        })()}
      </div>

      ${renderNodeBreakdownsSection(n)}

      ${(() => {
        const mergedParams = { ...(n.hyperparams || {}), ...(n.params || {}) };
        const hasMetaChips = Boolean(n.external_url || n.git_commit || n.seed !== undefined || n.group || n.command);
        if (!Object.keys(mergedParams).length && !hasMetaChips) return "";
        return `
        <div class="d-section" data-toc-label="${L("超参溯源", "Params & Git")}">
          <div class="d-sec-title">${LT.ico("sliders")} ${L("超参、代码版本与外部追踪", "Params, Reproducibility & Tracker Links")}</div>
          ${hasMetaChips ? `
            <div class="meta-chip-row">
              ${n.external_url ? `<a class="ext-url-chip" href="${esc(n.external_url)}" target="_blank" rel="noopener noreferrer">${LT.ico("external")} ${L("打开外部实验页", "Open External Run")}</a>` : ""}
              ${n.git_commit ? `<span class="git-sha-chip mono ${n.git_dirty ? "is-dirty" : ""}" title="${n.git_dirty ? L("工作区有未提交改动", "Dirty working tree") : L("干净提交", "Clean commit")}">git ${esc(n.git_commit)}${n.git_dirty ? " · dirty" : ""}</span>` : ""}
              ${(n.seed !== undefined && n.seed !== null && n.seed !== "") ? `<span class="pill pill-muted mono">seed=${esc(n.seed)}</span>` : ""}
              ${n.group ? `<span class="pill pill-planned mono">group=${esc(n.group)}</span>` : ""}
            </div>` : ""}
          ${n.command ? `<div class="live-log mono" style="margin-top:6px;">$ ${esc(n.command)}</div>` : ""}
          ${Object.keys(mergedParams).length ? renderProtocolGrid(mergedParams) : ""}
        </div>`;
      })()}

      ${renderNodeFailureModesSection(n)}

      ${Array.isArray(n.artifacts) && n.artifacts.length ? `
        <div class="d-section" data-toc-label="${L("复现资产", "Artifacts")}">
          <div class="d-sec-title">${LT.ico("box")} ${L("可复现资产与权重路径", "Reproducible Artifacts & Checkpoints")}</div>
          <div class="art-list">
            ${n.artifacts.map((art, idx) => {
              if (typeof art === "string") {
                return `
                  <div class="art-item">
                    <div class="art-path-row">
                      <div class="art-path mono">${esc(art)}</div>
                      <button type="button" class="copy-mini-btn" data-copy-art="${idx}">${LT.ico("copy")} ${L("复制", "Copy")}</button>
                    </div>
                  </div>`;
              }
              return `
                <div class="art-item">
                  <div class="art-head">
                    <span class="art-label">${esc(art.label || "Artifact")}</span>
                    ${art.note ? `<span class="art-note">${esc(art.note)}</span>` : ""}
                  </div>
                  <div class="art-path-row">
                    <div class="art-path mono">${esc(art.path || "")}</div>
                    ${art.path ? `<button type="button" class="copy-mini-btn" data-copy-art="${idx}">${LT.ico("copy")} ${L("复制", "Copy")}</button>` : ""}
                  </div>
                </div>`;
            }).join("")}
          </div>
        </div>` : ""}

      <div class="d-section" data-toc-label="${L("远端定位", "Remote")}">
        <div class="d-sec-title">${LT.ico("server")} ${L("远端执行与会话定位", "Execution & Session Location")}</div>
        <div class="kv-grid">
          <span class="kv-k">${L("宿主 / 端口", "Host / Ports")}</span>
          <div class="kv-v mono">${esc(rem.host || "—")}${rem.ports ? ` · :${esc(rem.ports)}` : ""}${rem.pid ? ` · PID ${esc(rem.pid)}` : ""}</div>
          <span class="kv-k">${L("远端路径", "Path")}</span>
          <div class="kv-v mono" style="font-size:11px;color:var(--text-2);display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
            <span style="word-break:break-all;">${esc(rem.path || rem.queue_dir || "—")}</span>
            ${(rem.path || rem.queue_dir) ? `<button type="button" class="copy-mini-btn" id="btn-copy-remote-path">${LT.ico("copy")} ${L("复制", "Copy")}</button>` : ""}
          </div>
          <span class="kv-k">${L("发起会话", "Session")}</span>
          <div class="kv-v mono" style="font-size:11.5px;">${esc(n.session_id || "—")}</div>
          <span class="kv-k">${L("远端核实", "Verified")}</span>
          <div class="kv-v mono" style="font-size:11.5px;" ${n.remote_updated_at ? `data-live-ts="${esc(n.remote_updated_at)}"` : ""}>${esc(fmtVerifiedTime(n.remote_updated_at))}</div>
        </div>
        ${n.live_detail ? `<div class="live-log mono">${esc(n.live_detail)}</div>` : ""}
      </div>

      ${LT.canEditUi() ? `<details class="d-section drawer-fold" data-node-edit-fold="1" data-toc-label="${L("本地管理", "Edit")}">
        <summary class="drawer-fold-sum">
          <span>${L("本地意图管理", "Local Run Management")}</span>
          <span class="pill pill-muted">${L("修改状态 / 备注 / 墓地 ▾", "Edit / Graveyard ▾")}</span>
        </summary>
        <div class="drawer-fold-body">
        <form id="edit-node-form" class="form-grid">
          <div class="field">
            <label>${L("状态", "Status")}</label>
            <select name="status">
              ${["running", "queued", "completed", "done", "paused", "stopped", "planned", "blocked", "failed", "withdrawn", "invalidated"].map((k) => {
                return `<option value="${k}" ${n.status === k ? "selected" : ""}>${nodeStatusLabel(k)} (${k})</option>`;
              }).join("")}
            </select>
          </div>
          <div class="field">
            <label>${L("优先级", "Priority")}</label>
            <select name="priority">
              ${["P0", "P1", "baseline", "normal", "low"].map((p) =>
                `<option value="${p}" ${(n.priority || "normal") === p ? "selected" : ""}>${p}</option>`
              ).join("")}
            </select>
          </div>
          <div class="field">
            <label>${L("大白话短名", "Display Name")}</label>
            <input name="plain_name" value="${esc(n.plain_name || "")}" />
          </div>
          <div class="field">
            <label>${L("所属阶段", "Stage")}</label>
            <select name="stage">
              ${stages.map((s) => `<option value="${esc(s.id)}" ${n.stage === s.id ? "selected" : ""}>${esc(s.label)}</option>`).join("")}
            </select>
          </div>
          <div class="field full">
            <label>${L("上游父节点（点击切换）", "Parent Run(s) (click to toggle)")}</label>
            <div class="parent-picker" id="edit-parents">
              ${otherNodes.map((o) => `
                <span class="pp-chip mono ${selectedParents.has(o.id) ? "selected" : ""}" data-pid="${esc(o.id)}">${esc(o.id)}</span>
              `).join("")}
            </div>
          </div>
          <div class="field full">
            <label>${L("变轨触发摘要", "Trigger / Pivot Badge")}</label>
            <input name="pivot_badge" value="${esc(n.pivot_badge || "")}" />
          </div>
          <div class="field full">
            <label>${L("假设说明", "Hypothesis")}</label>
            <textarea name="hypothesis">${esc(n.hypothesis || "")}</textarea>
          </div>
          <div class="field full">
            <label>${L("备注", "Notes")}</label>
            <textarea name="notes" style="min-height:46px;">${esc(n.notes || "")}</textarea>
          </div>
          ${LT.canEditUi() ? `
          <div class="field full">
            ${LT.renderRecorderChecklistHint ? LT.renderRecorderChecklistHint("node") : ""}
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:8px;">
              <button type="submit" class="btn btn-primary">${LT.ico("check")} ${L("保存本地修改", "Save Local Edits")}</button>
              <span class="safety-note">${LT.ico("shield")} ${L("仅更新本地看板意图，不影响远端运行进程", "Updates local cockpit state only; never affects running jobs")}</span>
            </div>
          </div>` : ""}
        </form>

        ${LT.canEditUi() ? `
        <div class="grave-box">
          ${!grave ? `
            <div class="field" style="gap:6px;">
              <label style="color:var(--pill-fail-text);">${LT.ico("archive")} ${L("移入作废墓地（隔离脏数据 / 证伪口径，自动扫描受影响信念）", "Move to Graveyard (isolate invalid run & check affected beliefs)")}</label>
              <input id="grave-reason-input" value="${esc(n.graveyard_reason || "")}" placeholder="${L("作废原因 *（例：验证集泄露 / 容器超时拼凑）", "Invalidation reason * (e.g. data leak / stitched retries)")}" />
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
                <input id="grave-myth-input" placeholder="${L("旧假象（可选，如：看似 84%）", "Old Myth (optional)")}" />
                <input id="grave-truth-input" placeholder="${L("核实真相（可选，如：实际仅 72%）", "Verified Truth (optional)")}" />
              </div>
              <div style="display:flex;justify-content:flex-end;">
                <button type="button" class="btn btn-rose btn-sm" id="btn-move-grave">${LT.ico("archive")} ${L("移入墓地", "Move to Graveyard")}</button>
              </div>
            </div>
          ` : `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <span class="grave-status-txt" style="font-size:11.5px;color:var(--pill-fail-text);">${L("当前节点位于作废墓地", "This run is currently in Graveyard")}</span>
              <button type="button" class="btn btn-emerald btn-sm" id="btn-restore-grave">${LT.ico("refresh")} ${L("移出墓地恢复", "Restore from Graveyard")}</button>
            </div>
          `}
        </div>` : ""}
        </div>
      </details>` : ""}
    `;
    }

    wireDrawerDirectives($("drawer-content"));
    if (canInlinePaired) loadNodePairedDiff("node-paired-diff-slot", pairedRef.node, n);
    const cpCtxBtn = $("btn-copy-ctx");
    if (cpCtxBtn) {
      cpCtxBtn.onclick = () => copyText(buildContextCopyText(n), L(`已复制 ${plainName(n)} (${n.id}) 对齐上下文`, `Copied context for ${plainName(n)} (${n.id})`));
    }
    $("drawer-content").querySelectorAll("[data-copy-art]").forEach((btn) => {
      btn.onclick = () => {
        const art = (n.artifacts || [])[Number(btn.dataset.copyArt)];
        const val = typeof art === "string" ? art : (art && art.path);
        if (val) copyText(val, L(`已复制路径：${(art && art.label) || "Artifact"}`, `Copied path: ${(art && art.label) || "Artifact"}`));
      };
    });
    const cpRemBtn = $("btn-copy-remote-path");
    if (cpRemBtn) {
      cpRemBtn.onclick = () => copyText(rem.path || rem.queue_dir || "", L("已复制远端路径", "Copied path"));
    }
    $("drawer-content").querySelectorAll("[data-jump-parent]").forEach((btn) => {
      btn.onclick = () => openNodeDrawer(btn.dataset.jumpParent);
    });

    if (!humanMode && LT.canEditUi()) {
      const runQuickNodeAction = async (buildBody, okMsg, revOverride = null) => {
        const revToUse = revOverride !== null ? revOverride : getRev();
        const body = buildBody(revToUse);
        const res = await LT.postJson("/api/node/update", body, {
          okMsg,
          onConflict: (cRes) => {
            showDrawerConflictBanner(
              cRes,
              (newRev) => {
                formExpectedRev = newRev;
                runQuickNodeAction(buildBody, okMsg, newRev);
              },
              () => openNodeDrawer(n.id)
            );
          },
        });
        if (res && res.ok) {
          formExpectedRev = getRev();
        }
      };

      const nodeHlBtn = $("btn-node-highlight");
      if (nodeHlBtn) nodeHlBtn.onclick = () => toggleNodeHighlight(n.id);
      wireEntityHighlightBar("node", n);
      const quickP0 = $("btn-quick-p0");
      if (quickP0) {
        quickP0.onclick = () => runQuickNodeAction(
          (rev) => ({ action: "update", id: n.id, priority: n.priority === "P0" ? "normal" : "P0", expected_rev: rev }),
          n.priority === "P0" ? L(`已取消 ${n.id} 的 P0 标记`, `Removed P0 flag from ${n.id}`) : L(`已将 ${n.id} 设为 P0`, `Marked ${n.id} as P0`)
        );
      }
      const quickBase = $("btn-quick-base");
      if (quickBase && !n.is_baseline) {
        quickBase.onclick = () => runQuickNodeAction(
          (rev) => ({ action: "update", id: n.id, is_baseline: true, expected_rev: rev }),
          L(`已将 ${n.id} 设为当前${meta.baseline_label}`, `Set ${n.id} as ${meta.baseline_label}`)
        );
      }
      $("edit-parents").querySelectorAll(".pp-chip").forEach((chip) => {
        chip.onclick = () => chip.classList.toggle("selected");
      });

      async function submitNodeForm(revToUse) {
        const form = $("edit-node-form");
        if (!form) return;
        const fd = new FormData(form);
        const parents = [...$("edit-parents").querySelectorAll(".pp-chip.selected")].map((c) => c.dataset.pid);
        const nextStatus = fd.get("status");
        await LT.postJson(
          "/api/node/update",
          {
            expected_rev: revToUse,
            action: "update",
            id: n.id,
            status: nextStatus,
            is_graveyard: nextStatus === "invalidated",
            priority: fd.get("priority"),
            plain_name: fd.get("plain_name"),
            stage: fd.get("stage"),
            parents,
            pivot_badge: fd.get("pivot_badge"),
            hypothesis: fd.get("hypothesis"),
            notes: fd.get("notes"),
          },
          {
            okMsg: L(`已保存 ${n.id} 本地意图`, `Saved local edits for ${n.id}`),
            onConflict: (cRes) => {
              showDrawerConflictBanner(
                cRes,
                (newRev) => { formExpectedRev = newRev; submitNodeForm(newRev); },
                () => openNodeDrawer(n.id)
              );
            },
          }
        );
      }

      $("edit-node-form").onsubmit = async (e) => {
        e.preventDefault();
        await submitNodeForm(formExpectedRev);
      };

      const moveGrave = $("btn-move-grave");
      if (moveGrave) {
        moveGrave.onclick = async () => {
          const reason = ($("grave-reason-input").value || "").trim() || L("手动标记为作废", "Manually invalidated");
          const myth = ($("grave-myth-input") && $("grave-myth-input").value || "").trim();
          const truth = ($("grave-truth-input") && $("grave-truth-input").value || "").trim();
          const res = await LT.postJson(
            "/api/run/invalidate",
            { id: n.id, reason, myth, truth, expected_rev: getRev() },
            { okMsg: L(`已将 ${n.id} 移入作废墓地`, `Moved ${n.id} to Graveyard`) }
          );
          if (res && res.ok && Array.isArray(res.affected_beliefs) && res.affected_beliefs.length > 0) {
            const ids = res.affected_beliefs.map((b) => b.id).join(", ");
            showToast(L(`注意：${res.affected_beliefs.length} 条活跃信念仍引用了 ${n.id} (${ids})`, `Warning: ${res.affected_beliefs.length} active belief(s) still cite ${n.id}: ${ids}`));
          }
        };
      }
      const restoreGrave = $("btn-restore-grave");
      if (restoreGrave) {
        restoreGrave.onclick = () => runQuickNodeAction(
          (rev) => ({ action: "update", id: n.id, is_graveyard: false, expected_rev: rev }),
          L(`已将 ${n.id} 从墓地恢复`, `Restored ${n.id} from Graveyard`)
        );
      }
    }

    buildDrawerToc($("drawer-content"));
    annotateGlossaryTerms($("drawer-content"));
    applyTextHighlights($("drawer-content"), { tab: ui.activeTab, scope_kind: "node_drawer", scope_id: n.id });
    openDrawerShell();
  }

  /* ---------- Drawer Mode: Ghost Claim ---------- */
  function openGhostDrawer(ghost) {
    if (LT.isReadOnlyUi()) return;
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "ghost";

    const stages = getStages().filter((s) => !s.collapsed_by_default);
    const defaultStage = stages.length ? stages[stages.length - 1].id : "";
    const allNodes = getNodes();
    const branches = getBranches();

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-invalidated">${LT.ico("alert")} ${L("未登记远端队列", "Unregistered Ghost Queue")}</span>
      <span class="mono" style="font-size:14px;font-weight:700;">${esc(ghost.id)}</span>
    `;
    $("drawer-subtitle").textContent = L("一键纳管为本地看板正式节点并补一句因果", "Adopt this discovered queue as a tracked run and record its hypothesis");

    $("drawer-content").innerHTML = `
      <div class="d-section">
        <div class="d-sec-title">${LT.ico("server")} ${L("远端探测信息", "Probed Queue Details")}</div>
        <div class="kv-grid">
          <span class="kv-k">${L("目录标识", "Directory ID")}</span><div class="kv-v mono">${esc(ghost.id)}</div>
          <span class="kv-k">${L("远端路径", "Path")}</span><div class="kv-v mono" style="font-size:11px;color:var(--text-2);">${esc(ghost.path || "—")}</div>
          <span class="kv-k">${L("状态 / PID", "Status / PID")}</span><div class="kv-v mono">${esc(ghost.status || "unknown")}${ghost.pid ? ` · PID ${esc(ghost.pid)} (${ghost.pid_alive ? L("存活", "alive") : L("已退", "exited")})` : ""}</div>
          <span class="kv-k">${L("摘要", "Summary")}</span><div class="kv-v">${esc(ghost.summary || "—")}</div>
        </div>
      </div>

      <div class="d-section">
        <div class="d-sec-title">${LT.ico("sliders")} ${L("纳管配置", "Adoption Config")}</div>
        <form id="claim-ghost-form" class="form-grid">
          <div class="field">
            <label>${L("节点 ID", "Run ID")}</label>
            <input name="node_id" required value="${esc(ghost.id)}" />
          </div>
          <div class="field">
            <label>${L("大白话短名", "Display Name")}</label>
            <input name="plain_name" required value="${esc(ghost.id)}" placeholder="${L("例：新探索实验", "e.g. New Sweep Run")}" />
          </div>
          <div class="field">
            <label>${L("所属阶段", "Stage")}</label>
            <select name="stage">
              ${getStages().map((s) => `<option value="${esc(s.id)}" ${s.id === defaultStage ? "selected" : ""}>${esc(s.label)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label>${L("状态", "Status")}</label>
            <select name="status">
              ${["running", "queued", "paused", "completed", "blocked", "failed"].map((k) =>
                `<option value="${k}" ${(ghost.status || "running") === k ? "selected" : ""}>${nodeStatusLabel(k)}</option>`
              ).join("")}
            </select>
          </div>
          ${branches.length ? `
            <div class="field full">
              <label>${L("同时挂入分支（可选）", "Attach to Branch (optional)")}</label>
              <select name="branch_id">
                <option value="">${L("（暂不挂入分支）", "(None)")}</option>
                ${branches.map((b) => `<option value="${esc(b.id)}">${esc(b.title)} (${esc(b.id)})</option>`).join("")}
              </select>
            </div>
          ` : ""}
          <div class="field full">
            <label>${L("上游父节点（可选）", "Parent Run(s) (optional)")}</label>
            <div class="parent-picker" id="claim-parents">
              ${allNodes.map((o) => `<span class="pp-chip mono" data-pid="${esc(o.id)}">${esc(o.id)}</span>`).join("")}
            </div>
          </div>
          <div class="field full">
            <label>${L("一句话说明为什么要跑这个队列", "Why run this queue? (1-line trigger)")}</label>
            <input name="pivot_badge" placeholder="${L("例：承自上游对照，验证新假设", "e.g. Follow-up from baseline to test new hypothesis")}" />
          </div>
          <div class="field full">
            <label>${L("假设说明", "Hypothesis")}</label>
            <textarea name="hypothesis" placeholder="${L("预期观察到什么？", "What result do you expect to observe?")}"></textarea>
          </div>
          <div class="field full">
            <button type="submit" class="btn btn-primary">${LT.ico("check")} ${L("确认纳管为正式节点", "Adopt as Tracked Run")}</button>
          </div>
        </form>
      </div>
    `;

    $("claim-parents").querySelectorAll(".pp-chip").forEach((c) => {
      c.onclick = () => c.classList.toggle("selected");
    });

    $("claim-ghost-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const parents = [...$("claim-parents").querySelectorAll(".pp-chip.selected")].map((c) => c.dataset.pid);
      const res = await LT.postJson(
        "/api/node/update",
        {
          action: "claim_ghost",
          expected_rev: getRev(),
          ghost_id: ghost.id,
          path: ghost.path || "",
          pid: ghost.pid || null,
          node_id: fd.get("node_id"),
          plain_name: fd.get("plain_name"),
          title: fd.get("plain_name"),
          stage: fd.get("stage"),
          status: fd.get("status"),
          branch_id: fd.get("branch_id") || "",
          priority: "normal",
          parents,
          pivot_badge: fd.get("pivot_badge"),
          hypothesis: fd.get("hypothesis"),
        },
        { okMsg: L(`已纳管远端队列 ${fd.get("node_id")}`, `Adopted queue as ${fd.get("node_id")}`) }
      );
      if (res && res.node) openNodeDrawer(res.node.id);
    };

    openDrawerShell();
  }

  /* ---------- Drawer Mode: Global Memory & Reflect (Beliefs / Recall / Reflect) ---------- */
  async function openMemoryDrawer(initialTab = null) {
    const epoch = ui.projectEpoch;
    if (initialTab) ui.memoryTab = initialTab;
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "memory";

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-planned">${LT.ico("brain")} ${L("研究记忆与体检", "Memory & Reflect")}</span>
      <span style="font-size:15px;font-weight:700;">Beliefs · Recall · Reflect</span>
    `;
    $("drawer-subtitle").textContent = L("跨会话科研信念库、多信号召回检索与零 LLM 体检审计", "Evidence-backed beliefs, BM25+DAG recall search, and zero-LLM reflection audit");

    const renderShell = (bodyHtml) => {
      $("drawer-content").innerHTML = `
        <div class="mem-tabs" role="tablist">
          <button type="button" class="mem-tab ${ui.memoryTab === "beliefs" ? "active" : ""}" data-mem-tab="beliefs">${LT.ico("brain")} ${L("研究信念", "Beliefs")} (${getBeliefs().length})</button>
          <button type="button" class="mem-tab ${ui.memoryTab === "recall" ? "active" : ""}" data-mem-tab="recall">${LT.ico("search")} ${L("记忆召回", "Recall")}</button>
          <button type="button" class="mem-tab ${ui.memoryTab === "reflect" ? "active" : ""}" data-mem-tab="reflect">${LT.ico("spark")} ${L("零 LLM 体检", "Reflect")}</button>
        </div>
        <div id="memory-tab-body" style="display:flex;flex-direction:column;gap:10px;">${bodyHtml}</div>
      `;
      $("drawer-content").querySelectorAll("[data-mem-tab]").forEach((btn) => {
        btn.addEventListener("click", () => openMemoryDrawer(btn.dataset.memTab));
      });
    };

    if (ui.memoryTab === "beliefs") {
      const renderBeliefsBody = (beliefs) => {
        const bListHtml = beliefs.length
          ? beliefs.map((bel) => renderBeliefCard(bel, { nodeAttr: "data-mem-open-node", editable: true })).join("")
          : `<div style="font-size:12px;color:var(--text-3);padding:12px;">${L("暂无研究信念", "No research beliefs recorded yet")}</div>`;

        renderShell(`
          <div class="d-section">
            <div class="d-sec-title">${LT.ico("brain")} ${L(`研究信念库 (${beliefs.length})`, `Evidence-Backed Beliefs (${beliefs.length})`)}</div>
            <div class="belief-list">${bListHtml}</div>
          </div>
          ${LT.canEditUi() ? `
            <div class="d-section">
              <div class="d-sec-title">${LT.ico("edit")} ${L("记录新研究信念", "Record New Belief")}</div>
              <form id="mem-new-belief-form" class="form-grid">
                <div class="field full">
                  <input name="claim" required placeholder="${L("写下可证伪的科研假设或观察...", "State a falsifiable research claim...")}" />
                </div>
                <div class="field">
                  <select name="status">
                    <option value="hypothesis">${L("待验证", "Hypothesis")}</option>
                    <option value="supported">${L("已支持", "Supported")}</option>
                    <option value="weakened">${L("证据动摇", "Weakened")}</option>
                    <option value="refuted">${L("已证伪", "Refuted")}</option>
                  </select>
                </div>
                <div class="field">
                  <button type="submit" class="btn btn-sm btn-primary">+ ${L("沉淀信念", "Save Belief")}</button>
                </div>
              </form>
            </div>` : ""}
        `);
        $("drawer-content").querySelectorAll("[data-mem-open-node]").forEach((btn) => {
          btn.addEventListener("click", () => openNodeDrawer(btn.dataset.memOpenNode));
        });
        $("drawer-content").querySelectorAll("[data-belief-status]").forEach((sel) => {
          sel.addEventListener("change", async () => {
            const bid = sel.dataset.beliefStatus;
            const res = await LT.postJson("/api/belief/upsert", { id: bid, status: sel.value, expected_rev: getRev() }, { okMsg: L("信念状态已更新", "Belief status updated") });
            if (res && res.ok) openMemoryDrawer("beliefs");
          });
        });
        $("drawer-content").querySelectorAll("[data-belief-delete]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const bid = btn.dataset.beliefDelete;
            const res = await LT.postJson("/api/belief/delete", { id: bid, expected_rev: getRev() }, { okMsg: L("已删除信念", "Belief deleted") });
            if (res && res.ok) openMemoryDrawer("beliefs");
          });
        });
        const nbForm = $("mem-new-belief-form");
        if (nbForm) {
          nbForm.onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(nbForm);
            const claim = String(fd.get("claim") || "").trim();
            if (!claim) return;
            const res = await LT.postJson("/api/belief/upsert", { claim, status: fd.get("status") || "hypothesis", expected_rev: getRev() }, { okMsg: L("已记录研究信念", "Belief saved") });
            if (res && res.ok) openMemoryDrawer("beliefs");
          };
        }
      };

      const initialBeliefs = getBeliefs();
      renderBeliefsBody(initialBeliefs);
      openDrawerShell();
      if (!ui.staticMode) {
        try {
          const resp = await fetch(LT.apiUrl("/api/beliefs"), { cache: "no-store" });
          if (resp.ok) {
            const data = await resp.json();
            if (epoch !== ui.projectEpoch) return;
            if (ui.drawerMode === "memory" && ui.memoryTab === "beliefs" && Array.isArray(data.beliefs)) {
              if (JSON.stringify(data.beliefs) !== JSON.stringify(initialBeliefs)) {
                renderBeliefsBody(data.beliefs);
              }
            }
          }
        } catch {}
      }
      return;
    }

    renderShell(`<div class="d-section" style="text-align:center;color:var(--text-3);padding:18px;">${L("加载中...", "Loading...")}</div>`);
    openDrawerShell();

    if (ui.memoryTab === "recall") {
      const runRecall = async (qStr) => {
        const pre = $("mem-recall-pre");
        if (pre) pre.textContent = L("检索中...", "Searching...");
        if (!ui.staticMode) {
          try {
            const resp = await fetch(LT.apiUrl(`/api/recall?q=${encodeURIComponent(qStr)}&max_chars=3600`), { cache: "no-store" });
            if (resp.ok) {
              const data = await resp.json();
              if (epoch !== ui.projectEpoch) return;
              if (pre) pre.textContent = data.rendered || L("无匹配结果", "No matches");
              return;
            }
          } catch {}
        }
        // Static snapshot local search fallback
        const low = qStr.toLowerCase();
        const hits = [];
        for (const b of getBranches()) {
          const hay = `${b.id} ${b.title} ${getBranchPurpose(b)} ${getBranchTakeaway(b)}`.toLowerCase();
          if (!low || hay.includes(low)) hits.push(`[branch] ${b.id}: ${b.title}`);
        }
        for (const bel of getBeliefs()) {
          if (!low || String(bel.claim || "").toLowerCase().includes(low)) hits.push(`[belief:${bel.status}] ${bel.id}: ${bel.claim}`);
        }
        if (pre) pre.textContent = hits.length ? hits.join("\n") : L("离线快照中未找到匹配项", "No local matches in static snapshot");
      };
      renderShell(`
        <div class="d-section">
          <form id="mem-recall-form" style="display:flex;gap:6px;">
            <input id="mem-recall-input" value="${esc(ui.memoryQuery)}" placeholder="${L("输入关键词召回信念 / 分支 / 实验 / 墓地警告...", "Query beliefs, branches, runs & graveyard warnings...")}" style="flex:1;background:var(--input-bg);color:var(--text);border:1px solid var(--border-strong);border-radius:var(--radius-sm);padding:6px 9px;font-size:12px;" />
            <button type="submit" class="btn btn-sm btn-primary">${LT.ico("search")} ${L("召回", "Recall")}</button>
          </form>
          <pre class="mem-pre mono" id="mem-recall-pre" style="margin-top:8px;"></pre>
        </div>
      `);
      const rf = $("mem-recall-form");
      if (rf) {
        rf.onsubmit = (e) => {
          e.preventDefault();
          ui.memoryQuery = ($("mem-recall-input") && $("mem-recall-input").value || "").trim();
          runRecall(ui.memoryQuery);
        };
      }
      await runRecall(ui.memoryQuery);
      return;
    }

    if (ui.memoryTab === "reflect") {
      let rendered = "";
      if (!ui.staticMode) {
        try {
          const resp = await fetch(LT.apiUrl("/api/reflect?max_chars=4800"), { cache: "no-store" });
          if (resp.ok) {
            const data = await resp.json();
            if (epoch !== ui.projectEpoch) return;
            rendered = data.rendered || "";
          }
        } catch {}
      }
      if (!rendered) {
        const pf = getAllPreflightWarnings();
        const hyg = getHygieneItems();
        rendered = [
          `[LabTree Reflect (Snapshot)] rev=${getRev()}`,
          `Pre-flight alerts: ${pf.length}`,
          ...pf.slice(0, 6).map((w) => `- ${w.branch_title}: ${w.note}`),
          `Hygiene items: ${hyg.length}`,
          ...hyg.slice(0, 6).map((d) => `- [${d.kind}] ${d.title}`),
        ].join("\n");
      }
      if (ui.drawerMode !== "memory" || ui.memoryTab !== "reflect") return;
      renderShell(`
        <div class="d-section">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div class="d-sec-title" style="margin:0;">${LT.ico("spark")} ${L("零 LLM 科研体检报告", "Zero-LLM Reflection Packet")}</div>
            <button type="button" class="btn btn-sm btn-ghost" id="btn-mem-copy-reflect">${LT.ico("copy")} ${L("复制", "Copy")}</button>
          </div>
          <pre class="mem-pre mono" id="mem-reflect-pre">${esc(rendered)}</pre>
        </div>
      `);
      if ($("btn-mem-copy-reflect")) {
        $("btn-mem-copy-reflect").onclick = () => copyText(rendered, L("已复制体检报告", "Copied reflection packet"));
      }
    }
  }

  Object.assign(LT, {
    buildDrawerToc,
    openDrawerShell,
    closeDrawer,
    showDrawerConflictBanner,
    renderBeliefCard,
    openBranchDrawer,
    openSessionsDrawer,
    openCharterFormDrawer,
    openBranchFormDrawer,
    openBranchDeleteDrawer,
    openNodeDrawer,
    openGhostDrawer,
    openMemoryDrawer,
  });
})(window.LT);
