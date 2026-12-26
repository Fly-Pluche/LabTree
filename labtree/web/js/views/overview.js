/* LabTree Web UI Module: js/views/overview.js */
((LT) => {
  "use strict";

  const { $, L, annotateGlossaryTerms, applyTextHighlights, copyText, esc, getAllPreflightWarnings, getCoverageDiagnostics, getGlossary, getHygieneItems, getMeta, getNorthStar, getOverview, openBriefModal, openGlossaryModal, renderComparisonTable, renderProtocolGrid, renderSingleOverviewDiagram, ui } = LT;

  // Older project templates supply decorative prefixes in their heading fields.
  // Keep measurements, user prose and diagram labels verbatim.
  function headingText(value) {
    return String(value || "").replace(/^\p{Emoji_Presentation}\uFE0F?\s+/u, "");
  }

  function foldLabel(open) {
    return LT.ico("chevron-down", "ov-toggle-icon") + L(open ? "折叠次级明细" : "展开全部深度明细",
      open ? "Collapse Details" : "Expand All Details");
  }

  function renderOverviewCharter(ov) {
    const ch = ov && ov.charter && typeof ov.charter === "object" ? ov.charter : null;
    if (!ch) return "";
    const mot = (ch.motivation && typeof ch.motivation === "object") ? ch.motivation : {};
    const sur = (ch.survey && typeof ch.survey === "object") ? ch.survey : {};
    const con = (ch.consensus && typeof ch.consensus === "object") ? ch.consensus : {};
    const goals = (ch.goals && typeof ch.goals === "object") ? ch.goals : {};

    const motPts = Array.isArray(mot.points) ? mot.points : [];
    const surItems = Array.isArray(sur.items) ? sur.items : [];
    const conRules = Array.isArray(con.rules) ? con.rules : [];
    const msList = Array.isArray(goals.milestones) ? goals.milestones : [];
    const nonGoals = Array.isArray(goals.non_goals) ? goals.non_goals : [];

    const showAll = Boolean(ui.charterShowAll);
    const hasMore = (motPts.length > 2) || (surItems.length > 2) || (conRules.length > 3) || (msList.length > 3) || (nonGoals.length > 2);

    const visMotPts = showAll ? motPts : motPts.slice(0, 2);
    const visSur = showAll ? surItems : surItems.slice(0, 2);
    const visRules = showAll ? conRules : conRules.slice(0, 3);
    const visMs = showAll ? msList : msList.slice(0, 3);
    const visNg = showAll ? nonGoals : nonGoals.slice(0, 2);

    const lockedCnt = conRules.filter((r) => (r && r.status) !== "evolving").length;
    const milestoneLabels = {
      achieved: L("已完成", "Achieved"), active: L("进行中", "Active"), planned: L("计划中", "Planned"),
    };

    const gridHtml = ui.charterCollapsed ? "" : `
      <div class="ov-charter-grid">
        <div class="charter-quad q-motivation">
          <div class="cq-head">
            <span class="cq-label">${LT.ico("target")} ${L("立项动机", "Motivation")}</span>
            ${motPts.length ? `<span class="pill pill-muted mono">${motPts.length} ${L("条痛点", "pts")}</span>` : ""}
          </div>
          ${mot.headline ? `<div class="cq-headline">${esc(mot.headline)}</div>` : `<div class="cq-empty">${L("待负责人补充", "TBD")}</div>`}
          ${visMotPts.length ? `
            <ul class="cq-list">
              ${visMotPts.map((pt) => `<li class="cq-item"><span class="cq-bullet" aria-hidden="true"></span><span class="cq-item-body">${esc(pt)}</span></li>`).join("")}
            </ul>` : ""}
          ${mot.source ? `<div class="cq-source">${L("来源：", "Source: ")}${esc(mot.source)}</div>` : ""}
        </div>

        <div class="charter-quad q-survey">
          <div class="cq-head">
            <span class="cq-label">${LT.ico("search")} ${L("前期调研", "Prior Survey")}</span>
            ${surItems.length ? `<span class="pill pill-muted mono">${surItems.length} ${L("项实证", "items")}</span>` : ""}
          </div>
          ${sur.headline ? `<div class="cq-headline">${esc(sur.headline)}</div>` : ""}
          ${visSur.length ? `
            <ul class="cq-list">
              ${visSur.map((it) => `
                <li class="cq-item">
                  <span class="cq-bullet" aria-hidden="true"></span>
                  <span class="cq-item-body">
                    ${it.topic ? `<span class="cq-item-topic">${esc(it.topic)}</span>${L("：", ": ")}` : ""}${esc(it.finding || "")}
                    ${it.takeaway ? `<span class="cq-takeaway"> → ${esc(it.takeaway)}</span>` : ""}
                  </span>
                </li>`).join("")}
            </ul>` : `<div class="cq-empty">${L("待负责人补充前期调研", "Survey TBD")}</div>`}
        </div>

        <div class="charter-quad q-consensus">
          <div class="cq-head">
            <span class="cq-label">${LT.ico("users")} ${L("团队共识与铁律", "Consensus & Guardrails")}</span>
            ${conRules.length ? `<span class="pill pill-p0 mono">${lockedCnt}/${conRules.length} ${L("锁定", "locked")}</span>` : ""}
          </div>
          ${con.headline ? `<div class="cq-headline">${esc(con.headline)}</div>` : ""}
          ${visRules.length ? `
            <ul class="cq-list">
              ${visRules.map((r) => {
                const isEv = r && r.status === "evolving";
                return `
                  <li class="cq-item">
                    <span class="cq-tag ${isEv ? "is-evolving" : "is-locked"}">${isEv ? L("演进", "Evolving") : LT.ico("lock") + L("锁定", "Locked")}</span>
                    <span class="cq-item-body">${r.title ? `<span class="cq-item-topic">${esc(r.title)}</span>${L("：", ": ")}` : ""}${esc(r.detail || "")}</span>
                  </li>`;
              }).join("")}
            </ul>` : `<div class="cq-empty">${L("待补充团队共识", "Consensus TBD")}</div>`}
        </div>

        <div class="charter-quad q-goals">
          <div class="cq-head">
            <span class="cq-label">${LT.ico("flag")} ${L("阶段目标与非目标", "Goals & Non-Goals")}</span>
            ${msList.length ? `<span class="pill pill-done mono">${msList.length} ${L("里程碑", "milestones")}</span>` : ""}
          </div>
          ${goals.north_star ? `<div class="cq-headline">${esc(goals.north_star)}</div>` : ""}
          ${visMs.length ? (() => {
            const frM = LT.getFreshnessAudit ? LT.getFreshnessAudit() : null;
            const staleIdxSet = new Set(Array.isArray(frM && frM.stale_milestone_indices) ? frM.stale_milestone_indices : []);
            return `
            <ul class="cq-list">
              ${visMs.map((m, idx) => {
                const st = (m && m.status) || "planned";
                const isStaleMs = staleIdxSet.has(idx);
                return `
                  <li class="cq-item">
                    <span class="cq-tag is-${esc(st)}" title="${esc(milestoneLabels[st] || st)}">${esc(m.horizon || milestoneLabels[st] || st)}</span>
                    <span class="cq-item-body">
                      <span class="cq-item-topic">${esc(m.target || "")}</span>${m.metric ? ` · <span class="cq-takeaway">${esc(m.metric)}</span>` : ""}
                      ${isStaleMs ? ` <span class="pill pill-reconcile">${LT.ico("alert")} ${L("已有记录 · 状态待核", "Has Runs · Verify")}</span>` : ""}
                    </span>
                  </li>`;
              }).join("")}
            </ul>`;
          })() : ""}
          ${visNg.length ? `
            <div class="cq-nongoals">
              <b>${LT.ico("ban")} ${L("非目标：", "Non-Goals: ")}</b>${esc(visNg.join(L("；", " · ")))}
            </div>` : ""}
        </div>
      </div>`;

    return `
      <div class="panel ov-charter-panel ${ui.charterCollapsed ? "is-collapsed" : ""}" id="ov-charter-panel">
        <div class="ov-charter-head">
          <div class="ov-charter-title">
            <span>${LT.ico("pin")} ${L("项目立项", "Project Charter")}</span>
            ${ch.updated_at ? `<span class="cq-updated">${L("更新于", "Updated")} ${esc(ch.updated_at)}</span>` : ""}
          </div>
          <div class="ov-charter-actions">
            ${(!ui.charterCollapsed && hasMore) ? `
              <button type="button" class="btn btn-sm btn-ghost" id="btn-charter-more" aria-expanded="${showAll}">
                ${LT.ico("chevron-down", "ov-toggle-icon")} ${showAll ? L("收紧摘要", "Compact") : L("展开全部要点", "Show All Items")}
              </button>` : ""}
            ${(!LT.isHumanMode() && LT.canEditUi()) ? `<button type="button" class="btn btn-sm btn-ghost" id="btn-edit-charter">${LT.ico("edit")} ${L("编辑立项前置", "Edit Charter")}</button>` : ""}
            <button type="button" class="btn btn-sm btn-ghost" id="btn-toggle-charter" aria-expanded="${!ui.charterCollapsed}">
              ${LT.ico("chevron-down", "ov-toggle-icon")} ${ui.charterCollapsed ? L("展开", "Show") : L("收起", "Hide")}
            </button>
          </div>
        </div>
        ${gridHtml}
      </div>`;
  }

  function renderOverviewSectionCard(sec) {
    if (!sec || typeof sec !== "object") return "";
    const kvHtml = (sec.kv && typeof sec.kv === "object" && Object.keys(sec.kv).length)
      ? renderProtocolGrid(sec.kv) : "";
    const bulletList = (Array.isArray(sec.bullets) && sec.bullets.length)
      ? sec.bullets
      : ((Array.isArray(sec.items) && sec.items.length) ? sec.items : []);
    const bulletsHtml = bulletList.length
      ? `<ul class="detail-list">${bulletList.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
    const formulaHtml = sec.formula_box
      ? `<div class="ov-formula">${esc(sec.formula_box)}</div>` : "";
    const tableHtml = sec.table ? renderComparisonTable(sec.table, { wide: true, hideTitle: true }) : "";
    const calloutHtml = sec.callout
      ? `<div class="ov-callout ${sec.callout_tone ? `is-${esc(sec.callout_tone)}` : ""}">${esc(sec.callout)}</div>` : "";

    return `
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>${LT.ico(sec.table ? "chart" : sec.formula_box ? "sliders" : "file-text")} ${esc(sec.title || "")}</span>
            ${sec.subtitle ? `<span class="panel-hint">${esc(sec.subtitle)}</span>` : ""}
          </div>
          ${sec.badge ? `<span class="pill pill-muted">${esc(sec.badge)}</span>` : ""}
        </div>
        <div class="ov-card-body">
          ${sec.summary ? `<div class="ov-section-summary">${esc(sec.summary)}</div>` : ""}
          ${formulaHtml}
          ${kvHtml}
          ${bulletsHtml}
          ${tableHtml}
          ${calloutHtml}
        </div>
      </div>`;
  }

  function renderOverviewTab() {
    const container = $("view-overview");
    if (!container) return;
    const ov = getOverview() || {};
    const { primary, archive } = LT.getOverviewReportGroups();
    if (!Object.keys(ov).length && !primary.length && !archive.length) {
      container.innerHTML = "";
      return;
    }
    const meta = getMeta();
    const ns = getNorthStar();
    const glossary = getGlossary();
    const champ = (ov.current_champion && typeof ov.current_champion === "object") ? ov.current_champion : null;
    const diagrams = Array.isArray(ov.diagrams) ? ov.diagrams : [];
    const sections = Array.isArray(ov.sections) ? ov.sections : [];
    const handoff = Array.isArray(ov.engineering_handoff) ? ov.engineering_handoff : [];

    const humanMode = LT.isHumanMode && LT.isHumanMode();
    const frOv = LT.getFreshnessAudit ? LT.getFreshnessAudit() : null;
    const staleSources = new Set(Array.isArray(frOv && frOv.overview_stale_sources) ? frOv.overview_stale_sources : []);
    const summaryIsStale = !humanMode && staleSources.has("overview.summary");
    const heroConflictChip = humanMode ? "" : ((frOv && frOv.status === "conflict")
      ? `<a href="#truth-sync-banner" class="pill pill-failed" style="text-decoration:none;">${esc(L(`${frOv.blocker_group_count || frOv.conflict_group_count || frOv.blocker_count} 项状态待核`, `${frOv.blocker_group_count || frOv.blocker_count} status conflict(s)`))} ${LT.ico("chevron-down")}</a>`
      : (frOv && frOv.status === "needs_review"
        ? `<a href="#truth-sync-banner" class="pill pill-queued" style="text-decoration:none;">${L("有后续新证据待核对", "New evidence to review")} ${LT.ico("chevron-down")}</a>`
        : ""));

    const heroHtml = `
      <div class="ov-hero${champ ? "" : " no-champ"}">
        <div class="ov-hero-main">
          <div class="ov-hero-meta">
            ${ov.eyebrow ? `<div class="hero-eyebrow">${esc(headingText(ov.eyebrow))}</div>` : ""}
            ${heroConflictChip}
          </div>
          <h1 class="ov-hero-title">${esc(ov.headline || ns.p0_question || meta.title)}</h1>
          ${ov.summary ? `<div class="ov-hero-summary" id="ov-summary">${esc(ov.summary)}</div>
            ${ov.summary.length > 140 ? `<button type="button" class="ov-summary-more" aria-controls="ov-summary" aria-expanded="false">
              ${LT.ico("chevron-down", "ov-toggle-icon")}<span>${L("展开摘要", "Read full summary")}</span>
            </button>` : ""}` : ""}
          ${summaryIsStale ? `<div class="ov-stale-note">${LT.ico("history")} ${esc(L(`以上为 ${frOv.overview_confirmed_at || "历史"} 确认摘要快照，部分条目的计划状态已被后续记录覆盖；请结合下方「待核对冲突」与分支实测判断。`, `Historical summary snapshot (${frOv.overview_confirmed_at || "prior"}); some planned items already have runs — check Pending Conflicts below.`))}</div>` : ""}
          <div class="ov-quick-actions">
            <button type="button" class="btn btn-primary" data-ov-jump="tree">${LT.ico("git-branch")} ${L("实验分支树", "Open Branch Tree")}</button>
            <button type="button" class="btn btn-ghost" data-ov-jump="compare">${LT.ico("chart")} ${L("指标对比", "Compare Runs")}</button>
            ${!humanMode ? `<button type="button" class="btn btn-ghost" data-ov-jump="ops">${LT.ico("server")} ${L("集群拓扑 & 墓地", "Ops & Graveyard")}</button>` : ""}
            ${glossary.length ? `<button type="button" class="btn btn-ghost" id="btn-ov-glossary">${LT.ico("book")} ${L(`术语词典 (${glossary.length})`, `Glossary (${glossary.length})`)}</button>` : ""}
            ${!humanMode ? `<button type="button" class="btn btn-ghost" id="btn-ov-brief">${LT.ico("file-text")} ${L("预览交接简报", "Handoff Brief")}</button>` : ""}
            ${(!humanMode && !ov.charter && LT.canEditUi()) ? `<button type="button" class="btn btn-ghost" id="btn-edit-charter">${LT.ico("pin")} ${L("补充立项前置", "Add Project Charter")}</button>` : ""}
          </div>
        </div>
        ${champ ? (() => {
          const fr = frOv;
          const isInv = Boolean(fr && fr.champion_invalid);
          const isStale = Boolean(fr && fr.is_overview_stale);
          const confAt = champ.confirmed_at || (fr && fr.overview_confirmed_at) || "";
          const badgeHtml = isInv
            ? `<span class="pill pill-failed">${L("已失效/冲突 · 勿直接采用", "Invalidated / Conflicted")}</span>`
            : (isStale ? `<span class="pill pill-queued">${L("有后续新证据待核对", "New Evidence Since Confirmed")}</span>` : `<span class="pill pill-done">${L("已确认推荐", "Confirmed")}</span>`);
          return `
          <div class="ov-champ-card ${isInv ? "is-conflicted" : (isStale ? "is-stale" : "")}" ${champ.node_id ? `data-ov-open-node="${esc(champ.node_id)}" role="button" tabindex="0" title="${L("点击查看当前推荐节点证据详情", "Inspect confirmed recommendation evidence")}"` : ""}>
            <div>
              <div class="ov-champ-head">
                <div class="ov-champ-k">${LT.ico("flag")} ${esc(headingText(champ.kicker) || L("项目推荐方案", "Project Recommendation"))}</div>
                ${badgeHtml}
              </div>
              ${champ.metric ? `<div class="ov-champ-val">${esc(champ.metric)}</div>` : ""}
              <div class="ov-champ-name">${esc(champ.name || "")}${champ.node_id ? ` <span class="code-tag mono">${esc(champ.node_id)}</span>` : ""}</div>
              ${confAt ? `<div class="ov-confirmed">${L("确认时间：", "Confirmed: ")}${esc(confAt)}</div>` : `<div class="ov-confirmed is-missing">${LT.ico("alert")} ${L("未登记确认时间", "Confirmation time missing")}</div>`}
            </div>
            ${champ.detail ? `<div class="ov-champ-sub">${esc(champ.detail)}</div>` : ""}
            ${(champ.scope_note || champ.caveat) ? `<div class="ov-champ-note">${LT.ico("info")} ${esc(champ.scope_note || champ.caveat)}</div>` : ""}
          </div>`;
        })() : ""}
      </div>
      ${LT.renderLatestVsRecommendedStrip ? LT.renderLatestVsRecommendedStrip() : ""}`;

    const charterHtml = renderOverviewCharter(ov);
    const kinds = [
      ["all", L("全部", "All"), archive],
      ["html", archive.some(r => r.kind === "pdf") ? L("HTML/PDF", "HTML/PDF") : L("HTML", "HTML"), archive.filter(r => ["html", "pdf"].includes(r.kind))],
      ["md", L("MD", "MD"), archive.filter(r => r.kind === "md")],
      ["data", L("CSV/数据", "CSV / Data"), archive.filter(r => !["html", "pdf", "md"].includes(r.kind))],
    ];
    const archiveList = () => LT.renderReportsSectionHtml((kinds.find(([k]) => k === ui.ovReportArchiveFilter) || kinds[0])[2],
      { showSourceBranch: true, showRoleBadge: true }) || `<p class="panel-hint">${L("此分类暂无报告", "No reports in this category")}</p>`;
    const reportsHtml = primary.length || archive.length ? `<section class="ov-reports">
      ${primary.length ? `<h3>${LT.ico("file-text")} ${L("核心里程碑报告", "Key Milestone Reports")} <span class="pill pill-muted mono">${primary.length}</span></h3>
        ${LT.renderReportsSectionHtml(primary, { showSourceBranch: true })}` : ""}
      ${archive.length ? `<details class="report-archive-details" id="ov-report-archive" ${ui.ovReportArchiveOpen ? "open" : ""}>
        <summary class="report-archive-summary">${LT.ico("chevron-right")} ${L(`其余历史分支报告与附件 (${archive.length})`, `Other Branch Reports & Attachments (${archive.length})`)}</summary>
        <div class="report-archive-body">
          <div class="report-archive-filters">${kinds.map(([k, label, items]) => `<button type="button" class="cohort-pill" data-archive-kind="${k}" aria-pressed="${ui.ovReportArchiveFilter === k}">${label} <span class="cnt mono">${items.length}</span></button>`).join("")}</div>
          <div id="ov-report-archive-list">${archiveList()}</div>
        </div>
      </details>` : ""}
    </section>` : "";

    const diagramsHtml = diagrams.length
      ? `<div class="ov-diagram-grid">${diagrams.map((d, i) => renderSingleOverviewDiagram(d, i)).join("")}</div>` : "";

    const dm = ov.decision_matrix && typeof ov.decision_matrix === "object" ? ov.decision_matrix : null;
    const decisionHtml = dm ? `
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>${LT.ico("target")} ${esc(dm.title || L("下一步三选一决策矩阵", "Next-Step Decision Matrix"))}</span>
            ${dm.subtitle ? `<span class="panel-hint">${esc(dm.subtitle)}</span>` : ""}
          </div>
          ${dm.badge ? `<span class="pill pill-p0">${esc(dm.badge)}</span>` : ""}
        </div>
        <div class="ov-card-body">
          ${renderComparisonTable(dm, { wide: true, hideTitle: true })}
          ${ov.recommended_sequence ? `<div class="ov-callout is-emerald"><b>${L("推荐推进顺序：", "Recommended Sequence: ")}</b>${esc(ov.recommended_sequence)}</div>` : ""}
        </div>
      </div>` : "";

    const foldOpenAttr = ui.ovAllExpanded ? "open" : "";
    const openSections = sections.filter((s) => s && (s.default_open === true || (!diagrams.length && s.default_open !== false)));
    const foldedSections = sections.filter((s) => s && !(s.default_open === true || (!diagrams.length && s.default_open !== false)));

    const openSectionsHtml = openSections.length
      ? `<div class="ov-grid-2">${openSections.map(renderOverviewSectionCard).join("")}</div>` : "";

    const foldedSectionsHtml = foldedSections.length ? `
      <details class="ov-fold" ${foldOpenAttr}>
        <summary class="ov-fold-sum">
          <div class="ov-fold-title-wrap">
            <span class="ov-fold-title">${LT.ico("layers")} ${L("核心架构细则、评测口径与防线说明", "Detailed Architecture, Metrics & Guardrails")}</span>
            <span class="ov-fold-sub">${esc(foldedSections.map((s) => s.title || "").filter(Boolean).join(" · "))}</span>
          </div>
          <span class="ov-fold-chev mono">${foldedSections.length} ${L("项 · 点击展开", "cards · Toggle")} ${LT.ico("chevron-down")}</span>
        </summary>
        <div class="ov-fold-body">
          <div class="ov-grid-2">${foldedSections.map(renderOverviewSectionCard).join("")}</div>
        </div>
      </details>` : "";

    const ds = ov.dataset_map && typeof ov.dataset_map === "object" ? ov.dataset_map : null;
    const dsRows = (ds && Array.isArray(ds.rows)) ? ds.rows.length : 0;
    const datasetHtml = ds ? `
      <details class="ov-fold" ${foldOpenAttr}>
        <summary class="ov-fold-sum">
          <div class="ov-fold-title-wrap">
            <span class="ov-fold-title">${LT.ico("box")} ${esc(ds.title || L("评测集与训练池全图", "Datasets & Evaluation Splits"))}</span>
            <span class="ov-fold-sub">${esc(ds.subtitle || L(`共 ${dsRows} 个核心数据集与评测口径`, `${dsRows} datasets & splits`))}</span>
          </div>
          <span class="ov-fold-chev mono">${ds.badge ? `${esc(ds.badge)} · ` : ""}${L("点击展开", "Toggle")} ${LT.ico("chevron-down")}</span>
        </summary>
        <div class="ov-fold-body">
          ${renderComparisonTable(ds, { wide: true, hideTitle: true })}
          ${ov.dataset_note ? `<div class="ov-callout">${esc(ov.dataset_note)}</div>` : ""}
        </div>
      </details>` : "";

    const handoffHtml = handoff.length ? `
      <details class="ov-fold" ${foldOpenAttr}>
        <summary class="ov-fold-sum">
          <div class="ov-fold-title-wrap">
            <span class="ov-fold-title">${LT.ico("wrench")} ${esc(ov.handoff_title || L("可复现工程入口（代码仓 / 脚本 / 冠军权重）", "Reproducible Entrypoints (Repos / Scripts / Checkpoints)"))}</span>
            <span class="ov-fold-sub">${L(`含 ${handoff.length} 个实测档案入口，展开后支持一键复制路径与命令`, `${handoff.length} verified paths & scripts with 1-click copy`)}</span>
          </div>
          <span class="ov-fold-chev mono">${handoff.length} ${L("项 · 点击展开", "items · Toggle")} ${LT.ico("chevron-down")}</span>
        </summary>
        <div class="ov-fold-body">
          <div class="ov-handoff-grid">
            ${handoff.map((item, idx) => `
              <div class="ov-copy-card">
                <div class="ov-copy-head">
                  <span class="ov-copy-label">${esc(item.label || L("入口", "Entry"))}</span>
                  ${item.copy_value ? `<button type="button" class="copy-mini-btn" data-ov-copy="${idx}">${LT.ico("copy")} ${L("复制", "Copy")}</button>` : ""}
                </div>
                ${item.value ? `<div class="ov-copy-code">${esc(item.value)}</div>` : ""}
                ${item.note ? `<div class="ov-copy-note">${esc(item.note)}</div>` : ""}
              </div>
            `).join("")}
          </div>
        </div>
      </details>` : "";

    const glossaryPreviewHtml = glossary.length ? `
      <details class="ov-fold" ${foldOpenAttr}>
        <summary class="ov-fold-sum">
          <div class="ov-fold-title-wrap">
            <span class="ov-fold-title">${LT.ico("book")} ${L("高频内部术语速查", "Key Project Glossary")}</span>
            <span class="ov-fold-sub">${L(`全站带虚线下划线的术语均可悬停直看释义 · 共 ${glossary.length} 条（快捷键 g）`, `Hover any dotted term across the site for instant definition · ${glossary.length} terms (press g)`)}</span>
          </div>
          <span class="ov-fold-chev mono">${glossary.length} ${L("词 · 点击展开", "terms · Toggle")} ${LT.ico("chevron-down")}</span>
        </summary>
        <div class="ov-fold-body">
          <div style="display:flex;justify-content:flex-end;">
            <button type="button" class="btn btn-sm btn-primary" id="btn-ov-glossary-all">${L(`打开完整搜索词典 (${glossary.length} 词) →`, `Open Full Searchable Glossary (${glossary.length}) →`)}</button>
          </div>
          <div class="glossary-grid">
            ${glossary.slice(0, 6).map((g) => `
              <div class="gloss-card">
                <div class="gloss-card-head">
                  <span class="gloss-term">${esc(g.term || "")}</span>
                  ${g.category ? `<span class="pill pill-muted">${esc(g.category)}</span>` : ""}
                </div>
                ${g.full ? `<div class="gloss-full">${esc(g.full)}</div>` : ""}
                <div class="gloss-desc">${esc(g.desc || "")}</div>
              </div>
            `).join("")}
          </div>
        </div>
      </details>` : "";

    const covOv = getCoverageDiagnostics();
    const pfOv = getAllPreflightWarnings();
    const hygOv = getHygieneItems();
    const colOvTxt = covOv.collinear.length ? covOv.collinear.map((a) => L(a.label, a.en)).join(" / ") : L("无过度集中", "None");
    const blkOvTxt = covOv.blank.length ? covOv.blank.slice(0, 3).map((a) => L(a.label, a.en)).join(" / ") : L("已覆盖", "Covered");
    const optPulseFoldHtml = `
      <details class="ov-fold" id="ov-optimizer-fold" ${foldOpenAttr}>
        <summary class="ov-fold-sum">
          <div class="ov-fold-title-wrap">
            <span class="ov-fold-title">${LT.ico("compass")} ${L("探索效率与风控脉冲（覆盖维度 / 预检避坑 / 健康清理）", "Exploration & Risk Pulse (Coverage / Pre-flight / Hygiene)")}</span>
            <span class="ov-fold-sub mono">${L(`覆盖维度 ${covOv.covered}/${covOv.totalAxes} · 预检提醒 ${pfOv.length} · 待清理 ${hygOv.length}`, `Coverage ${covOv.covered}/${covOv.totalAxes} · Pre-flight ${pfOv.length} · Hygiene ${hygOv.length}`)}</span>
          </div>
          <span class="ov-fold-chev mono">${L("点击展开", "Toggle")} ${LT.ico("chevron-down")}</span>
        </summary>
        <div class="ov-fold-body">
          <div class="ov-pulse-grid">
            <div class="ov-pulse-tile">
              <span class="ov-pulse-k">${LT.ico("compass")} ${L("探索覆盖维度", "Exploration Coverage")}</span>
              <span class="ov-pulse-v mono">${covOv.covered}/${covOv.totalAxes} ${L("维已实测", "axes tested")}</span>
              <span class="ov-pulse-sub">${L("集中：", "Focused: ")}${esc(colOvTxt)} · ${L("未探索：", "Unexplored: ")}${esc(blkOvTxt)}</span>
            </div>
            <div class="ov-pulse-tile">
              <span class="ov-pulse-k">${LT.ico("shield")} ${L("预检避坑与健康清理", "Pre-Flight & Hygiene")}</span>
              <span class="ov-pulse-v mono">${pfOv.length} ${L("条提醒", "alerts")} · ${hygOv.length} ${L("条待清", "hygiene")}</span>
              <span class="ov-pulse-sub">${hygOv.length ? esc(hygOv[0].title) : L("看板数据健康，无高危清理项", "Board hygiene is clean")}</span>
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;">
            <button type="button" class="btn btn-sm btn-primary" id="btn-ov-open-diag">${LT.ico("compass")} ${L("前往分支树打开完整诊断面板 →", "Open Full Diagnostics in Branch Tree →")}</button>
          </div>
        </div>
      </details>`;

    const hasFolds = Boolean(foldedSectionsHtml || datasetHtml || (!humanMode && (handoffHtml || glossaryPreviewHtml || optPulseFoldHtml)));
    const foldBarHtml = hasFolds ? `
      <div class="ov-fold-bar">
        <span>${LT.ico("layers")} ${L("技术明细", "Technical details")}</span>
        <button type="button" class="btn btn-sm btn-ghost" id="btn-ov-toggle-all" aria-expanded="${ui.ovAllExpanded}">
          ${foldLabel(ui.ovAllExpanded)}
        </button>
      </div>` : "";

    const handoffActionHtml = (!humanMode && LT.renderHandoffActionPanel) ? LT.renderHandoffActionPanel({ compact: false }) : "";
    const freshnessBannerHtml = (!humanMode && LT.renderFreshnessBanner) ? LT.renderFreshnessBanner({ compact: false }) : "";
    const missingGapsHtml = (!humanMode && LT.renderMissingGapsPanel) ? LT.renderMissingGapsPanel({ compact: false }) : "";
    const harnessTailHtml = humanMode ? "" : `${handoffHtml}${glossaryPreviewHtml}${optPulseFoldHtml}`;
    container.innerHTML = `<div class="ov-wrap">${heroHtml}${handoffActionHtml}${freshnessBannerHtml}${charterHtml}${missingGapsHtml}${reportsHtml}${diagramsHtml}${openSectionsHtml}${decisionHtml}${foldBarHtml}${foldedSectionsHtml}${datasetHtml}${harnessTailHtml}</div>`;
    // Diagram headings come from the shared SVG renderer. Leave SVG content alone.
    container.querySelectorAll(".ov-diagram-panel .panel-title > span:first-child").forEach(el => {
      el.innerHTML = LT.ico("route") + " " + esc(headingText(el.textContent));
    });
    const more = container.querySelector(".ov-summary-more");
    if (more) more.onclick = () => {
      const open = $("ov-summary").classList.toggle("is-expanded");
      more.setAttribute("aria-expanded", String(open));
      more.querySelector("span").textContent = open ? L("收起摘要", "Collapse summary") : L("展开摘要", "Read full summary");
    };
    if (LT.wireHandoffInteractions) LT.wireHandoffInteractions(container);
    const details = container.querySelector("#ov-report-archive");
    if (details) {
      details.ontoggle = () => { if (details.isConnected) ui.ovReportArchiveOpen = details.open; };
      const filters = details.querySelectorAll("[data-archive-kind]");
      filters.forEach(btn => btn.onclick = () => {
        ui.ovReportArchiveFilter = btn.dataset.archiveKind;
        filters.forEach(el => el.setAttribute("aria-pressed", el === btn));
        details.querySelector("#ov-report-archive-list").innerHTML = archiveList();
      });
    }


    const chToggle = $("btn-toggle-charter");
    if (chToggle) {
      chToggle.addEventListener("click", () => {
        ui.charterCollapsed = !ui.charterCollapsed;
        renderOverviewTab();
        $("btn-toggle-charter")?.focus({ preventScroll: true });
      });
    }
    const chMore = $("btn-charter-more");
    if (chMore) {
      chMore.addEventListener("click", () => {
        ui.charterShowAll = !ui.charterShowAll;
        renderOverviewTab();
        $("btn-charter-more")?.focus({ preventScroll: true });
      });
    }
    const chEdit = $("btn-edit-charter");
    if (chEdit) {
      chEdit.addEventListener("click", () => LT.openCharterFormDrawer());
    }

    container.querySelectorAll("[data-ov-jump]").forEach((btn) => {
      btn.addEventListener("click", () => LT.switchTab(btn.dataset.ovJump));
    });
    container.querySelectorAll("[data-ov-open-node]").forEach((el) => {
      el.addEventListener("click", () => LT.openNodeDrawer(el.dataset.ovOpenNode));
      el.addEventListener("keydown", event => {
        if (event.target === el && (event.key === "Enter" || event.key === " ")) {
          event.preventDefault();
          el.click();
        }
      });
    });
    container.querySelectorAll("[data-open-node]").forEach((el) => {
      el.addEventListener("click", () => LT.openNodeDrawer(el.dataset.openNode));
    });
    container.querySelectorAll("[data-ov-copy]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = handoff[Number(btn.dataset.ovCopy)];
        if (item && item.copy_value) copyText(item.copy_value, L(`已复制：${item.label || "路径"}`, `Copied: ${item.label || "path"}`));
      });
    });
    const ovToggleAll = $("btn-ov-toggle-all");
    if (ovToggleAll) {
      ovToggleAll.addEventListener("click", () => {
        ui.ovAllExpanded = !ui.ovAllExpanded;
        container.querySelectorAll("details.ov-fold").forEach((d) => { d.open = ui.ovAllExpanded; });
        ovToggleAll.setAttribute("aria-expanded", String(ui.ovAllExpanded));
        ovToggleAll.innerHTML = foldLabel(ui.ovAllExpanded);
      });
    }
    const ovGloss = $("btn-ov-glossary");
    if (ovGloss) ovGloss.addEventListener("click", () => openGlossaryModal(true));
    const ovGlossAll = $("btn-ov-glossary-all");
    if (ovGlossAll) ovGlossAll.addEventListener("click", () => openGlossaryModal(true));
    const ovBrief = $("btn-ov-brief");
    if (ovBrief) ovBrief.addEventListener("click", () => openBriefModal(true));
    const ovOpenDiag = $("btn-ov-open-diag");
    if (ovOpenDiag) {
      ovOpenDiag.addEventListener("click", () => {
        ui.diagOpen = true;
        LT.switchTab("tree");
      });
    }

    annotateGlossaryTerms(container);
    applyTextHighlights(container, { tab: "overview", scope_kind: "tab", scope_id: "" });
  }

  Object.assign(LT, {
    renderOverviewCharter,
    renderOverviewSectionCard,
    renderOverviewTab,
  });
})(window.LT);
