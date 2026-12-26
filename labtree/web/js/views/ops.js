/* LabTree Web UI Module: js/views/ops.js */
((LT) => {
  "use strict";

  const { $, L, NODE_STATUS_META, applyTextHighlights, esc, fmtPrimaryLabel, fmtRelative, fmtVerifiedTime, getBranchMap, getBranches, getClusterSnapshot, getDiscoveredMap, getDiscoveredNodes, getLedgerHints, getMeta, getNodeMap, getNodes, getRev, isGraveNode, isNum, nodeStatusLabel, plainName, ui } = LT;

  /* ---------- TAB 3: 远端队列 & 墓地 ---------- */
  function renderOpsTab() {
    const container = $("view-ops");
    const meta = getMeta();
    const queues = (ui.payload && ui.payload.queues) || [];
    const ghosts = (ui.payload && ui.payload.ghost_queues) || [];
    const discovered = getDiscoveredNodes();
    const graveNodes = getNodes().filter((n) => LT.isExcludedNode ? LT.isExcludedNode(n) : isGraveNode(n));
    const negBranches = getBranches().filter((b) => ["failed", "stopped", "withdrawn", "abandoned", "invalidated"].includes(LT.normBranchStatus(b.status)));
    const nodeMap = getNodeMap();
    const branchMap = getBranchMap();

    const unregTotal = ghosts.length + discovered.length;
    const ghostHeaderPill = unregTotal > 0
      ? `<span class="pill pill-queued">${LT.ico("alert")} ${L(`${unregTotal} 项待纳管（${discovered.length} 新实验 · ${ghosts.length} 幽灵队列）`, `${unregTotal} unadopted (${discovered.length} ${discovered.length === 1 ? "run" : "runs"} · ${ghosts.length} ${ghosts.length === 1 ? "ghost" : "ghosts"})`)}</span>`
      : queues.length ? `<span class="pill pill-done">${L("已全部纳管 · 0 未登记项", "All tracked · 0 unregistered")}</span>` : "";

    const queueCardsHtml = queues.length ? queues.map((q) => {
      const sm = NODE_STATUS_META[q.status] || NODE_STATUS_META.paused;
      const done = isNum(q.progress_done) ? q.progress_done : null;
      const total = isNum(q.progress_total) ? q.progress_total : null;
      const pct = done !== null && done >= 0 && total > 0 ? Math.min(100, done / total * 100) : null;
      const linked = Array.isArray(q.linked_node_ids) ? q.linked_node_ids : [];
      const health = q.pid_alive == null ? L("状态未核实", "unverified") : q.pid_alive ? L("存活", "alive") : L("已退出", "exited");
      const pidTxt = q.pid ? `PID ${q.pid} (${health})` : L("未记录 PID", "No PID recorded");

      return `
        <div class="queue-card status-${esc(q.status || "paused")}">
          <div class="qc-top">
            <div class="qc-title">${esc(q.label || q.queue_id)}</div>
            <span class="pill ${sm.pill}">${esc(nodeStatusLabel(q.status))}</span>
          </div>
          ${q.current_task || q.detail ? `<div class="qc-task">${esc(q.current_task || q.detail)}</div>` : ""}
          ${total > 0 ? `
            <div class="qc-progress">
              <div class="slim-track" role="progressbar" aria-label="${L("队列进度", "Queue progress")}"
                ${pct !== null ? `aria-valuenow="${pct}"` : ""}>
                ${pct !== null ? `<div class="slim-fill" style="width:${pct}%"></div>` : ""}
              </div>
              <span>${done ?? "—"}/${total}</span>
            </div>` : ""}
          <div class="qc-kv">
            <span class="qc-k">${L("进程/端口", "PID / Ports")}</span>
            <span class="qc-v mono">${esc(pidTxt)}${q.ports ? ` · ${L("端口", "ports")} ${esc(q.ports)}` : ""}</span>
            <span class="qc-k">${L("远端路径", "Path")}</span>
            <span class="qc-v mono">${esc(q.path || "—")}</span>
            <span class="qc-k">${L("核实时间", "Verified")}</span>
            <span class="qc-v mono" ${q.updated_at ? `data-live-ts="${esc(q.updated_at)}"` : ""}>${esc(fmtVerifiedTime(q.updated_at))}</span>
          </div>
          ${linked.length ? `
            <div class="qc-links">
              ${linked.map((id) => {
                const ln = nodeMap.get(id);
                const title = ln ? plainName(ln) : id;
                return `<button type="button" class="node-link-btn" data-open-node="${esc(id)}">${LT.ico("link")}
                  <span>${esc(title)}${title !== id ? ` <span class="mono">(${esc(id)})</span>` : ""}</span></button>`;
              }).join("")}
            </div>` : ""}
        </div>
      `;
    }).join("") : `<div class="ops-empty">${LT.ico("server")} ${ui.staticMode
      ? L("快照中没有队列记录", "No queues in this snapshot")
      : L("暂无队列缓存。点击顶栏刷新按钮可执行只读探测。", "No live queue cache yet. Use the refresh button for a read-only probe.")}</div>`;

    const discoveredZoneHtml = discovered.length ? `
      <div class="ghost-zone">
        ${LT.canEditUi() && discovered.length > 1 ? `
          <div style="display:flex;justify-content:flex-end;margin-bottom:4px;">
            <button type="button" class="btn btn-sm btn-amber" id="btn-ops-adopt-all">${L(`+ 一键全部纳入 (${discovered.length})`, `+ Adopt All (${discovered.length})`)}</button>
          </div>` : ""}
        ${discovered.map((d) => {
          const targetBr = d.suggested_branch_id && branchMap.get(d.suggested_branch_id);
          const prog = fmtPrimaryLabel(d);
          const rem = d.remote || {};
          return `
            <div class="discovered-row">
              <div style="min-width:0;flex:1;">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                  <span class="pill pill-queued">${L("新发现实验", "Discovered Run")}</span>
                  <span class="mono" style="font-weight:700;color:var(--pill-queue-text);">${esc(d.id)}</span>
                  <span style="font-weight:600;color:var(--text-strong);">${esc(plainName(d))}</span>
                  ${prog !== "—" ? `<span class="mono" style="font-size:11.5px;color:var(--text-body);">${esc(prog)}</span>` : ""}
                  ${targetBr ? `<span class="pill pill-muted">${L("建议分支：", "Suggested: ")}${esc(targetBr.title)}</span>` : ""}
                </div>
                <div class="mono" style="font-size:11px;color:var(--text-3);margin-top:3px;">${esc(rem.path || d.config_diff || "")}</div>
              </div>
              ${LT.canEditUi() ? `
                <div style="display:flex;gap:7px;">
                  <button type="button" class="btn btn-sm btn-amber" data-ops-adopt="${esc(d.id)}">${L("+ 纳入看板", "+ Adopt")}</button>
                </div>` : ""}
            </div>
          `;
        }).join("")}
      </div>` : "";

    const ghostZoneHtml = ghosts.length ? `
      <div class="ghost-zone">
        ${ghosts.map((g, idx) => `
          <div class="ghost-row">
            <div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <span class="pill pill-invalidated">${L("未登记队列", "Ghost Queue")}</span>
                <span class="mono" style="font-weight:700;color:var(--pill-fail-text);">${esc(g.id)}</span>
                <span style="font-size:11.5px;color:var(--text-2);">${esc(g.summary || g.status || "")}</span>
              </div>
              <div class="mono" style="font-size:11px;color:var(--text-3);margin-top:3px;">${esc(g.path || "")}</div>
            </div>
            ${LT.canEditUi() ? `
              <div style="display:flex;gap:7px;">
                <button type="button" class="btn btn-sm btn-rose" data-claim-ghost="${idx}">+ ${L("一键纳管", "Adopt")}</button>
                <button type="button" class="btn btn-sm" data-ignore-ghost="${idx}">${L("忽略", "Ignore")}</button>
              </div>` : ""}
          </div>
        `).join("")}
      </div>` : "";

    const mythCardsHtml = graveNodes.length ? graveNodes.map((n) => {
      const ovt = n.old_vs_truth && typeof n.old_vs_truth === "object" ? n.old_vs_truth : null;
      const isWd = LT.isWithdrawnNode && LT.isWithdrawnNode(n);
      const misleading = (ovt && (ovt.misleading || ovt.myth || ovt.old)) || n.pivot_badge || L(`${plainName(n)}（${isWd ? "已撤回记录" : "旧口径结果"}）`, `${plainName(n)} (${isWd ? "withdrawn run" : "legacy result"})`);
      const truth = (ovt && ovt.truth) || n.withdrawal_reason || n.graveyard_reason || L(isWd ? "已撤回，不参与主线胜负对比" : "已作废，不参与当前主线对比", isWd ? "Withdrawn; excluded from main comparisons" : "Invalidated; excluded from main comparisons");

      return `
        <article class="myth-card ${isWd ? "is-withdrawn" : ""}" data-open-node="${esc(n.id)}" role="button" tabindex="0">
          <div class="myth-head">
            <div class="myth-title">
              <span class="plain-title">${esc(plainName(n))}</span>
              <span class="code-tag">${esc(n.id)}</span>
            </div>
            <span class="pill pill-invalidated">${isWd ? L("已撤回", "Withdrawn") : L("已作废", "Invalidated")}</span>
          </div>
          <div class="myth-box">
            <div class="myth-old"><b>${isWd ? L("撤回背景", "Context") : L("旧假象", "Old Myth")}</b>${esc(misleading)}</div>
            <div class="myth-truth"><b>${isWd ? L("撤回原因", "Reason") : L("真相", "Verified Truth")}</b>${esc(truth)}</div>
          </div>
          <div class="myth-foot">
            <span>${L("来源", "Source")} ${esc(n.session_id || "—")}</span>
            <span>${LT.canEditUi() ? L("查看详情或恢复", "Inspect or restore") : L("查看详情", "Inspect run")} ${LT.ico("chevron-right")}</span>
          </div>
        </article>
      `;
    }).join("") : `<div class="ops-empty">${LT.ico("archive")} ${L("墓地与撤回区为空", "Graveyard & withdrawn list is empty")}</div>`;

    const negBranchesPanelHtml = negBranches.length ? `
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>${LT.ico("stop")} ${L("已失败 / 停止 / 撤回 / 作废的探索路线", "Failed, Stopped, Withdrawn & Abandoned Routes")}</span>
            <span class="panel-hint">${L("保留负面结果与止损依据，防止接手者重复走弯路", "Preserves negative routes and stop reasons so newcomers avoid dead ends")}</span>
          </div>
          <span class="pill pill-muted mono">${L(`${negBranches.length} 支`, `${negBranches.length} routes`)}</span>
        </div>
        <div class="grave-grid">
          ${negBranches.map((b) => {
            const st = LT.normBranchStatus(b.status);
            const bm = LT.BRANCH_STATUS_META[st] || LT.BRANCH_STATUS_META.failed;
            const reason = b.withdrawal_reason || b.stop_reason || b.takeaway || (b.findings && b.findings.length ? LT.findingToText(b.findings[0]) : "");
            return `
              <article class="myth-card" data-ops-branch="${esc(b.id)}" role="button" tabindex="0">
                <div class="myth-head">
                  <div class="myth-title">
                    <span class="plain-title">${esc(b.title || b.id)}</span>
                    <span class="code-tag">${esc(b.id)}</span>
                  </div>
                  <span class="pill ${bm.pill}">${LT.branchStatusLabel(st)}</span>
                </div>
                <div class="myth-box">
                  ${b.purpose || b.rationale ? `<div class="myth-old"><b>${L("原假设 / 目的", "Original Goal")}</b>${esc(b.purpose || b.rationale)}</div>` : ""}
                  <div class="myth-truth${reason ? "" : " is-missing"}"><b>${L("结果与原因", "Outcome & Reason")}</b>${reason ? esc(reason) : `<span>${LT.ico("alert")} ${L("尚未补写原因", "Reason not recorded")}</span>`}</div>
                </div>
                <div class="myth-foot">
                  <span>${b.parent_id ? `${L("承自", "From")} ${esc(b.parent_id)}` : L("独立路线", "Independent route")}</span>
                  <span>${L("打开分支详情", "Inspect branch")} ${LT.ico("chevron-right")}</span>
                </div>
              </article>`;
          }).join("")}
        </div>
      </div>` : "";

    const hints = getLedgerHints();
    const hintsPanelHtml = hints.length ? `
      <div class="panel" id="ops-hints-panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>${LT.ico("file-text")} ${L("外部记录线索（只读参考）", "External Ledger Hints (Read-Only)")}</span>
            <span class="panel-hint">${L("自动读取外部实验账本事件，可一键转为正式分支", "Read-only events from external experiment ledger · promote to branch in 1 click")}</span>
          </div>
          <span class="pill pill-muted mono">${L(`${hints.length} 条`, `${hints.length} items`)}</span>
        </div>
        <div class="hints-list">
          ${hints.map((h, idx) => `
            <div class="hint-item">
              <div class="hint-item-main">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="pill pill-muted">${esc(h.kind || "hint")}</span>
                  <span class="hint-item-meta mono">${esc(h.id || "")}${h.at ? ` · ${esc(fmtRelative(h.at))}` : ""}</span>
                </div>
                <div class="hint-item-summary">${esc(h.summary || h.id)}</div>
              </div>
              ${LT.canEditUi() ? `<button type="button" class="btn btn-sm btn-ghost" data-ops-branch-hint="${idx}">${L("+ 建分支", "+ Branch")}</button>` : ""}
            </div>
          `).join("")}
        </div>
      </div>
    ` : "";

    const clusterSnap = getClusterSnapshot();
    const renderClusterSnapshotPanel = (cs) => {
      if (!cs) return "";
      const nodes = Array.isArray(cs.nodes) ? cs.nodes : [];
      const redlines = Array.isArray(cs.redlines) ? cs.redlines : [];
      return `
        <div class="panel">
          <div class="panel-head">
            <div class="panel-title">
              <span>${LT.ico("server")} ${esc(cs.title || L("集群拓扑与最近核查快照（离线归档）", "Cluster Topology & Verified Snapshot"))}</span>
              ${cs.subtitle ? `<span class="panel-hint">${esc(cs.subtitle)}</span>` : ""}
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${cs.snapshot_at ? `<span class="pill pill-muted mono">${LT.ico("clock")} ${L("快照时间", "Snapshot")} ${esc(cs.snapshot_at)}</span>` : ""}
              ${cs.status_badge ? `<span class="pill pill-done">${esc(cs.status_badge)}</span>` : ""}
            </div>
          </div>
          <div class="cluster-snap-wrap">
            ${cs.summary ? `<div class="ov-callout is-sky">${esc(cs.summary)}</div>` : ""}
            ${nodes.length ? `
              <div class="cluster-grid">
                ${nodes.map((cn) => `
                  <div class="cluster-node-card">
                    <div class="cluster-node-head">
                      <span class="cluster-node-name mono">${esc(cn.name || "")}</span>
                      ${cn.role ? `<span class="pill pill-muted">${esc(cn.role)}</span>` : ""}
                    </div>
                    <div class="qc-kv">
                      ${cn.hardware ? `<span class="qc-k">${L("算力/内存", "Compute/RAM")}</span><span class="qc-v mono">${esc(cn.hardware)}</span>` : ""}
                      ${cn.storage ? `<span class="qc-k">${L("磁盘/红线", "Storage")}</span><span class="qc-v mono">${esc(cn.storage)}</span>` : ""}
                      ${cn.network ? `<span class="qc-k">${L("互联拓扑", "Network")}</span><span class="qc-v mono">${esc(cn.network)}</span>` : ""}
                      ${cn.gpu_snapshot ? `<span class="qc-k">${L("最近实态", "Live State")}</span><span class="qc-v">${esc(cn.gpu_snapshot)}</span>` : ""}
                    </div>
                  </div>
                `).join("")}
              </div>` : ""}
            ${redlines.length ? `<ul class="detail-list">${redlines.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
          </div>
        </div>`;
    };

    const queuesPanelHtml = (queues.length === 0 && !discovered.length && !ghosts.length && clusterSnap)
      ? renderClusterSnapshotPanel(clusterSnap)
      : `
        <div class="panel">
          <div class="panel-head">
            <div class="panel-title">
              <span>${LT.ico("server")} ${esc(meta.remote_label)} ${L("活态队列详情", "Live Queues")}</span>
              <span class="panel-hint">${L("只读探测 PID、端口、路径与实时进度", "Strictly read-only probe of PIDs, ports, paths & live progress")}</span>
            </div>
            ${ghostHeaderPill}
          </div>
          <div class="ops-grid">${queueCardsHtml}</div>
          ${discoveredZoneHtml}
          ${ghostZoneHtml}
        </div>
        ${clusterSnap ? renderClusterSnapshotPanel(clusterSnap) : ""}`;

    container.innerHTML = `
      ${queuesPanelHtml}

      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>${LT.ico("archive")} ${L("已作废与已撤回实验墓地", "Invalidated & Withdrawn Runs (Graveyard)")}</span>
            <span class="panel-hint">${esc(L(`这些记录不参与当前${meta.baseline_label}对比`, `Excluded from current ${meta.baseline_label} comparisons`))}</span>
          </div>
          <span class="pill pill-muted mono">${L(`${graveNodes.length} 项`, `${graveNodes.length} items`)}</span>
        </div>
        <div class="grave-grid">${mythCardsHtml}</div>
      </div>
      ${negBranchesPanelHtml}
      ${hintsPanelHtml}
    `;

    container.querySelectorAll("[data-ops-branch-hint]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const hint = hints[Number(btn.dataset.opsBranchHint)];
        if (!hint) return;
        const allBr = getBranches();
        LT.openBranchFormDrawer({
          mode: "create",
          defaultParentId: hint.suggested_branch_id || (allBr[0] ? allBr[0].id : null),
          prefill: {
            title: hint.summary ? hint.summary.slice(0, 48) : hint.id,
            rationale: hint.rationale || hint.summary || "",
            changes: hint.source ? `${L("参考脚本: ", "Source: ")}${hint.source}` : "",
            findings: Array.isArray(hint.next) ? hint.next : [],
          },
        });
      });
    });

    container.querySelectorAll(".myth-card").forEach((card) => {
      card.addEventListener("keydown", (event) => {
        if (event.target === card && (event.key === "Enter" || event.key === " ")) {
          event.preventDefault();
          card.click();
        }
      });
    });
    container.querySelectorAll("[data-open-node]").forEach((el) => {
      el.addEventListener("click", () => LT.openNodeDrawer(el.dataset.openNode));
    });
    container.querySelectorAll("[data-ops-branch]").forEach((el) => {
      el.addEventListener("click", () => LT.openBranchDrawer(el.dataset.opsBranch));
    });
    const opsAdoptAll = $("btn-ops-adopt-all");
    if (opsAdoptAll) {
      opsAdoptAll.addEventListener("click", async () => {
        await LT.postJson(
          "/api/node/adopt-all",
          { expected_rev: getRev() },
          { okMsg: L("已一键纳管全部未登记实验", "Batch-adopted all discovered runs") }
        );
      });
    }
    container.querySelectorAll("[data-ops-adopt]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const did = btn.dataset.opsAdopt;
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
          { okMsg: L(`已纳管节点 ${item.id}`, `Adopted run ${item.id}`) }
        );
      });
    });
    container.querySelectorAll("[data-claim-ghost]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = ghosts[Number(btn.dataset.claimGhost)];
        if (g) LT.openGhostDrawer(g);
      });
    });
    container.querySelectorAll("[data-ignore-ghost]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const g = ghosts[Number(btn.dataset.ignoreGhost)];
        if (g) {
          await LT.postJson(
            "/api/node/update",
            { action: "ignore_ghost", ghost_id: g.id, path: g.path, expected_rev: getRev() },
            { okMsg: L(`已忽略 ${g.id}`, `Ignored ${g.id}`) }
          );
        }
      });
    });
    applyTextHighlights(container, { tab: "ops", scope_kind: "tab", scope_id: "" });
  }

  Object.assign(LT, {
    renderOpsTab,
  });
})(window.LT);
