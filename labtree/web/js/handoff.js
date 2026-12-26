/* LabTree Web UI Module: js/handoff.js
 * Generic freshness/conflict banner, comparability contract & pairwise checks,
 * 6-link research reasoning chain, actionable handoff cards, and recorder gap feedback.
 */
((LT) => {
  "use strict";

  const {
    BRANCH_STATUS_META,
    L,
    NODE_STATUS_META,
    activeCaveats,
    branchStatusLabel,
    copyText,
    effectiveDenom,
    esc,
    fmtPrimaryLabel,
    fmtPrimaryShort,
    fmtRelative,
    formatBranchChanges,
    formatBranchRationale,
    getBaselineNode,
    getBranchMap,
    getBranchPurpose,
    getBranchTakeaway,
    getBranches,
    getMeta,
    getNodeMap,
    getNodes,
    getOutcomeBadge,
    getServerDiagnostics,
    isExcludedNode,
    isGraveNode,
    isNum,
    isPartialNode,
    isSmallSampleNode,
    isWithdrawnNode,
    nodeStatusLabel,
    normBranchStatus,
    plainName,
    primaryScore,
    ui,
  } = LT;

  function getFreshnessAudit() {
    const d = getServerDiagnostics();
    return (d && d.freshness && typeof d.freshness === "object") ? d.freshness : null;
  }

  function getHandoffPackage() {
    const d = getServerDiagnostics();
    return (d && d.handoff && typeof d.handoff === "object") ? d.handoff : null;
  }

  function getMetricSpec() {
    const d = getServerDiagnostics();
    return (d && d.metric_spec && typeof d.metric_spec === "object") ? d.metric_spec : null;
  }

  function getComparabilityMap() {
    const d = getServerDiagnostics();
    return (d && d.comparability && typeof d.comparability === "object") ? d.comparability : {};
  }

  function getNodeComparability(nodeOrId) {
    const id = typeof nodeOrId === "string" ? nodeOrId : (nodeOrId && nodeOrId.id);
    if (!id) return null;
    const map = getComparabilityMap();
    if (map[id]) return map[id];
    const n = typeof nodeOrId === "object" ? nodeOrId : getNodeMap().get(id);
    if (!n) return null;
    const denom = effectiveDenom(n);
    const partial = isPartialNode(n);
    const small = isSmallSampleNode(n);
    return {
      node_id: id,
      status: String(n.status || ""),
      dataset_hash: n.dataset_hash || null,
      git_diff_hash: n.git_diff_hash || null,
      git_diff_status: n.git_diff_status || null,
      params_hash: n.params_hash || null,
      fact_sealed: Boolean(n.fact_sealed),
      fact_mutated: Boolean(n.fact_mutated),
      tier: n.tier || "milestone",
      has_score: primaryScore(n) !== null,
      is_excluded: isExcludedNode(n),
      cohort: n.cohort || null,
      metric_kind: n.metric_kind || null,
      eval_scope: n.eval_scope || (partial ? "partial" : (small ? "local" : "unknown")),
      eval_mode: n.eval_mode || n.environment || "unknown",
      eval_method: n.eval_method || null,
      sample_size: isNum(n.sample_size) ? n.sample_size : denom,
      denominator_label: n.denominator_label || null,
      budget: typeof n.budget === "string" ? n.budget : (n.budget && typeof n.budget === "object" ? Object.entries(n.budget).map(([k, v]) => `${k}=${v}`).join(", ") : null),
      is_partial: partial,
      is_small_sample: small,
      missing_fields: [],
      completeness: isExcludedNode(n) ? "excluded" : "partial",
    };
  }

  function fmtScopeChip(scope) {
    const s = String(scope || "unknown").toLowerCase();
    if (s === "full") return `<span class="comp-chip is-full" title="${L("整体/全量评测", "Overall / Full evaluation")}">${L("整体", "Overall")}</span>`;
    if (s === "local") return `<span class="comp-chip is-local" title="${L("局部子集或组件评测，不可直接替代整体结论", "Local subset/component eval; not equivalent to overall")}">${L("局部", "Local")}</span>`;
    if (s === "partial") return `<span class="comp-chip is-partial" title="${L("部分完成/进行中，不可直接宣布胜负", "Partial / in-flight run; do not declare winner")}">${L("部分", "Partial")}</span>`;
    return `<span class="comp-chip is-missing" title="${L("未标明整体或局部范围", "Scope unspecified")}">${L("范围未标", "Scope ?")}</span>`;
  }

  function fmtModeChip(mode) {
    const m = String(mode || "unknown").toLowerCase();
    if (m === "real") return `<span class="comp-chip is-real" title="${L("真实/线上/实际环境实测", "Real / production / actual evaluation")}">${L("实际", "Real")}</span>`;
    if (m === "simulated") return `<span class="comp-chip is-sim" title="${L("模拟/离线仿真环境，不可与实际环境直接划等号", "Simulated / offline proxy; not equivalent to real")}">${L("模拟", "Simulated")}</span>`;
    return `<span class="comp-chip is-missing" title="${L("未标明实际或模拟环境", "Environment unspecified")}">${L("环境未标", "Env ?")}</span>`;
  }

  function checkPairComparability(nodeA, nodeB) {
    if (!nodeA || !nodeB) {
      return { comparable: false, verdict: "incomparable", blockers: [L("缺少参照实验", "Missing reference run")], cautions: [] };
    }
    const ca = getNodeComparability(nodeA) || {};
    const cb = getNodeComparability(nodeB) || {};
    const blockers = [];
    const cautions = [];

    if (ca.dataset_hash && cb.dataset_hash && ca.dataset_hash !== cb.dataset_hash) {
      blockers.push(L(
        `数据集物理指纹不同（${ca.dataset_hash} vs ${cb.dataset_hash}）`,
        `Different dataset fingerprint (${ca.dataset_hash} vs ${cb.dataset_hash})`
      ));
    }
    if (nodeA.git_commit && nodeA.git_commit === nodeB.git_commit && (
      (ca.git_diff_status ?? null) !== (cb.git_diff_status ?? null)
      || (ca.git_diff_hash ?? null) !== (cb.git_diff_hash ?? null)
      || (nodeA.git_dirty ?? null) !== (nodeB.git_dirty ?? null)
    )) {
      cautions.push(L(
        "同一提交下工作区状态或差异指纹不同",
        "Different working tree state or diff fingerprint at the same commit"
      ));
    }
    if (ca.fact_mutated || cb.fact_mutated) {
      cautions.push(L(
        "终态封存后指标曾被人工改写",
        "Metrics mutated after initial completion seal"
      ));
    }
    if (ca.is_excluded || cb.is_excluded) {
      const who = [ca.is_excluded ? nodeA.id : null, cb.is_excluded ? nodeB.id : null].filter(Boolean).join(", ");
      blockers.push(L(`包含已作废或已撤回记录（${who}），严禁宣布胜负`, `Excluded/invalidated/withdrawn run (${who}) cannot be used to declare a winner`));
    }
    if ((ca.metric_kind || "") !== (cb.metric_kind || "")) {
      blockers.push(L(
        `指标口径域不同（${ca.metric_kind || "主口径"} vs ${cb.metric_kind || "主口径"}）`,
        `Different metric domains (${ca.metric_kind || "primary"} vs ${cb.metric_kind || "primary"})`
      ));
    }
    if (ca.cohort && cb.cohort && ca.cohort !== cb.cohort) {
      blockers.push(L(`评测口径不同（${ca.cohort} vs ${cb.cohort}）`, `Different cohorts (${ca.cohort} vs ${cb.cohort})`));
    } else if (Boolean(ca.cohort) !== Boolean(cb.cohort)) {
      const missId = ca.cohort ? nodeB.id : nodeA.id;
      blockers.push(L(
        `${missId} 缺少评测口径，无法确认与「${ca.cohort || cb.cohort}」同口径可比`,
        `Missing cohort on ${missId} (cannot verify comparability with ${ca.cohort || cb.cohort})`
      ));
    }
    const modeA = ca.eval_mode || "unknown";
    const modeB = cb.eval_mode || "unknown";
    if (modeA !== "unknown" && modeB !== "unknown" && modeA !== modeB) {
      blockers.push(L(`模拟与实际环境不同（${modeA} vs ${modeB}），不可直接判胜负`, `Simulated vs Real mismatch (${modeA} vs ${modeB})`));
    } else if ((modeA === "unknown") !== (modeB === "unknown")) {
      cautions.push(L(`一方未标明实际/模拟环境（${modeA} vs ${modeB}）`, `Eval environment unspecified on one run (${modeA} vs ${modeB})`));
    }
    const scopeA = ca.eval_scope || "unknown";
    const scopeB = cb.eval_scope || "unknown";
    if (scopeA !== "unknown" && scopeB !== "unknown" && scopeA !== scopeB) {
      blockers.push(L(`局部/部分评测与整体评测范围不一致（${scopeA} vs ${scopeB}）`, `Local/partial vs overall scope mismatch (${scopeA} vs ${scopeB})`));
    }
    const na = ca.sample_size;
    const nb = cb.sample_size;
    if (na == null && nb == null && !ca.cohort && !cb.cohort && !ca.eval_method && !cb.eval_method) {
      cautions.push(L("双方均缺少样本量、评测口径与评测方式，差值仅供参考，暂不能直接宣布胜负", "Missing sample size, cohort, and eval protocol on both runs — treat delta as unverified"));
    } else if ((na == null) !== (nb == null)) {
      const missId = na != null ? nodeB.id : nodeA.id;
      blockers.push(L(`${missId} 缺少样本量/分母，无法确认同口径可比`, `Missing sample size/denominator on ${missId}`));
    } else if (na != null && nb != null && Number(na) !== Number(nb)) {
      cautions.push(L(`样本量不一致（n=${na} vs n=${nb}）`, `Sample size differs (n=${na} vs n=${nb})`));
    }
    if (ca.budget && cb.budget && String(ca.budget).trim().toLowerCase() !== String(cb.budget).trim().toLowerCase()) {
      blockers.push(L(`预算/算力约束不同（${ca.budget} vs ${cb.budget}）`, `Different budget constraints (${ca.budget} vs ${cb.budget})`));
    } else if (Boolean(ca.budget) !== Boolean(cb.budget)) {
      cautions.push(L(`一方未登记预算约束（${ca.budget || "未登记"} vs ${cb.budget || "未登记"}）`, `Budget missing on one run (${ca.budget || "unspecified"} vs ${cb.budget || "unspecified"})`));
    }
    if (ca.is_partial || cb.is_partial) {
      blockers.push(L("包含进行中/部分样本记录，完成前不能宣布胜负", "Includes partial/in-flight run; wait for completion before declaring winner"));
    }
    if (ca.is_small_sample || cb.is_small_sample) {
      cautions.push(L("包含小样本探针，仅作方向参考", "Includes small-sample probe; directional only"));
    }
    if (!ca.eval_method || !cb.eval_method) {
      cautions.push(L("至少一方未登记评测方式，推广前请核对", "Eval method unspecified on one or both runs"));
    }

    const verdict = blockers.length ? "incomparable" : (cautions.length ? "caution" : "comparable");
    return { comparable: blockers.length === 0, verdict, blockers, cautions };
  }

  function getBranchConflictInfo(branchId) {
    const fr = getFreshnessAudit();
    if (!fr || !fr.branch_conflict_map || !branchId) return null;
    return fr.branch_conflict_map[branchId] || null;
  }

  function renderReconciledBranchStatusPill(branch, { short = false } = {}) {
    if (!branch) return "";
    const st = normBranchStatus(branch.status);
    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
    const cinfo = getBranchConflictInfo(branch.id);
    if (cinfo && cinfo.has_status_conflict) {
      const lbl = L(cinfo.badge_zh || "已有记录 · 状态待核", cinfo.badge_en || "Has Runs · Verify Status");
      const tip = L(cinfo.note_zh || cinfo.note_en || "", cinfo.note_en || "");
      return `<span class="pill pill-reconcile" title="${esc(tip)}">${LT.ico("alert")} ${esc(lbl)}</span>`;
    }
    if (st === "running") {
      return `<span class="pill pill-running"><span class="dot dot-running" style="width:${short ? "5.5px" : "6px"};height:${short ? "5.5px" : "6px"};"></span>${short ? L("进行中", "Run") : L("进行中", "Running")}</span>`;
    }
    return `<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`;
  }

  function formatEvalMethodDisplay(nc) {
    if (!nc) {
      return { text: L("未登记", "Not recorded"), isDefault: false, isMissing: true };
    }
    if (nc.eval_method) {
      return { text: String(nc.eval_method), isDefault: false, isMissing: false };
    }
    if (nc.project_default_eval_method) {
      return {
        text: L(
          `该次未确认（项目默认：${nc.project_default_eval_method}）`,
          `Unconfirmed for this run (project default: ${nc.project_default_eval_method})`
        ),
        isDefault: true,
        isMissing: true,
      };
    }
    return { text: L("未登记", "Not recorded"), isDefault: false, isMissing: true };
  }

  function renderFreshnessBanner({ compact = false } = {}) {
    const fr = getFreshnessAudit();
    if (!fr) return "";
    const status = fr.status || "synced";
    const conflicts = Array.isArray(fr.conflicts) ? fr.conflicts : [];
    const groups = Array.isArray(fr.conflict_groups) && fr.conflict_groups.length ? fr.conflict_groups : null;
    const newEv = Array.isArray(fr.new_evidence) ? fr.new_evidence : [];

    const bannerId = compact ? "truth-sync-banner-compact" : "truth-sync-banner";
    if (status === "empty") {
      return `
        <div class="truth-sync-banner is-empty" id="${bannerId}">
          <div class="ts-head">
            <span class="pill pill-planned">${LT.ico("git-branch")} ${L("空白项目 · 待初始化", "Blank Project · Ready to Start")}</span>
            <span class="ts-desc">${L("尚未登记立项动机、实验分支与实测记录；信息缺口将如实提示，不会假造结论或命令。", "No motivation, branches, or runs recorded yet. Missing items are shown explicitly without fabrication.")}</span>
          </div>
        </div>`;
    }

    const toneCls = status === "conflict" ? "is-conflict" : (status === "needs_review" ? "is-warn" : "is-synced");
    const grpCnt = groups ? groups.length : conflicts.length;
    const blkGrpCnt = groups ? (fr.blocker_group_count || groups.filter((g) => g.severity === "blocker").length) : (fr.blocker_count || 0);
    const statusPill = status === "conflict"
      ? `<span class="pill pill-failed">${LT.ico("alert")} ${L(`待核对冲突 (${esc(blkGrpCnt)} 项对象 / ${conflicts.length} 处来源)`, `Conflicts (${esc(blkGrpCnt)} target / ${conflicts.length} check)`)}</span>`
      : (status === "needs_review"
        ? `<span class="pill pill-queued">${LT.ico("alert")} ${L(`存在后续新证据 / 待复核 (${newEv.length} 新记录 · ${grpCnt} 项提醒)`, `Needs Review (${newEv.length} new · ${grpCnt} alert)`)}</span>`
        : `<span class="pill pill-done">✓ ${L("首页与分支实测已同步", "Summary & Branch Evidence Synced")}</span>`);

    const confTimeHtml = fr.overview_confirmed_at
      ? `<span class="ts-meta-chip mono">${L("最后确认", "Confirmed")}: <b>${esc(fr.overview_confirmed_at)}</b></span>`
      : (fr.has_overview ? `<span class="ts-meta-chip is-missing mono">${LT.ico("alert")} ${L("缺少最后确认时间", "No confirmed_at")}</span>` : "");
    const latestTimeHtml = fr.latest_evidence_at
      ? `<span class="ts-meta-chip mono">${L("最新实测记录", "Latest Evidence")}: <b>${esc(fr.latest_evidence_at)}</b></span>`
      : "";

    const renderConflictJump = (c) => {
      if (c.target_kind === "branch" && getBranchMap().has(c.target_id)) {
        return `<button type="button" class="btn btn-sm btn-ghost" data-ho-branch="${esc(c.target_id)}">${L("核对分支 →", "Inspect Branch →")}</button>`;
      }
      if (c.target_kind === "node" && getNodeMap().has(c.target_id)) {
        return `<button type="button" class="btn btn-sm btn-ghost" data-ho-node="${esc(c.target_id)}">${L("核对节点 →", "Inspect Run →")}</button>`;
      }
      if (c.target_kind === "belief") {
        return `<button type="button" class="btn btn-sm btn-ghost" data-ho-memory="beliefs">${L("查看信念 →", "Inspect Beliefs →")}</button>`;
      }
      return "";
    };

    const renderGroupedConflicts = () => {
      if (!groups || !groups.length) return "";
      const list = compact ? groups.slice(0, 3) : groups;
      return `
        <div class="ts-conflicts">
          <div class="ts-subhead">${LT.ico("alert")} ${L("待核对冲突（按对象归组；保留可展开历史原文与出处，切勿将旧状态当作实时结论）", "Pending Conflicts (Grouped by target; expand to inspect original stale excerpts)")}</div>
          ${list.map((g) => {
            const evList = Array.isArray(g.actual_evidence) ? g.actual_evidence : [];
            const histList = Array.isArray(g.historical_sources) ? g.historical_sources : [];
            const scopeNote = g.is_partial_or_local_only
              ? `<span class="pill pill-queued">${L("仅局部/模拟或缺口径试跑 ≠ 整条路线完成", "Local/partial/uncalibrated probe ≠ route complete")}</span>`
              : "";
            const evChips = evList.length ? `
              <div class="ts-ev-inline">
                ${evList.map((e) => {
                  const metaBits = [
                    e.display || "",
                    e.eval_scope && e.eval_scope !== "unknown" ? e.eval_scope : "",
                    e.eval_mode && e.eval_mode !== "unknown" ? e.eval_mode : "",
                    e.sample_size != null ? `n=${e.sample_size}` : L("缺n", "no n"),
                  ].filter(Boolean).join(" · ");
                  return `<button type="button" class="ev-jump-chip mono" data-ho-node="${esc(e.node_id)}">${LT.ico("flask")} ${esc(e.node_id)}${metaBits ? ` (${esc(metaBits)})` : ""}</button>`;
                }).join("")}
              </div>` : "";
            const histFold = histList.length ? `
              <details class="ts-hist-fold">
                <summary>${LT.ico("history")} ${L(`查看历史状态与原文出处 (${histList.length} 处)`, `View historical statements & sources (${histList.length})`)}</summary>
                <ul class="ts-hist-list">
                  ${histList.map((h) => `
                    <li>
                      <span class="code-tag mono">${esc(h.source || h.kind)}</span>
                      <span>${esc(L(h.title_zh || h.title_en, h.title_en))}</span>
                      ${(h.detail_zh || h.detail_en) ? `<div class="ts-hist-detail">${esc(L(h.detail_zh || h.detail_en, h.detail_en))}</div>` : ""}
                    </li>`).join("")}
                </ul>
              </details>` : "";
            return `
              <div class="ts-conflict-row sev-${esc(g.severity || "warn")}">
                <div class="ts-conflict-main">
                  <div class="ts-conflict-title">
                    <span class="pill ${g.severity === "blocker" ? "pill-failed" : "pill-queued"}">${g.severity === "blocker" ? L("状态待核", "Verify Status") : L("待复核", "Review")}</span>
                    ${g.count > 1 ? `<span class="pill pill-muted mono">${esc(g.count)} ${L("处来源", "sources")}</span>` : ""}
                    <span>${esc(L(g.summary_zh || g.summary_en, g.summary_en))}</span>
                  </div>
                  ${scopeNote ? `<div style="margin-top:2px;">${scopeNote}</div>` : ""}
                  ${evChips}
                  ${histFold}
                </div>
                ${renderConflictJump(g)}
              </div>`;
          }).join("")}
        </div>`;
    };

    const conflictsHtml = groups
      ? renderGroupedConflicts()
      : (conflicts.length ? `
        <div class="ts-conflicts">
          <div class="ts-subhead">${LT.ico("alert")} ${L("待核对冲突（新证据已覆盖或与首页/分支状态不一致，切勿静默沿用旧判断）", "Pending Conflicts (Do not silently rely on outdated summaries)")}</div>
          ${(compact ? conflicts.slice(0, 3) : conflicts).map((c) => `
            <div class="ts-conflict-row sev-${esc(c.severity || "warn")}">
              <div class="ts-conflict-main">
                <div class="ts-conflict-title">
                  <span class="pill ${c.severity === "blocker" ? "pill-failed" : "pill-queued"}">${c.severity === "blocker" ? L("状态冲突", "Conflict") : L("待复核", "Review")}</span>
                  <span>${esc(L(c.zh_title || c.title, c.title))}</span>
                </div>
                <div class="ts-conflict-detail">${esc(L(c.zh_detail || c.detail, c.detail))}</div>
              </div>
              ${renderConflictJump(c)}
            </div>
          `).join("")}
        </div>` : "");

    const newEvHtml = (fr.is_overview_stale && newEv.length) ? `
      <div class="ts-newev">
        <div class="ts-subhead">${LT.ico("spark")} ${L(`上次确认后新增的后续证据 (${esc(fr.new_evidence_count)} 条)`, `Subsequent Evidence Since Last Confirmation (${esc(fr.new_evidence_count)})`)}</div>
        <div class="ts-newev-chips">
          ${newEv.slice(0, compact ? 4 : 8).map((ev) => {
            const attr = ev.kind === "branch" ? `data-ho-branch="${esc(ev.id)}"` : `data-ho-node="${esc(ev.id)}"`;
            const icon = LT.ico(ev.kind === "branch" ? "git-branch" : "flask");
            return `
              <button type="button" class="ts-ev-chip" ${attr} title="${esc(ev.summary || ev.title)}">
                <span>${icon} ${esc(ev.title)}</span>
                <span class="code-tag mono">${esc(ev.status)}</span>
                ${ev.timestamp ? `<span class="mono ts-ev-time">${esc(ev.timestamp)}</span>` : ""}
              </button>`;
          }).join("")}
        </div>
      </div>` : "";

    if (compact && status === "synced" && !conflicts.length && !newEv.length) return "";

    if (compact) {
      const hasDetails = Boolean(conflictsHtml || newEvHtml);
      return `
        <div class="truth-sync-banner is-compact ${toneCls}" id="${bannerId}">
          <div class="ts-head">
            <div class="ts-head-left">
              ${statusPill}
              ${confTimeHtml}
              ${latestTimeHtml}
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${hasDetails ? `<details class="ts-inline-details"><summary class="btn btn-sm btn-ghost">${L("展开核对明细 ▾", "Details ▾")}</summary><div class="ts-inline-pop">${conflictsHtml}${newEvHtml}</div></details>` : ""}
              <button type="button" class="btn btn-sm btn-ghost" data-ho-brief="1">${LT.ico("file-text")} ${L("交接简报", "Brief")}</button>
            </div>
          </div>
        </div>`;
    }

    return `
      <div class="truth-sync-banner ${toneCls}" id="${bannerId}">
        <div class="ts-head">
          <div class="ts-head-left">
            ${statusPill}
            ${confTimeHtml}
            ${latestTimeHtml}
          </div>
        </div>
        ${conflictsHtml}
        ${newEvHtml}
      </div>`;
  }

  function renderLatestVsRecommendedStrip() {
    const fr = getFreshnessAudit();
    if (!fr || !fr.latest_run || !fr.latest_run.differs_from_recommended) return "";
    const lr = fr.latest_run;
    const sm = NODE_STATUS_META[lr.status] || NODE_STATUS_META.paused;
    return `
      <div class="latest-vs-rec-strip" id="latest-vs-rec-strip">
        <div class="lvr-left">
          <span class="lvr-label">${LT.ico("clock")} ${L("最新记录 ≠ 当前推荐方案", "Latest Run ≠ Recommended")}</span>
          <span class="lvr-name"><b>${esc(lr.name)}</b> <span class="code-tag mono">${esc(lr.node_id)}</span></span>
          <span class="pill ${sm.pill}">${esc(nodeStatusLabel(lr.status))}</span>
          ${lr.metric_text ? `<span class="mono lvr-val">${esc(lr.metric_text)}</span>` : ""}
          ${lr.timestamp ? `<span class="mono lvr-ts">${esc(lr.timestamp)}</span>` : ""}
        </div>
        <div class="lvr-body">
          <span>${esc(L(lr.caution_zh || lr.caution_en, lr.caution_en))}</span>
          <button type="button" class="btn btn-sm btn-ghost" data-ho-node="${esc(lr.node_id)}">${L("查看记录", "Inspect Run")} ${LT.ico("chevron-right")}</button>
        </div>
      </div>`;
  }

  function renderHandoffActionPanel({ compact = false } = {}) {
    const ho = getHandoffPackage();
    if (!ho) return "";
    const prob = ho.current_problem || {};
    const acts = Array.isArray(ho.next_actions) ? ho.next_actions : [];
    const globalRepro = Array.isArray(ho.global_repro_entrypoints) ? ho.global_repro_entrypoints : [];

    const missingPill = (lbl) => `<span class="ho-missing-tag">${LT.ico("alert")} ${esc(lbl)}</span>`;

    const actsHtml = acts.length ? `
      <div class="ho-action-list">
        ${(compact ? acts.slice(0, 2) : acts).map((act, idx) => {
          const st = normBranchStatus(act.status);
          const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
          const actBr = act.branch_id ? getBranchMap().get(act.branch_id) : null;
          const actConflict = act.branch_id ? getBranchConflictInfo(act.branch_id) : null;
          const statusPillHtml = actBr
            ? renderReconciledBranchStatusPill(actBr)
            : `<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`;
          const mats = Array.isArray(act.required_materials) ? act.required_materials : [];
          const repros = Array.isArray(act.repro_entrypoints) ? act.repro_entrypoints : [];
          const evRefs = Array.isArray(act.evidence_refs) ? act.evidence_refs : [];
          return `
            <div class="ho-action-card">
              <div class="ho-act-head">
                <div class="ho-act-title-wrap">
                  ${statusPillHtml}
                  ${act.priority === "P0" ? `<span class="pill pill-p0">P0</span>` : (act.priority === "P1" ? `<span class="pill pill-muted">P1</span>` : "")}
                  <span class="ho-act-title">${esc(act.title)}</span>
                </div>
                ${act.branch_id && getBranchMap().has(act.branch_id)
                  ? `<button type="button" class="btn btn-sm btn-ghost" data-ho-branch="${esc(act.branch_id)}">${L("打开分支详情 →", "Open Branch →")}</button>`
                  : ""}
              </div>
              ${actConflict && actConflict.has_status_conflict
                ? `<div class="ov-stale-note">${LT.ico("alert")} ${esc(L(actConflict.note_zh || actConflict.note_en, actConflict.note_en))}</div>`
                : ""}
              <div class="ho-act-grid">
                <div class="ho-slot">
                  <span class="ho-slot-k">${LT.ico("lightbulb")} ${L("依据", "Rationale")}</span>
                  <div class="ho-slot-v">
                    ${act.rationale ? esc(act.rationale) : missingPill(L("未登记推进依据", "Rationale missing"))}
                    ${evRefs.length ? `<div class="ho-ref-chips">${evRefs.map((ref) => {
                      if (ref.startsWith("branch:")) {
                        const bid = ref.slice(7);
                        return getBranchMap().has(bid) ? `<button type="button" class="ev-jump-chip mono" data-ho-branch="${esc(bid)}">${LT.ico("git-branch")} ${esc(bid)}</button>` : "";
                      }
                      return getNodeMap().has(ref) ? `<button type="button" class="ev-jump-chip mono" data-ho-node="${esc(ref)}">${LT.ico("paperclip")} ${esc(ref)}</button>` : "";
                    }).join("")}</div>` : ""}
                  </div>
                </div>
                <div class="ho-slot">
                  <span class="ho-slot-k">${LT.ico("box")} ${L("所需材料", "Materials")}</span>
                  <div class="ho-slot-v">
                    ${mats.length
                      ? `<ul class="ho-mini-list">${mats.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>`
                      : missingPill(L("未登记所需数据/权重/环境材料", "Required materials not recorded"))}
                  </div>
                </div>
                <div class="ho-slot">
                  <span class="ho-slot-k">${LT.ico("wrench")} ${L("复现入口", "Repro Entry")}</span>
                  <div class="ho-slot-v">
                    ${repros.length ? repros.map((cmd) => `
                      <div class="ho-cmd-row">
                        <code class="ho-cmd mono">${esc(cmd)}</code>
                        <button type="button" class="copy-mini-btn" data-ho-copy-val="${esc(cmd)}">${LT.ico("copy")} ${L("复制", "Copy")}</button>
                      </div>`).join("")
                      : missingPill(L("未登记复现命令或脚本（请勿自行假造命令）", "Repro command not recorded — do not invent"))}
                  </div>
                </div>
                <div class="ho-slot">
                  <span class="ho-slot-k">${LT.ico("check")} ${L("继续条件", "Continue / Go")}</span>
                  <div class="ho-slot-v">${act.continue_criteria ? esc(act.continue_criteria) : missingPill(L("未登记继续/晋升条件", "Continue criteria missing"))}</div>
                </div>
                <div class="ho-slot">
                  <span class="ho-slot-k">${LT.ico("stop")} ${L("停止 / 止损条件", "Stop / Rollback")}</span>
                  <div class="ho-slot-v">${act.stop_criteria ? esc(act.stop_criteria) : missingPill(L("未登记停止/回滚条件", "Stop criteria missing"))}</div>
                </div>
              </div>
            </div>`;
        }).join("")}
      </div>` : `<div class="ho-empty-note">${LT.ico("alert")} ${L("当前未登记待执行的下一步分支或行动项，请先确认最新实验结论或联系记录者补录。", "No active or planned next steps recorded yet.")}</div>`;

    const globalReproHtml = (!compact && globalRepro.length) ? `
      <div class="ho-global-repro">
        <div class="ts-subhead">${LT.ico("link")} ${L("已登记项目级复现入口（真实记录，一键复制）", "Registered Project Repro Entrypoints")}</div>
        <div class="ho-repro-chips">
          ${globalRepro.map((g) => `
            <div class="ho-repro-pill">
              <span class="ho-repro-lbl">${esc(g.label)}</span>
              <code class="mono">${esc(g.value)}</code>
              ${g.copy_value ? `<button type="button" class="copy-mini-btn" data-ho-copy-val="${esc(g.copy_value)}" aria-label="${L("复制", "Copy")}">${LT.ico("copy")}</button>` : ""}
            </div>`).join("")}
        </div>
      </div>` : "";

    return `
      <div class="panel ho-panel" id="${compact ? "handoff-action-panel-compact" : "handoff-action-panel"}">
        <div class="panel-head">
          <div class="panel-title">
            <span>${LT.ico("route")} ${L("接手指南", "Research handoff")}</span>
          </div>
          <span class="pill pill-muted mono">${acts.length} ${L("项动作", "actions")}</span>
        </div>
        <div class="ho-panel-body">
          <div class="ho-problem-bar">
            <span class="ho-prob-k">${LT.ico("target")} ${L("当前要解决的问题：", "Current Problem: ")}</span>
            <span class="ho-prob-v">${prob.missing ? missingPill(L("尚未登记当前核心问题", "Current problem not specified")) : esc(prob.text)}</span>
          </div>
          ${ho.recommended_sequence ? `<div class="ov-callout is-emerald"><b>${L("推荐推进顺序：", "Recommended Sequence: ")}</b>${esc(ho.recommended_sequence)}</div>` : ""}
          ${actsHtml}
          ${globalReproHtml}
        </div>
      </div>`;
  }

  function renderMissingGapsPanel({ compact = false } = {}) {
    const ho = getHandoffPackage();
    if (!ho) return "";
    const gaps = Array.isArray(ho.missing_gaps) ? ho.missing_gaps : [];
    const catMap = {
      origin: L("研究起因", "Origin"),
      problem: L("核心问题", "Problem"),
      freshness: L("确认时间", "Freshness"),
      metric_spec: L("指标定义", "Metric Spec"),
      comparability: L("可比口径", "Comparability"),
      handoff_action: L("复现/门槛", "Repro / Gates"),
      negative_reason: L("失败/作废原因", "Failure Reason"),
      causality: L("因果/对照", "Causality"),
    };

    if (!gaps.length) {
      if (compact) return "";
      return `
        <div class="panel ho-gaps-panel is-clean" id="${compact ? "handoff-gaps-panel-compact" : "handoff-gaps-panel"}">
          <div class="panel-head">
            <div class="panel-title"><span>${LT.ico("check")} ${L("接手信息完整度核查：未发现关键缺口", "Handoff Completeness Audit: No Critical Gaps")}</span></div>
            <span class="pill pill-done">0 ${L("项缺口", "gaps")}</span>
          </div>
        </div>`;
    }

    const renderGapJump = (g) => {
      if (g.target_kind === "branch" && getBranchMap().has(g.target_id)) {
        return `<button type="button" class="btn btn-sm btn-ghost" data-ho-branch="${esc(g.target_id)}">${L("定位分支 →", "Open Branch →")}</button>`;
      }
      if (g.target_kind === "node" && getNodeMap().has(g.target_id)) {
        return `<button type="button" class="btn btn-sm btn-ghost" data-ho-node="${esc(g.target_id)}">${L("定位节点 →", "Open Run →")}</button>`;
      }
      return "";
    };

    const visibleGaps = compact ? gaps.slice(0, 4) : gaps;
    return `
      <div class="panel ho-gaps-panel" id="${compact ? "handoff-gaps-panel-compact" : "handoff-gaps-panel"}">
        <div class="panel-head">
          <div class="panel-title">
            <span>${LT.ico("alert")} ${L("待补充的信息", "Information gaps")}</span>
            <span class="pill pill-queued mono">${gaps.length} ${L("项待补录", "gaps")}</span>
          </div>
          <button type="button" class="btn btn-sm btn-primary" data-copy-recorder-feedback="1">${LT.ico("copy")} ${L("复制补录反馈给记录者", "Copy Recorder Feedback")}</button>
        </div>
        <div class="ho-gaps-body">
          ${visibleGaps.map((g) => `
            <div class="ho-gap-row sev-${esc(g.severity || "warn")}">
              <div class="ho-gap-main">
                <div class="ho-gap-top">
                  <span class="pill ${g.severity === "blocker" ? "pill-failed" : (g.severity === "info" ? "pill-muted" : "pill-queued")}">${esc(catMap[g.category] || g.category)}</span>
                  <span class="ho-gap-reader">${esc(L(g.zh_reader_note || g.reader_note, g.reader_note))}</span>
                </div>
                <details class="ho-recorder-fold">
                  <summary>${LT.ico("edit")} ${L("给记录者的补录指引与字段", "Recorder fix guidance & field path")}</summary>
                  <div class="ho-gap-recorder">
                    <span>${esc(L(g.zh_recorder_hint || g.recorder_hint, g.recorder_hint))}</span>
                    ${g.field_path ? `<code class="ho-field-path mono">${esc(g.field_path)}</code>` : ""}
                  </div>
                </details>
              </div>
              ${renderGapJump(g)}
            </div>
          `).join("")}
          <details class="ho-feedback-fold">
            <summary>${L("查看完整补录清单", "Preview recorder checklist")}</summary>
            <pre class="ho-feedback-pre mono">${esc(L(ho.zh_recorder_feedback || ho.recorder_feedback, ho.recorder_feedback))}</pre>
          </details>
        </div>
      </div>`;
  }

  function renderMetricContractPanel() {
    const spec = getMetricSpec();
    const meta = getMeta();
    const pm = (spec && spec.primary) || meta.primary_metric || {};
    const secs = (spec && Array.isArray(spec.secondary)) ? spec.secondary : (meta.secondary_metrics || []);
    const base = getBaselineNode();
    const dirTxt = pm.direction_explicit === false
      ? L("方向未登记，暂用默认设置", "Direction unspecified (default)")
      : (pm.higher_is_better === false ? L("↓ 越低越好", "↓ Lower is better") : L("↑ 越高越好", "↑ Higher is better"));
    const unitTxt = pm.unit || (pm.kind === "ratio" ? "%" : L("未标单位", "No unit"));
    const isScalar = pm.kind === "scalar";
    const denomFieldLbl = isScalar ? L("评测样本", "Coverage") : L("比率分母", "Denominator");
    const denomTxt = pm.denominator_label || (isScalar ? L("见各节点评测样本数 n（与指标公式分母区分）", "See per-run eval count n (distinct from formula denom)") : (pm.denominator_key || "total"));

    const nodes = getNodes().filter((n) => !isExcludedNode(n));
    const comps = nodes.map((n) => getNodeComparability(n)).filter(Boolean);
    const hasMixedModes = new Set(comps.map((c) => c.eval_mode).filter((m) => m && m !== "unknown")).size > 1;
    const hasMixedScopes = new Set(comps.map((c) => c.eval_scope).filter((s) => s && s !== "unknown")).size > 1;
    const missingProtoCnt = comps.filter((c) => c.has_score && Array.isArray(c.missing_fields) && c.missing_fields.length > 0).length;
    const notices = [
      hasMixedModes && L("包含模拟与实测", "Mixed simulated and real runs"),
      hasMixedScopes && L("包含不同评测范围", "Mixed evaluation scopes"),
      missingProtoCnt > 0 && L(`${missingProtoCnt} 条记录缺少可比信息`, `${missingProtoCnt} run(s) missing protocol details`),
    ].filter(Boolean);
    const reference = base
      ? `<button type="button" class="btn btn-sm btn-ghost mc-reference" data-ho-node="${esc(base.id)}">
          ${LT.ico("flag")} <span>${L("项目基线", "Project baseline")} · ${esc(plainName(base))} (${esc(base.id)} · ${esc(fmtPrimaryShort(base))})</span>
        </button>`
      : `<span class="mc-unset">${LT.ico("info")} ${L("未设置项目基线", "No global baseline set")}</span>`;
    const secondary = secs.map(s => {
      const direction = s.higher_is_better === false ? "↓" : s.higher_is_better === true ? "↑" : "";
      const unit = s.unit || s.suffix || s.prefix;
      return `<span class="mc-sec-chip"><b>${esc(s.label || s.key)}</b>${unit ? ` (${esc(unit)})` : ""} ${direction}</span>`;
    }).join(" ");
    const definitions = secs.filter(s => s.description).map(s =>
      `<p><b>${esc(s.label || s.key)}</b> · ${esc(s.description)}</p>`).join("");

    return `<section class="panel metric-contract-panel" id="metric-contract-panel">
      <div class="panel-head">
        <div class="panel-title">${LT.ico("sliders")} ${L("指标与比较条件", "Metrics & comparability")}
          <span class="mc-direction">${esc(dirTxt)}</span>
        </div>
        ${reference}
      </div>
      <div class="mc-body">
        <div class="mc-grid">
          <div class="mc-tile">
            <span class="mc-k">${L("主指标", "Primary metric")}</span>
            <div class="mc-v"><b>${esc(pm.label || pm.key || L("主指标", "Primary"))}</b> · ${esc(unitTxt)}
              ${pm.description ? `<div>${esc(pm.description)}</div>` : `<div class="mc-unset">${L("指标含义未登记", "Description missing")}</div>`}
            </div>
          </div>
          <div class="mc-tile">
            <span class="mc-k">${esc(denomFieldLbl)}</span>
            <div class="mc-v">${esc(denomTxt)}${pm.small_sample_threshold ?
              `<div>${L("小样本阈值", "Small sample")} <b>n &lt; ${esc(pm.small_sample_threshold)}</b></div>` : ""}</div>
          </div>
          <div class="mc-tile">
            <span class="mc-k">${L("默认评测方式", "Default evaluation")}</span>
            <div class="mc-v">${pm.eval_method ? esc(pm.eval_method) :
              `<span class="mc-unset">${L("见各节点协议", "See per-run protocol")}</span>`}
              ${pm.budget_note ? `<div>${L("预算", "Budget")} · ${esc(pm.budget_note)}</div>` : ""}</div>
          </div>
          ${secondary ? `<div class="mc-tile"><span class="mc-k">${L("辅助与约束指标", "Secondary metrics & constraints")}</span>
            <div class="mc-v">${secondary}
              ${definitions ? `<details class="mc-definitions"><summary>${L("查看指标定义", "Metric definitions")}</summary>${definitions}</details>` : ""}
            </div></div>` : ""}
        </div>
        <div class="mc-guard-strip${notices.length ? " has-warn" : ""}">
          <span class="mc-rule">${LT.ico("shield")}<span>${L("只有评测组、范围、实测或模拟环境、样本量与预算一致，且记录有效时，才能用差值判断胜负。", "Use differences to rank valid runs only when cohort, scope, real or simulated environment, sample size and budget match.")}</span></span>
          ${notices.length ? `<span class="mc-notices">${LT.ico("alert")}<span>${esc(notices.join(" · "))}</span></span>` : ""}
        </div>
      </div>
    </section>`;
  }

  function renderBranchReasoningChain(branch, nodeMap, branchMap) {
    if (!branch) return "";
    const parent = branch.parent_id ? branchMap.get(branch.parent_id) : null;
    const children = getBranches().filter((c) => c.parent_id === branch.id);
    const linked = (branch.node_ids || []).map((id) => nodeMap.get(id)).filter(Boolean);

    // 1. Prior bottleneck / parent link
    const priorTxt = branch.prior_bottleneck || formatBranchRationale(branch) || "";
    const parentHtml = parent
      ? `<button type="button" class="rc-branch-link" data-ho-branch="${esc(parent.id)}">${LT.ico("git-branch")} ${L("承接上游分支：", "From parent: ")}<b>${esc(parent.title)}</b> <span class="code-tag">${esc(parent.status)}</span>${getBranchTakeaway(parent) ? ` — ${esc(getBranchTakeaway(parent).slice(0, 90))}` : ""}</button>`
      : `<div class="rc-root-note">${LT.ico("git-branch")} ${L("独立起点分支（未声明上游父分支；请勿按排列先后推断父子因果）", "Independent root track (no parent branch declared; order does not imply causality)")}</div>`;

    // 2. Hypothesis & Changes
    const hyp = branch.hypothesis || getBranchPurpose(branch) || "";
    const chg = formatBranchChanges(branch) || "";

    // 3. Controls & Comparability
    const ctrlSet = new Map();
    const cohorts = new Set();
    const modes = new Set();
    const scopes = new Set();
    for (const nd of linked) {
      const c = getNodeComparability(nd) || {};
      if (c.cohort) cohorts.add(c.cohort);
      if (c.eval_mode && c.eval_mode !== "unknown") modes.add(c.eval_mode);
      if (c.eval_scope && c.eval_scope !== "unknown") scopes.add(c.eval_scope);
      if (nd.control_id && nodeMap.has(nd.control_id)) {
        ctrlSet.set(nd.control_id, nodeMap.get(nd.control_id));
      } else if (nd.is_baseline) {
        ctrlSet.set(nd.id, nd);
      }
    }
    const ctrlHtml = ctrlSet.size
      ? [...ctrlSet.values()].map((cn) => `<button type="button" class="ev-jump-chip mono" data-ho-node="${esc(cn.id)}">${LT.ico("flag")} ${esc(plainName(cn))} (${esc(cn.id)}: ${esc(fmtPrimaryShort(cn))})</button>`).join(" ")
      : `<span class="ho-missing-tag">${LT.ico("alert")} ${L("本分支未显式绑定对照节点（请核对全局基线或补录 control_id）", "No explicit paired control linked")}</span>`;
    const scopeMeta = [
      cohorts.size ? `${L("口径", "Cohort")}: ${[...cohorts].join(", ")}` : "",
      scopes.size ? `${L("范围", "Scope")}: ${[...scopes].join(", ")}` : "",
      modes.size ? `${L("环境", "Env")}: ${[...modes].join(", ")}` : "",
    ].filter(Boolean).join(" · ");

    // 4. Results summary
    const resultHtml = linked.length
      ? linked.slice(0, 6).map((nd) => {
          const bdg = getOutcomeBadge(nd);
          return `<button type="button" class="ev-jump-chip mono" data-ho-node="${esc(nd.id)}">${esc(nd.id)} · ${esc(fmtPrimaryShort(nd))} <span class="pill ${esc(bdg.cls)}" style="font-size:9.5px;padding:0 4px;">${esc(bdg.text)}</span></button>`;
        }).join(" ")
      : `<span class="ho-missing-tag">${L("尚未关联实测实验节点", "No runs linked yet")}</span>`;

    // 5. Limitations & Caveats
    const lims = Array.isArray(branch.limitations) ? branch.limitations.slice() : [];
    for (const nd of linked) {
      for (const cav of activeCaveats(nd)) {
        const line = `[${nd.id}] ${cav}`;
        if (!lims.includes(line) && lims.length < 6) lims.push(line);
      }
    }
    const st = normBranchStatus(branch.status);
    const negReason = branch.withdrawal_reason || branch.stop_reason || "";

    // 6. Decision & Child routes
    const decTxt = branch.decision || branch.takeaway || "";
    const contTxt = branch.continue_criteria || branch.decision_gate || "";
    const stopTxt = branch.stop_criteria || (branch.step_plan && branch.step_plan.stop_loss_gate) || "";
    const mats = Array.isArray(branch.required_materials) ? branch.required_materials : [];
    const repro = branch.repro_entrypoint || "";

    return `
      <div class="d-section rc-section" data-toc-label="${L("推理链", "Reasoning")}">
        <div class="d-sec-title">${LT.ico("compass")} ${L("研究推理链（问题 → 假设与改动 → 对照 → 结果 → 局限 → 决策）", "Research Reasoning Chain (Problem → Hypothesis → Control → Result → Limits → Decision)")}</div>
        ${negReason ? `<div class="ov-callout is-rose"><b>${st === "withdrawn" ? LT.ico("history") + L(" 撤回原因：", " Withdrawal Reason: ") : LT.ico("stop") + L(" 停止 / 失败原因：", " Stop / Failure Reason: ")}</b>${esc(negReason)}</div>` : ""}
        <div class="rc-steps">
          <div class="rc-step">
            <span class="rc-step-n">1</span>
            <div class="rc-step-body">
              <div class="rc-step-k">${L("前一轮遇到的困难 / 触发起因", "Prior Difficulty / Trigger")}</div>
              ${parentHtml}
              <div class="rc-step-v">${priorTxt ? esc(priorTxt) : `<span class="ho-missing-tag">${L("未登记触发困难", "Not recorded")}</span>`}</div>
            </div>
          </div>
          <div class="rc-step">
            <span class="rc-step-n">2</span>
            <div class="rc-step-body">
              <div class="rc-step-k">${L("本轮假设与核心改动", "Hypothesis & Changes")}</div>
              <div class="rc-step-v"><b>${L("假设：", "Hypothesis: ")}</b>${hyp ? esc(hyp) : `<span class="ho-missing-tag">${L("未登记假设", "Not recorded")}</span>`}</div>
              <div class="rc-step-v"><b>${L("改动：", "Changes: ")}</b>${chg ? esc(chg) : `<span class="ho-missing-tag">${L("未登记具体改动", "Not recorded")}</span>`}</div>
            </div>
          </div>
          <div class="rc-step">
            <span class="rc-step-n">3</span>
            <div class="rc-step-body">
              <div class="rc-step-k">${L("有效对照与可比范围", "Control & Comparability Scope")}</div>
              <div class="rc-step-v">${ctrlHtml}</div>
              ${scopeMeta ? `<div class="rc-step-sub mono">${esc(scopeMeta)}</div>` : ""}
            </div>
          </div>
          <div class="rc-step">
            <span class="rc-step-n">4</span>
            <div class="rc-step-body">
              <div class="rc-step-k">${L("实测结果（点击任意节点直达原始证据）", "Measured Results (Click any run for evidence)")}</div>
              <div class="rc-step-v rc-chip-wrap">${resultHtml}</div>
            </div>
          </div>
          <div class="rc-step">
            <span class="rc-step-n">5</span>
            <div class="rc-step-body">
              <div class="rc-step-k">${L("局限、边界与注意事项", "Limitations & Boundaries")}</div>
              <div class="rc-step-v">
                ${lims.length
                  ? `<ul class="ho-mini-list">${lims.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`
                  : `<span class="ho-missing-tag">${L("尚未登记局限与边界", "No limitations recorded")}</span>`}
              </div>
            </div>
          </div>
          <div class="rc-step">
            <span class="rc-step-n">6</span>
            <div class="rc-step-body">
              <div class="rc-step-k">${L("后续决策、复现入口与延伸分支", "Decision, Repro & Next Branches")}</div>
              <div class="rc-step-v"><b>${L("决策/结论：", "Decision: ")}</b>${decTxt ? esc(decTxt) : `<span class="ho-missing-tag">${L("待决策", "Pending decision")}</span>`}</div>
              ${contTxt ? `<div class="rc-step-v"><b>${LT.ico("check")} ${L("继续条件：", "Continue: ")}</b>${esc(contTxt)}</div>` : ""}
              ${stopTxt ? `<div class="rc-step-v"><b>${LT.ico("stop")} ${L("停止条件：", "Stop: ")}</b>${esc(stopTxt)}</div>` : ""}
              ${mats.length ? `<div class="rc-step-v"><b>${LT.ico("box")} ${L("所需材料：", "Materials: ")}</b>${esc(mats.join(" · "))}</div>` : ""}
              ${repro ? `<div class="ho-cmd-row" style="margin-top:4px;"><code class="ho-cmd mono">${esc(repro)}</code><button type="button" class="copy-mini-btn" data-ho-copy-val="${esc(repro)}">${LT.ico("copy")} ${L("复制", "Copy")}</button></div>` : ""}
              ${children.length ? `
                <div class="rc-children">
                  <span class="rc-step-sub">${L(`由此分叉出的后续路线 (${children.length})：`, `Spawned child branch(es) (${children.length}):`)}</span>
                  <div class="rc-chip-wrap">
                    ${children.map((ch) => `<button type="button" class="rc-branch-link" data-ho-branch="${esc(ch.id)}">↳ ${esc(ch.title)} <span class="code-tag">${branchStatusLabel(normBranchStatus(ch.status))}</span></button>`).join("")}
                  </div>
                </div>` : ""}
            </div>
          </div>
        </div>
      </div>`;
  }

  function renderRecorderChecklistHint(kind = "branch") {
    const items = kind === "node"
      ? [
          L("评测口径 cohort（如 heldout_v2）与样本量/分母", "Eval cohort & sample_size / denominator"),
          L("评测范围 eval_scope（整体 full / 局部 local）与环境 eval_mode（实际 real / 模拟 simulated）", "eval_scope (full/local) & eval_mode (real/simulated)"),
          L("预算 budget、评测方式 eval_method 与配对对照 control_id", "budget, eval_method & paired control_id"),
          L("显式上游父节点 parents（勿依赖记录顺序）与可复现 command / git_commit", "Explicit parents & real repro command / git_commit"),
        ]
      : [
          L("前一轮困难（rationale）与本轮假设/改动（purpose / changes）", "Prior difficulty, hypothesis & exact changes"),
          L("局限边界（limitations）与继续/停止门槛（decision_gate / stop_criteria）", "Limitations & continue/stop criteria"),
          L("所需材料与真实复现入口（required_materials / repro_entrypoint）", "Required materials & real repro entrypoint"),
          L("若分支结束/失败/撤回，请同步更新状态并写明原因，避免与首页冲突", "Keep status synced with runs & log stop/withdrawal reasons"),
        ];
    return `
      <div class="recorder-hint-box">
        <div class="rh-title">${LT.ico("edit")} ${L("录入防遗漏自检（避免接手者遇到信息缺口）", "Recorder Completeness Checklist")}</div>
        <ul class="ho-mini-list">${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      </div>`;
  }

  function wireHandoffInteractions(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll("[data-ho-node]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openNodeDrawer(el.dataset.hoNode);
      });
    });
    rootEl.querySelectorAll("[data-ho-branch]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openBranchDrawer(el.dataset.hoBranch);
      });
    });
    rootEl.querySelectorAll("[data-ho-memory]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openMemoryDrawer(el.dataset.hoMemory || "beliefs");
      });
    });
    rootEl.querySelectorAll("[data-ho-brief]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        LT.openBriefModal(true);
      });
    });
    rootEl.querySelectorAll("[data-ho-copy-val]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const val = btn.dataset.hoCopyVal;
        if (val) copyText(val, L("已复制到剪贴板", "Copied to clipboard"));
      });
    });
    rootEl.querySelectorAll("[data-copy-recorder-feedback]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const ho = getHandoffPackage();
        if (!ho) return;
        const txt = L(ho.zh_recorder_feedback || ho.recorder_feedback, ho.recorder_feedback);
        if (txt) copyText(txt, L("已复制补录反馈清单", "Copied recorder feedback checklist"));
      });
    });
  }

  Object.assign(LT, {
    getFreshnessAudit,
    getHandoffPackage,
    getMetricSpec,
    getComparabilityMap,
    getNodeComparability,
    getBranchConflictInfo,
    renderReconciledBranchStatusPill,
    formatEvalMethodDisplay,
    fmtScopeChip,
    fmtModeChip,
    checkPairComparability,
    renderFreshnessBanner,
    renderLatestVsRecommendedStrip,
    renderHandoffActionPanel,
    renderMissingGapsPanel,
    renderMetricContractPanel,
    renderBranchReasoningChain,
    renderRecorderChecklistHint,
    wireHandoffInteractions,
  });
})(window.LT);
