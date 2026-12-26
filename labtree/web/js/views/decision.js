/* Human view: a recommendation, its control and the research path behind it. */
((LT) => {
  "use strict";
  const { L, esc, ui, isNum, plainName, primaryScore, fmtPrimaryLabel, fmtPrimaryShort, fmtSecondaryVal } = LT;

  function completedResult(n) {
    if (!n || LT.isExcludedNode(n) || n.tier === "raw" || !["done", "completed"].includes(n.status)) return false;
    const info = LT.getNodeComparability(n);
    return !info.is_excluded && !info.is_partial && info.eval_scope !== "partial" && !LT.isPartialNode(n) && isNum(primaryScore(n));
  }

  const smallSample = n => LT.isSmallSampleNode(n) || LT.getNodeComparability(n).is_small_sample;

  // A default init has no secondary metric definitions. Infer only fields
  // with explicit units, and always respect the project's own definitions.
  function secondaryMetrics(group) {
    const { primary_metric: pm, secondary_metrics: configured } = LT.getMeta();
    if (configured.length) return configured;
    return [
      {key: "cloud_usd_1x", label: L("谷时云费", "Off-peak cost"), prefix: "$", decimals: 4},
      {key: "cloud_usd", label: L("云费", "Cloud cost"), prefix: "$", decimals: 2},
      {key: "cost_usd", label: L("费用", "Cost"), prefix: "$", decimals: 2},
      {key: "avg_calls", label: L("平均调用次数", "Mean calls"), decimals: 2},
      {key: "duration_s", label: L("耗时", "Duration"), suffix: "s", decimals: 1},
    ].filter(m => m.key !== (pm.key || pm.numerator_key) && group.some(n => isNum(n.metrics?.[m.key])))
      .map(m => ({...m, higher_is_better: false}));
  }

  function metricRows(group) {
    const pm = LT.getMeta().primary_metric;
    const rows = [{
      ...pm, id: "primary", primary: true, number: primaryScore, display: fmtPrimaryLabel,
      percent: pm.format === "percent" || pm.unit === "%",
    }];
    for (const sec of secondaryMetrics(group)) {
      const number = n => n?.metrics?.[sec.key];
      if (!group.some(n => isNum(number(n)))) continue;
      rows.push({
        ...sec, id: "secondary:" + sec.key, number, display: n => fmtSecondaryVal(n, sec), percent: sec.suffix === "%",
      });
    }
    return rows;
  }

  function formatDelta(metric, value, reference) {
    const delta = value - reference;
    if (metric.percent) return LT.fmtPrimaryDelta(delta, { format: "percent" }, { unit: " pp" });
    if (metric.primary) return LT.fmtPrimaryDelta(delta, metric);
    const sign = delta > 0 ? "+" : delta < 0 ? "−" : "";
    return sign + metric.display({ metrics: { [metric.key]: Math.abs(delta) } });
  }

  function summaryChange(metric, focus, control) {
    const diff = formatDelta(metric, metric.number(focus), metric.number(control));
    if (LT.isEn()) return diff;
    const key = metric.numerator_key;
    if (metric.primary && metric.kind === "ratio" && ["passed", "clean_pass"].includes(key) &&
        LT.effectiveDenom(focus) === LT.effectiveDenom(control)) {
      const count = focus.metrics[key] - control.metrics[key];
      if (Number.isInteger(count)) {
        if (!count) return "通过数持平";
        return `${count > 0 ? "多" : "少"}通过 ${Math.abs(count)} 项`;
      }
    }
    return diff.replace(/ pp$/, " 个百分点");
  }

  function nodeLink(n, label = plainName(n)) {
    return `<button type="button" class="decision-link" data-open-node="${esc(n.id)}">${esc(label)}</button>`;
  }

  const cohortOf = n => String(n?.cohort || "").trim();
  const cohortLabel = name => name || L("未标明评测组", "Unspecified cohort");
  const metricLabel = m => {
    const label = String(m.label || m.key).replace(/%$/, "").trim();
    if (m.suffix === "m") return label.replace(/\s+min$/i, "");
    if (m.prefix === "$") return label.replace(/\s+USD$/i, "") || label;
    return label;
  };
  const direction = m => m.higher_is_better === false ? "↓" : m.higher_is_better === true ? "↑" : "";

  // A cohort only defines which records to inspect. A pairwise check is still
  // required before computing deltas or describing a measured lead.
  function activePanel(board) {
    return board?.panels?.find(p => p.id === ui.decisionPanel) || board?.panels?.[0];
  }

  function protocolMismatch(n, ref) {
    const info = LT.getNodeComparability(n), base = LT.getNodeComparability(ref);
    if (!info.cohort && !base.cohort && !(info.dataset_hash && info.dataset_hash === base.dataset_hash)) {
      return L("未标明同一评测组", "Cohort unverified");
    }
    if (info.eval_method && base.eval_method && info.eval_method !== base.eval_method) {
      return L("评测方法不同", "Different evaluation methods");
    }
    if (info.sample_size !== base.sample_size || LT.effectiveDenom(n) !== LT.effectiveDenom(ref)) {
      return L("样本量不同", "Different sample sizes");
    }
    return "";
  }

  function checkControl(n, ref, board) {
    const pair = LT.checkPairComparability(n, ref);
    const reason = board?.automatic && pair.comparable && protocolMismatch(n, ref);
    return reason ? {...pair, comparable: false, blockers: [reason]} : pair;
  }

  function decisionContext(board) {
    const nodes = LT.getNodeMap();
    const exec = LT.getExecutiveSummary() || {};
    const overview = LT.getOverview();
    const panel = activePanel(board);
    const rec = panel ? {node_id: panel.recommendation, branch_id: panel.branch_id, detail: panel.takeaway,
      scope_note: panel.note} : overview?.current_champion || {};
    const audit = LT.getFreshnessAudit() || {};
    const target = nodes.get(rec.node_id);
    const completed = [...nodes.values()].filter(n => completedResult(n) && !(audit.champion_invalid && n.id === overview?.current_champion?.node_id));
    const valid = completed.filter(n => !smallSample(n));
    const recommended = (panel ? completed : valid).includes(target) ? target : null;
    const base = nodes.get(exec.baseline?.id) || LT.getBaselineNode();
    const initial = recommended || [nodes.get(exec.champion?.id), base].find(n => valid.includes(n)) || valid[0] || completed[0];
    const cohorts = new Map();
    for (const n of nodes.values()) {
      const key = cohortOf(n);
      if (!cohorts.has(key)) cohorts.set(key, []);
      cohorts.get(key).push(n);
    }
    const choice = ui.decisionChoice || {};
    const cohort = cohorts.has(choice.cohort) ? choice.cohort : cohortOf(initial || nodes.values().next().value);
    const group = cohorts.get(cohort) || [];
    const full = valid.filter(n => cohortOf(n) === cohort);
    const runs = full.length ? full : completed.filter(n => cohortOf(n) === cohort);
    const metrics = metricRows(runs);
    const inGroup = runs.includes(recommended);
    const selection = metrics.find(m => m.id === choice.metric && direction(m));
    const metric = selection || metrics[0];
    const projectChoice = inGroup && !selection;
    const scored = runs.filter(n => isNum(metric.number(n)));
    const sign = metric.higher_is_better === false ? 1 : -1;
    scored.sort((a, b) => sign * (metric.number(a) - metric.number(b)));
    const ties = scored.filter(n => metric.number(n) === metric.number(scored[0]));
    const focus = (projectChoice || ties.includes(recommended)) ? recommended : scored[0];
    const controlId = focus && (focus.control_id || LT.getNodeComparability(focus)?.control_id);
    // Never silently replace a declared control that is missing or excluded.
    const ref = controlId ? nodes.get(controlId) : runs.includes(base) ? base : runs.find(n => n.is_baseline);
    const control = runs.includes(ref) ? ref : null;
    const pair = focus && control && focus !== control ? checkControl(focus, control, board) : null;
    const branches = LT.getBranches();
    const branch = focus && (
      (focus === recommended && branches.find(b => b.id === rec.branch_id && b.node_ids?.includes(focus.id))) ||
      branches.find(b => b.id === focus.branch_id) || branches.find(b => b.node_ids?.includes(focus.id))
    );
    return { exec, rec, audit, recommended, focus, branch, control, pair, cohorts, cohort, group, runs, probe: !full.length,
      metrics, metric, scored, ties, projectChoice, inGroup };
  }

  function renderPicker(ctx) {
    const { cohort, cohorts, metrics, metric, recommended, inGroup, projectChoice } = ctx;
    const projectLabel = ctx.board?.panels ? L("场景重点", "Scenario focus") : ctx.board?.rows ? L("首轮推荐", "First-round pick")
      : inGroup ? L("项目推荐", "Project pick") : L("返回项目推荐", "Back to project pick");
    const option = (key, name, active) =>
      `<button type="button" data-decision-metric="${esc(key)}" aria-pressed="${active}">${esc(name)}</button>`;
    return `<div class="decision-picker">
      <div class="decision-options" role="group" aria-label="${L("优先指标", "Priority")}">
        ${recommended ? option("project", projectLabel, projectChoice) : ""}
        ${metrics.filter(direction).map(m => option(m.id, `${metricLabel(m)} ${direction(m)}`, !projectChoice && m === metric)).join("")}
      </div>
      ${cohorts.size > 1 ? `<label class="decision-cohort">${L("评测组", "Cohort")}
        <select id="decision-cohort" title="${esc(cohortLabel(cohort))}">
          ${[...cohorts].map(([name, list]) => `<option value="${esc(name)}" ${name === cohort ? "selected" : ""}>${esc(cohortLabel(name))} · ${list.length}</option>`).join("")}
        </select>
      </label>` : ""}
    </div>`;
  }

  function decisionTitle(nameHtml, role) {
    return `<div class="decision-title"><h1>${nameHtml}</h1><span>${esc(role)}</span></div>`;
  }

  function stat(label, value, change = "", color = "") {
    return `<div class="decision-stat"><span>${esc(label)}</span>
      <strong>${esc(value)}</strong>${change ? `<b class="${color}">${esc(change)}</b>` : ""}</div>`;
  }

  function renderLead(ctx) {
    const { focus, metric, metrics, control, pair, scored, ties, recommended, audit, projectChoice, probe } = ctx;
    if (!ctx.cohorts.size) {
      return `<h1>${L("等待首条实验记录", "Waiting for the first run")}</h1>
        <p class="board-thesis">${L("实验入库后，这里会自动展示方案、指标和相对基线的变化。", "Logged experiments will appear here with their metrics and changes from the baseline.")}</p>`;
    }
    if (!focus) return `<h1>${L("这组还没有可用于判断的完整结果", "No eligible results in this cohort yet")}</h1>`;
    const info = LT.getNodeComparability(focus);
    const scope = [info.eval_mode === "real" ? L("实测", "Real") : info.eval_mode === "simulated" ? L("模拟", "Simulation") : "",
      info.eval_scope === "local" ? L("局部评测", "Subset") : "", info.sample_size != null ? `n = ${info.sample_size}` : ""].filter(Boolean);
    if (scored.length < ctx.runs.length) {
      scope.push(L(`仅 ${scored.length}/${ctx.runs.length} 个方案记录了此项`, `Reported by ${scored.length}/${ctx.runs.length} runs`));
    }
    const lower = metric.higher_is_better === false;
    const ranking = lower ? L("最低记录", "Lowest recorded") : L("最高记录", "Highest recorded");
    const label = probe ? L("小样本 · 仅供参考", "Small sample · directional only")
      : projectChoice ? (ctx.board?.panels ? L("场景重点", "Scenario focus")
        : ctx.board?.rows ? L("首轮推荐", "First-round pick") : L("项目推荐", "Project pick"))
      : scored.length === 1 ? L("仅一条有效记录", "Only one eligible result")
      : `${metricLabel(metric)} · ${ranking}${ties.length > 1 ? L(`（${ties.length} 项并列）`, ` (tie ×${ties.length})`) : ""}`;
    const name = projectChoice && ctx.rec.name && ctx.rec.name.length < 42 ? ctx.rec.name : plainName(focus);
    const caveat = LT.activeCaveats(focus)[0] || (projectChoice && (ctx.rec.scope_note || ctx.rec.caveat));
    const concerns = [];
    if (focus === recommended && audit.is_overview_stale && !ctx.board?.panels) concerns.push(ctx.board?.rows
      ? L("本组为首轮记录，三轮结果见实验总表", "First round only. See summary for all rounds.")
      : L("项目推荐待复核", "Review project recommendation"));
    if (!control) concerns.push(L("缺少有效对照，仅展示记录值", "No valid control. Recorded values only."));
    if (pair?.blockers.length) {
      const reason = pair.blockers[0].split(/[（(]/)[0].trim();
      concerns.push(L(`${reason}，不能直接判定胜负`, `Incomparable · ${reason}`));
    }
    if (pair?.cautions.length && pair.comparable && !probe) concerns.push(pair.cautions[0]);
    if (caveat) {
      const short = String(caveat).split(/[。；]/)[0];
      concerns.push(short.length > 100 ? short.slice(0, 99) + "…" : short);
    }
    const stats = [metric, ...metrics.filter(m => m !== metric)].slice(0, 3).map(m => {
      const val = m.number(focus);
      if (!isNum(val)) return "";
      const ref = control && m.number(control);
      const change = !probe && pair?.comparable && isNum(ref) ? summaryChange(m, focus, control) : "";
      return stat(metricLabel(m), m.display(focus), change, tone(m, val, ref));
    }).join("");
    const comparison = control && pair?.comparable && !probe
      ? L("对照方案", "Compared with") + " " + nodeLink(control) : "";
    return `${decisionTitle(nodeLink(focus, name), label)}
      <div class="decision-summary">${stats}</div>
      <div class="decision-scope">${[comparison, ...scope.map(v => esc(v))].filter(Boolean).join(" · ")}</div>
      ${concerns.length ? `<div class="decision-warning">${esc(concerns.join(" · "))}
        <button type="button" class="decision-link" data-see-evidence>${L("查看依据", "See why")} ↓</button></div>` : ""}`;
  }

  function tone(metric, val, ref) {
    if (val === ref || !direction(metric)) return "";
    return (val > ref) === metric.higher_is_better ? "is-gain" : "is-cost";
  }

  function renderTable(ctx) {
    const { metric, metrics, scored, runs, focus, control, recommended } = ctx;
    if (!focus) return "";
    const columns = [metric, ...metrics.filter(m => m !== metric)];
    const list = [...new Set([focus, control, ...scored, ...runs].filter(Boolean))];
    const max = scored.reduce((max, n) => Math.max(max, metric.number(n)), 0);
    const bar = max > 0 && scored.every(n => metric.number(n) >= 0);
    const row = n => {
      const check = control && n !== control ? checkControl(n, control, ctx.board) : null;
      const val = metric.number(n);
      const ref = control && metric.number(control);
      const delta = !ctx.probe && check?.comparable && isNum(val) && isNum(ref);
      const tag = n === control ? L("对照", "Control") : n === recommended ?
        (ctx.board?.panels ? L("重点", "Focus") : ctx.board?.rows ? L("首轮", "Round 1") : L("推荐", "Pick")) : "";
      const desc = check?.blockers[0] || check?.cautions[0] || "";
      const blocked = check && !check.comparable;
      const method = changeFacts(n, control, ctx.board).text;
      return `<tr class="${n === focus ? "is-focus" : ""}">
        <th scope="row">${tag ? `<span class="decision-tag">${tag}</span>` : ""}${nodeLink(n)}</th>
        <td class="board-copy">${esc(method)}</td>
        ${columns.map(m => `<td>${esc(m.display(n))}${m === metric && bar && isNum(val) ?
          `<div class="decision-bar"><i style="width:${Math.min(100, val / max * 100)}%"></i></div>` : ""}</td>`).join("")}
        <td title="${esc(desc)}" class="${delta ? tone(metric, val, ref) : ""}">${delta
          ? esc(formatDelta(metric, val, ref)) + (desc ? " *" : "")
          : blocked ? L("不可比", "Blocked") : "—"}</td>
      </tr>`;
    };
    return `<div class="decision-table-head">
        <h2>${L("方案对照", "Alternatives")}</h2>
        <span>${control ? L("对照组", "Control") + " · " + nodeLink(control) : L("未指定有效对照", "No valid control")}</span>
        <button type="button" class="decision-link" data-decision-workbench>${L("去工作台分析", "Open workbench")} →</button>
      </div>
      <div class="decision-scroll"><table class="decision-table with-method${ctx.board.automatic && ui.decisionSummary ? " board-comparison" : ""}">
        <thead><tr><th scope="col">${L("方案", "Approach")}</th>
          <th scope="col">${control ? L("相对基线改了什么", "Change from baseline") : L("具体做法", "Method")}</th>
          ${columns.map(m => `<th scope="col" title="${esc(m.description || m.label)}">${esc(metricLabel(m))} ${direction(m)}</th>`).join("")}
          <th scope="col">Δ ${esc(metricLabel(metric))}</th>
        </tr></thead>
        <tbody>${list.map(row).join("")}</tbody>
      </table></div>
      ${list.length > 5 ? `<button type="button" class="decision-link" data-more-runs aria-expanded="false">${L(`展开全部 ${list.length} 个方案`, `All ${list.length} approaches`)}</button>` : ""}`;
  }

  function renderEvidence(ctx, description) {
    const { focus, branch, control, recommended, pair, rec, audit } = ctx;
    if (!focus) return "";
    const info = LT.getNodeComparability(focus);
    const note = (key, value) => value && typeof value === "string" ?
      `<div><dt>${key}</dt><dd>${esc(value)}</dd></div>` : "";
    const notes = focus === recommended ? rec : {};
    const items = !ui.staticMode && control && focus !== control && focus.item_results_path && control.item_results_path;
    const method = info.eval_method || L("未登记", "Unrecorded");
    const issues = [...(pair?.blockers || []), ...(pair?.cautions || []), ...LT.activeCaveats(focus)];
    const reports = LT.getEntityReports(focus, { includeArtifacts: true });
    if (branch) reports.push(...LT.getEntityReports(branch).filter(r => !reports.some(a => a.path === r.path)));
    return `<details class="decision-fold" data-fold="evidence">
      <summary>${L("方案改动、可信度与证据", "Changes, confidence & evidence")}</summary>
      <dl class="decision-notes">
        ${note(L("研究问题", "Question"), ctx.exec.p0_question || LT.getNorthStar().p0_question || LT.getStory().hero_question)}
        ${note(L("研究目标", "Goal"), LT.getOverview()?.charter?.motivation?.headline || LT.getOverview()?.summary)}
        ${note(L("做了什么", "Change"), focus.config_diff || focus.hypothesis || LT.formatBranchChanges(branch))}
        ${note(L("项目说明", "Rationale"), notes.detail || LT.getBranchTakeaway(branch) || focus.notes)}
        ${note(L("适用范围", "Scope"), notes.caveat || notes.scope_note)}
        ${note(L("指标定义", "Metric"), description)}
        ${note(L("评测方法", "Method"), method)}
        ${note(L("预算", "Budget"), info.budget)}
        ${note(L("需留意", "Limitations"), issues.join(" · "))}
        ${note(L("推荐确认日期", "Pick confirmed"), notes.confirmed_at || (focus === recommended && audit.overview_confirmed_at))}
        ${note(L("逐题变化", "Per-item diff"), !items && L("未提供可在本页配对的逐题数据", "No paired item data available here"))}
      </dl>
      <div class="decision-actions">
        ${nodeLink(focus, items ? L("查看逐题变化与实测详情", "Item changes & run details") : L("查看实测详情", "Run details"))}
        ${branch ? `<button type="button" class="decision-link" data-inspect-branch="${esc(branch.id)}">${L("分支结论与案例", "Branch findings & cases")}</button>` : ""}
        ${ui.staticMode ? reports.map(r => `<span>${esc(r.title)} · ${esc(r.path)}</span>`).join("") :
          LT.renderReportChipsHtml(reports, { branchId: branch?.id })}
      </div>
    </details>`;
  }

  function renderOtherRuns({ group, runs, board }) {
    const others = group.filter(n => !runs.includes(n));
    if (!others.length) return "";
    return `<details class="decision-fold" data-fold="other">
      <summary>${L("本组未参与比较的记录", "Other records in this cohort")} · ${others.length}</summary>
      ${others.map(n => {
        const reason = LT.isGraveNode(n) ? L("已作废", "Invalidated") : LT.normBranchStatus(n.status) !== "completed" ? LT.nodeStatusLabel(n.status)
          : n.tier === "raw" ? L("过程试验", "Raw") : smallSample(n)
          ? L("小样本", "Small sample") : L("结果待核", "Incomplete");
        return `<div class="decision-other"><span>${esc(reason)}</span>${nodeLink(n)}${board?.methods?.[n.id] ? `<span>${esc(board.methods[n.id])}</span>` : ""}</div>`;
      }).join("")}
    </details>`;
  }

  function renderPath(branch) {
    if (!branch) return "";
    const byId = LT.getBranchMap();
    const path = LT.computeMomentumChain(branch.id).hops.map(hop => byId.get(hop.id)).filter(Boolean);
    if (!path.length) return "";
    return `<section class="decision-path">
      <div class="decision-path-head"><h2>${L("这条路线怎么走到这里", "How we got here")}</h2>
        <button type="button" class="decision-link" data-locate-branch="${esc(branch.id)}">${L("在树中定位", "Locate in tree")} ↓</button></div>
      <ol>${path.map((b, i) => {
        const detail = LT.getBranchTakeaway(b) || LT.formatBranchChanges(b) || LT.getBranchPurpose(b);
        return `<li class="${i === path.length - 1 ? "is-current" : ""}">
          <span class="decision-period">${esc(b.period || String(i + 1).padStart(2, "0"))}</span>
          <div><button type="button" class="decision-link" data-inspect-branch="${esc(b.id)}">${esc(b.title || b.id)}</button>
          ${detail ? `<p>${esc(detail)}</p>` : ""}</div>
          <button type="button" class="decision-locate" data-locate-branch="${esc(b.id)}">${L("定位", "Locate")} ↘</button>
        </li>`;
      }).join("")}</ol>
      ${path.length > 3 ? `<button type="button" class="decision-link" data-more-steps aria-expanded="false">${L(`展开更早的 ${path.length - 3} 步`, `Show ${path.length - 3} earlier steps`)}</button>` : ""}
    </section>`;
  }

  // Project-wide activity is independent of the selected cohort or report date.
  function renderStatus(exec, progressHtml = "") {
    const running = exec.running || {};
    const queue = running.first_queue;
    const run = running.first_node;
    const progress = isNum(queue?.progress_done) && queue.progress_total > 0 ? ` · ${queue.progress_done}/${queue.progress_total}` : "";
    const issues = LT.getNodes().filter(n => n.tier !== "raw" && !LT.isExcludedNode(n) &&
      (n.status === "failed" || n.status === "blocked"));
    const actions = LT.getHandoffPackage()?.next_actions;
    const branches = LT.getBranchMap();
    const next = Array.isArray(actions) && actions.find(a => a?.title && a.status === "planned" &&
      (!a.branch_id || (branches.get(a.branch_id)?.status === "planned" &&
        !LT.getBranchConflictInfo(a.branch_id)?.has_status_conflict)));
    const directives = LT.getOpenDirectives().slice().reverse();
    const count = directives.length;
    if (!progressHtml && !queue && !run && !issues.length && !next && !count) return "";
    return `<section class="decision-status" aria-label="${L("项目进展", "Project activity")}">
      ${progressHtml}
      ${queue || run ? `<div>${L("进行中", "Running")} · ${queue
        ? esc((queue.current_task || queue.queue_id) + progress) : nodeLink(run, run.title || run.id)}</div>` : ""}
      ${issues.length ? `<details class="decision-issues">
        <summary>${L(`项目中失败或受阻的实验 · ${issues.length} 项`, `Failed or blocked project runs · ${issues.length}`)}</summary>
        ${issues.map(n => `<div>${n.status === "failed" ? L("失败", "Failed") : L("受阻", "Blocked")} · ${nodeLink(n)}</div>`).join("")}
      </details>` : ""}
      ${next ? `<div>${L("下一步", "Next planned")} · ${next.branch_id
        ? `<button type="button" class="decision-link" data-inspect-branch="${esc(next.branch_id)}">${esc(next.title)}</button>`
        : esc(next.title)}</div>` : ""}
      ${count ? `<div class="exec-dir-list"><b>${L(`${count} 待处理`, `${count} open`)}</b>
        ${directives.map(d => `<div class="exec-dir-row">
          <span class="exec-dir-txt"><b>${esc(d.target_id || L("全局", "All"))}</b> · ${esc(d.text)}</span>
          ${!ui.staticMode ? `<button type="button" class="exec-dir-done" data-resolve-directive="${esc(d.id)}">${L("完成", "Resolve")}</button>` : ""}
        </div>`).join("")}</div>` : ""}
    </section>`;
  }

  // Always derive live comparisons from the current payload. A report row may
  // summarize several rounds, so never use its counts to score a single run.
  function changeFacts(n, ref, board, spec) {
    const label = key => spec?.factors?.find(f => f.key === key)?.label || board?.factor_labels?.[key] || key;
    const entry = node => ({node, values: spec?.rows?.find(r => r.node_id === node.id)?.values});
    const diff = ref && ref !== n ? LT.ablationFactors([entry(ref), entry(n)]).rows : null;
    const row = diff?.[1];
    const keys = row?.flipped || [];
    const format = v => typeof v === "boolean" ? (v ? L("开启", "on") : L("关闭", "off"))
      : typeof v === "object" ? JSON.stringify(v) : String(v);
    const changes = keys.map(key => {
      const after = row.params[key], before = diff[0].params[key];
      if (typeof before === "boolean" && typeof after === "boolean") return L(
        `${format(after)}${label(key)}`, `Turn ${format(after)} ${label(key)}`);
      return `${label(key)} ${format(before)} → ${format(after)}`;
    });
    const prose = [board?.methods?.[n.id], n.config_diff].find(s => typeof s === "string" && s.trim());
    const text = prose || changes.slice(0, 3).join(" · ") || (ref === n || n.is_baseline ? L("原始对照", "Reference") :
      L("缺少改动说明", "Change not recorded"));
    return { text, changes, unknown: Boolean(row?.unrecorded?.length || !row?.flipped) };
  }

  function liveComparison(n, ref, pm, facts) {
    const skip = reason => ({reason, delta: "", color: ""});
    if (!ref) return skip(L("缺少对照", "Missing control"));
    if (ref === n) return skip(L("基线", "Baseline"));
    if (!completedResult(ref)) return skip(L("对照未完成或已失效", "Control incomplete or excluded"));
    const { pair, noiseBand } = LT.ablationComparisons(ref, [n]).pairs.get(n);
    if (!pair.comparable) return skip(pair.blockers[0].split(/[（(]/)[0].trim());
    const mismatch = protocolMismatch(n, ref);
    if (mismatch) return skip(mismatch);
    const info = LT.getNodeComparability(n), base = LT.getNodeComparability(ref);
    const score = primaryScore(n), baseline = primaryScore(ref);
    const delta = formatDelta(pm, score, baseline);
    const gain = tone(pm, score, baseline);
    const result = gain === "is-gain" ? L("改善", "improved") : gain === "is-cost" ? L("退化", "regressed") : L("持平", "unchanged");
    const caution = smallSample(n) || smallSample(ref) ? L("小样本，仅供参考", "Small sample")
      : noiseBand > 0 && Math.abs(score - baseline) <= noiseBand ? L("差异在轮间波动内", "Within run variation")
      : n.params?.num_runs !== ref.params?.num_runs ? L("重复次数待核", "Check repeats")
      : n.seed !== ref.seed ? L("随机种子不同", "Different seeds")
      : info.eval_scope === "local" || base.eval_scope === "local" ? L("局部评测", "Subset only")
      : info.eval_mode === "simulated" ? L("模拟评测", "Simulation")
      : Boolean(info.dataset_hash) !== Boolean(base.dataset_hash) ? L("数据集指纹不全", "Incomplete dataset fingerprints")
      : pair.cautions[0];
    const single = !facts.unknown && facts.changes.length === 1;
    const scope = facts.changes.length > 1 ? L("多项同时改动", "Multiple changes")
      : facts.unknown ? L("参数不全，无法判断单项效果", "Incomplete parameters")
      : !single ? L("未记录参数变化", "No parameter change")
      : facts.changes[0];
    const reason = [scope, caution || (single ? result : "")].filter(Boolean).join(" · ");
    return {delta, reason, single, caution, color: caution ? "" : gain};
  }

  function liveResults(board) {
    const nodes = LT.getNodeMap();
    const baseline = LT.getBaselineNode();
    const completed = [...nodes.values()].filter(completedResult);
    const specs = new Map();
    for (const b of LT.getBranches()) {
      if (!b.ablation) continue;
      const ids = (b.ablation.rows || []).map(r => r.node_id);
      for (const id of ids.length ? ids : b.node_ids || []) specs.set(id, b.ablation);
    }
    const pm = metricRows([])[0];
    const secondary = secondaryMetrics(completed);
    const sec = secondary.find(m => m.key === board?.resource_key) || secondary.find(m => m.prefix === "$") || secondary[0];
    const owner = n => {
      const spec = specs.get(n.id);
      const id = n.control_id || LT.getNodeComparability(n).control_id || spec?.control_id;
      if (id) return nodes.get(id);
      if (n.is_baseline || board?.panels?.some(p => p.baseline === n.id)) return n;
      if (baseline && cohortOf(n) === cohortOf(baseline)) return baseline;
      return null;
    };
    // Bulk imports can give the entire archive one synchronization time. Prefer
    // the recorded experiment time for previously curated runs.
    const stamp = n => Math.max(Date.parse(n.timestamp) || 0, Date.parse(n.local_status_updated_at) || 0,
      board?.methods?.[n.id] ? (board.use_remote_dates ? Date.parse(n.remote_updated_at) || 0 : 0)
        : Date.parse(n.fact_snapshot?.sealed_at || n.remote_updated_at) || 0);
    const list = completed.reverse().sort((a,b) => stamp(b) - stamp(a));
    const comparisons = list.map(n => {
      const ref = owner(n);
      const facts = changeFacts(n, ref, board, specs.get(n.id));
      const change = liveComparison(n, ref, pm, facts);
      return {n, ref, facts, change};
    });
    const quality = board?.pass_key && LT.getMeta().secondary_metrics.find(m => m.key === board.rate_key);
    return {comparisons, pm, sec, quality, board};
  }

  function renderLiveResults({ comparisons, pm, sec, quality, board }) {
    if (!comparisons.length) return "";
    const more = comparisons.length > 2;
    const visible = ui.liveAll ? comparisons : comparisons.slice(0, 2);
    const hasValues = sec && visible.some(({n}) => isNum(n.metrics?.[sec.key]));
    const rows = visible.map(({n, ref, facts, change}) => {
      const value = change.delta ? `${fmtPrimaryShort(ref)} → ${fmtPrimaryShort(n)}` : fmtPrimaryLabel(n);
      const cost = sec && isNum(n.metrics?.[sec.key]) ? fmtSecondaryVal(n, sec) : "—";
      const refCost = sec && change.delta && isNum(ref?.metrics?.[sec.key]) && cost !== "—" ?
        fmtSecondaryVal(ref, sec) + " → " : "";
      const rate = node => fmtSecondaryVal(node, quality);
      const costDiff = quality && refCost && ref.metrics[sec.key] > 0
        ? LT.fmtPrimaryDelta(100 * (n.metrics[sec.key] / ref.metrics[sec.key] - 1), {format:"percent"}, {decimals:2, unit:"%"}) : "";
      const rateDiff = quality && change.delta && isNum(n.metrics?.[quality.key]) && isNum(ref.metrics?.[quality.key])
        ? LT.fmtPrimaryDelta(n.metrics[quality.key] - ref.metrics[quality.key], {format:"percent"}, {decimals:2, unit:" pp"}) : "";
      return `<tr data-result-id="${esc(n.id)}">
        <th scope="row">${nodeLink(n, n.short_label || plainName(n))}<small>${esc(cohortLabel(cohortOf(n)))}</small></th>
        <td class="board-copy">${esc(facts.text)}${ref && ref !== n ? `<small>${L("对照", "vs")} · ${nodeLink(ref, ref.id)}</small>` : ""}</td>
        ${quality ? `<td>${esc(cost !== "—" ? refCost + cost : metricLabel(pm) + " " + fmtPrimaryShort(n))}</td>
          <td>${esc(costDiff || "—")}</td><td>${rateDiff ? esc(rate(ref)) + " → " : ""}${esc(rate(n))}</td>
          <td>${esc(rateDiff || "—")}</td>` : `<td>${esc(value)}</td><td class="${change.color}">${esc(change.delta || "—")}</td>
          ${hasValues ? `<td>${esc(refCost + cost)}</td>` : ""}`}
        <td class="board-copy">${esc(change.reason)}${board?.warnings?.[n.id] ? `<small>${esc(board.warnings[n.id])}</small>` : ""}</td>
      </tr>`;
    }).join("");
    return `<section class="live-results">
      <div class="decision-table-head"><h2>${L("最新实测", "Latest results")}</h2>
        <span>${L(`自动更新 · ${comparisons.length} 项有完整结果 · 每行只和自己的对照比`,
          `Auto-updated · ${comparisons.length} complete · each row uses its own control`)}</span>
        ${more ? `<button type="button" class="decision-link" data-live-all aria-expanded="${!!ui.liveAll}">${ui.liveAll ?
          L("收起", "Collapse") : L(`全部 ${comparisons.length} 项`, `All ${comparisons.length} results`)}</button>` : ""}
      </div>
      <div class="decision-scroll"><table class="live-table">
        <thead><tr><th>${L("方案与评测组", "Run / cohort")}</th><th>${L("改了什么", "Change")}</th>
          ${quality ? `<th>${L("费用", "Cost")}</th><th>${L("云费变化", "Cost delta")}</th>
            <th>${esc(metricLabel(quality))}</th><th>${L("通过率变化", "Rate delta")}</th>`
            : `<th>${esc(metricLabel(pm))}</th><th>${L("变化", "Delta")}</th>
              ${hasValues ? `<th>${esc(metricLabel(sec))}</th>` : ""}`}
          <th>${L("能否判断改动效果", "What the change shows")}</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
    </section>`;
  }


  // A signed-off report may aggregate several rounds. Keep its denominator and
  // amounts separate from live nodes, which can represent an individual run.
  function projectBoard() {
    const board = LT.getOverview()?.decision_board;
    if (Array.isArray(board?.panels) && board.panels.length && board.panels.every(p =>
      typeof p?.id === "string" && typeof p.baseline === "string" &&
      (!p.members || Array.isArray(p.members)) && (!p.exclude || Array.isArray(p.exclude)))) return board;
    if (!Array.isArray(board?.rows) || !Number.isInteger(board.trials) || board.trials <= 0) return null;
    const nodes = LT.getNodeMap();
    const rows = board.rows.filter(r => r?.id && isNum(r.cost) && r.cost >= 0 &&
      [r.passed, r.clean].every(v => isNum(v) && v >= 0 && v <= board.trials) &&
      !LT.isExcludedNode(nodes.get(r.id)));
    return rows.some(r => r.id === board.baseline) ? { ...board, rows } : null;
  }

  function boardNav(panels = "") {
    return `<div class="board-nav">
      <div class="decision-options" role="group" aria-label="${L("选择范围", "Scope")}">
        <button type="button" data-board-page="summary" aria-pressed="${ui.decisionSummary}">${L("实验总表", "Project summary")}</button>
        <button type="button" data-board-page="group" aria-pressed="${!ui.decisionSummary}">${L("分组对照", "By cohort")}</button>
      </div>
      ${panels}
      <button type="button" class="decision-link" data-show-tree>${L("实验分支", "Branches")} · ${LT.getBranches().length} ↓</button>
    </div>`;
  }

  function renderAutoProgress(ctx, live) {
    const all = LT.getNodes().filter(n => n.tier !== "raw");
    if (!all.length) return "";
    const running = all.filter(n => n.status === "running" && !LT.isExcludedNode(n)).length;
    const excluded = all.filter(LT.isExcludedNode).length;
    const count = live.comparisons.length;
    const parts = [
      L(`${all.length} 项实验`, `${all.length} runs`),
      L(`${count} 项有完整结果`, `${count} with results`),
      running && L(`${running} 项进行中`, `${running} running`),
      excluded && L(`${excluded} 项已隔离`, `${excluded} excluded`),
      ctx.cohorts.size > 1 ? L(`${ctx.cohorts.size} 个评测组`, `${ctx.cohorts.size} cohorts`) : ctx.cohort,
    ].filter(Boolean);
    return `<div class="board-progress">${parts.map(s => `<span>${esc(s)}</span>`).join(" · ")}</div>`;
  }

  function boardSource(path, label) {
    const url = !ui.staticMode && typeof path === "string" && LT.resolveReportUrl(path);
    return url ? `<a class="decision-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`
      : `<span title="${esc(path)}">${esc(label)}</span>`;
  }

  function pointChange(after, before, total) {
    return LT.fmtPrimaryDelta(100 * (after - before) / total, { format: "percent" }, { unit: "" });
  }

  function renderEffects(board, live) {
    const nodes = LT.getNodeMap();
    const effects = Array.isArray(board?.effects) ? board.effects.filter(e => e?.label && isNum(e.trials) && e.trials > 0 &&
      [e.before, e.after].every(v => isNum(v) && v >= 0 && v <= e.trials) &&
      [e.from_id, e.to_id].every(id => !id || (completedResult(nodes.get(id)) && !nodes.get(id).fact_mutated))) : [];
    // Only pairs with exactly one recorded factor and no missing keys are
    // candidates for module-level interpretation. Keep uncertainty visible.
    const singles = live.comparisons.filter(c => c.change.single && !c.change.caution);
    if (!effects.length && !singles.length) return "";
    const observed = (ui.liveAll ? singles : singles.slice(0, 3)).map(({n, ref, facts, change}) => {
      const name = facts.changes[0];
      return `<tr data-effect-id="${esc(n.id)}">
        <th scope="row">${esc(name)}<small>${nodeLink(ref, ref.id)} → ${nodeLink(n, n.id)}</small></th>
        <td>${esc(cohortLabel(cohortOf(n)))}</td>
        <td>${esc(fmtPrimaryShort(ref))} → ${esc(fmtPrimaryShort(n))}</td>
        <td class="${change.color}">${esc(change.delta)}</td>
        <td class="board-copy">${esc(facts.text === name ? metricLabel(live.pm) : facts.text)} · ${L("单项对照，未检验显著性", "One change, significance untested")}</td>
      </tr>`;
    }).join("");
    return `<section class="board-effects">
      <h2>${L("哪些改动有用", "What helped")}</h2>
      <div class="decision-scroll"><table class="decision-table board-table">
        <thead><tr><th>${L("改动", "Change")}</th><th>${L("评测集", "Evaluation")}</th>
          <th>${L("对照 → 结果", "Control → Result")}</th><th>${L("变化", "Change")}</th><th>${L("怎么看", "Interpretation")}</th></tr></thead>
        <tbody>${observed}${effects.map(e => {
          const ref = e.branch_id && LT.getBranchMap().has(e.branch_id)
            ? `<button type="button" class="decision-link" data-inspect-branch="${esc(e.branch_id)}">${esc(e.ref)} →</button>`
            : boardSource(e.report, e.ref);
          const change = LT.fmtPrimaryDelta(100 * (e.after - e.before) / e.trials, {format:"percent"},
            {decimals: board.decimals === 2 ? 2 : 1, unit: L(" 个百分点", " pp")});
          return `<tr><th scope="row">${esc(e.label)}<small>${ref}</small></th><td>${esc(e.context)}</td>
            <td>${esc(e.before)} → ${esc(e.after)}</td><td class="${e.diagnostic ? "" : tone({ higher_is_better: true }, e.after, e.before)}">${esc(change)}</td>
            <td class="board-copy">${esc(e.detail)}</td></tr>`;
        }).join("")}</tbody>
      </table></div>
    </section>`;
  }

  // A live panel names the reference and evaluation group, never a copy of the
  // measurements. New comparable milestones can join without editing the report.
  function panelSummary(board, panel, status) {
    const nodes = LT.getNodeMap();
    const base = nodes.get(panel.baseline);
    const cohort = panel.cohort || cohortOf(base);
    const items = [...nodes.values()].filter(n => completedResult(n) && cohort && cohortOf(n) === cohort &&
      (!base || (base.metric_kind || "") === (n.metric_kind || "")) &&
      (!panel.members || panel.members.includes(n.id)) && !(panel.exclude || []).includes(n.id));
    const ref = items.includes(base) ? base : null;
    const pm = LT.getMeta().primary_metric;
    const passed = n => n.metrics[board.pass_key || pm.numerator_key];
    const total = n => LT.effectiveDenom(n) || LT.getNodeComparability(n).sample_size;
    const valid = n => isNum(passed(n)) && total(n) > 0 && passed(n) >= 0 && passed(n) <= total(n);
    // Recover the total count when the archived field is a rounded mean of
    // several runs. Never round the mean before computing the percentage.
    const trials = n => {
      const rounds = panel.rounds?.[n.id];
      return Number.isInteger(rounds) && rounds > 1 && !n.fact_mutated ? rounds : 1;
    };
    const tally = n => trials(n) === 1 ? passed(n) : Math.round(passed(n) * trials(n));
    const count = n => total(n) * trials(n);
    const rate = n => valid(n) ? 100 * tally(n) / count(n) : null;
    const resource = LT.getMeta().secondary_metrics.find(m => m.key === (panel.resource_key || board.resource_key));
    const amount = n => resource && n.metrics[resource.key];
    const pick = items.find(n => n.id === panel.recommendation && valid(n));
    const precision = board.decimals === 2 ? 2 : 1;
    const pct = n => valid(n) ? rate(n).toFixed(precision) + "%" : "—";
    const label = n => board.labels?.[n.id] || plainName(n);
    const decimals = Number.isInteger(board.resource_decimals) && board.resource_decimals >= 0 && board.resource_decimals <= 8
      ? board.resource_decimals : resource?.decimals;
    const value = n => isNum(amount(n)) ? LT.fmtSecondaryVal(n, {...resource, decimals,
      suffix: resource.suffix === " calls" ? L(" 次", " calls") : resource.suffix}) : "—";
    const pair = n => {
      if (!ref || n === ref || !valid(n) || !valid(ref)) return null;
      const check = LT.checkPairComparability(n, ref);
      if (n.eval_method && ref.eval_method && n.eval_method !== ref.eval_method) return null;
      if (total(n) !== total(ref) || !check.comparable || n.fact_mutated || ref.fact_mutated) return null;
      return {
        change: LT.fmtPrimaryDelta(rate(n) - rate(ref), {format:"percent"}, {decimals: precision, unit:""}),
        caution: check.cautions[0] || "",
      };
    };
    const resourceChange = (n, cmp) => {
      if (!ref || n === ref) return "—";
      if (!cmp || !isNum(amount(n)) || !isNum(amount(ref)) || amount(ref) === 0) return "—";
      return LT.fmtPrimaryDelta(100 * (amount(n) / amount(ref) - 1), {format:"percent"}, {unit:"%", decimals: precision});
    };
    const name = resource && (panel.resource_label || board.resource_label || metricLabel(resource));
    const keys = [["pick", L("推荐优先", "Preferred")], ["passed", L("通过率", "Pass rate")]];
    if (resource && items.some(n => isNum(amount(n)))) keys.push(["cost", name]);
    const showResource = keys.length === 3;
    // If the experiment recorded its own savings vs this exact control,
    // display that reported metric instead of inferring a new comparison.
    const reported = resource?.prefix === "$" && board.reported_savings_key && ref &&
      items.every(n => n === ref || (n.control_id === ref.id && isNum(n.metrics[board.reported_savings_key])));
    const resourceDelta = (n, cmp) => reported && n !== ref
      ? LT.fmtPrimaryDelta(-n.metrics[board.reported_savings_key], {format:"percent"}, {unit:"%", decimals:precision})
      : resourceChange(n, cmp);
    const order = keys.some(([key]) => key === ui.decisionSort) ? ui.decisionSort : "pick";
    const rank = n => n === pick ? 0 : n === ref ? 1 : 2;
    if (order === "pick") items.sort((a,b) => rank(a) - rank(b));
    if (order === "passed") items.sort((a,b) => (rate(b) ?? -1) - (rate(a) ?? -1));
    if (order === "cost") {
      const score = n => isNum(amount(n)) ? amount(n) * (resource.higher_is_better ? -1 : 1) : Infinity;
      items.sort((a,b) => score(a) - score(b));
    }
    const diff = pick && pair(pick);
    const method = n => board.methods?.[n.id] || changeFacts(n, ref, board).text;
    const row = n => {
      const cmp = pair(n);
      return `<tr class="${n === pick ? "is-focus" : ""}" data-panel-run="${esc(n.id)}">
        <th scope="row">${nodeLink(n, label(n))}</th>
        <td class="board-copy">${esc(method(n))}</td>
        <td>${valid(n) ? `${esc(tally(n))}/${esc(count(n))} · ${pct(n)}` : "—"}</td>
        <td class="${cmp && !cmp.caution ? tone({higher_is_better:true},rate(n),rate(ref)) : ""}"
          title="${esc(cmp?.caution || "")}">${cmp ? esc(cmp.change) + (cmp.caution ? " *" : "") : n === ref ? "—" : L("待核", "Verify")}</td>
        ${showResource ? `<td>${esc(value(n))}</td><td>${esc(resourceDelta(n, cmp))}</td>` : ""}
      </tr>`;
    };
    const sources = panel.report ? boardSource(panel.report, L("查看原报告", "Source report")) : "";
    const panels = `<div class="board-panels" role="group" aria-label="${L("实验场景", "Evaluation")}">
      ${board.panels.map(p => `<button type="button" data-board-panel="${esc(p.id)}" aria-pressed="${p === panel}">${esc(p.label)}</button>`).join("")}
    </div>`;
    const change = pick && showResource && !pick.fact_mutated && !ref?.fact_mutated ? resourceDelta(pick, diff) : "—";
    const vs = ref && pick && pick !== ref;
    return `${boardNav(panels)}
    <div class="decision-lead" aria-live="polite">
      ${decisionTitle(pick ? nodeLink(pick, label(pick)) : L("原方案需复核", "Review previous choice"), panel.role)}
      ${pick ? `<p class="board-thesis">${esc(method(pick))}</p>
        <div class="decision-summary">
          ${stat(L("通过率", "Pass rate"), pct(pick), `${tally(pick)}/${count(pick)}`)}
          ${vs ? stat(L("较基线", "vs control"), diff ? `${diff.change} ${L("个百分点", "pp")}` : L("分差待核", "Unverified")) : ""}
          ${showResource ? stat(name, value(pick), change === "—" ? "" : change,
            diff && !diff.caution && !reported ? tone(resource, amount(pick), amount(ref)) : "") : ""}
        </div>` : ""}
      <div class="decision-scope">${[vs && L("基线", "Control") + " " + nodeLink(ref, label(ref)),
        esc(panel.scope), panel.as_of && `<time>${esc(panel.as_of)}</time>`].filter(Boolean).join(" · ")}</div>
      ${pick && ref && !pick.fact_mutated && !ref.fact_mutated ? `<p class="board-takeaway">${esc(panel.takeaway)}</p>`
        : `<p class="decision-warning">${L("记录有变化，请重新核对该组结论。", "Records changed. Review this conclusion.")}</p>`}
    </div>
    ${status}
    <div class="decision-table-head"><h2>${L("方案对照", "Approaches")}</h2>
      ${sources}
      ${panel.branch_id && LT.getBranchMap().has(panel.branch_id) ? `<button type="button" class="decision-link board-panel-source" data-inspect-branch="${esc(panel.branch_id)}">${L("分支证据", "Evidence")} →</button>` : ""}
      <div class="board-sort">${keys.map(([key,title]) => `<button type="button" data-board-sort="${key}" aria-pressed="${order===key}">${esc(title)}</button>`).join("")}</div>
    </div>
    <div class="decision-scroll"><table class="decision-table board-table board-comparison">
      <thead><tr><th>${L("方案", "Approach")}</th><th>${L("相对基线改了什么", "Change from baseline")}</th>
      <th>${L("通过次数与通过率", "Passes and rate")}</th><th>${L("变化（百分点）", "Change (pp)")}</th>
      ${showResource ? `<th>${esc(name)}</th><th>${reported ? L("云费变化", "Cost change") : L("相对变化", "Relative change")}</th>` : ""}</tr></thead>
      <tbody>${items.map(row).join("")}</tbody>
    </table></div>
    ${panel.note ? `<p class="decision-caption">${esc(panel.note)}</p>` : ""}`;
  }


  // The archive also includes historical measurements recorded before the
  // current primary metric existed. Preserve their units and do not rank them.
  function renderRecordIndex(board) {
    const byStage = new Map();
    const names = new Map(LT.getStages().map(s => [s.id, s.label]));
    const nodes = LT.getNodeMap();
    const metrics = Array.isArray(board.archive_metrics) ? board.archive_metrics : [];
    for (const n of nodes.values()) {
      if (n.tier === "raw") continue;
      if (!byStage.has(n.stage)) byStage.set(n.stage, []);
      byStage.get(n.stage).push(n);
    }
    const record = n => {
      const finished = !LT.isExcludedNode(n) && ["completed", "done"].includes(n.status);
      const metric = metrics.find(m => m?.key && isNum(n.metrics?.[m.key]));
      const score = metric ? `${metric.label} ${fmtSecondaryVal(n, metric)}` :
        `${metricLabel(LT.getMeta().primary_metric)} ${fmtPrimaryLabel(n)}`;
      const result = finished ? score : LT.nodeStatusLabel(n.status);
      return `<tr data-record-id="${esc(n.id)}"><th scope="row">${nodeLink(n, board.labels?.[n.id] || n.short_label || plainName(n))}</th>
        <td>${esc(changeFacts(n, nodes.get(n.control_id), board).text)}</td><td>${esc(result)}</td></tr>`;
    };
    const groups = [...byStage.entries()].reverse();
    if (!groups.length) return "";
    const count = groups.reduce((sum,[,items]) => sum + items.length, 0);
    return `<details class="decision-fold board-index"><summary>${L("全部实验明细", "All experiment records")} · ${count}</summary>
      ${groups.map(([stage,items]) => `<details><summary>${esc(names.get(stage) || stage || L("未分阶段", "Unassigned"))} · ${items.length}</summary>
        <div class="decision-scroll"><table class="live-table"><thead><tr><th>${L("方案", "Approach")}</th>
          <th>${L("具体做法", "Method")}</th><th>${L("记录值或状态", "Result or status")}</th></tr></thead>
          <tbody>${items.map(record).join("")}</tbody></table></div></details>`).join("")}</details>`;
  }

  function renderProjectSummary(board) {
    const live = liveResults(board);
    const branches = LT.getBranchMap();
    const progress = Array.isArray(board.progress) ? board.progress.filter(p => p && branches.has(p.branch_id)) : [];
    const steps = progress.length ? `<div class="board-progress">${progress.map(p => `<button type="button" class="decision-link" data-inspect-branch="${esc(p.branch_id)}">${esc(p.label)}</button>`).join('<span aria-hidden="true">→</span>')}</div>` : "";
    const status = renderStatus(LT.getExecutiveSummary() || {}, steps);
    if (board.panels) {
      const panel = activePanel(board);
      return `<section id="exec-decision-strip" class="exec-strip board-report">
        ${panelSummary(board, panel, status)}
        ${renderLiveResults(live)}${renderEffects(board, live)}
        ${Array.isArray(board.history) && board.history.length ? `<details class="decision-fold board-history">
          <summary>${L("历史实验摘要", "Earlier results")} · ${board.history.length}</summary>
          <dl class="decision-notes">${board.history.map(item => {
            const link = item.branch_id && branches.has(item.branch_id)
              ? `<button type="button" class="decision-link" data-inspect-branch="${esc(item.branch_id)}">${esc(item.label)}</button>`
              : boardSource(item.report, item.label);
            return `<div><dt>${link}</dt><dd>${esc(item.text)}</dd></div>`;
          }).join("")}</dl>
        </details>` : ""}
        ${renderRecordIndex(board)}
        <div class="board-sources">
          <button type="button" class="decision-link" data-jump-tab="overview">${L("项目背景与报告", "Background & reports")}</button>
          <button type="button" class="decision-link" data-board-page="group">${L("查看各组原始记录", "Inspect cohort runs")} →</button>
        </div>
        <details class="decision-fold"><summary>${L("历史范围与证据限制", "History & limitations")}</summary>
          ${(Array.isArray(board.notes) ? board.notes : []).map(n => `<p class="decision-caption">${esc(n)}</p>`).join("")}
        </details>
      </section>`;
    }
    const { rows, trials, methods } = board;
    const base = rows.find(r => r.id === board.baseline);
    const pick = rows.find(r => r.id === board.recommendation);
    const sort = ui.decisionSort;
    const score = sort === "clean" ? "clean" : "passed";
    const sorted = [...rows];
    if (sort === "cost") sorted.sort((a,b) => a.cost - b.cost);
    else if (sort !== "pick") sorted.sort((a,b) => b[score] - a[score]);
    const best = Math.max(...rows.map(r => r[score]));
    const rate = r => (r[score] * 100 / trials).toFixed(1) + "%";
    const price = r => `$${r.cost.toFixed(3)}${r.missing ? "*" : ""}`;
    const costDelta = r => base.cost ? LT.fmtPrimaryDelta((r.cost / base.cost - 1) * 100, {format: "percent"}, {unit: "%"}) : "—";
    const ordering = [
      ["pick", L("交付优先", "Delivery")], ["passed", L("综合通过率", "Pass rate")],
      ["clean", L("按时通过率", "On-time rate")], ["cost", L("云费最低", "Lowest cost")],
    ];
    const top = rows.reduce((a, b) => a.passed >= b.passed ? a : b);
    const label = r => `${esc(r.id)} · ${esc(r.label)}`;
    return `<section id="exec-decision-strip" class="exec-strip board-report">
      ${boardNav()}
      <div class="decision-lead">
        ${decisionTitle(pick ? label(pick) : L("原交付方案待复核", "Review delivery choice"), L("主交付方案", "Delivery choice"))}
        ${pick ? `<p class="board-thesis">${esc(methods?.[pick.id])}</p>
          <div class="decision-summary">
            ${stat(L("综合通过率", "Pass rate"), (pick.passed * 100 / trials).toFixed(1) + "%",
              `${pointChange(pick.passed, base.passed, trials)} ${L("个百分点", "pp")}`)}
            ${stat(L("每轮谷时云费", "Off-peak / round"), price(pick), costDelta(pick), tone({higher_is_better:false}, pick.cost, base.cost))}
            ${top !== pick ? stat(L("通过率最高", "Highest pass rate"), `${top.id} · ${(top.passed * 100 / trials).toFixed(1)}%`) : ""}
          </div>` : ""}
        <div class="decision-scope">${L("基线", "Baseline")} ${label(base)} · ${esc(board.scope)} · <time>${esc(board.as_of)}</time> ${L("终报", "report")}</div>
        ${pick ? `<p class="board-takeaway">${esc(board.takeaway)}</p>` : ""}
      </div>
      ${status}
      ${renderLiveResults(live)}
      <div class="decision-table-head">
        <h2>${L("终报方案对照", "Report approaches")}</h2>
        <span>${L("基线", "Baseline")} · ${label(base)}</span>
        <div class="board-sort">${ordering.map(([id, name]) => `<button type="button" data-board-sort="${id}" aria-pressed="${id===sort}">${name}</button>`).join("")}</div>
      </div>
      <div class="decision-scroll"><table class="decision-table board-table">
        <thead><tr><th>${L("方案", "Approach")}</th><th>${L("相对基线改了什么", "Change from baseline")}</th>
          <th>${score === "clean" ? L("按时通过率", "On-time rate") : L("综合通过率", "Pass rate")}</th>
          <th>${L("变化（百分点）", "Change (pp)")}</th>
          <th>${L("每轮谷时云费", "Off-peak / round")}</th><th>${L("费用变化", "Cost change")}</th></tr></thead>
        <tbody>${sorted.map(r => `<tr class="${r===pick ? "is-focus" : ""}">
          <th scope="row">${label(r)}</th><td class="board-copy">${esc(r.method || methods?.[r.id] || L("改动未记录", "Not recorded"))}</td>
          <td class="${r[score] === best ? "board-top" : ""}" title="${r[score]}/${trials}${isNum(r[score === "clean" ? "clean_sd" : "sd"]) ? " · SD " + r[score === "clean" ? "clean_sd" : "sd"] + "%" : ""}">${rate(r)}</td>
          <td class="${tone({ higher_is_better:true },r[score],base[score])}">${r===base ? "—" : pointChange(r[score],base[score],trials)}</td>
          <td>${price(r)}</td><td class="${tone({higher_is_better:false},r.cost,base.cost)}">${r===base ? "—" : costDelta(r)}</td>
        </tr>`).join("")}</tbody>
      </table></div>
      <p class="decision-caption">${L("* 有缺账，费用为下界。分差按未取整的通过次数计算。", "* Incomplete bill, cost is a lower bound. Changes use unrounded counts.")}</p>
      ${renderEffects(board, live)}
      <div class="board-sources">
        <span>${L("终报快照", "Report snapshot")} · ${esc(board.as_of)}</span>
        ${boardSource(board.report, L("查看原始终报", "Open report"))}
        <button type="button" class="decision-link" data-board-page="group">${L("查看各组原始记录", "Inspect cohort runs")} →</button>
      </div>
      <details class="decision-fold"><summary>${L("统计口径与未入表方案", "Method & exclusions")}</summary>
        ${(Array.isArray(board.notes) ? board.notes : []).map(n => `<p class="decision-caption">${esc(n)}</p>`).join("")}
      </details>
    </section>`;
  }


  function renderDecision() {
    const custom = projectBoard();
    if (custom && ui.decisionSummary) return renderProjectSummary(custom);
    // Derive the default board on every refresh, including legacy projects
    // without an overview. Nothing is written to the experiment ledger.
    const board = custom || {automatic: true};
    const ctx = decisionContext(board);
    ctx.board = board;
    const live = ui.decisionSummary ? liveResults(board) : null;
    const glossary = LT.getGlossary();
    const { metric, rec, recommended, exec, audit } = ctx;
    const latest = LT.getNodeMap().get(audit.latest_run?.node_id);
    const def = glossary.find(g => [g.term, ...(Array.isArray(g.aliases) ? g.aliases : [])]
      .some(a => String(a).toLowerCase() === String(metric.label).toLowerCase()));
    const desc = metric.description || def?.short || def?.full;
    return `<section id="exec-decision-strip" class="exec-strip${live ? " board-report board-auto" : ""}">
      ${boardNav()}
      ${ctx.cohorts.size ? renderPicker(ctx) : ""}
      <div class="decision-lead" aria-live="polite">
        ${rec.node_id && !recommended ? `<div class="decision-warning">${L("原推荐缺少有效实测，已退出比较。", "Previous pick unavailable or excluded.")}</div>` : ""}
        ${renderLead(ctx)}
      </div>
      ${renderStatus(exec, live ? renderAutoProgress(ctx, live) : "")}
      ${renderTable(ctx)}
      ${desc && desc.length <= 72 ? `<p class="decision-caption">${esc(desc)}</p>` : ""}
      ${renderEvidence(ctx, desc?.length > 72 ? desc : "")}
      ${renderOtherRuns(ctx)}
      ${live ? renderLiveResults(live) + renderEffects(board, live) + renderRecordIndex(board) : ""}
      <div class="decision-actions">
        ${LT.hasOverview() ? `<button type="button" class="decision-link" data-jump-tab="overview">${L("项目背景与报告", "Background & reports")}</button>` : ""}
        ${latest && latest !== ctx.focus && completedResult(latest) ? nodeLink(latest, L("最近实测", "Latest result")) : ""}
        ${glossary.length ? `<button type="button" class="decision-link" data-open-glossary="1">${L(`术语 (${glossary.length})`, `Glossary (${glossary.length})`)}</button>` : ""}
        ${!ui.staticMode ? `<button type="button" class="decision-link" data-directive-open="project" data-directive-target="" data-directive-label="${esc(LT.getMeta().project)}">${L("下达批示", "+ Directive")}</button>` : ""}
      </div>
    </section>${renderPath(ctx.branch)}`;
  }

  function locateBranch(id) {
    const find = () => Array.from(document.querySelectorAll("#tree-canvas-slot .branch-card")).find(el => el.dataset.branchId === id);
    if (!find()) {
      ui.branchFilter = "all";
      ui.searchQuery = "";
      ui.axisFilter = null;
      for (const hop of LT.computeMomentumChain(id).hops) ui.collapsedBranches.delete(hop.id);
      LT.renderTreeTab();
    }
    const card = find();
    if (!card) return;
    card.tabIndex = -1;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ block: "center", inline: "center" });
  }

  function wireDecision(root) {
    const all = root.querySelector("[data-live-all]");
    if (all) all.onclick = () => {
      ui.liveAll = !ui.liveAll;
      LT.renderTreeTab();
      root.querySelector("[data-live-all]")?.focus({ preventScroll: true });
    };
    root.querySelectorAll("[data-board-page]").forEach(btn => {
      btn.onclick = () => {
        ui.decisionSummary = btn.dataset.boardPage === "summary";
        LT.renderTreeTab();
        root.querySelector('.board-nav [aria-pressed="true"]')?.focus({ preventScroll: true });
        window.scrollTo(0, 0);
      };
    });
    root.querySelectorAll("[data-board-panel]").forEach(btn => {
      btn.onclick = () => {
        ui.decisionPanel = btn.dataset.boardPanel;
        ui.decisionChoice = null;
        ui.decisionSort = "pick";
        LT.renderTreeTab();
        root.querySelector('.board-panels [aria-pressed="true"]')?.focus({ preventScroll: true });
      };
    });
    root.querySelectorAll("[data-board-sort]").forEach(btn => {
      btn.onclick = () => {
        ui.decisionSort = btn.dataset.boardSort;
        LT.renderTreeTab();
        root.querySelector('.board-sort [aria-pressed="true"]')?.focus({ preventScroll: true });
      };
    });
    const select = root.querySelector("#decision-cohort");
    if (select) select.onchange = () => {
      ui.decisionChoice = { cohort: select.value, metric: ui.decisionChoice?.metric };
      LT.renderTreeTab();
      root.querySelector("#decision-cohort")?.focus({ preventScroll: true });
    };
    root.querySelectorAll("[data-decision-metric]").forEach(btn => {
      btn.onclick = () => {
        const metric = btn.dataset.decisionMetric;
        ui.decisionChoice = metric === "project" ? null : { metric, cohort: select?.value };
        LT.renderTreeTab();
        root.querySelector('[data-decision-metric][aria-pressed="true"]')?.focus({ preventScroll: true });
      };
    });
    root.querySelectorAll("[data-locate-branch]").forEach(btn => {
      btn.onclick = () => locateBranch(btn.dataset.locateBranch);
    });
    const evidence = root.querySelector("[data-see-evidence]");
    if (evidence) evidence.onclick = () => {
      const fold = root.querySelector('[data-fold="evidence"]');
      fold.open = true;
      fold.querySelector("summary").focus({ preventScroll: true });
      fold.scrollIntoView({ block: "start" });
    };
    root.querySelector("[data-show-tree]").onclick = () => LT.$("tree-toolbar-row").scrollIntoView();
    const workbench = root.querySelector("[data-decision-workbench]");
    if (workbench) workbench.onclick = () => {
      const { cohort, control, metric } = decisionContext(projectBoard());
      LT.setCompareCohorts(cohort ? [cohort] : []);
      ui.cohortUserExplicit = true;
      ui.wbSelectedOnly = false;
      ui.wbBaselineId = control?.id || null;
      ui.wbDeltaMetric = metric.primary ? null : metric.key;
      ui.diffIds = [];
      LT.switchTab("compare");
      window.scrollTo(0, 0);
    };
    for (const [key, cls] of [["runs", "all-runs"], ["steps", "all-steps"]]) {
      const more = root.querySelector(`[data-more-${key}]`);
      if (!more) continue;
      const label = more.textContent;
      more.onclick = () => {
        const expanded = more.parentElement.classList.toggle(cls);
        more.setAttribute("aria-expanded", String(expanded));
        more.textContent = expanded ? L("收起", "Collapse") : label;
      };
    }
  }

  Object.assign(LT, { renderDecision, wireDecision });
})(window.LT);
