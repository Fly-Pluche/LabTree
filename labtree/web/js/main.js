/* LabTree Web UI Module: js/main.js */
((LT) => {
  "use strict";

  const { $, DEFAULT_META, L, applyLang, applyTheme, closeDrawer, copyResearchBrief, esc, fmtClock, fmtRelative, fmtVerifiedTime, getBranchMap, getBranches, getDiscoveredNodes, getGlossary, getHighlightedBranches, getHighlightedNodes, getMeta, getNodeMap, getNodes, getRev, getSessions, getTextHighlights, hasOverview, hideMarkPop, initAutoSync, initLangFromPayload, initOverlayListeners, initTheme, isDiagPanelOpen, isGraveNode, isNum, openBranchDrawer, openBranchFormDrawer, openBriefModal, openGlossaryModal, openHighlightsDrawer, openMemoryDrawer, openNodeDrawer, openSessionsDrawer, openShortcutsModal, renderCompareControls, renderGlossaryModalBody, renderOpsTab, renderOverviewTab, renderScatter, renderScorecard, renderTreeTab, setTreeZoom, showToast, ui, updateAutoSyncLabel } = LT;

  function switchTab(tabName) {
    const prevTab = ui.activeTab;
    if (tabName !== "compare") {
      LT.closeScatterPicker();
      LT.dismissScatterTip();
    }
    if (tabName === "ops" && LT.isHumanMode()) tabName = "tree";
    if (tabName === "overview" && !hasOverview()) tabName = "tree";
    ui.activeTab = tabName;
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${tabName}`);
    });
    const pageEl = document.querySelector(".page");
    if (pageEl) pageEl.classList.toggle("is-tree-wide", tabName === "tree");
    if (tabName === "overview") {
      renderOverviewTab();
    } else if (tabName === "tree") {
      renderTreeTab();
    } else if (tabName === "compare") {
      renderCompareControls();
      renderScatter();
      renderScorecard();
    } else if (tabName === "ops") {
      renderOpsTab();
    }
    if (prevTab && prevTab !== tabName && typeof window !== "undefined" && typeof window.scrollTo === "function") {
      window.scrollTo(0, 0);
    }
  }

  /* ---------- Header & Global Error ---------- */
  // Older adapters can decorate their own labels or only supply Chinese text.
  function headerLabel(value, fallback) {
    const text = String(value || "").replace(/[\p{Extended_Pictographic}\uFE0F\u200D]/gu, "").trim();
    return !text || (LT.isEn() && /\p{Script=Han}/u.test(text)) ? fallback : text;
  }

  function labelTab(tab, label, compact) {
    const button = $("tab-btn-" + tab);
    button.title = label;
    button.setAttribute("aria-label", label);
    LT.setLabel(button.id, label);
    let short = button.querySelector(".lt-short");
    if (!short) {
      short = document.createElement("span");
      short.className = "lt-short";
      button.querySelector(".lt-lbl").after(short);
    }
    short.textContent = compact;
  }

  function syncRefreshLabel() {
    const configured = getMeta().refresh_button_label;
    const normal = configured === DEFAULT_META.refresh_button_label ? L("同步", configured)
      : headerLabel(configured, L("同步", "Sync"));
    const label = ui.refreshing ? L("拉取中…", "Refreshing…") : normal;
    $("refresh-icon").classList.toggle("spin", ui.refreshing);
    $("refresh-label").textContent = label;
    $("btn-refresh").title = label;
    $("btn-refresh").setAttribute("aria-label", label);
  }

  function renderHeader() {
    const meta = getMeta();
    const st = (ui.payload && ui.payload.state) || {};
    const live = ui.payload && ui.payload.live;
    const ghosts = (ui.payload && ui.payload.ghost_queues) || [];
    const discovered = getDiscoveredNodes();
    const queues = (ui.payload && ui.payload.queues) || [];
    const graveCount = getNodes().filter((n) => (LT.isExcludedNode ? LT.isExcludedNode(n) : isGraveNode(n))).length;
    const sessions = getSessions();
    const activeSessions = sessions.filter((s) => s.status === "active");
    const hasStaleSession = activeSessions.some((s) => s.is_stale);

    const displayTitle = meta.title || st.title || meta.project || st.project || "Experiment Cockpit";
    $("app-title").textContent = headerLabel(displayTitle, headerLabel(meta.project, "LabTree"));
    $("app-title").title = displayTitle;
    document.title = displayTitle;
    syncViewModeUi();
    syncReadOnlyBodyClass();
    renderHub();

    const human = LT.isHumanMode();
    $("tab-btn-overview").style.display = hasOverview() ? "inline-flex" : "none";
    const tabs = meta.tab_labels;
    const title = (key, fallback) => tabs[key] === DEFAULT_META.tab_labels[key] ? fallback : headerLabel(tabs[key], fallback);
    labelTab("overview", title("overview", human ? L("项目背景", "Onboarding") : L("接手必读", "Onboarding")), L("背景", "Intro"));
    labelTab("tree", title("tree", human ? L("方案与分支", "Results & Tree") : L("实验分支树", "Branch Tree")), L("分支", "Tree"));
    labelTab("compare", L("实验工作台", "Experiments"), L("工作台", "Runs"));
    labelTab("ops", title("ops", L("队列与归档", "Ops & Graveyard")), L("队列", "Ops"));

    const glossBtn = $("btn-glossary");
    if (glossBtn) glossBtn.style.display = getGlossary().length > 0 ? "flex" : "none";
    const hlBtn = $("btn-highlights");
    const hlBadge = $("hl-count-badge");
    if (hlBtn) {
      const hlTotal = getHighlightedBranches().length + getHighlightedNodes().length + getTextHighlights().length;
      hlBtn.classList.toggle("has-hl", hlTotal > 0);
      const lblEl = hlBtn.querySelector(".hl-btn-label");
      if (lblEl) lblEl.textContent = L("重点收藏", "Starred Focus");
      if (hlBadge) {
        hlBadge.style.display = hlTotal > 0 ? "inline-flex" : "none";
        hlBadge.textContent = String(hlTotal);
      }
    }
    const langBtn = $("btn-lang");
    if (langBtn) langBtn.style.display = meta.hide_lang_toggle ? "none" : "flex";

    syncRefreshLabel();

    const sessPill = $("btn-sessions");
    if (sessPill) {
      sessPill.style.display = activeSessions.length > 0 ? "inline-flex" : "none";
    }
    $("sessions-pill-text").textContent = L(`${activeSessions.length} 活跃会话`, `${activeSessions.length} Active`);
    sessPill?.setAttribute("aria-label", $("sessions-pill-text").textContent);
    $("sessions-stale-dot").style.display = hasStaleSession ? "inline-block" : "none";

    const topNewBtn = $("btn-top-new-branch");
    if (topNewBtn) topNewBtn.style.display = LT.isReadOnlyUi() ? "none" : "inline-flex";

    const staticPill = $("static-pill");
    if (ui.staticMode) {
      staticPill.style.display = "inline-flex";
      const expAt = ui.payload && ui.payload.exported_at ? fmtClock(ui.payload.exported_at) : "";
      staticPill.title = expAt ? L(`静态快照 · ${expAt}`, `Snapshot · ${expAt}`) : L("静态快照", "Snapshot");
      staticPill.innerHTML = `<span class="lt-lbl">${esc(staticPill.title)}</span><span class="lt-short">${L("快照", "Snapshot")}</span>`;
      $("btn-refresh").disabled = true;
      $("btn-export").style.display = "none";
    } else {
      staticPill.style.display = "none";
      $("btn-refresh").disabled = ui.refreshing;
      $("btn-export").style.display = "flex";
    }

    const ghostDot = $("ops-ghost-dot");
    const opsBadge = $("ops-count-badge");
    const unregisteredCount = ghosts.length + discovered.length;
    if (unregisteredCount > 0) {
      ghostDot.style.display = "inline-block";
      opsBadge.textContent = L(`${unregisteredCount} 待纳管`, `${unregisteredCount} new`);
    } else {
      ghostDot.style.display = "none";
      opsBadge.textContent = `${queues.length + graveCount}`;
    }

    const fresh = $("freshness-chip");
    fresh.className = "freshness";
    fresh.title = "";
    if (live && live.fetched_at) {
      const ageMin = (Date.now() - Date.parse(live.fetched_at)) / 60000;
      fresh.textContent = fmtRelative(live.fetched_at);
      const rLabel = live.host || meta.remote_label || "remote";
      fresh.title = `${rLabel} · ${L("核实于", "Synced")} ${fmtClock(live.fetched_at)}${isNum(live.duration_ms) ? ` (${(live.duration_ms / 1000).toFixed(1)}s)` : ""}`;
      if (ageMin > 30) fresh.classList.add("stale");
      else if (live.ok) fresh.classList.add("fresh");
    } else {
      fresh.textContent = L("未拉取", "Not synced");
    }

    const errSlot = $("global-error-slot");
    const err = ui.payload && ui.payload.refresh_error;
    if (err && ui.dismissedError !== err) {
      errSlot.innerHTML = `
        <div class="alert-bar">
          <span>⚠️ ${esc(meta.remote_label)} ${L("刷新提示：", "refresh notice: ")}${esc(err)}${L("（已保留上次缓存快照）", " (showing last cached snapshot)")}</span>
          <button type="button" class="btn btn-sm" id="btn-dismiss-err">${L("知道了", "Dismiss")}</button>
        </div>`;
      $("btn-dismiss-err").onclick = () => {
        ui.dismissedError = err;
        renderHeader();
      };
    } else if (ui.pendingExternalSync && !ui.staticMode) {
      const revTag = ui.pendingExternalRev ? ` (rev ${ui.pendingExternalRev})` : "";
      errSlot.innerHTML = `
        <div class="alert-bar is-info" id="pending-sync-banner">
          <span>🔄 ${L(`检测到外部新实验记录${revTag}，关闭编辑后将自动同步`, `External experiment updates detected${revTag}; will sync once editing closes`)}</span>
          <span class="alert-bar-actions">
            <button type="button" class="btn btn-sm btn-primary" id="btn-sync-now">${L("立即同步", "Sync Now")}</button>
          </span>
        </div>`;
      const syncBtn = $("btn-sync-now");
      if (syncBtn) syncBtn.onclick = () => { syncLatestState({ silent: false, reason: "manual_banner" }); };
    } else {
      errSlot.innerHTML = "";
    }
  }

  /* ---------- Network & Render Orchestration ---------- */
  function initDefaultTabFromPayload() {
    if (ui.tabInitialized) return;
    ui.tabInitialized = true;
    const defTab = getMeta().default_tab;
    if (LT.isHarnessMode() && defTab === "overview" && hasOverview()) {
      ui.activeTab = "overview";
    } else {
      ui.activeTab = "tree";
    }
    document.querySelector(".page").classList.toggle("is-tree-wide", ui.activeTab === "tree");
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      const active = btn.dataset.tab === ui.activeTab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${ui.activeTab}`);
    });
  }

  function recordPayloadVersion(payload) {
    if (!payload || typeof payload !== "object") return;
    const tok = payload.version_token || (payload.rev != null ? `r${payload.rev}` : null);
    if (tok) ui.lastVersionToken = String(tok);
    ui.pendingExternalSync = false;
    ui.pendingExternalRev = null;
  }

  function isUserActivelyEditing() {
    if (
      ui.drawerMode === "branch_form" ||
      ui.drawerMode === "charter_form" ||
      ui.drawerMode === "branch_delete" ||
      ui.drawerMode === "ghost"
    ) {
      return true;
    }
    if (ui.imeComposing) return true;
    const drawerEl = $("drawer");
    if (drawerEl && drawerEl.classList.contains("open")) {
      if (drawerEl.querySelector("details[open] form")) return true;
      const ae = document.activeElement;
      if (ae && drawerEl.contains(ae) && /^(INPUT|TEXTAREA|SELECT)$/.test(ae.tagName)) return true;
    }
    const ae = document.activeElement;
    if (ae && /^(INPUT|TEXTAREA|SELECT)$/.test(ae.tagName) && ae.id !== "branch-search-input") {
      return true;
    }
    return false;
  }

  async function syncLatestState({ silent = true, reason = "poll" } = {}) {
    if (ui.staticMode || ui.refreshing) return false;
    const prevRev = getRev();
    const prevWinY = window.scrollY;
    const vp = document.querySelector(".tree-viewport");
    const prevVpX = vp ? vp.scrollLeft : 0;
    const prevVpY = vp ? vp.scrollTop : 0;
    const drawerContent = $("drawer-content");
    const prevDrawerY = drawerContent ? drawerContent.scrollTop : 0;
    const prevDrawerMode = ui.drawerMode;
    const prevBranchId = ui.selectedBranchId;
    const prevNodeId = ui.selectedNodeId;

    try {
      const epoch = ui.projectEpoch;
      const nextPayload = await fetchPayload();
      if (epoch !== ui.projectEpoch || (reason !== "manual_banner" && isUserActivelyEditing())) return false;
      ui.payload = nextPayload;
      ui.staticMode = Boolean(ui.payload.static_mode);
      recordPayloadVersion(ui.payload);
      updateAutoSyncLabel();
      renderAll();

      if (prevDrawerMode === "branch" && prevBranchId && getBranchMap().has(prevBranchId)) {
        openBranchDrawer(prevBranchId);
      } else if (prevDrawerMode === "node" && prevNodeId && getNodeMap().has(prevNodeId)) {
        openNodeDrawer(prevNodeId);
      } else if (prevDrawerMode === "memory") {
        openMemoryDrawer();
      } else if (prevDrawerMode === "sessions") {
        openSessionsDrawer();
      } else if (prevDrawerMode === "highlights") {
        openHighlightsDrawer();
      }

      requestAnimationFrame(() => {
        const vp2 = document.querySelector(".tree-viewport");
        if (vp2) { vp2.scrollLeft = prevVpX; vp2.scrollTop = prevVpY; }
        const dc2 = $("drawer-content");
        if (dc2 && prevDrawerMode && prevDrawerY > 0) dc2.scrollTop = prevDrawerY;
        if (Math.abs(window.scrollY - prevWinY) > 4) window.scrollTo(0, prevWinY);
      });

      const nextRev = getRev();
      if (!silent || nextRev !== prevRev || reason === "manual_banner") {
        showToast(L(`⚡ 已自动同步最新实验记录 (rev ${nextRev})`, `⚡ Auto-synced latest updates (rev ${nextRev})`));
      }
      return true;
    } catch {
      return false;
    }
  }

  async function checkForExternalUpdates({ reason = "poll", force = false } = {}) {
    if (!ui.payload || ui.staticMode || !ui.autoSync || ui.refreshing || ui.syncChecking) return;
    if (!force && document.hidden) return;
    const nowMs = Date.now();
    if (!force && nowMs - ui.lastSyncCheckAt < 1500) return;
    ui.syncChecking = true;
    ui.lastSyncCheckAt = nowMs;
    try {
      const epoch = ui.projectEpoch;
      const resp = await fetch(LT.apiUrl("/api/health"), { cache: "no-store" });
      if (!resp.ok) return;
      const health = await resp.json();
      if (epoch !== ui.projectEpoch) return null;
      const nextToken = health && (health.version_token || (health.rev != null ? `r${health.rev}` : null));
      if (!nextToken) return;
      if (!ui.lastVersionToken) {
        ui.lastVersionToken = String(nextToken);
        return;
      }
      if (String(nextToken) !== ui.lastVersionToken) {
        if (isUserActivelyEditing()) {
          const changed = !ui.pendingExternalSync || ui.pendingExternalRev !== health.rev;
          ui.pendingExternalSync = true;
          ui.pendingExternalRev = health.rev || null;
          if (changed) renderHeader();
        } else {
          await syncLatestState({ silent: true, reason });
        }
      }
    } catch {
      // Transient network hiccup; next poll will retry quietly.
    } finally {
      ui.syncChecking = false;
    }
  }

  function syncViewModeUi() {
    const human = LT.isHumanMode();
    document.body.classList.toggle("mode-human", human);
    document.body.classList.toggle("mode-harness", !human);
    const btnH = $("btn-mode-human");
    const btnA = $("btn-mode-harness");
    if (btnH) {
      btnH.classList.toggle("active", human);
      btnH.setAttribute("aria-pressed", String(human));
      LT.setLabel(btnH.id, L("决策", "Human"));
      btnH.setAttribute("aria-label", L("决策", "Human"));
      btnH.title = L("人类极简决策视图（快捷键 v）", "Human Decision View (v)");
    }
    if (btnA) {
      btnA.classList.toggle("active", !human);
      btnA.setAttribute("aria-pressed", String(!human));
      LT.setLabel(btnA.id, "Harness");
      btnA.setAttribute("aria-label", "Harness");
      btnA.title = L("Harness 完整调试与记忆视图（快捷键 v）", "Harness Inspector View (v)");
    }
    if ($("kbd-modal-backdrop") && $("kbd-modal-backdrop").classList.contains("open") && LT.renderShortcutsGrid) {
      LT.renderShortcutsGrid();
    }
  }

  function hasUnsavedDrawerDraft() {
    const drawerEl = $("drawer");
    if (!drawerEl || !drawerEl.classList.contains("open")) return false;
    return [...drawerEl.querySelectorAll("input, textarea, select")].some((el) => {
      if (el.type === "hidden" || el.id === "mem-recall-input") return false;
      if (el.tagName === "SELECT") {
        return [...el.options].some((o) => o.selected !== o.defaultSelected);
      }
      if (el.type === "checkbox" || el.type === "radio") {
        return el.checked !== el.defaultChecked;
      }
      return String(el.value || "") !== String(el.defaultValue || "");
    });
  }

  function applyViewMode(mode, { persist = true, toast = false, force = false } = {}) {
    const next = mode === "harness" ? "harness" : "human";
    if (next === ui.viewMode && ui.payload) {
      syncViewModeUi();
      return;
    }
    if (!force && (isUserActivelyEditing() || hasUnsavedDrawerDraft())) {
      showToast(L("请先保存或关闭当前编辑表单后再切换视图", "Save or close active edit form before switching views"));
      return;
    }
    ui.viewMode = next;
    if (persist) {
      try { localStorage.setItem("labtree_view_mode", next); } catch {}
    }
    if (next === "human") {
      ui.diagOpen = false;
      if (ui.activeTab === "ops") ui.activeTab = "tree";
      if (["sessions", "memory", "branch_form", "charter_form", "branch_delete", "ghost", "highlights"].includes(ui.drawerMode)) {
        closeDrawer();
      }
    }
    syncViewModeUi();
    if (ui.payload) {
      document.querySelectorAll(".nav-tab").forEach((btn) => {
        const active = btn.dataset.tab === ui.activeTab;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });
      document.querySelectorAll(".tab-view").forEach((sec) => {
        sec.classList.toggle("active", sec.id === `view-${ui.activeTab}`);
      });
      const pageEl = document.querySelector(".page");
      if (pageEl) pageEl.classList.toggle("is-tree-wide", ui.activeTab === "tree");
      renderAll();
      if (ui.drawerMode === "branch" && ui.selectedBranchId) openBranchDrawer(ui.selectedBranchId);
      else if (ui.drawerMode === "node" && ui.selectedNodeId) openNodeDrawer(ui.selectedNodeId);
    }
    if (toast) {
      showToast(next === "human"
        ? L("👤 已切换至人类决策视图（零杂音）", "👤 Switched to Human Decision View")
        : L("🤖 已切换至 Harness 完整视图", "🤖 Switched to Harness Inspector View"));
    }
  }

  function syncReadOnlyBodyClass() {
    const locked = LT.isReadOnlyUi();
    document.body.classList.toggle("is-readonly-ui", locked);
    const btn = $("btn-toggle-edit-mode");
    btn.style.display = ui.staticMode ? "none" : "inline-flex";
    const label = locked ? L("🔒 只读", "🔒 Read-Only") : L("编辑", "Edit");
    btn.innerHTML = LT.ico(locked ? "lock" : "edit") + `<span class="lt-lbl">${esc(label)}</span>`;
    btn.setAttribute("aria-label", label);
    btn.setAttribute("aria-pressed", String(!locked));
    btn.classList.toggle("is-edit-unlocked", !locked);
    btn.title = locked ? L("点击解锁手动编辑控件", "Click to unlock manual edit controls")
      : L("点击切回纯净只读看板", "Click to return to clean read-only cockpit");
  }

  function toggleEditMode() {
    if (ui.staticMode) return;
    const nextEdit = LT.isReadOnlyUi();
    ui.editModeOverride = nextEdit;
    try { sessionStorage.setItem(LT.editModeStorageKey(), nextEdit ? "1" : "0"); } catch {}
    hideMarkPop();
    if (!nextEdit && ["branch_form", "charter_form", "branch_delete", "ghost"].includes(ui.drawerMode)) closeDrawer();
    syncReadOnlyBodyClass();
    renderAll();
    switch (ui.drawerMode) {
      case "branch": openBranchDrawer(ui.selectedBranchId); break;
      case "node": openNodeDrawer(ui.selectedNodeId); break;
      case "memory": openMemoryDrawer(); break;
      case "sessions": openSessionsDrawer(); break;
      case "highlights": openHighlightsDrawer(); break;
    }
    showToast(nextEdit ? L("✏️ 已解锁编辑模式", "✏️ Edit mode unlocked") : L("🔒 已切回只读模式", "🔒 Switched to Read-Only mode"));
  }

  async function fetchProjectsList() {
    try {
      const resp = await fetch(LT.apiUrl("/api/projects"), { cache: "no-store" });
      if (!resp.ok) return;
      const data = await resp.json();
      if (data.ok === false || !Array.isArray(data.projects)) return;
      ui.projects = data.projects.filter(p => p && p.slug);
      ui.defaultProjectSlug = data.default_slug || ui.projects.find(p => p.is_default)?.slug || null;
    } catch {} // Older single-project servers have no directory.
  }

  const hub = $("hub-project-switcher");
  let hubSignature = null;
  function renderHub() {
    const visible = !ui.staticMode && ui.projects.length > 0;
    hub.style.display = visible ? "block" : "none";
    $("app-title").style.display = visible ? "none" : "";
    $("brand-dot").style.display = visible ? "none" : "";
    if (!visible) { closeHub(); return; }
    const signature = JSON.stringify([ui.activeProjectSlug, ui.lang, ui.projects]);
    if (signature === hubSignature) return;
    hubSignature = signature;
    const focused = hub.contains(document.activeElement) ? document.activeElement : null;
    const active = ui.projects.find(p => p.slug === ui.activeProjectSlug) || { slug: ui.activeProjectSlug };
    const shortName = p => headerLabel(p.project, headerLabel(p.slug, "LabTree"));
    const name = p => esc(headerLabel(p.title, shortName(p)));
    const dot = '<span class="hub-live-dot" aria-hidden="true"></span>';
    const isExampleProject = (p) => {
      const slug = String(p?.slug || "").toLowerCase();
      const title = String(p?.title || "").toLowerCase();
      const dir = String(p?.data_dir || "").replace(/\\/g, "/").toLowerCase();
      return /(?:^|[-_])(example|template|demo)(?:$|[-_])/.test(slug)
        || dir.includes("/examples/")
        || /\b(example|template)\b/.test(title);
    };
    const renderItem = (p) => {
      const selected = p.slug === ui.activeProjectSlug;
      const live = p.running_queues > 0;
      return `<button type="button" class="hub-project-item" role="option" aria-selected="${selected}" data-switch-project="${esc(p.slug)}">
        ${live ? dot : '<span class="hub-idle-dot"></span>'}
        <span>${name(p)}<small class="mono">${esc(p.slug)} · rev ${esc(p.rev ?? "—")}${live ? ` · ${esc(p.running_queues)} ${L("运行中", "live")}` : ""}</small></span>
        ${selected ? LT.ico("check") : ""}
      </button>`;
    };
    const realProjects = ui.projects.filter(p => !isExampleProject(p));
    const exampleProjects = ui.projects.filter(isExampleProject);
    const menuItemsHtml = (realProjects.length && exampleProjects.length)
      ? `<div class="hub-group-label" role="presentation">${L("研究项目", "Projects")}</div>
         ${realProjects.map(renderItem).join("")}
         <div class="hub-group-sep" role="separator"></div>
         <div class="hub-group-label" role="presentation">${L("示例与模板", "Examples & Templates")}</div>
         ${exampleProjects.map(renderItem).join("")}`
      : ui.projects.map(renderItem).join("");
    hub.innerHTML = `
      <button id="btn-hub-switcher" type="button" aria-haspopup="listbox" aria-controls="hub-switcher-menu" aria-expanded="${ui.hubMenuOpen}" title="${name(active)}">
        ${active.running_queues > 0 ? dot : ""}<span class="hub-name lt-lbl">${name(active)}</span><span class="hub-name lt-short">${esc(shortName(active))}</span>
        ${ui.projects.length > 1 ? `<span class="tab-count mono">${ui.projects.length}</span>` : ""}${LT.ico("chevron-right", "hub-chevron")}
      </button>
      <div id="hub-switcher-menu" role="listbox" aria-label="${L("切换项目", "Switch project")}" ${ui.hubMenuOpen ? "" : "hidden"}>
        ${menuItemsHtml}
      </div>`;
    if (focused) {
      const item = [...hub.querySelectorAll("[role=option]")].find(el => el.dataset.switchProject === focused.dataset.switchProject);
      (ui.hubMenuOpen && item || $("btn-hub-switcher")).focus({ preventScroll: true });
    }
  }

  function closeHub() {
    ui.hubMenuOpen = false;
    if ($("hub-switcher-menu")) $("hub-switcher-menu").hidden = true;
    $("btn-hub-switcher")?.setAttribute("aria-expanded", "false");
  }

  function openHub() {
    closeToolsMenu();
    ui.hubMenuOpen = true;
    $("hub-switcher-menu").hidden = false;
    $("btn-hub-switcher").setAttribute("aria-expanded", "true");
    (hub.querySelector('[aria-selected="true"]') || hub.querySelector("[role=option]"))?.focus();
    fetchProjectsList().then(renderHub);
  }

  hub.addEventListener("click", e => {
    const option = e.target.closest("[data-switch-project]");
    if (option) switchProject(option.dataset.switchProject);
    else if (e.target.closest("#btn-hub-switcher")) ui.hubMenuOpen ? closeHub() : openHub();
  });
  hub.addEventListener("keydown", e => {
    if (e.key === "Tab" && ui.hubMenuOpen) {
      closeHub();
      $("btn-hub-switcher").focus();
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    if (!ui.hubMenuOpen) return openHub();
    const items = [...hub.querySelectorAll("[role=option]")];
    const index = items.indexOf(document.activeElement) + (e.key === "ArrowUp" ? -1 : 1);
    items[e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : (index + items.length) % items.length]?.focus();
  });
  document.addEventListener("click", e => {
    if (!hub.contains(e.target)) closeHub();
    const copy = e.target.closest("[data-copy-report-path]");
    if (copy) LT.copyText(copy.dataset.copyReportPath, L("已复制路径", "Copied path"));
  }, true);

  let refreshAbort = null;

  function resetRefreshButton() {
    ui.refreshing = false;
    if ($("btn-refresh")) $("btn-refresh").disabled = ui.staticMode;
    syncRefreshLabel();
  }

  async function switchProject(slug) {
    if (ui.staticMode || !slug || !ui.projects.some(p => p.slug === slug)) return;
    closeHub();
    $("btn-hub-switcher")?.focus();
    if (slug === ui.activeProjectSlug && ui.payload) return;
    ui.projectEpoch++;
    if (refreshAbort) {
      refreshAbort.abort();
      refreshAbort = null;
    }
    resetRefreshButton();
    ui.pendingExternalSync = false;
    closeDrawer();
    closeDirectiveModal();
    closeToolsMenu();
    hideMarkPop();
    openBriefModal(false);
    openGlossaryModal(false);
    openShortcutsModal(false);
    LT.closeScatterPicker();
    $("scatter-tooltip").classList.remove("show");
    Object.assign(ui, {
      ...LT.scatterDefaults(), ovReportArchiveOpen: false, ovReportArchiveFilter: "all", showRawRuns: false,
      activeProjectSlug: slug, payload: null, decisionChoice: null, decisionSummary: true, decisionSort: "pick",
      decisionPanel: null, liveAll: false,
      branchFilter: "all", axisFilter: null, purposeFilter: "all",
      searchQuery: "", zoom: 1, diffIds: [], scatterX: null, cardDensity: null,
      dismissedError: null, pendingExternalRev: null, lastVersionToken: null, tabInitialized: false,
      hlFilterColor: "all", hlFilterTab: "all", glossaryScope: "all", glossaryCategory: "all",
      scFilter: "valid", scGroupSeeds: false, scatterShowGrave: false, imeComposing: false,
      activeTab: "tree", memoryQuery: "", glossaryQuery: "", memoryTab: "beliefs", diagOpen: false,
    });
    LT.initEditModeFromUrlAndStorage(slug);
    syncReadOnlyBodyClass();
    for (const set of [ui.collapsedBranches, ui.expandedDetails, ui.expandedTables, ui.expandedSeedGroups]) set.clear();
    $("branch-search-input").value = "";
    $("drawer-content").replaceChildren();
    $("glossary-search-input").value = "";
    LT.resetBriefCache();
    const u = new URL(location.href);
    if (u.pathname.startsWith("/p/")) u.pathname = "/";
    u.searchParams.set("project", slug);
    history.replaceState(null, "", u.pathname + u.search + u.hash);
    renderHub();
    await loadState(false);
  }

  async function fetchPayload() {
    const get = async endpoint => {
      const resp = await fetch(LT.apiUrl(endpoint), { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      return resp.json();
    };
    const [payload, meta] = await Promise.all([get("/api/state"), get("/api/meta").catch(() => null)]);
    if (meta && meta.ok !== false) {
      const { ok, ...fields } = meta;
      const stateMeta = payload.adapter_meta || {};
      payload.adapter_meta = { ...stateMeta, ...fields };
      for (const key of ["tab_labels", "primary_metric"]) {
        if (fields[key] && stateMeta[key]) payload.adapter_meta[key] = { ...stateMeta[key], ...fields[key] };
      }
    }
    return payload;
  }

  async function loadState(initial = true) {
    const epoch = ui.projectEpoch;
    const page = document.querySelector(".page");
    const status = $("project-status");
    document.querySelector(".toolbar").inert = true;
    document.querySelector(".nav-tabs").inert = true;
    page.hidden = true;
    page.inert = true;
    status.hidden = false;
    status.textContent = L("加载中…", "Loading…");
    try {
      if (window.__STATIC_SNAPSHOT__) {
        ui.staticMode = true;
        ui.payload = window.__STATIC_SNAPSHOT__;
      } else {
        if (initial) {
          await fetchProjectsList();
          ui.activeProjectSlug = LT.parseInitialProjectSlug() || ui.defaultProjectSlug;
          LT.initEditModeFromUrlAndStorage(ui.activeProjectSlug);
          renderHub();
        }
        const payload = await fetchPayload();
        if (epoch !== ui.projectEpoch) return;
        ui.payload = payload;
        ui.staticMode = Boolean(payload.static_mode);
      }
      LT.loadScatterPrefsForActiveProject();
      recordPayloadVersion(ui.payload);
      syncViewModeUi();
      syncReadOnlyBodyClass();
      initLangFromPayload();
      initDefaultTabFromPayload();
      updateAutoSyncLabel();
      status.hidden = true;
      page.hidden = false;
      document.querySelector(".toolbar").inert = false;
      document.querySelector(".nav-tabs").inert = false;
      page.inert = false;
      renderAll();
    } catch (err) {
      if (epoch !== ui.projectEpoch) return;
      status.hidden = false;
      status.textContent = `${L("加载状态失败：", "Failed to load state: ")}${err.message} `;
      const retry = document.createElement("button");
      retry.className = "btn btn-ghost";
      retry.textContent = L("重试", "Retry");
      retry.onclick = () => loadState(initial);
      status.append(retry);
    }
  }

  async function triggerRefresh() {
    if (!ui.payload || ui.staticMode || ui.refreshing) return;
    const meta = getMeta();
    const epoch = ui.projectEpoch;
    const controller = new AbortController();
    refreshAbort = controller;
    ui.refreshing = true;
    ui.dismissedError = null;
    $("btn-refresh").disabled = true;
    syncRefreshLabel();

    try {
      const headers = { "X-LabTree-Request": "1" };
      if (meta.project_uid) headers["X-LabTree-Project-Uid"] = String(meta.project_uid);
      const resp = await fetch(LT.apiUrl("/api/refresh"), {
        method: "POST",
        headers,
        signal: controller.signal,
      });
      if (epoch !== ui.projectEpoch) return null;
      const res = await resp.json();
      if (epoch !== ui.projectEpoch) return null;
      if (res.data) {
        ui.payload = { ...res.data, adapter_meta: { ...ui.payload.adapter_meta, ...res.data.adapter_meta } };
        recordPayloadVersion(ui.payload);
      }
      if (resp.status === 409 || res.busy) {
        showToast(res.error || L("刷新正在进行中，请稍候", "Refresh already in progress; please wait"));
      } else if (res.ok) {
        const sec = isNum(res.duration_ms) ? `${(res.duration_ms / 1000).toFixed(1)}s` : "";
        showToast(L(`${meta.remote_label} 已刷新${sec ? `（${sec}）` : ""}`, `${meta.remote_label} refreshed${sec ? ` (${sec})` : ""}`));
      } else {
        showToast(res.error || L(`${meta.remote_label} 刷新失败`, `${meta.remote_label} refresh failed`));
      }
      renderAll();
      fetchProjectsList().then(renderHub);
      if (ui.drawerMode === "node" && ui.selectedNodeId) openNodeDrawer(ui.selectedNodeId);
    } catch (err) {
      if (epoch !== ui.projectEpoch || (err && err.name === "AbortError")) return null;
      showToast(L(`刷新请求失败：${err.message}`, `Refresh request failed: ${err.message}`));
    } finally {
      if (refreshAbort === controller) refreshAbort = null;
      if (epoch !== ui.projectEpoch) return;
      resetRefreshButton();
    }
  }

  const DIRECTIVE_READONLY_ENDPOINTS = new Set(["/api/directives", "/api/directives/resolve"]);

  async function postJson(endpoint, body, opts = {}) {
    if (!ui.payload || ui.staticMode) return null;
    const allowRo = Boolean(opts.allowInReadOnly && DIRECTIVE_READONLY_ENDPOINTS.has(endpoint));
    if (LT.isReadOnlyUi() && !allowRo) return null;
    const { okMsg = L("已保存", "Saved"), onConflict = null, method = "POST" } = opts;
    try {
      const epoch = ui.projectEpoch;
      const headers = { "X-LabTree-Request": "1", "Content-Type": "application/json" };
      const projectUid = getMeta().project_uid;
      if (projectUid) headers["X-LabTree-Project-Uid"] = String(projectUid);
      const resp = await fetch(LT.apiUrl(endpoint), {
        method,
        headers,
        body: JSON.stringify(body),
      });
      const res = await resp.json();
      if (epoch !== ui.projectEpoch) return null;

      if (resp.status === 409 && res && res.conflict) {
        if (res.data) {
          ui.payload = { ...res.data, adapter_meta: { ...ui.payload.adapter_meta, ...res.data.adapter_meta } };
          recordPayloadVersion(ui.payload);
        }
        renderBackgroundViews();
        showToast(res.error || L("检测到版本冲突，请确认后重试", "Revision conflict detected; review and retry"));
        if (onConflict) onConflict(res);
        return res;
      }

      if (!resp.ok || !res.ok) {
        throw new Error(res.error || `HTTP ${resp.status}`);
      }

      if (res.data) {
        ui.payload = { ...res.data, adapter_meta: { ...ui.payload.adapter_meta, ...res.data.adapter_meta } };
        recordPayloadVersion(ui.payload);
      }
      showToast(okMsg);
      renderAll();
      if (ui.drawerMode === "node" && ui.selectedNodeId && getNodeMap().has(ui.selectedNodeId)) {
        openNodeDrawer(ui.selectedNodeId);
      } else if (ui.drawerMode === "branch" && ui.selectedBranchId && getBranchMap().has(ui.selectedBranchId)) {
        openBranchDrawer(ui.selectedBranchId);
      } else if (ui.drawerMode === "highlights") {
        openHighlightsDrawer();
      }
      if ($("glossary-modal-backdrop") && $("glossary-modal-backdrop").classList.contains("open")) {
        renderGlossaryModalBody();
      }
      return res;
    } catch (err) {
      showToast(L(`操作失败：${err.message}`, `Action failed: ${err.message}`));
      return null;
    }
  }

  function renderBackgroundViews() {
    if (ui.activeTab === "overview" && !hasOverview()) {
      const ovEl = $("view-overview");
      if (ovEl) ovEl.innerHTML = "";
      renderHeader();
      switchTab("tree");
      return;
    }
    renderHeader();
    if (ui.activeTab === "overview") {
      renderOverviewTab();
    } else if (ui.activeTab === "tree") {
      renderTreeTab();
    } else if (ui.activeTab === "compare") {
      renderCompareControls();
      renderScatter();
      renderScorecard();
    } else if (ui.activeTab === "ops") {
      renderOpsTab();
    }
  }

  async function submitDirective({ kind = "note", target_kind = "project", target_id = "", text = "", author = "human" }) {
    const cleanText = String(text || "").trim();
    if (!cleanText || ui.staticMode) return null;
    const body = { kind, target_kind, text: cleanText, author, expected_rev: getRev() };
    if (target_id) body.target_id = target_id;
    return postJson("/api/directives", body, {
      allowInReadOnly: true,
      okMsg: L("✓ 批示已同步给 Harness", "✓ Directive sent to Harness"),
    });
  }

  async function resolveDirectiveById(id, resolutionNote = "") {
    if (!id || ui.staticMode) return null;
    const body = { id, resolution_note: String(resolutionNote || "").trim(), expected_rev: getRev() };
    return postJson("/api/directives/resolve", body, {
      allowInReadOnly: true,
      okMsg: L("✓ 批示已关闭", "✓ Directive resolved"),
    });
  }

  let directiveModalEpoch = null;
  let directiveModalSlug = null;

  function syncDirectiveModalLabels() {
    const bd = $("directive-modal-backdrop");
    if (!bd) return;
    LT.setLabel("directive-modal-title", L("下达人类批示（直达下一轮 Harness）", "Leave Human Directive"));
    const labels = {
      approve: L("👍 批准推进", "👍 Approve"),
      park: L("⏸ 暂缓搁置", "⏸ Park"),
      reject: L("✕ 停止/拒绝", "✕ Reject"),
      note: L("💬 批注指令", "💬 Note"),
    };
    bd.querySelectorAll(".dir-kind-opt").forEach((lbl) => {
      const inp = lbl.querySelector("input");
      const sp = lbl.querySelector("span");
      if (inp && sp && labels[inp.value]) sp.textContent = labels[inp.value];
    });
    const ta = $("directive-text-input");
    if (ta) {
      ta.placeholder = L("输入简洁决策指令，下轮 Agent 会话启动将自动置顶收到…", "Short instruction for the next Harness / Agent session...");
    }
    const cancelBtn = $("btn-directive-cancel");
    const submitBtn = $("btn-directive-submit");
    if (cancelBtn) cancelBtn.textContent = L("取消", "Cancel");
    if (submitBtn) submitBtn.textContent = L("发送给 Harness", "Send to Harness");
  }

  function closeDirectiveModal() {
    directiveModalEpoch = null;
    directiveModalSlug = null;
    const bd = $("directive-modal-backdrop");
    if (bd) {
      bd.classList.remove("open");
      bd.setAttribute("aria-hidden", "true");
    }
  }

  function openDirectiveModal({ kind = "note", target_kind = "project", target_id = "", target_label = "" } = {}) {
    if (ui.staticMode) return;
    const bd = $("directive-modal-backdrop");
    if (!bd) return;
    directiveModalEpoch = ui.projectEpoch;
    directiveModalSlug = ui.activeProjectSlug;
    syncDirectiveModalLabels();
    $("directive-target-badge").textContent = target_label || target_id || L("项目全局", "project");
    $("directive-target-kind").value = target_kind;
    $("directive-target-id").value = target_id || "";
    bd.querySelectorAll(".dir-kind-opt input").forEach((inp) => {
      inp.checked = inp.value === kind;
    });
    const ta = $("directive-text-input");
    if (ta) ta.value = "";
    bd.classList.add("open");
    bd.setAttribute("aria-hidden", "false");
    if (ta) setTimeout(() => ta.focus(), 20);
  }

  function refreshOpenUiForLang() {
    if ($("directive-modal-backdrop") && $("directive-modal-backdrop").classList.contains("open")) {
      syncDirectiveModalLabels();
      if (!$("directive-target-id").value) {
        $("directive-target-badge").textContent = getMeta().project || L("项目全局", "project");
      }
    }
    if (!ui.payload || isUserActivelyEditing() || hasUnsavedDrawerDraft()) return;
    if (ui.drawerMode === "branch" && ui.selectedBranchId && getBranchMap().has(ui.selectedBranchId)) {
      openBranchDrawer(ui.selectedBranchId);
    } else if (ui.drawerMode === "node" && ui.selectedNodeId && getNodeMap().has(ui.selectedNodeId)) {
      openNodeDrawer(ui.selectedNodeId);
    } else if (ui.drawerMode === "memory") {
      openMemoryDrawer();
    } else if (ui.drawerMode === "sessions") {
      openSessionsDrawer();
    } else if (ui.drawerMode === "highlights") {
      openHighlightsDrawer();
    }
  }

  function renderAll() {
    renderBackgroundViews();
  }

  /* ---------- Event Wiring ---------- */
  function closeToolsMenu() {
    const dd = $("tools-dropdown-menu");
    const btn = $("btn-tools-menu");
    if (dd) { dd.classList.remove("open"); dd.setAttribute("aria-hidden", "true"); }
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  /* ---------- Event Wiring & Bootstrap ---------- */
  if ($("btn-tools-menu")) {
    $("btn-tools-menu").addEventListener("click", (e) => {
      e.stopPropagation();
      closeHub();
      const dd = $("tools-dropdown-menu");
      const open = dd && !dd.classList.contains("open");
      if (dd) { dd.classList.toggle("open", open); dd.setAttribute("aria-hidden", open ? "false" : "true"); }
      $("btn-tools-menu").setAttribute("aria-expanded", open ? "true" : "false");
    });
  }
  document.addEventListener("click", (e) => {
    if (e.target && e.target.closest && e.target.closest("#tools-menu-wrap")) return;
    closeToolsMenu();
  });

  if ($("btn-mode-human")) $("btn-mode-human").addEventListener("click", () => applyViewMode("human", { toast: true }));
  if ($("btn-mode-harness")) $("btn-mode-harness").addEventListener("click", () => applyViewMode("harness", { toast: true }));
  if ($("directive-modal-close")) $("directive-modal-close").addEventListener("click", closeDirectiveModal);
  if ($("btn-directive-cancel")) $("btn-directive-cancel").addEventListener("click", closeDirectiveModal);
  if ($("directive-modal-backdrop")) {
    $("directive-modal-backdrop").addEventListener("click", (e) => {
      if (e.target === $("directive-modal-backdrop")) closeDirectiveModal();
    });
  }
  if ($("directive-modal-form")) {
    $("directive-modal-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (directiveModalEpoch !== ui.projectEpoch || directiveModalSlug !== ui.activeProjectSlug) {
        closeDirectiveModal();
        showToast(L("项目已切换，原批示弹窗已取消", "Project changed; cancelled stale directive dialog"));
        return;
      }
      const fd = new FormData($("directive-modal-form"));
      const text = String(fd.get("text") || "").trim();
      if (!text) return;
      const res = await submitDirective({
        kind: String(fd.get("kind") || "note"),
        target_kind: String(fd.get("target_kind") || "project"),
        target_id: String(fd.get("target_id") || ""),
        text,
      });
      if (res && res.ok) closeDirectiveModal();
    });
  }

  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  $("btn-sessions").addEventListener("click", () => openSessionsDrawer());
  if ($("btn-sessions-menu")) $("btn-sessions-menu").addEventListener("click", () => { closeToolsMenu(); openSessionsDrawer(); });
  if ($("btn-memory")) $("btn-memory").addEventListener("click", () => { closeToolsMenu(); openMemoryDrawer(); });
  if ($("btn-top-new-branch")) {
    $("btn-top-new-branch").addEventListener("click", () => {
      if (LT.isReadOnlyUi()) return;
      const branches = getBranches();
      openBranchFormDrawer({ mode: "create", defaultParentId: branches.length ? branches[0].id : null });
    });
  }
  $("btn-refresh").addEventListener("click", triggerRefresh);
  $("btn-copy-brief").addEventListener("click", () => { closeToolsMenu(); openBriefModal(true); });
  if ($("btn-glossary")) {
    $("btn-glossary").addEventListener("click", () => { closeToolsMenu(); openGlossaryModal(true); });
  }
  if ($("btn-highlights")) {
    $("btn-highlights").addEventListener("click", () => { closeToolsMenu(); openHighlightsDrawer(); });
  }
  if ($("brief-modal-close")) $("brief-modal-close").addEventListener("click", () => openBriefModal(false));
  if ($("btn-brief-modal-done")) $("btn-brief-modal-done").addEventListener("click", () => openBriefModal(false));
  if ($("btn-brief-modal-copy")) {
    $("btn-brief-modal-copy").addEventListener("click", async () => {
      await copyResearchBrief();
    });
  }
  if ($("brief-modal-backdrop")) {
    $("brief-modal-backdrop").addEventListener("click", (e) => {
      if (e.target === $("brief-modal-backdrop")) openBriefModal(false);
    });
  }
  if ($("glossary-modal-close")) $("glossary-modal-close").addEventListener("click", () => openGlossaryModal(false));
  if ($("glossary-modal-backdrop")) {
    $("glossary-modal-backdrop").addEventListener("click", (e) => {
      if (e.target === $("glossary-modal-backdrop")) openGlossaryModal(false);
    });
  }
  if ($("glossary-search-input")) {
    $("glossary-search-input").addEventListener("input", (e) => {
      ui.glossaryQuery = e.target.value;
      renderGlossaryModalBody();
    });
  }
  // Persistent IME-safe branch search input wiring (mounted once in index.html!)
  const persistentSearch = $("branch-search-input");
  if (persistentSearch) {
    persistentSearch.addEventListener("compositionstart", () => { ui.imeComposing = true; });
    persistentSearch.addEventListener("compositionend", (e) => {
      ui.imeComposing = false;
      ui.searchQuery = e.target.value;
      renderTreeTab();
    });
    persistentSearch.addEventListener("input", (e) => {
      if (ui.imeComposing) return;
      ui.searchQuery = e.target.value;
      renderTreeTab();
    });
  }
  if ($("btn-search-clear")) {
    $("btn-search-clear").addEventListener("click", () => {
      ui.searchQuery = "";
      if (persistentSearch) { persistentSearch.value = ""; persistentSearch.focus(); }
      renderTreeTab();
    });
  }

  $("btn-export").addEventListener("click", () => {
    closeToolsMenu();
    if (!ui.staticMode) window.location.href = LT.apiUrl("/api/export");
  });

  if ($("btn-scatter-yscale")) {
    $("btn-scatter-yscale").addEventListener("click", () => {
      const currentlyAuto = ui.scatterYAuto === null ? Boolean(LT.hasActiveScatterPins?.()) : Boolean(ui.scatterYAuto);
      ui.scatterYAuto = !currentlyAuto;
      renderCompareControls();
      renderScatter();
    });
  }
  $("btn-scatter-grave").addEventListener("click", () => {
    ui.scatterShowGrave = !ui.scatterShowGrave;
    renderScatter();
    renderScorecard();
  });
  if ($("btn-sc-group-seeds")) {
    $("btn-sc-group-seeds").addEventListener("click", () => {
      ui.scGroupSeeds = !ui.scGroupSeeds;
      renderCompareControls();
      renderScorecard();
    });
  }

  if ($("btn-auto-sync")) {
    $("btn-auto-sync").addEventListener("click", () => {
      closeToolsMenu();
      ui.autoSync = !ui.autoSync;
      try { localStorage.setItem("labtree_auto_sync", ui.autoSync ? "on" : "off"); } catch {}
      updateAutoSyncLabel();
      showToast(ui.autoSync
        ? L("⚡ 已开启自动同步（每 5 秒 + 切回前台自动刷新）", "⚡ Auto-Sync enabled (every 5s + on tab focus)")
        : L("已暂停自动同步（可手动点击刷新）", "Auto-Sync paused (use manual Sync button)"));
      if (ui.autoSync) checkForExternalUpdates({ reason: "toggle", force: true });
    });
  }
  if ($("btn-lang")) {
    $("btn-lang").addEventListener("click", () => {
      closeToolsMenu();
      applyLang(ui.lang === "en" ? "zh" : "en");
      refreshOpenUiForLang();
      showToast(ui.lang === "en" ? "Switched UI to English" : "已切换为中文界面");
    });
  }
  $("btn-theme").addEventListener("click", () => {
    closeToolsMenu();
    applyTheme(ui.theme === "dark" ? "light" : "dark");
    showToast(ui.theme === "light" ? L("已切换为浅色论文主题", "Switched to Light Paper theme") : L("已切换为深色研究主题", "Switched to Dark Research theme"));
  });
  $("btn-shortcuts").addEventListener("click", () => {
    closeToolsMenu();
    const bd = $("kbd-modal-backdrop");
    openShortcutsModal(!(bd && bd.classList.contains("open")));
  });
  $("kbd-modal-close").addEventListener("click", () => openShortcutsModal(false));
  $("kbd-modal-backdrop").addEventListener("click", (e) => {
    if (e.target === $("kbd-modal-backdrop")) openShortcutsModal(false);
  });

  $("drawer-close").addEventListener("click", closeDrawer);
  $("drawer-backdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    const tag = (document.activeElement && document.activeElement.tagName) || "";
    const inField = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
    if (e.key === "Escape") {
      if (ui.scatterPickerOpen) { LT.closeScatterPicker(); $("btn-scatter-picker").focus(); return; }
      if ($("scatter-tooltip").classList.contains("show")) { LT.dismissScatterTip(); return; }
      if (ui.hubMenuOpen) { closeHub(); $("btn-hub-switcher")?.focus(); return; }
      closeToolsMenu();
      if ($("directive-modal-backdrop") && $("directive-modal-backdrop").classList.contains("open")) {
        closeDirectiveModal();
      } else if ($("hl-mark-pop") && $("hl-mark-pop").classList.contains("show")) {
        hideMarkPop();
      } else if ($("brief-modal-backdrop") && $("brief-modal-backdrop").classList.contains("open")) {
        openBriefModal(false);
      } else if ($("glossary-modal-backdrop") && $("glossary-modal-backdrop").classList.contains("open")) {
        openGlossaryModal(false);
      } else if ($("kbd-modal-backdrop") && $("kbd-modal-backdrop").classList.contains("open")) {
        openShortcutsModal(false);
      } else if (ui.drawerMode) {
        closeDrawer();
      } else if (ui.searchQuery) {
        ui.searchQuery = "";
        if (persistentSearch) persistentSearch.value = "";
        renderTreeTab();
      }
      return;
    }
    if (!ui.payload || inField || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "/") {
      e.preventDefault();
      if (ui.activeTab !== "tree") switchTab("tree");
      const inp = $("branch-search-input");
      if (inp) inp.focus();
    } else if (e.key === "?") {
      e.preventDefault();
      const bd = $("kbd-modal-backdrop");
      openShortcutsModal(!(bd && bd.classList.contains("open")));
    } else if ((e.key === "g" || e.key === "G") && getGlossary().length > 0) {
      e.preventDefault();
      const bd = $("glossary-modal-backdrop");
      openGlossaryModal(!(bd && bd.classList.contains("open")));
    } else if (e.key === "v" || e.key === "V") {
      e.preventDefault();
      applyViewMode(LT.isHumanMode() ? "harness" : "human", { toast: true });
    } else if (e.key === "h" || e.key === "H") {
      if (LT.isHumanMode()) return;
      e.preventDefault();
      if (ui.drawerMode === "highlights") closeDrawer();
      else openHighlightsDrawer();
    } else if (e.key === "m" || e.key === "M") {
      if (LT.isHumanMode()) return;
      e.preventDefault();
      if (ui.drawerMode === "memory") closeDrawer();
      else openMemoryDrawer();
    } else if (e.key === "0") {
      if (ui.activeTab === "tree") setTreeZoom(1);
    } else if (e.key === "1") {
      switchTab("tree");
    } else if (e.key === "2") {
      switchTab("compare");
    } else if (e.key === "3") {
      if (LT.isHarnessMode()) switchTab("ops");
    } else if (e.key === "4") {
      if (hasOverview()) switchTab("overview");
    } else if (e.key === "t" || e.key === "T") {
      applyTheme(ui.theme === "dark" ? "light" : "dark");
    } else if ((e.key === "l" || e.key === "L") && !getMeta().hide_lang_toggle) {
      applyLang(ui.lang === "en" ? "zh" : "en");
      refreshOpenUiForLang();
    } else if (e.key === "d" || e.key === "D") {
      if (LT.isHumanMode()) return;
      e.preventDefault();
      ui.diagOpen = !isDiagPanelOpen();
      if (ui.activeTab !== "tree") switchTab("tree");
      else renderTreeTab();
    } else if (e.key === "c" || e.key === "C") {
      if (LT.isHumanMode()) return;
      openBriefModal(true);
    } else if (e.key === "r" || e.key === "R") {
      triggerRefresh();
    } else if ((e.key === "n" || e.key === "N") && LT.isHarnessMode() && LT.canEditUi()) {
      e.preventDefault();
      const branches = getBranches();
      openBranchFormDrawer({ mode: "create", defaultParentId: branches.length ? branches[0].id : null });
    } else if (e.key === "=" || e.key === "+") {
      if (ui.activeTab === "tree") setTreeZoom(ui.zoom + 0.1);
    } else if (e.key === "-") {
      if (ui.activeTab === "tree") setTreeZoom(ui.zoom - 0.1);
    }
  });

  initOverlayListeners();

  const AUTO_POLL_MS = 5000;
  setInterval(() => {
    checkForExternalUpdates({ reason: "poll" });
  }, AUTO_POLL_MS);

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      checkForExternalUpdates({ reason: "visibility", force: true });
    }
  });
  window.addEventListener("focus", () => {
    checkForExternalUpdates({ reason: "focus" });
  });

  setInterval(() => {
    if (ui.payload && !ui.staticMode) {
      renderHeader();
      document.querySelectorAll("[data-live-ts]").forEach((el) => {
        if (el.dataset.liveTs) el.textContent = fmtVerifiedTime(el.dataset.liveTs);
      });
    }
  }, 30000);

  Object.assign(LT, {
    syncViewModeUi, applyViewMode, submitDirective, resolveDirectiveById, openDirectiveModal, closeDirectiveModal,
    syncReadOnlyBodyClass, toggleEditMode, switchProject,
    switchTab,
    renderHeader,
    initDefaultTabFromPayload,
    recordPayloadVersion,
    isUserActivelyEditing,
    syncLatestState,
    checkForExternalUpdates,
    loadState,
    triggerRefresh,
    postJson,
    renderBackgroundViews,
    renderAll,
    closeToolsMenu,
  });

  document.querySelectorAll("[data-ico]").forEach(slot => {
    slot.innerHTML = LT.ico(slot.dataset.ico);
  });
  // Tool drawers replace their heading when an asynchronous request completes.
  // Watch only the heading's direct children, never the drawer or run content.
  const toolIcons = { sessions: "users", memory: "brain", highlights: "star" };
  const heading = $("drawer-title-row");
  new MutationObserver(() => {
    const icon = toolIcons[ui.drawerMode];
    const title = heading.firstElementChild;
    if (!icon || !title || title.querySelector("svg")) return;
    title.innerHTML = LT.ico(icon) + " " + esc(headerLabel(title.textContent, ""));
  }).observe(heading, { childList: true });
  LT.initViewModeFromUrlAndStorage();
  syncViewModeUi();
  LT.initEditModeFromUrlAndStorage();
  $("btn-toggle-edit-mode").addEventListener("click", toggleEditMode);
  const topbar = document.querySelector(".topbar");
  new ResizeObserver(() => {
    document.body.style.setProperty("--header-height", topbar.offsetHeight + "px");
  }).observe(topbar);
  initTheme();
  initAutoSync();
  try {
    const savedLang = localStorage.getItem("labtree_lang");
    const preLang = (savedLang === "en" || savedLang === "zh")
      ? savedLang
      : ((navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en");
    if (preLang === "zh") applyLang("zh", false);
  } catch {}
  loadState();
})(window.LT);
