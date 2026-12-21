/* LabTree Web UI Module: js/i18n.js */
((LT) => {
  "use strict";

  const { $, BRANCH_STATUS_META, NODE_STATUS_META, copyText, esc, getBranches, getMeta, getNodes, getNorthStar, getRev, getStory, ui } = LT;

  function isEn() {
    return ui.lang === "en";
  }

  function L(zh, en) {
    return ui.lang === "en" ? en : zh;
  }

  function nodeStatusLabel(status) {
    const enMap = {
      running: "Running",
      queued: "Queued",
      completed: "Done",
      done: "Done",
      paused: "Paused",
      planned: "Planned",
      blocked: "Blocked",
      failed: "Failed",
      stopped: "Stopped",
      withdrawn: "Withdrawn",
      invalidated: "Invalidated",
    };
    if (isEn()) return enMap[status] || status || "Unknown";
    return (NODE_STATUS_META[status] && NODE_STATUS_META[status].label) || status || "未知";
  }

  function branchStatusLabel(status) {
    const enMap = {
      running: "🔥 Running",
      completed: "✅ Done",
      done: "✅ Done",
      paused: "⏸️ Paused",
      planned: "📋 Planned",
      failed: "❌ Failed",
      stopped: "⏹️ Stopped",
      withdrawn: "↩️ Withdrawn",
      abandoned: "🚫 Abandoned",
      invalidated: "🪦 Invalidated",
    };
    if (isEn()) return enMap[status] || enMap.planned;
    return (BRANCH_STATUS_META[status] && BRANCH_STATUS_META[status].label) || BRANCH_STATUS_META.planned.label;
  }

  function initLangFromPayload() {
    if (ui.langExplicit) return;
    let saved = null;
    try { saved = localStorage.getItem("labtree_lang"); } catch {}
    const metaLang = getMeta().ui_lang;
    const chosen = (saved === "en" || saved === "zh") ? saved : (metaLang === "en" ? "en" : "zh");
    applyLang(chosen, false);
  }

  function renderShortcutsGrid() {
    const grid = $("kbd-modal-grid");
    if (!grid) return;
    const human = LT.isHumanMode && LT.isHumanMode();
    const rows = [
      [L("切换人类决策视图 / Harness 完整视图", "Toggle Human Decision / Harness View"), `<kbd class="kbd-key">v</kbd>`],
      [L("搜索分支 / 依据 / 节点", "Search branches / nodes"), `<kbd class="kbd-key">/</kbd>`],
      human
        ? [L("切换主视图（1 树 · 2 对比 · 4 总览）", "Switch tabs (1 Tree · 2 Compare · 4 Overview)"), `<kbd class="kbd-key">1</kbd> <kbd class="kbd-key">2</kbd> <kbd class="kbd-key">4</kbd>`]
        : [L("切换主视图（1 树 · 2 对比 · 3 集群 · 4 总览）", "Switch tabs (1 Tree · 2 Compare · 3 Ops · 4 Overview)"), `<kbd class="kbd-key">1</kbd> <kbd class="kbd-key">2</kbd> <kbd class="kbd-key">3</kbd> <kbd class="kbd-key">4</kbd>`],
      ...(!human ? [
        [L("打开记忆与体检（Beliefs / Recall / Reflect）", "Open Memory & Reflect (Beliefs / Recall / Reflect)"), `<kbd class="kbd-key">m</kbd>`],
        [L("展开 / 收起探索诊断面板（覆盖 / 预检 / 清理）", "Toggle Diagnostics panel (Coverage / Pre-flight / Hygiene)"), `<kbd class="kbd-key">d</kbd>`],
        ...(LT.canEditUi() ? [[L("新建实验分支", "New experiment branch"), `<kbd class="kbd-key">n</kbd>`]] : []),
        [L("打开一页研究交接简报（预览与复制）", "Open Research Brief modal"), `<kbd class="kbd-key">c</kbd>`],
        [L("打开重点收藏汇总", "Open Starred Focus drawer"), `<kbd class="kbd-key">h</kbd>`],
      ] : []),
      [L("打开项目术语词典", "Open Project Glossary"), `<kbd class="kbd-key">g</kbd>`],
      [L("刷新远端 / 本地实测状态", "Sync live run status"), `<kbd class="kbd-key">r</kbd>`],
      [L("切换深色 / 浅色主题", "Toggle Dark / Light theme"), `<kbd class="kbd-key">t</kbd>`],
      [L("切换中 / 英文界面", "Switch EN / ZH language"), `<kbd class="kbd-key">l</kbd>`],
      [L("画布缩放 / 重置 100%（支持 ⌘/Ctrl+滚轮、拖拽平移）", "Canvas zoom / reset 100% (Cmd/Ctrl+wheel, drag to pan)"), `<kbd class="kbd-key">-</kbd> <kbd class="kbd-key">+</kbd> <kbd class="kbd-key">0</kbd>`],
      [L("关闭抽屉或弹窗 / 清空搜索", "Close drawer/modal or clear search"), `<kbd class="kbd-key">Esc</kbd>`],
      [L("打开 / 关闭快捷键说明", "Toggle this shortcuts help"), `<kbd class="kbd-key">?</kbd>`],
    ];
    grid.innerHTML = rows.map(([lbl, keys]) => `<div class="kbd-row"><span>${esc(lbl)}</span><span>${keys}</span></div>`).join("");
  }

  function applyLang(lang, persist = true) {
    ui.lang = lang === "en" ? "en" : "zh";
    LT.syncReadOnlyBodyClass();
    if (persist) {
      ui.langExplicit = true;
      try { localStorage.setItem("labtree_lang", ui.lang); } catch {}
    }
    document.documentElement.lang = ui.lang === "en" ? "en" : "zh-CN";
    const langLbl = $("btn-lang-label");
    if (langLbl) langLbl.textContent = ui.lang === "en" ? "🌐 Switch to Chinese" : "🌐 Switch to English";
    const themeLbl = $("btn-theme-label");
    if (themeLbl) {
      themeLbl.textContent = ui.theme === "light"
        ? L("🌙 深色研究主题", "🌙 Dark Research Theme")
        : L("☀️ 浅色论文主题", "☀️ Light Paper Theme");
    }
    const topNew = $("btn-top-new-branch");
    if (topNew) topNew.textContent = L("+ 新建", "+ New");
    const memBtn = $("btn-memory");
    if (memBtn) {
      const sp = memBtn.querySelector(".tools-item-label");
      if (sp) sp.textContent = L("🧠 记忆与体检", "🧠 Memory & Reflect");
    }
    const copyBtn = $("btn-copy-brief");
    if (copyBtn) {
      const sp = copyBtn.querySelector(".tools-item-label");
      if (sp) sp.textContent = L("📋 研究交接简报", "📋 Research Brief");
    }
    const glossBtn = $("btn-glossary");
    if (glossBtn) {
      const sp = glossBtn.querySelector(".tools-item-label");
      if (sp) sp.textContent = L("📖 术语词典", "📖 Glossary");
    }
    const sessMenuBtn = $("btn-sessions-menu");
    if (sessMenuBtn) {
      const sp = sessMenuBtn.querySelector(".tools-item-label");
      if (sp) sp.textContent = L("👥 会话认领与交接", "👥 Sessions & Handoffs");
    }
    const expBtn = $("btn-export");
    if (expBtn) {
      const sp = expBtn.querySelector(".tools-item-label");
      if (sp) sp.textContent = L("⬇️ 导出离线 HTML", "⬇️ Export Offline HTML");
    }
    updateAutoSyncLabel();
    const kbdBtn = $("btn-shortcuts");
    if (kbdBtn) {
      const sp = kbdBtn.querySelector(".tools-item-label");
      if (sp) sp.textContent = L("⌨️ 键盘快捷键", "⌨️ Keyboard Shortcuts");
    }
    const kbdTitle = $("kbd-modal-title");
    if (kbdTitle) kbdTitle.textContent = L("⌨️ 键盘快捷键", "⌨️ Keyboard Shortcuts");
    renderShortcutsGrid();
    const bTitle = $("brief-modal-title");
    if (bTitle) bTitle.textContent = L("📋 一页研究交接简报", "📋 One-Page Research Brief");
    const bHint = $("brief-modal-hint");
    if (bHint) bHint.textContent = L("可直接粘贴给新接手研究者、评审同事或下一轮 Agent 会话，同步主问题、基线、分支、关键信念与墓地红线。", "Paste directly into a coding agent session, review thread, or collaborator handoff to sync P0 goals, branches, beliefs, and Graveyard warnings.");
    const bCopy = $("btn-brief-modal-copy");
    if (bCopy) bCopy.textContent = L("📋 一键复制到剪贴板", "📋 Copy to Clipboard");
    const bDone = $("btn-brief-modal-done");
    if (bDone) bDone.textContent = L("关闭", "Close");
    const gTitle = $("glossary-modal-title");
    if (gTitle) gTitle.textContent = L("📖 项目术语与代号词典", "📖 Project Glossary & Terms");
    const gSearch = $("glossary-search-input");
    if (gSearch) gSearch.placeholder = L("搜索术语、代号或缩写...", "Search terms, aliases, or definitions...");
    const bSearch = $("branch-search-input");
    if (bSearch) bSearch.placeholder = L("搜索分支 / 依据 / 节点", "Search branches / nodes");

    $("btn-scatter-pareto-only").textContent = L("⚡ 仅帕累托前沿", "⚡ Pareto Only");
    $("btn-scatter-reset").textContent = L("↺ 重置", "↺ Reset");
    const search = $("scatter-picker-search");
    search.placeholder = L("搜索编号、名称或口径", "Search ID, name or cohort");
    search.setAttribute("aria-label", search.placeholder);
    document.querySelector('[data-picker-act="all"]').textContent = L("全选", "Select All");
    document.querySelector('[data-picker-act="frontier"]').textContent = L("只选前沿", "Frontier Only");
    document.querySelector('[data-picker-act="clear"]').textContent = L("清空自选", "Clear");
    const scTitle = $("scatter-title");
    if (scTitle) scTitle.textContent = L("帕累托权衡散点", "Pareto Trade-Off Scatter");
    const scHint = $("scatter-hint");
    if (scHint) scHint.textContent = L("帕累托权衡 · 点击点位下钻", "Pareto trade-off · click any point to inspect");
    const grBtn = $("btn-scatter-grave");
    if (grBtn) grBtn.textContent = L("含已作废", "Show Graveyard");
    const cardTitle = $("scorecard-title");
    if (cardTitle) cardTitle.textContent = L("视觉记分卡", "Visual Scorecard");
    const cardHint = $("scorecard-hint");
    if (cardHint) cardHint.textContent = L("勾选 2 行做 Diff · 点击行下钻详情", "Check 2 runs to diff · click row to inspect");
    if (ui.payload) LT.renderAll();
  }

  function updateAutoSyncLabel() {
    const btn = $("btn-auto-sync");
    if (btn) btn.style.display = ui.staticMode ? "none" : "flex";
    const lbl = $("btn-auto-sync-label");
    if (lbl) {
      lbl.textContent = ui.autoSync
        ? L("⚡ 自动同步：开（5s / 切回前台）", "⚡ Auto-Sync: ON (5s / Focus)")
        : L("⚡ 自动同步：关", "⚡ Auto-Sync: OFF");
    }
  }

  function initAutoSync() {
    let saved = null;
    try { saved = localStorage.getItem("labtree_auto_sync"); } catch {}
    ui.autoSync = !(saved === "off" || saved === "0" || saved === "false");
    updateAutoSyncLabel();
  }

  function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem("labtree_theme"); } catch {}
    applyTheme(saved === "light" ? "light" : "dark", false);
  }

  function applyTheme(theme, persist = true) {
    ui.theme = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", ui.theme);
    const lbl = $("btn-theme-label");
    if (lbl) {
      lbl.textContent = ui.theme === "light"
        ? L("🌙 深色研究主题", "🌙 Dark Research Theme")
        : L("☀️ 浅色论文主题", "☀️ Light Paper Theme");
    }
    if (persist) {
      try { localStorage.setItem("labtree_theme", ui.theme); } catch {}
    }
    if (ui.payload && ui.activeTab === "compare") LT.renderScatter();
  }

  function openShortcutsModal(open) {
    const el = $("kbd-modal-backdrop");
    if (!el) return;
    if (open) renderShortcutsGrid();
    el.classList.toggle("open", Boolean(open));
    el.setAttribute("aria-hidden", open ? "false" : "true");
  }

  let _cachedBriefText = "";
  LT.resetBriefCache = () => { _cachedBriefText = ""; };

  async function fetchResearchBrief(maxChars = 2400) {
    const epoch = ui.projectEpoch;
    if (!ui.staticMode) {
      try {
        const resp = await fetch(LT.apiUrl(`/api/brief?max_chars=${encodeURIComponent(maxChars)}`), { cache: "no-store" });
        if (resp.ok) {
          const data = await resp.json();
          if (epoch !== ui.projectEpoch) return "";
          if (data && typeof data.brief === "string") {
            _cachedBriefText = data.brief;
            return data.brief;
          }
        }
      } catch {}
    }
    if (epoch !== ui.projectEpoch) return "";
    if (ui.payload && typeof ui.payload.brief_text === "string" && ui.payload.brief_text.trim()) {
      _cachedBriefText = ui.payload.brief_text;
      return ui.payload.brief_text;
    }
    const st = (ui.payload && ui.payload.state) || {};
    const ns = getNorthStar();
    const lines = [
      `[${st.project || getMeta().project}] rev=${getRev()}`,
      `P0: ${ns.p0_question || (getStory().hero_question) || "-"}`,
    ];
    for (const b of getBranches().slice(0, 8)) {
      lines.push(`- ${b.id} [${LT.normBranchStatus(b.status)}/${b.priority || "normal"}] ${b.title}`);
    }
    const graves = getNodes().filter(LT.isGraveNode);
    if (graves.length) {
      lines.push(`Graveyard (DO NOT cite as valid): ${graves.slice(0, 6).map((n) => n.id).join(", ")}`);
    }
    _cachedBriefText = lines.join("\n");
    return _cachedBriefText;
  }

  async function openBriefModal(open) {
    const el = $("brief-modal-backdrop");
    if (!el) return;
    el.classList.toggle("open", Boolean(open));
    el.setAttribute("aria-hidden", open ? "false" : "true");
    if (open) {
      const pre = $("brief-preview-text");
      const badge = $("brief-meta-badge");
      if (pre) pre.textContent = L("正在生成简报...", "Loading brief...");
      const text = await fetchResearchBrief(2400);
      if (!text) return;
      if (pre) pre.textContent = text;
      if (badge) {
        const estTok = Math.max(1, Math.round(text.length / 3.2));
        badge.textContent = `${text.length} chars · ~${estTok} tok`;
      }
    }
  }

  async function copyResearchBrief() {
    const text = _cachedBriefText || await fetchResearchBrief(2400);
    if (!text) return;
    await copyText(
      text,
      L("📋 已复制研究简报（≤500 token，可直接粘贴给 Agent / 团队）", "📋 Copied research brief to clipboard")
    );
  }

  Object.assign(LT, {
    isEn,
    L,
    nodeStatusLabel,
    branchStatusLabel,
    initLangFromPayload,
    renderShortcutsGrid,
    applyLang,
    updateAutoSyncLabel,
    initAutoSync,
    initTheme,
    applyTheme,
    openShortcutsModal,
    fetchResearchBrief,
    openBriefModal,
    copyResearchBrief,
  });
})(window.LT);
