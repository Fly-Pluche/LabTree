(() => {
  "use strict";

  const DEFAULT_META = {
    project: "project",
    title: "Experiment Cockpit",
    remote_label: "Live Sync",
    refresh_button_label: "Refresh Live",
    tab_labels: {
      overview: "🧭 Onboarding",
      tree: "🌳 Branch Tree",
      compare: "📊 Compare",
      ops: "🖥️ Ops & Graveyard",
    },
    primary_metric: {
      kind: "ratio",
      numerator_key: "passed",
      denominator_key: "total",
      completed_key: "completed",
      format: "percent",
      label: "Pass Rate",
      unit: "",
      higher_is_better: true,
    },
    secondary_metrics: [],
    small_sample_threshold: 0,
    small_sample_label: "Small n",
    baseline_label: "Baseline",
    matrix_default_corner: "Row\\Col",
  };

  const NODE_STATUS_META = {
    running:     { label: "运行中", pill: "pill-running",     dot: "dot-running",     color: "#38bdf8" },
    queued:      { label: "排队中", pill: "pill-queued",      dot: "dot-queued",      color: "#f59e0b" },
    completed:   { label: "已完成", pill: "pill-done",        dot: "dot-done",        color: "#34d399" },
    done:        { label: "已完成", pill: "pill-done",        dot: "dot-done",        color: "#34d399" },
    paused:      { label: "已暂停", pill: "pill-paused",      dot: "dot-paused",      color: "#94a3b8" },
    planned:     { label: "计划中", pill: "pill-planned",     dot: "dot-planned",     color: "#818cf8" },
    blocked:     { label: "已阻断", pill: "pill-blocked",     dot: "dot-blocked",     color: "#fb7185" },
    failed:      { label: "失败",   pill: "pill-failed",      dot: "dot-failed",      color: "#fb7185" },
    stopped:     { label: "已收官", pill: "pill-paused",      dot: "dot-stopped",     color: "#94a3b8" },
    invalidated: { label: "已作废", pill: "pill-invalidated", dot: "dot-invalidated", color: "#fb7185" },
  };

  const BRANCH_STATUS_META = {
    running:   { label: "🔥 进行中", pill: "pill-running",   dot: "dot-running" },
    completed: { label: "✅ 已完赛", pill: "pill-done",      dot: "dot-done" },
    done:      { label: "✅ 已完赛", pill: "pill-done",      dot: "dot-done" },
    paused:    { label: "⏸️ 已暂停", pill: "pill-paused",    dot: "dot-paused" },
    planned:   { label: "📋 未进行", pill: "pill-planned",   dot: "dot-planned" },
    failed:    { label: "❌ 已失败", pill: "pill-failed",    dot: "dot-failed" },
    abandoned: { label: "🚫 已放弃", pill: "pill-abandoned", dot: "dot-abandoned" },
  };

  const ui = {
    payload: null,
    staticMode: false,
    theme: "dark", // "dark" | "light"
    lang: "zh", // "zh" | "en"
    langExplicit: false,
    tabInitialized: false,
    activeTab: "tree", // "overview" | "tree" | "compare" | "ops"
    cardDensity: null, // null (auto) | "bird" | "compact" | "detailed"
    compareOrder: "tables", // "tables" | "charts"
    ovAllExpanded: false,
    charterCollapsed: false,
    charterShowAll: false,
    diagOpen: false, // Default collapsed to keep first screen clean; toggle via button or 'd'
    diagTab: "axes", // "axes" | "purpose" | "step" | "momentum" | "decay"
    purposeFilter: "all", // "all" | "axis" | "open"
    axisFilter: null,
    decayShowAll: false,
    glossaryQuery: "",
    glossaryScope: "all",
    glossaryCategory: "all",
    hlFilterColor: "all",
    hlFilterTab: "all",
    branchFilter: "all", // "all" | "highlighted" | "p0" | "running" | "pending" | "completed" | "negative"
    searchQuery: "",
    imeComposing: false,
    zoom: 1,
    collapsedBranches: new Set(),
    expandedDetails: new Set(),
    expandedTables: new Set(),
    compareCohort: "all",
    scatterX: null,
    scatterYAuto: false,
    scatterShowGrave: false,
    scFilter: "valid", // "valid" | "small" | "all"
    scSort: "primary",
    scGroupSeeds: false,
    expandedSeedGroups: new Set(),
    diffIds: [],
    memoryTab: "beliefs", // "beliefs" | "recall" | "reflect"
    memoryQuery: "",
    selectedNodeId: null,
    selectedBranchId: null,
    drawerMode: null, // "node" | "branch" | "ghost" | "branch_form" | "branch_delete" | "sessions" | "memory" | "highlights"
    dismissedError: null,
    refreshing: false,
    autoSync: true,
    lastVersionToken: null,
    pendingExternalSync: false,
    pendingExternalRev: null,
    syncChecking: false,
    lastSyncCheckAt: 0,
  };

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
      abandoned: "🚫 Abandoned",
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
    const rows = [
      [L("搜索分支 / 依据 / 节点", "Search branches / nodes"), `<kbd class="kbd-key">/</kbd>`],
      [L("切换主视图（1 树 · 2 对比 · 3 集群 · 4 总览）", "Switch tabs (1 Tree · 2 Compare · 3 Ops · 4 Overview)"), `<kbd class="kbd-key">1</kbd> <kbd class="kbd-key">2</kbd> <kbd class="kbd-key">3</kbd> <kbd class="kbd-key">4</kbd>`],
      [L("打开记忆与体检（Beliefs / Recall / Reflect）", "Open Memory & Reflect (Beliefs / Recall / Reflect)"), `<kbd class="kbd-key">m</kbd>`],
      [L("展开 / 收起探索诊断面板（覆盖 / 预检 / 清理）", "Toggle Diagnostics panel (Coverage / Pre-flight / Hygiene)"), `<kbd class="kbd-key">d</kbd>`],
      [L("新建实验分支", "New experiment branch"), `<kbd class="kbd-key">n</kbd>`],
      [L("打开一页研究交接简报（预览与复制）", "Open Research Brief modal"), `<kbd class="kbd-key">c</kbd>`],
      [L("打开重点收藏汇总", "Open Starred Focus drawer"), `<kbd class="kbd-key">h</kbd>`],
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
    if (persist) {
      ui.langExplicit = true;
      try { localStorage.setItem("labtree_lang", ui.lang); } catch {}
    }
    document.documentElement.lang = ui.lang === "en" ? "en" : "zh-CN";
    const langLbl = $("btn-lang-label");
    if (langLbl) langLbl.textContent = ui.lang === "en" ? "🌐 切换中文" : "🌐 Switch to English";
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

    const scTitle = $("scatter-title");
    if (scTitle) scTitle.textContent = L("帕累托权衡散点", "Pareto Trade-Off Scatter");
    const scHint = $("scatter-hint");
    if (scHint) scHint.textContent = L("越优越显著 · 点击点位下钻", "Better is top-left · click any point to inspect");
    const grBtn = $("btn-scatter-grave");
    if (grBtn) grBtn.textContent = L("含已作废", "Show Graveyard");
    const cardTitle = $("scorecard-title");
    if (cardTitle) cardTitle.textContent = L("视觉记分卡", "Visual Scorecard");
    const cardHint = $("scorecard-hint");
    if (cardHint) cardHint.textContent = L("勾选 2 行做 Diff · 点击行下钻详情", "Check 2 runs to diff · click row to inspect");
    if (ui.payload) renderAll();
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
    if (ui.payload && ui.activeTab === "compare") renderScatter();
  }

  function openShortcutsModal(open) {
    const el = $("kbd-modal-backdrop");
    if (!el) return;
    if (open) renderShortcutsGrid();
    el.classList.toggle("open", Boolean(open));
    el.setAttribute("aria-hidden", open ? "false" : "true");
  }

  let _cachedBriefText = "";

  async function fetchResearchBrief(maxChars = 2400) {
    if (!ui.staticMode) {
      try {
        const resp = await fetch(`/api/brief?max_chars=${encodeURIComponent(maxChars)}`, { cache: "no-store" });
        if (resp.ok) {
          const data = await resp.json();
          if (data && typeof data.brief === "string") {
            _cachedBriefText = data.brief;
            return data.brief;
          }
        }
      } catch {}
    }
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
      lines.push(`- ${b.id} [${normBranchStatus(b.status)}/${b.priority || "normal"}] ${b.title}`);
    }
    const graves = getNodes().filter(isGraveNode);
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
      if (pre) pre.textContent = text;
      if (badge) {
        const estTok = Math.max(1, Math.round(text.length / 3.2));
        badge.textContent = `${text.length} chars · ~${estTok} tok`;
      }
    }
  }

  function _glossTextUnits(str) {
    let w = 0;
    for (const ch of String(str || "")) {
      const code = ch.charCodeAt(0);
      if (code > 127) w += 1.04;
      else if (/[MW@#%&]/.test(ch)) w += 0.78;
      else if (/[A-Z]/.test(ch)) w += 0.66;
      else if (/[il1.,:;|! ]/.test(ch)) w += 0.36;
      else w += 0.56;
    }
    return w;
  }

  function _glossSvgWrap(text, maxUnits, maxLines = 3) {
    const s = String(text || "").trim();
    if (!s) return [];
    const lim = Math.max(4, maxUnits);
    const rawTokens = s.match(/[A-Za-z0-9_$%.:=+\-/()]+|\s+|[^\sA-Za-z0-9_$%.:=+\-/()]/g) || [s];
    const tokens = [];
    for (const tok of rawTokens) {
      if (_glossTextUnits(tok) <= lim || tok.length <= 2) {
        tokens.push(tok);
      } else {
        let piece = "";
        let pw = 0;
        for (const ch of tok) {
          const cw = _glossTextUnits(ch);
          if (piece && pw + cw > lim) {
            tokens.push(piece);
            piece = ch;
            pw = cw;
          } else {
            piece += ch;
            pw += cw;
          }
        }
        if (piece) tokens.push(piece);
      }
    }
    const out = [];
    let cur = "";
    let weight = 0;
    for (const tok of tokens) {
      if (!cur && /^\s+$/.test(tok)) continue;
      const w = _glossTextUnits(tok);
      if (cur && weight + w > lim) {
        if (out.length < maxLines - 1) {
          out.push(cur.trimEnd());
          cur = /^\s+$/.test(tok) ? "" : tok;
          weight = /^\s+$/.test(tok) ? 0 : w;
        } else {
          let trimmed = cur.trimEnd();
          while (trimmed.length > 1 && _glossTextUnits(trimmed + "…") > lim) {
            trimmed = trimmed.slice(0, -1);
          }
          out.push(trimmed + "…");
          return out;
        }
      } else {
        cur += tok;
        weight += w;
      }
    }
    if (cur.trim()) out.push(cur.trimEnd());
    return out.slice(0, maxLines);
  }

  function renderGlossaryMiniDiagram(diag, idx) {
    if (!diag || typeof diag !== "object") return "";
    const kind = String(diag.kind || "flow").toLowerCase();
    const mkId = `gl-arr-${idx}`;
    const mkFbId = `gl-arr-fb-${idx}`;
    let W = 780;
    let H = 140;
    let svgInner = "";

    if (kind === "flow") {
      const nodes = Array.isArray(diag.nodes) ? diag.nodes : [];
      if (!nodes.length) return "";
      if (nodes.length >= 5) W = 860;
      const padX = 12;
      const gap = nodes.length >= 5 ? 20 : 24;
      const cardW = Math.floor((W - padX * 2 - gap * (nodes.length - 1)) / nodes.length);
      const innerW = Math.max(84, cardW - 20);
      const titleUnits = innerW / 12.6;
      const subUnits = innerW / 10.8;

      const pre = nodes.map((nd, i) => {
        const tLines = _glossSvgWrap(nd.title || "", titleUnits, 3);
        const sLines = _glossSvgWrap(nd.sub || "", subUnits, 3);
        const needH = 26 + 10 + tLines.length * 16 + (sLines.length ? 4 + sLines.length * 14 : 0) + 10;
        return { nd, i, tLines, sLines, needH };
      });
      const cardH = Math.max(84, ...pre.map((p) => p.needH));
      const cardY = 12;
      const fb = diag.feedback || diag.loop_back;
      const hasFb = Boolean(fb && typeof fb === "object");
      H = cardY + cardH + (hasFb ? 56 : 14);

      const cardsHtml = pre.map(({ nd, i, tLines, sLines }) => {
        const x = padX + i * (cardW + gap);
        const tc = _ovToneColors(nd.tone);
        const badgeTxt = nd.badge || nd.step || `STEP ${i + 1}`;
        const badgeFit = _glossSvgWrap(badgeTxt, (cardW - 18) / 10.6, 1)[0] || badgeTxt;
        const metricTxt = nd.metric ? (_glossSvgWrap(nd.metric, Math.max(4, (cardW - 18) / 10.4 - _glossTextUnits(badgeFit) - 1.2), 1)[0] || "") : "";
        const showMetric = Boolean(nd.metric && _glossTextUnits(badgeFit) + _glossTextUnits(nd.metric) + 1.4 <= (cardW - 18) / 10.4);
        const arrowHtml = i < nodes.length - 1
          ? `<line x1="${x + cardW + 3}" y1="${cardY + cardH / 2}" x2="${x + cardW + gap - 5}" y2="${cardY + cardH / 2}" stroke="var(--sky)" stroke-width="1.9" marker-end="url(#${mkId})" />`
          : "";
        return `
          <g>
            <rect x="${x}" y="${cardY}" width="${cardW}" height="${cardH}" rx="10" fill="var(--card)" stroke="${tc.stroke}" stroke-width="1.5" />
            <rect x="${x}" y="${cardY}" width="${cardW}" height="22" rx="10" fill="${tc.fill}" />
            <rect x="${x}" y="${cardY + 12}" width="${cardW}" height="10" fill="${tc.fill}" />
            <text x="${x + 10}" y="${cardY + 15}" fill="${tc.text}" font-size="10.2" font-weight="700" class="mono">${esc(badgeFit)}</text>
            ${showMetric ? `<text x="${x + cardW - 10}" y="${cardY + 15}" text-anchor="end" fill="${tc.text}" font-size="9.8" font-weight="650" class="mono">${esc(nd.metric)}</text>` : ""}
            ${tLines.map((ln, li) => `<text x="${x + 10}" y="${cardY + 41 + li * 16}" fill="var(--text-strong)" font-size="12.2" font-weight="700">${esc(ln)}</text>`).join("")}
            ${sLines.map((ln, li) => `<text x="${x + 10}" y="${cardY + 44 + tLines.length * 16 + li * 14}" fill="var(--text-2)" font-size="10.5">${esc(ln)}</text>`).join("")}
          </g>
          ${arrowHtml}`;
      }).join("");

      let fbHtml = "";
      if (hasFb) {
        const fromIdx = Math.max(0, Math.min(nodes.length - 1, typeof fb.from === "number" ? fb.from : (nodes.length - 1)));
        const toIdx = Math.max(0, Math.min(nodes.length - 1, typeof fb.to === "number" ? fb.to : 0));
        const fromX = padX + fromIdx * (cardW + gap) + cardW / 2;
        const toX = padX + toIdx * (cardW + gap) + cardW / 2;
        const yBot = cardY + cardH + 34;
        const midX = (fromX + toX) / 2;
        const dir = fromX >= toX ? -1 : 1;
        const lbl = String(fb.label || "").trim();
        const fbTone = _ovToneColors(fb.tone || "emerald");
        const maxPillW = W - 40;
        const lblFit = lbl ? (_glossSvgWrap(lbl, (maxPillW - 24) / 10.8, 1)[0] || lbl) : "";
        const lblW = lblFit ? Math.min(maxPillW, Math.max(120, Math.ceil(_glossTextUnits(lblFit) * 10.8 + 24))) : 0;
        const clampedMidX = lblW ? Math.max(lblW / 2 + 12, Math.min(W - lblW / 2 - 12, midX)) : midX;
        fbHtml = `
          <path d="M ${fromX} ${cardY + cardH + 2} L ${fromX} ${yBot - 10} Q ${fromX} ${yBot} ${fromX + dir * 10} ${yBot} L ${toX - dir * 10} ${yBot} Q ${toX} ${yBot} ${toX} ${yBot - 10} L ${toX} ${cardY + cardH + 7}" fill="none" stroke="${fbTone.stroke}" stroke-width="1.8" stroke-dasharray="5 4" marker-end="url(#${mkFbId})" />
          ${lblFit ? `
            <rect x="${clampedMidX - lblW / 2}" y="${yBot - 11}" width="${lblW}" height="21" rx="10.5" fill="var(--bg-elev)" stroke="${fbTone.stroke}" stroke-width="1.15" />
            <text x="${clampedMidX}" y="${yBot + 3}" text-anchor="middle" fill="${fbTone.text}" font-size="10.5" font-weight="650">${esc(lblFit)}</text>
          ` : ""}`;
      }
      svgInner = cardsHtml + fbHtml;
    } else if (kind === "compare_flow") {
      const lanes = Array.isArray(diag.lanes) ? diag.lanes : [];
      if (!lanes.length) return "";
      W = 820;
      const padX = 10;
      const railW = 136;
      const outW = 152;
      const flowStart = padX + railW + 14;
      const flowEnd = W - padX - outW - 16;
      const laneGap = 10;

      let cursorY = 10;
      const renderedLanes = lanes.map((lane, lIdx) => {
        const ltc = _ovToneColors(lane.tone || (lIdx === 0 ? "slate" : "emerald"));
        const nodes = Array.isArray(lane.nodes) ? lane.nodes : [];
        const nCount = Math.max(1, nodes.length);
        const gap = nCount >= 3 ? 16 : 20;
        const cardW = Math.floor((flowEnd - flowStart - gap * (nCount - 1)) / nCount);
        const innerW = Math.max(76, cardW - 16);
        const railInnerW = railW - 22;
        const outInnerW = outW - 16;

        const laneTitleLines = _glossSvgWrap(lane.label || "", railInnerW / 12.2, 3);
        const badgeFit = lane.badge ? (_glossSvgWrap(lane.badge, railInnerW / 10.4, 1)[0] || lane.badge) : "";
        const railNeedH = (badgeFit ? 24 : 10) + laneTitleLines.length * 15 + 12;

        const preNodes = nodes.map((nd) => {
          const tLines = _glossSvgWrap(nd.title || "", innerW / 12.0, 2);
          const sLines = _glossSvgWrap(nd.sub || "", innerW / 10.4, 3);
          const h = 14 + tLines.length * 15 + (sLines.length ? 3 + sLines.length * 13 : 0) + 10;
          return { nd, tLines, sLines, h };
        });

        const out = lane.outcome || {};
        const outLines = _glossSvgWrap(out.label || "", outInnerW / 12.2, 2);
        const outSubLines = _glossSvgWrap(out.sub || "", outInnerW / 10.4, 3);
        const outNeedH = 14 + outLines.length * 15 + (outSubLines.length ? 3 + outSubLines.length * 13 : 0) + 10;

        const cardH = Math.max(64, railNeedH, outNeedH, ...preNodes.map((p) => p.h));
        const laneH = cardH + 16;
        const y0 = cursorY;
        cursorY += laneH + laneGap;
        const cardY = y0 + 8;
        const midY = cardY + cardH / 2;

        const stepsHtml = preNodes.map(({ nd, tLines, sLines }, i) => {
          const x = flowStart + i * (cardW + gap);
          const ntc = _ovToneColors(nd.tone || lane.tone);
          const textBlockH = tLines.length * 15 + (sLines.length ? 3 + sLines.length * 13 : 0);
          const textStartY = cardY + Math.max(18, (cardH - textBlockH) / 2 + 11);
          const arr = i < nodes.length - 1
            ? `<line x1="${x + cardW + 2}" y1="${midY}" x2="${x + cardW + gap - 5}" y2="${midY}" stroke="${ltc.stroke}" stroke-width="1.6" marker-end="url(#${mkId})" />`
            : `<line x1="${x + cardW + 2}" y1="${midY}" x2="${flowEnd + 11}" y2="${midY}" stroke="${ltc.stroke}" stroke-width="1.6" marker-end="url(#${mkId})" />`;
          return `
            <rect x="${x}" y="${cardY}" width="${cardW}" height="${cardH}" rx="8" fill="var(--card)" stroke="${ntc.stroke}" stroke-width="1.35" />
            ${tLines.map((ln, li) => `<text x="${x + 8}" y="${textStartY + li * 15}" fill="var(--text-strong)" font-size="11.6" font-weight="700">${esc(ln)}</text>`).join("")}
            ${sLines.map((ln, li) => `<text x="${x + 8}" y="${textStartY + tLines.length * 15 + 3 + li * 13}" fill="var(--text-2)" font-size="10.2">${esc(ln)}</text>`).join("")}
            ${arr}`;
        }).join("");

        const otc = _ovToneColors(out.tone || lane.tone);
        const outX = flowEnd + 16;
        const outBlockH = outLines.length * 15 + (outSubLines.length ? 3 + outSubLines.length * 13 : 0);
        const outStartY = cardY + Math.max(18, (cardH - outBlockH) / 2 + 11);
        const railTitleY = badgeFit ? (cardY + 34) : (cardY + Math.max(20, (cardH - laneTitleLines.length * 15) / 2 + 12));

        return `
          <g>
            <rect x="${padX}" y="${y0}" width="${W - padX * 2}" height="${laneH}" rx="10" fill="var(--card)" fill-opacity="0.5" stroke="${ltc.stroke}" stroke-opacity="0.4" stroke-width="1.15" />
            <rect x="${padX + 8}" y="${cardY}" width="${railW - 8}" height="${cardH}" rx="8" fill="${ltc.fill}" stroke="${ltc.stroke}" stroke-width="1.35" />
            ${badgeFit ? `<text x="${padX + 16}" y="${cardY + 17}" fill="${ltc.text}" font-size="10" font-weight="700" class="mono">${esc(badgeFit)}</text>` : ""}
            ${laneTitleLines.map((ln, li) => `<text x="${padX + 16}" y="${railTitleY + li * 15}" fill="var(--text-strong)" font-size="11.8" font-weight="700">${esc(ln)}</text>`).join("")}
            ${stepsHtml}
            <rect x="${outX}" y="${cardY}" width="${outW}" height="${cardH}" rx="8" fill="${otc.fill}" stroke="${otc.stroke}" stroke-width="1.45" />
            ${outLines.map((ln, li) => `<text x="${outX + outW / 2}" y="${outStartY + li * 15}" text-anchor="middle" fill="${otc.text}" font-size="11.6" font-weight="750">${esc(ln)}</text>`).join("")}
            ${outSubLines.map((ln, li) => `<text x="${outX + outW / 2}" y="${outStartY + outLines.length * 15 + 3 + li * 13}" text-anchor="middle" fill="var(--text-2)" font-size="10.1">${esc(ln)}</text>`).join("")}
          </g>`;
      }).join("");
      H = cursorY;
      svgInner = renderedLanes;
    } else {
      return "";
    }

    const fbToneStroke = (diag.feedback && diag.feedback.tone) ? _ovToneColors(diag.feedback.tone).stroke : "var(--emerald)";
    return `
      <div class="gloss-diagram-wrap">
        <svg class="gloss-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(diag.caption || L("术语流程示意图", "Glossary flow diagram"))}">
          <defs>
            <marker id="${mkId}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
              <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="var(--sky)" />
            </marker>
            <marker id="${mkFbId}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
              <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="${fbToneStroke}" />
            </marker>
          </defs>
          ${svgInner}
        </svg>
        ${diag.caption ? `<div class="gloss-diagram-caption">${esc(diag.caption)}</div>` : ""}
      </div>`;
  }

  function glossaryScopeBadgeHtml(scope) {
    if (scope === "project") {
      return `<span class="pill gloss-scope-pill is-project">🏷️ ${L("项目自定", "Project Plan")}</span>`;
    }
    if (scope === "general") {
      return `<span class="pill gloss-scope-pill is-general">📚 ${L("业界通识", "General")}</span>`;
    }
    return "";
  }

  function renderGlossaryModalBody() {
    const items = getGlossary();
    const catsEl = $("glossary-cats");
    const bodyEl = $("glossary-list-body");
    const cntEl = $("glossary-count-badge");
    if (!bodyEl) return;

    const projectCnt = items.filter((g) => g && g.scope === "project").length;
    const generalCnt = items.filter((g) => g && g.scope === "general").length;
    const hasScopes = projectCnt > 0 || generalCnt > 0;
    if (!hasScopes) ui.glossaryScope = "all";

    const scopePool = hasScopes && ui.glossaryScope !== "all"
      ? items.filter((g) => g && g.scope === ui.glossaryScope)
      : items;

    const defCat = L("通用", "General");
    const cats = [];
    const seenCat = new Set();
    for (const g of scopePool) {
      const c = String(g.category || defCat).trim();
      if (c && !seenCat.has(c)) { seenCat.add(c); cats.push(c); }
    }
    if (ui.glossaryCategory !== "all" && !seenCat.has(ui.glossaryCategory)) {
      ui.glossaryCategory = "all";
    }
    if (catsEl) {
      const scopeRowHtml = hasScopes ? `
        <div class="glossary-scope-row">
          <div class="gloss-scope-tabs" role="tablist" aria-label="${L("术语来源筛选", "Glossary scope filter")}">
            <button type="button" class="gloss-scope-btn ${ui.glossaryScope === "all" ? "active" : ""}" data-gscope="all">${L("全部", "All")} <span class="cnt mono">${items.length}</span></button>
            <button type="button" class="gloss-scope-btn ${ui.glossaryScope === "project" ? "active" : ""}" data-gscope="project">🏷️ ${L("本项目自定代号", "Project Plan Codes")} <span class="cnt mono">${projectCnt}</span></button>
            <button type="button" class="gloss-scope-btn ${ui.glossaryScope === "general" ? "active" : ""}" data-gscope="general">📚 ${L("业界通识", "General Concepts")} <span class="cnt mono">${generalCnt}</span></button>
          </div>
          <span class="gloss-scope-hint">${L("区分「本项目实验计划自定编号」与「通用 ML/RL 术语」", "Separates project-local plan codes from general ML/RL concepts")}</span>
        </div>` : "";
      const catRowHtml = `
        <div class="glossary-cat-row">
          <button type="button" class="filter-pill ${ui.glossaryCategory === "all" ? "active" : ""}" data-gcat="all">${L("全部分类", "All Categories")} <span class="cnt mono">${scopePool.length}</span></button>
          ${cats.map((c) => {
            const n = scopePool.filter((g) => String(g.category || defCat).trim() === c).length;
            return `<button type="button" class="filter-pill ${ui.glossaryCategory === c ? "active" : ""}" data-gcat="${esc(c)}">${esc(c)} <span class="cnt mono">${n}</span></button>`;
          }).join("")}
        </div>`;
      catsEl.innerHTML = scopeRowHtml + catRowHtml;
      catsEl.querySelectorAll("[data-gscope]").forEach((btn) => {
        btn.addEventListener("click", () => {
          ui.glossaryScope = btn.dataset.gscope || "all";
          ui.glossaryCategory = "all";
          renderGlossaryModalBody();
        });
      });
      catsEl.querySelectorAll("[data-gcat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          ui.glossaryCategory = btn.dataset.gcat;
          renderGlossaryModalBody();
        });
      });
    }

    const q = (ui.glossaryQuery || "").trim().toLowerCase();
    const scored = [];
    scopePool.forEach((g, origIdx) => {
      const c = String(g.category || defCat).trim();
      if (ui.glossaryCategory !== "all" && c !== ui.glossaryCategory) return;
      const aliases = Array.isArray(g.aliases) ? g.aliases : [];
      const related = Array.isArray(g.related) ? g.related : [];
      if (!q) {
        scored.push({ g, origIdx, score: 0, exact: false });
        return;
      }
      const termL = String(g.term || "").toLowerCase();
      const aliasLs = aliases.map((a) => String(a || "").toLowerCase());
      const exact = termL === q || aliasLs.includes(q);
      const prefix = termL.startsWith(q) || aliasLs.some((a) => a.startsWith(q));
      const inHead = termL.includes(q) || aliasLs.some((a) => a.includes(q)) || String(g.short || "").toLowerCase().includes(q);
      const inBody = [g.full, g.category, g.desc, g.example, g.pitfall, ...related].some((f) => f && String(f).toLowerCase().includes(q));
      if (!exact && !prefix && !inHead && !inBody) return;
      const score = exact ? 4 : (prefix ? 3 : (inHead ? 2 : 1));
      scored.push({ g, origIdx, score, exact });
    });
    if (q) {
      scored.sort((a, b) => (b.score - a.score) || (a.origIdx - b.origIdx));
    }

    if (cntEl) cntEl.textContent = `${scored.length}/${items.length} ${L("词", "terms")}`;

    if (!scored.length) {
      bodyEl.innerHTML = `<div style="padding:28px;text-align:center;color:var(--text-3);">${L("未找到匹配术语", "No matching glossary terms")}</div>`;
      return;
    }

    bodyEl.innerHTML = `
      <div class="glossary-grid">
        ${scored.map(({ g, exact }, idx) => {
          const hasDiag = Boolean(g.diagram && typeof g.diagram === "object");
          const aliases = Array.isArray(g.aliases) ? g.aliases : [];
          const termParts = new Set(String(g.term || "").split(/[\/·|()（）,，]+/).map((s) => s.trim().toLowerCase()).filter(Boolean));
          const displayAliases = aliases.filter((a) => !termParts.has(String(a || "").trim().toLowerCase()));
          const related = Array.isArray(g.related) ? g.related : [];
          const showFull = Boolean(g.full && g.full !== g.short);
          const scopeCls = g.scope === "project" ? "scope-project" : (g.scope === "general" ? "scope-general" : "");
          return `
            <div class="gloss-card ${scopeCls} ${hasDiag ? "has-diagram" : ""} ${exact ? "is-exact-hit" : ""}">
              <div class="gloss-card-head">
                <div class="gloss-head-left">
                  <span class="gloss-term">${esc(g.term || "")}</span>
                  ${displayAliases.length ? `<span class="gloss-aliases">${L("又叫", "aka")} ${esc(displayAliases.slice(0, 4).join(" / "))}</span>` : ""}
                </div>
                <div class="gloss-head-right">
                  ${glossaryScopeBadgeHtml(g.scope)}
                  ${hasDiag ? `<span class="pill gloss-diag-badge">📊 ${L("含图解", "Diagram")}</span>` : ""}
                  ${g.category ? `<span class="pill pill-muted">${esc(g.category)}</span>` : ""}
                </div>
              </div>
              ${g.short ? `<div class="gloss-short">🎯 ${esc(g.short)}</div>` : ""}
              ${showFull ? `<div class="gloss-full">${esc(g.full)}</div>` : ""}
              <div class="gloss-desc">${esc(g.desc || "")}</div>
              ${hasDiag ? renderGlossaryMiniDiagram(g.diagram, idx) : ""}
              ${g.example ? `<div class="gloss-example"><span class="gloss-box-lbl">💡 ${L("举个例子", "Example")}</span><span>${esc(g.example)}</span></div>` : ""}
              ${g.pitfall ? `<div class="gloss-pitfall"><span class="gloss-box-lbl">⚠️ ${L("注意 / 演进", "Watch out")}</span><span>${esc(g.pitfall)}</span></div>` : ""}
              ${related.length ? `
                <div class="gloss-related">
                  <span class="gloss-rel-lbl">🔗 ${L("关联术语", "Related")}</span>
                  ${related.map((r) => `<button type="button" class="gloss-rel-chip" data-gloss-jump="${esc(r)}">${esc(r)}</button>`).join("")}
                </div>` : ""}
            </div>`;
        }).join("")}
      </div>`;

    bodyEl.querySelectorAll("[data-gloss-jump]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.glossJump || "";
        ui.glossaryScope = "all";
        ui.glossaryCategory = "all";
        ui.glossaryQuery = target;
        const inp = $("glossary-search-input");
        if (inp) inp.value = target;
        renderGlossaryModalBody();
        bodyEl.scrollTop = 0;
      });
    });
    applyTextHighlights(bodyEl, { tab: ui.activeTab, scope_kind: "glossary", scope_id: "" });
  }

  function openGlossaryModal(open, initialQuery = null) {
    const el = $("glossary-modal-backdrop");
    if (!el) return;
    if (open) {
      if (typeof initialQuery === "string") {
        ui.glossaryScope = "all";
        ui.glossaryCategory = "all";
        ui.glossaryQuery = initialQuery;
      }
      const inp = $("glossary-search-input");
      if (inp) inp.value = ui.glossaryQuery;
      renderGlossaryModalBody();
      const bodyEl = $("glossary-list-body");
      if (bodyEl) bodyEl.scrollTop = 0;
    }
    el.classList.toggle("open", Boolean(open));
    el.setAttribute("aria-hidden", open ? "false" : "true");
    if (open) {
      const inp = $("glossary-search-input");
      if (inp) setTimeout(() => inp.focus(), 30);
    }
  }

  function activeCaveats(node) {
    const raw = Array.isArray(node && node.caveats) ? node.caveats : [];
    const st = node && node.status;
    return raw.filter((c) => {
      if (typeof c !== "string" || !c.trim()) return false;
      if (st !== "running" && /当前仍在运行中|仍在运行/.test(c)) return false;
      return true;
    });
  }

  function stripLeadingLabel(text, prefix) {
    if (!text) return "";
    return String(text).replace(new RegExp(`^${prefix}[：:]\\s*`), "");
  }

  const $ = (id) => document.getElementById(id);

  function esc(val) {
    if (val === null || val === undefined) return "";
    return String(val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function isNum(v) {
    return typeof v === "number" && Number.isFinite(v);
  }

  function fmtRelative(isoStr) {
    if (!isoStr) return L("未记录", "Never");
    const t = Date.parse(isoStr);
    if (Number.isNaN(t)) return String(isoStr);
    const rawDiffSec = Math.floor((Date.now() - t) / 1000);
    if (rawDiffSec < -45) return "";
    const diffSec = Math.max(0, rawDiffSec);
    if (diffSec < 45) return L("刚刚", "Just now");
    if (diffSec < 3600) return L(`${Math.floor(diffSec / 60)}m 前`, `${Math.floor(diffSec / 60)}m ago`);
    if (diffSec < 86400) return L(`${Math.floor(diffSec / 3600)}h 前`, `${Math.floor(diffSec / 3600)}h ago`);
    return L(`${Math.floor(diffSec / 86400)}d 前`, `${Math.floor(diffSec / 86400)}d ago`);
  }

  function fmtVerifiedTime(isoStr) {
    if (!isoStr) return "—";
    const clk = fmtClock(isoStr);
    const rel = fmtRelative(isoStr);
    return rel ? `${clk} (${rel})` : clk;
  }

  function fmtClock(isoStr) {
    if (!isoStr) return "—";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return String(isoStr);
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    const ss = String(d.getSeconds()).padStart(2, "0");
    return `${hh}:${mm}:${ss}`;
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  /* ---------- Adapter Metadata & Generic Metric Helpers ---------- */
  function getMeta() {
    const raw = (ui.payload && ui.payload.adapter_meta) || {};
    return {
      ...DEFAULT_META,
      ...raw,
      tab_labels: { ...DEFAULT_META.tab_labels, ...(raw.tab_labels || {}) },
      primary_metric: { ...DEFAULT_META.primary_metric, ...(raw.primary_metric || {}) },
      secondary_metrics: Array.isArray(raw.secondary_metrics) ? raw.secondary_metrics : DEFAULT_META.secondary_metrics,
    };
  }

  function getRev() {
    return (ui.payload && typeof ui.payload.rev === "number") ? ui.payload.rev : 1;
  }

  function getNodes() {
    return (ui.payload && Array.isArray(ui.payload.nodes)) ? ui.payload.nodes : [];
  }

  function getDiscoveredNodes() {
    return (ui.payload && Array.isArray(ui.payload.discovered_nodes)) ? ui.payload.discovered_nodes : [];
  }

  function getLedgerHints() {
    return (ui.payload && Array.isArray(ui.payload.ledger_hints)) ? ui.payload.ledger_hints : [];
  }

  function getStages() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.stages))
      ? ui.payload.state.stages : [];
  }

  function getStory() {
    return (ui.payload && ui.payload.state && ui.payload.state.story) || {};
  }

  function getNorthStar() {
    return (ui.payload && ui.payload.state && ui.payload.state.north_star) || {};
  }

  function getBranches() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.branches))
      ? ui.payload.state.branches : [];
  }

  function getBeliefs() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.beliefs))
      ? ui.payload.state.beliefs : [];
  }

  function getComparisonMatrices() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.comparison_matrices))
      ? ui.payload.state.comparison_matrices : [];
  }

  function getOverview() {
    const ov = ui.payload && ui.payload.state && ui.payload.state.overview;
    return (ov && typeof ov === "object" && Object.keys(ov).length > 0) ? ov : null;
  }

  function hasOverview() {
    return Boolean(getOverview());
  }

  function getGlossary() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.glossary))
      ? ui.payload.state.glossary : [];
  }

  function getClusterSnapshot() {
    const cs = ui.payload && ui.payload.state && ui.payload.state.cluster_snapshot;
    return (cs && typeof cs === "object" && Object.keys(cs).length > 0) ? cs : null;
  }

  function getMethodologyWarnings() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.methodology_warnings))
      ? ui.payload.state.methodology_warnings : [];
  }

  function getEffectiveDensity() {
    if (ui.cardDensity === "bird" || ui.cardDensity === "compact" || ui.cardDensity === "detailed") {
      return ui.cardDensity;
    }
    return getBranches().length >= 6 ? "bird" : "detailed";
  }

  /* ---------- Global Safe Inline Glossary Tooltip Annotator ---------- */
  const GLOSSARY_STOP_WORDS = new Set([
    "全量", "基线", "方案", "模型", "策略", "实验", "指标", "测试", "对比", "评估",
    "数据", "样本", "分数", "成本", "时间", "状态", "结果", "方法", "问题", "系统",
    "训练", "验证", "版本", "阶段", "队列", "主线", "结论", "细节", "运行", "规则",
  ]);
  let _glossIndexCache = { src: null, entries: [] };

  function getGlossaryIndex() {
    const raw = getGlossary();
    if (_glossIndexCache.src === raw) return _glossIndexCache.entries;
    const tokenMap = new Map();
    const registerToken = (tok, item) => {
      const clean = String(tok || "").trim();
      if (!clean || clean.length < 2 || clean.length > 36) return;
      if (GLOSSARY_STOP_WORDS.has(clean)) return;
      if (/^[0-9.%+-]+$/.test(clean)) return;
      const isAscii = /^[\x00-\x7F]+$/.test(clean);
      if (isAscii && clean.length < 2) return;
      const key = isAscii ? clean.toLowerCase() : clean;
      if (!tokenMap.has(key)) {
        tokenMap.set(key, { token: clean, key, isAscii, item });
      }
    };
    for (const g of raw) {
      if (!g || !g.term || !g.desc) continue;
      const term = String(g.term).trim();
      registerToken(term, g);
      const parts = term.split(/[\/·|()（）,，]+/).map((s) => s.trim()).filter(Boolean);
      for (const p of parts) {
        if (p.length >= 2) registerToken(p, g);
      }
      if (Array.isArray(g.aliases)) {
        for (const a of g.aliases) {
          const al = String(a || "").trim();
          if (al.length >= 2) registerToken(al, g);
        }
      }
    }
    const entries = [...tokenMap.values()].sort((a, b) => b.token.length - a.token.length);
    _glossIndexCache = { src: raw, entries };
    return entries;
  }

  function _isAsciiWordChar(ch) {
    return Boolean(ch) && /[A-Za-z0-9_]/.test(ch);
  }

  function annotateGlossaryTerms(rootEl) {
    if (!rootEl) return;
    const entries = getGlossaryIndex();
    if (!entries.length) return;
    const SKIP_TAGS = new Set([
      "SVG", "PRE", "CODE", "BUTTON", "INPUT", "TEXTAREA", "SELECT",
      "A", "SCRIPT", "STYLE", "KBD", "SUMMARY",
    ]);
    const SKIP_SEL = ".term-tip, .code-tag, .nav-tab, .pill, .period-chip, .owner-chip, .belief-pill-chip, .copy-mini-btn, .gloss-card, .bc-actions, .drawer-toc, .ov-svg-wrap, .ov-formula, .ov-copy-code, .cmp-delta, .bird-kpi-metric, .bc-title, .bc-head-main, .hero-question, .bird-summary, svg";

    const termHits = new Map();
    const MAX_HITS_PER_TERM = 3;
    const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
    const textNodes = [];
    let cur = walker.nextNode();
    while (cur) {
      const txt = cur.nodeValue;
      const parent = cur.parentElement;
      if (txt && txt.trim().length >= 2 && parent && !SKIP_TAGS.has(parent.tagName) && !parent.closest(SKIP_SEL)) {
        textNodes.push(cur);
      }
      cur = walker.nextNode();
    }

    for (const tn of textNodes) {
      const text = tn.nodeValue;
      const lower = text.toLowerCase();
      const matches = [];
      for (const ent of entries) {
        const hitKey = ent.item.term;
        if ((termHits.get(hitKey) || 0) >= MAX_HITS_PER_TERM) continue;
        const needle = ent.isAscii ? ent.key : ent.token;
        const hay = ent.isAscii ? lower : text;
        let idx = hay.indexOf(needle);
        while (idx !== -1) {
          const end = idx + ent.token.length;
          const okBound = !ent.isAscii || (!_isAsciiWordChar(text[idx - 1]) && !_isAsciiWordChar(text[end]));
          if (okBound) {
            const overlaps = matches.some((m) => !(end <= m.start || idx >= m.end));
            if (!overlaps) {
              matches.push({ start: idx, end, item: ent.item });
              termHits.set(hitKey, (termHits.get(hitKey) || 0) + 1);
              break;
            }
          }
          idx = hay.indexOf(needle, idx + 1);
        }
        if (matches.length >= 4) break;
      }
      if (!matches.length) continue;
      matches.sort((a, b) => a.start - b.start);
      const frag = document.createDocumentFragment();
      let cursor = 0;
      for (const m of matches) {
        if (m.start > cursor) frag.appendChild(document.createTextNode(text.slice(cursor, m.start)));
        const span = document.createElement("span");
        span.className = "term-tip";
        span.tabIndex = 0;
        span.dataset.glossTerm = m.item.term;
        span.textContent = text.slice(m.start, m.end);
        frag.appendChild(span);
        cursor = m.end;
      }
      if (cursor < text.length) frag.appendChild(document.createTextNode(text.slice(cursor)));
      if (tn.parentNode) tn.parentNode.replaceChild(frag, tn);
    }
  }

  let _activeTermEl = null;

  function showTermTooltip(el) {
    const tip = $("term-tooltip");
    if (!tip || !el) return;
    const termName = el.dataset.glossTerm;
    const item = getGlossary().find((g) => g && g.term === termName);
    if (!item) return;
    _activeTermEl = el;
    const rawDesc = String(item.desc || "").trim();
    const descPreview = rawDesc.length > 150 ? `${rawDesc.slice(0, 149)}…` : rawDesc;
    const hasDiag = Boolean(item.diagram && typeof item.diagram === "object");
    tip.innerHTML = `
      <div class="term-tooltip-head">
        <span class="term-tooltip-title">${esc(item.term)}</span>
        <span style="display:inline-flex;align-items:center;gap:4px;flex-wrap:wrap;">
          ${glossaryScopeBadgeHtml(item.scope)}
          ${item.category ? `<span class="pill pill-muted">${esc(item.category)}</span>` : ""}
        </span>
      </div>
      ${item.short ? `<div class="term-tooltip-short">🎯 ${esc(item.short)}</div>` : (item.full ? `<div class="term-tooltip-full">${esc(item.full)}</div>` : "")}
      <div class="term-tooltip-desc">${esc(descPreview)}</div>
      <div class="term-tooltip-foot">${hasDiag ? L("📊 含流程图解 · 点击打开完整词条 →", "📊 Includes diagram · Click to open →") : L("点击在术语词典中查看完整词条 →", "Click to open in Glossary →")}</div>
    `;
    tip.classList.add("show");
    const rect = el.getBoundingClientRect();
    const tw = tip.offsetWidth || 300;
    const th = tip.offsetHeight || 110;
    let left = rect.left + rect.width / 2 - tw / 2;
    left = Math.max(10, Math.min(window.innerWidth - tw - 10, left));
    let top = rect.top - th - 8;
    if (top < 10) top = Math.min(window.innerHeight - th - 10, rect.bottom + 8);
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }

  function hideTermTooltip() {
    const tip = $("term-tooltip");
    if (tip) tip.classList.remove("show");
    _activeTermEl = null;
  }

  /* ---------- Dual Highlight System (A: Focus + B: Reader Text Marks) ---------- */
  const HL_COLORS = ["amber", "emerald", "sky", "rose"];
  const HL_COLOR_META = {
    amber:   { zh: "重点", en: "Focus",      stroke: "var(--amber)",   hex: "#f59e0b" },
    emerald: { zh: "结论", en: "Conclusion", stroke: "var(--emerald)", hex: "#10b981" },
    sky:     { zh: "待查", en: "Check",      stroke: "var(--sky)",     hex: "#38bdf8" },
    rose:    { zh: "风险", en: "Risk",       stroke: "var(--rose)",    hex: "#fb7185" },
  };

  function hlColorOf(val) {
    const c = String(val || "").trim().toLowerCase();
    return HL_COLORS.includes(c) ? c : "amber";
  }

  function hlColorLabel(color) {
    const m = HL_COLOR_META[hlColorOf(color)] || HL_COLOR_META.amber;
    return L(m.zh, m.en);
  }

  function getTextHighlights() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.highlights))
      ? ui.payload.state.highlights : [];
  }

  function getHighlightedBranches() {
    return getBranches().filter((b) => b && b.highlighted);
  }

  function getHighlightedNodes() {
    return getNodes().filter((n) => n && n.highlighted);
  }

  function normHlTab(tab) {
    const t = String(tab || "tree").trim().toLowerCase();
    return t === "cluster" ? "ops" : t;
  }

  function hlLocationLabel(hl) {
    const tabMap = {
      overview: L("🧭 接手必读", "🧭 Overview"),
      tree:     L("🌳 分支树", "🌳 Branch Tree"),
      compare:  L("📊 指标对比", "📊 Compare"),
      ops:      L("🖥️ 队列/墓地", "🖥️ Ops"),
      cluster:  L("🖥️ 队列/墓地", "🖥️ Ops"),
    };
    if (hl.scope_kind === "glossary") return L("📖 术语词典", "📖 Glossary");
    if (hl.scope_kind === "branch_drawer") {
      const br = getBranchMap().get(hl.scope_id);
      return `📂 ${br ? br.title.slice(0, 18) : (hl.scope_id || L("分支详情", "Branch"))}`;
    }
    if (hl.scope_kind === "node_drawer") {
      const nd = getNodeMap().get(hl.scope_id);
      return `🔬 ${nd ? plainName(nd).slice(0, 18) : (hl.scope_id || L("节点详情", "Node"))}`;
    }
    return tabMap[hl.tab] || tabMap.tree;
  }

  function ensureHlPopovers() {
    let markPop = $("hl-mark-pop");
    if (!markPop) {
      markPop = document.createElement("div");
      markPop.id = "hl-mark-pop";
      markPop.className = "hl-mark-pop";
      markPop.setAttribute("aria-hidden", "true");
      document.body.appendChild(markPop);
    }
    return { markPop };
  }

  let _activeMarkHlId = null;
  let _markPopOpenedAt = 0;

  function hideMarkPop() {
    const el = $("hl-mark-pop");
    if (el) {
      el.classList.remove("show");
      el.setAttribute("aria-hidden", "true");
    }
    _activeMarkHlId = null;
  }

  const HL_SKIP_TAGS = new Set(["SVG", "SCRIPT", "STYLE", "BUTTON", "INPUT", "TEXTAREA", "SELECT", "KBD"]);
  const HL_SKIP_SEL = "svg, button, input, textarea, select, .hl-sel-bar, .hl-mark-pop, .term-tooltip, .scatter-tooltip, .drawer-toc, .bc-actions, .drawer-actions, .hl-inline-bar, .hl-drawer-panel, .branch-toolbar, .topbar, .glossary-bar";

  function collectReadableTextNodes(rootEl) {
    if (!rootEl) return [];
    const out = [];
    const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
    let cur = walker.nextNode();
    while (cur) {
      const parent = cur.parentElement;
      if (cur.nodeValue && cur.nodeValue.length > 0 && parent && !HL_SKIP_TAGS.has(parent.tagName) && !parent.closest(HL_SKIP_SEL)) {
        out.push(cur);
      }
      cur = walker.nextNode();
    }
    return out;
  }

  function unwrapUserHighlights(rootEl) {
    if (!rootEl) return;
    const marks = [...rootEl.querySelectorAll("mark.user-hl")];
    if (!marks.length) return;
    for (const m of marks) {
      const parent = m.parentNode;
      if (!parent) continue;
      while (m.firstChild) parent.insertBefore(m.firstChild, m);
      parent.removeChild(m);
      parent.normalize();
    }
  }

  function applyTextHighlights(rootEl, ctx) {
    if (!rootEl || !ctx) return;
    unwrapUserHighlights(rootEl);
    const all = getTextHighlights();
    if (!all.length) return;
    const targetKind = ctx.scope_kind || "tab";
    const targetId = String(ctx.scope_id || "");
    const targetTab = normHlTab(ctx.tab || ui.activeTab);

    const matching = all.filter((h) => {
      if (!h || !h.quote || h.quote.length < 2) return false;
      const hk = h.scope_kind || "tab";
      if (hk !== targetKind) return false;
      if (targetKind === "tab") return normHlTab(h.tab) === targetTab;
      if (targetKind === "glossary") return true;
      return String(h.scope_id || "") === targetId;
    });
    if (!matching.length) return;

    const textNodes = collectReadableTextNodes(rootEl);
    if (!textNodes.length) return;

    const segs = [];
    let fullText = "";
    for (const tn of textNodes) {
      const start = fullText.length;
      const str = tn.nodeValue;
      fullText += str;
      segs.push({ node: tn, start, end: fullText.length });
    }

    const usedRanges = [];
    const placements = [];

    for (const hl of matching) {
      const q = String(hl.quote);
      const qLen = q.length;
      const pref = String(hl.prefix || "");
      const suff = String(hl.suffix || "");
      let idx = fullText.indexOf(q);
      let bestPos = -1;
      let bestScore = -1;
      while (idx !== -1) {
        const endPos = idx + qLen;
        const overlaps = usedRanges.some((r) => !(endPos <= r.start || idx >= r.end));
        if (!overlaps) {
          let score = 1;
          if (pref) {
            const actualPref = fullText.slice(Math.max(0, idx - pref.length), idx);
            let mLen = 0;
            for (let k = 1; k <= Math.min(pref.length, actualPref.length); k++) {
              if (pref[pref.length - k] === actualPref[actualPref.length - k]) mLen += 1;
              else break;
            }
            score += mLen * 3;
          }
          if (suff) {
            const actualSuff = fullText.slice(endPos, Math.min(fullText.length, endPos + suff.length));
            let mLen = 0;
            for (let k = 0; k < Math.min(suff.length, actualSuff.length); k++) {
              if (suff[k] === actualSuff[k]) mLen += 1;
              else break;
            }
            score += mLen * 3;
          }
          if (score > bestScore) {
            bestScore = score;
            bestPos = idx;
          }
        }
        idx = fullText.indexOf(q, idx + 1);
      }
      if (bestPos !== -1) {
        const rangeObj = { start: bestPos, end: bestPos + qLen, hl };
        usedRanges.push(rangeObj);
        placements.push(rangeObj);
      }
    }

    if (!placements.length) return;
    placements.sort((a, b) => b.start - a.start);
    for (const pl of placements) {
      const color = hlColorOf(pl.hl.color);
      const hasNote = Boolean(pl.hl.note && String(pl.hl.note).trim());
      const intersecting = [];
      for (let i = segs.length - 1; i >= 0; i--) {
        const seg = segs[i];
        if (seg.end <= pl.start || seg.start >= pl.end) continue;
        intersecting.push(seg);
      }
      intersecting.forEach((seg, idxFromRight) => {
        const localStart = Math.max(0, pl.start - seg.start);
        const localEnd = Math.min(seg.end - seg.start, pl.end - seg.start);
        const tn = seg.node;
        if (!tn.parentNode || localEnd <= localStart) return;
        if (localEnd < tn.nodeValue.length) tn.splitText(localEnd);
        const targetNode = localStart > 0 ? tn.splitText(localStart) : tn;
        const mark = document.createElement("mark");
        mark.className = `user-hl hl-${color}${idxFromRight === 0 && hasNote ? " has-note" : ""}`;
        mark.dataset.hlId = pl.hl.id;
        if (hasNote) mark.title = `💬 ${pl.hl.note}`;
        targetNode.parentNode.insertBefore(mark, targetNode);
        mark.appendChild(targetNode);
        seg.end = seg.start + localStart;
      });
    }
  }

  function positionFloatingBox(boxEl, rect, preferAbove = true) {
    boxEl.classList.add("show");
    boxEl.setAttribute("aria-hidden", "false");
    const bw = boxEl.offsetWidth || 240;
    const bh = boxEl.offsetHeight || 44;
    let left = rect.left + rect.width / 2 - bw / 2;
    left = Math.max(8, Math.min(window.innerWidth - bw - 8, left));
    let top = preferAbove ? (rect.top - bh - 10) : (rect.bottom + 8);
    if (top < 8) top = Math.min(window.innerHeight - bh - 8, rect.bottom + 8);
    if (top + bh > window.innerHeight - 8) top = Math.max(8, rect.top - bh - 10);
    boxEl.style.left = `${Math.round(left)}px`;
    boxEl.style.top = `${Math.round(top)}px`;
  }

  function showMarkPopover(markEl) {
    const hid = markEl && markEl.dataset.hlId;
    if (!hid) return;
    const hl = getTextHighlights().find((h) => h && h.id === hid);
    if (!hl) return;
    const { markPop } = ensureHlPopovers();
    hideTermTooltip();
    _activeMarkHlId = hid;
    _markPopOpenedAt = Date.now();
    const curColor = hlColorOf(hl.color);
    const rect = markEl.getBoundingClientRect();

    if (ui.staticMode) {
      markPop.innerHTML = `
        <div class="hl-pop-quote" style="border-left-color:${HL_COLOR_META[curColor].stroke};">${esc(hl.quote)}</div>
        <div style="font-size:11.5px;color:var(--text-body);">${hl.note ? `💬 ${esc(hl.note)}` : `<span style="color:var(--text-3);">${L("无批注（静态快照只读）", "No note (read-only snapshot)")}</span>`}</div>`;
      positionFloatingBox(markPop, rect, true);
      return;
    }

    const dotsHtml = HL_COLORS.map((c) => `
      <button type="button" class="hl-dot c-${c} ${curColor === c ? "active" : ""}" data-pop-color="${c}" title="${esc(hlColorLabel(c))}"></button>
    `).join("");

    markPop.innerHTML = `
      <div class="hl-pop-row" style="justify-content:space-between;">
        <div class="hl-dot-row">${dotsHtml}</div>
        <button type="button" class="btn btn-sm btn-rose" id="btn-pop-del-hl" style="height:22px;padding:0 7px;font-size:10.5px;">🗑️ ${L("删除", "Delete")}</button>
      </div>
      <div class="hl-pop-row">
        <input type="text" class="hl-pop-note-input" id="hl-pop-note-input" value="${esc(hl.note || "")}" placeholder="${L("添加或修改批注（回车保存）...", "Edit note (Enter to save)...")}" maxlength="500" />
      </div>
      <div class="hl-pop-row" style="justify-content:space-between;">
        <button type="button" class="btn btn-sm btn-ghost" id="btn-pop-open-drawer" style="height:22px;padding:0 7px;font-size:10.5px;">🖍️ ${L("查看全部高亮", "All highlights")}</button>
        <button type="button" class="btn btn-sm btn-primary" id="btn-pop-save-note" style="height:22px;padding:0 8px;font-size:10.5px;">${L("保存批注", "Save")}</button>
      </div>`;

    markPop.querySelectorAll("[data-pop-color]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const nextC = btn.dataset.popColor;
        hideMarkPop();
        await postJson(
          `/api/highlights/${encodeURIComponent(hid)}`,
          { color: nextC, expected_rev: getRev() },
          { method: "PATCH", okMsg: L("已切换高亮颜色", "Highlight color updated") }
        );
      });
    });
    const saveNote = async () => {
      const inp = $("hl-pop-note-input");
      const nextNote = inp ? inp.value.trim() : "";
      hideMarkPop();
      await postJson(
        `/api/highlights/${encodeURIComponent(hid)}`,
        { note: nextNote, expected_rev: getRev() },
        { method: "PATCH", okMsg: L("已更新批注", "Annotation updated") }
      );
    };
    const saveBtn = $("btn-pop-save-note");
    if (saveBtn) saveBtn.addEventListener("click", (e) => { e.stopPropagation(); saveNote(); });
    const noteInp = $("hl-pop-note-input");
    if (noteInp) {
      noteInp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); saveNote(); }
        else if (e.key === "Escape") { e.preventDefault(); hideMarkPop(); }
      });
    }
    const delBtn = $("btn-pop-del-hl");
    if (delBtn) {
      delBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        hideMarkPop();
        await postJson(
          `/api/highlights/${encodeURIComponent(hid)}`,
          { expected_rev: getRev() },
          { method: "DELETE", okMsg: L("已删除划词高亮", "Highlight deleted") }
        );
      });
    }
    const allBtn = $("btn-pop-open-drawer");
    if (allBtn) {
      allBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        hideMarkPop();
        openHighlightsDrawer();
      });
    }
    positionFloatingBox(markPop, rect, true);
  }

  async function toggleBranchHighlight(branchId, opts = {}) {
    if (ui.staticMode || !branchId) return null;
    const body = { expected_rev: getRev(), ...opts };
    return await postJson(
      `/api/branches/${encodeURIComponent(branchId)}/highlight`,
      body,
      { okMsg: opts.highlighted === false ? L("已取消分支高亮", "Branch unhighlighted") : L("已更新分支重点高亮", "Branch highlight saved") }
    );
  }

  async function toggleNodeHighlight(nodeId, opts = {}) {
    if (ui.staticMode || !nodeId) return null;
    const body = { expected_rev: getRev(), ...opts };
    return await postJson(
      `/api/nodes/${encodeURIComponent(nodeId)}/highlight`,
      body,
      { okMsg: opts.highlighted === false ? L("已取消节点高亮", "Node unhighlighted") : L("已更新节点重点高亮", "Node highlight saved") }
    );
  }

  function renderEntityHighlightBar(kind, item) {
    if (!item || !item.highlighted) return "";
    const color = hlColorOf(item.highlight_color);
    const note = String(item.highlight_note || "").trim();
    if (ui.staticMode) {
      return `
        <div class="hl-inline-bar hl-${color}">
          <span class="pill hl-pill hl-${color}">★ ${L("已标亮", "Highlighted")} · ${esc(hlColorLabel(color))}</span>
          ${note ? `<span style="font-size:11.5px;color:var(--text-strong);">${esc(note)}</span>` : ""}
        </div>`;
    }
    const dotsHtml = HL_COLORS.map((c) => `
      <button type="button" class="hl-dot c-${c} ${color === c ? "active" : ""}" data-ent-hl-color="${c}" title="${esc(hlColorLabel(c))}"></button>
    `).join("");
    return `
      <div class="hl-inline-bar hl-${color}" id="entity-hl-bar">
        <div class="hl-dot-row">${dotsHtml}</div>
        <input type="text" id="entity-hl-note" value="${esc(note)}" placeholder="${L("填写标亮理由（如：组会重点 / 关键转折）...", "Add highlight reason...")}" maxlength="240" />
        <button type="button" class="btn btn-sm btn-primary" id="btn-entity-hl-save" style="height:26px;">${L("保存", "Save")}</button>
        <button type="button" class="btn btn-sm btn-ghost" id="btn-entity-hl-clear" style="height:26px;">${L("取消高亮", "Clear")}</button>
      </div>`;
  }

  function wireEntityHighlightBar(kind, item) {
    if (ui.staticMode || !item || !item.highlighted) return;
    const bar = $("entity-hl-bar");
    if (!bar) return;
    let curColor = hlColorOf(item.highlight_color);
    const saveFn = async (nextColor = curColor) => {
      const inp = $("entity-hl-note");
      const note = inp ? inp.value.trim() : "";
      const fn = kind === "branch" ? toggleBranchHighlight : toggleNodeHighlight;
      await fn(item.id, { highlighted: true, highlight_color: nextColor, highlight_note: note });
    };
    bar.querySelectorAll("[data-ent-hl-color]").forEach((btn) => {
      btn.addEventListener("click", () => {
        curColor = btn.dataset.entHlColor;
        saveFn(curColor);
      });
    });
    const saveBtn = $("btn-entity-hl-save");
    if (saveBtn) saveBtn.addEventListener("click", () => saveFn(curColor));
    const inp = $("entity-hl-note");
    if (inp) inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); saveFn(curColor); } });
    const clearBtn = $("btn-entity-hl-clear");
    if (clearBtn) {
      clearBtn.addEventListener("click", async () => {
        const fn = kind === "branch" ? toggleBranchHighlight : toggleNodeHighlight;
        await fn(item.id, { highlighted: false });
      });
    }
  }

  function jumpToTextHighlight(hl) {
    if (!hl) return;
    hideMarkPop();
    const targetTab = normHlTab(hl.tab || "tree");
    const tabExists = targetTab === "overview" ? hasOverview() : true;
    const effectiveTab = tabExists ? targetTab : "tree";

    if (hl.scope_kind === "glossary") {
      closeDrawer();
      openGlossaryModal(true, "");
    } else if (hl.scope_kind === "branch_drawer" && hl.scope_id && getBranchMap().has(hl.scope_id)) {
      if (ui.activeTab !== effectiveTab) switchTab(effectiveTab);
      openBranchDrawer(hl.scope_id);
    } else if (hl.scope_kind === "node_drawer" && hl.scope_id && getNodeMap().has(hl.scope_id)) {
      if (ui.activeTab !== effectiveTab) switchTab(effectiveTab);
      openNodeDrawer(hl.scope_id);
    } else {
      closeDrawer();
      if (ui.activeTab !== effectiveTab) switchTab(effectiveTab);
    }

    setTimeout(() => {
      const mark = document.querySelector(`mark.user-hl[data-hl-id="${CSS.escape(hl.id)}"]`);
      if (mark) {
        const fold = mark.closest("details");
        if (fold) fold.open = true;
        mark.scrollIntoView({ behavior: "smooth", block: "center" });
        mark.classList.remove("hl-jump-flash");
        void mark.offsetWidth;
        mark.classList.add("hl-jump-flash");
      } else {
        showToast(L("已切至来源位置（该段可能位于折叠区域）", "Switched to source location"));
      }
    }, 90);
  }

  function buildHighlightsMarkdown() {
    const meta = getMeta();
    const title = meta.title || meta.project || "Experiment Cockpit";
    const hlBranches = getHighlightedBranches();
    const hlNodes = getHighlightedNodes();
    const textHls = getTextHighlights();
    const lines = [L(`# 🖍️ ${title} · 重点高亮与批注汇总`, `# 🖍️ ${title} · Highlights & Notes`), ""];
    if (hlBranches.length || hlNodes.length) {
      lines.push(L("## ⭐ 重点高亮分支与节点", "## ⭐ Starred Branches & Runs"));
      for (const b of hlBranches) {
        const note = b.highlight_note ? ` — ${b.highlight_note}` : "";
        lines.push(`- **[${L("分支", "Branch")} · ${hlColorLabel(b.highlight_color)}]** ${b.title} (\`${b.id}\`)${note}`);
      }
      for (const n of hlNodes) {
        const note = n.highlight_note ? ` — ${n.highlight_note}` : "";
        lines.push(`- **[${L("节点", "Run")} · ${hlColorLabel(n.highlight_color)}]** ${plainName(n)} (\`${n.id}\`, ${fmtPrimaryShort(n)})${note}`);
      }
      lines.push("");
    }
    if (textHls.length) {
      lines.push(L("## 🖍️ 文本划词高亮与批注", "## 🖍️ Saved Text Highlights & Notes"));
      for (const h of textHls) {
        const loc = hlLocationLabel(h);
        lines.push(`- **[${hlColorLabel(h.color)} · ${loc}]** "${h.quote}"`);
        if (h.note) lines.push(`  - 💬 ${L("批注：", "Note: ")}${h.note}`);
      }
      lines.push("");
    }
    return lines.join("\n");
  }

  function openHighlightsDrawer() {
    hideMarkPop();
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "highlights";

    const hlBranches = getHighlightedBranches();
    const hlNodes = getHighlightedNodes();
    const textHls = getTextHighlights();
    const totalCnt = hlBranches.length + hlNodes.length + textHls.length;

    $("drawer-title-row").innerHTML = `
      <span style="font-size:15.5px;font-weight:700;">🖍️ ${L("重点高亮与批注汇总", "Highlights & Annotations")}</span>
      <span class="pill pill-muted mono">${totalCnt}</span>
    `;
    $("drawer-subtitle").textContent = L(
      "持久化保存在 state.json · 汇总已标亮的重点分支、实验节点与历史批注",
      "Persisted in state.json · Starred branches, runs, and saved annotations"
    );

    const filteredText = textHls.filter((h) => {
      if (ui.hlFilterColor !== "all" && hlColorOf(h.color) !== ui.hlFilterColor) return false;
      if (ui.hlFilterTab !== "all" && normHlTab(h.tab) !== ui.hlFilterTab) return false;
      return true;
    });

    const entityHtml = (hlBranches.length || hlNodes.length) ? `
      <div class="hl-drawer-panel">
        ${hlBranches.map((b) => {
          const c = hlColorOf(b.highlight_color);
          return `
            <div class="hl-summary-item hl-${c}">
              <div class="hl-summary-head">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="pill hl-pill hl-${c}">★ ${L("分支", "Branch")} · ${esc(hlColorLabel(c))}</span>
                  <span style="font-weight:650;color:var(--text-strong);">${esc(b.title || b.id)}</span>
                </div>
                <span class="code-tag">${esc(b.id)}</span>
              </div>
              ${b.highlight_note ? `<div class="hl-summary-note">💬 ${esc(b.highlight_note)}</div>` : ""}
              <div class="hl-summary-acts">
                <div style="display:flex;gap:5px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm btn-ghost" data-hld-focus-tree="1">⭐ ${L("树中聚焦", "Focus Tree")}</button>
                  <button type="button" class="btn btn-sm btn-ghost" data-hld-open-branch="${esc(b.id)}">${L("打开详情 →", "Open →")}</button>
                </div>
                ${!ui.staticMode ? `<button type="button" class="btn btn-sm btn-ghost" data-hld-clear-branch="${esc(b.id)}">${L("取消高亮", "Clear")}</button>` : ""}
              </div>
            </div>`;
        }).join("")}
        ${hlNodes.map((n) => {
          const c = hlColorOf(n.highlight_color);
          return `
            <div class="hl-summary-item hl-${c}">
              <div class="hl-summary-head">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="pill hl-pill hl-${c}">★ ${L("节点", "Node")} · ${esc(hlColorLabel(c))}</span>
                  <span style="font-weight:650;color:var(--text-strong);">${esc(plainName(n))}</span>
                  <span class="mono" style="font-size:11px;color:var(--text-2);">${esc(fmtPrimaryShort(n))}</span>
                </div>
                <span class="code-tag">${esc(n.id)}</span>
              </div>
              ${n.highlight_note ? `<div class="hl-summary-note">💬 ${esc(n.highlight_note)}</div>` : ""}
              <div class="hl-summary-acts">
                <button type="button" class="btn btn-sm btn-ghost" data-hld-open-node="${esc(n.id)}">${L("打开节点 →", "Open →")}</button>
                ${!ui.staticMode ? `<button type="button" class="btn btn-sm btn-ghost" data-hld-clear-node="${esc(n.id)}">${L("取消高亮", "Clear")}</button>` : ""}
              </div>
            </div>`;
        }).join("")}
      </div>` : `<div style="font-size:12px;color:var(--text-3);">${L("暂无标亮分支或节点 — 点任意分支卡上的 ☆ 或抽屉顶部「⭐ 重点高亮」即可标亮。", "No highlighted branches or nodes yet — click ☆ on any branch card or drawer.")}</div>`;

    const colorFilterHtml = `
      <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
        <button type="button" class="filter-pill ${ui.hlFilterColor === "all" ? "active" : ""}" data-hl-fcolor="all">${L("全色", "All")} <span class="cnt mono">${textHls.length}</span></button>
        ${HL_COLORS.map((c) => {
          const cnt = textHls.filter((h) => hlColorOf(h.color) === c).length;
          return `<button type="button" class="filter-pill ${ui.hlFilterColor === c ? "active" : ""}" data-hl-fcolor="${c}">${esc(hlColorLabel(c))} <span class="cnt mono">${cnt}</span></button>`;
        }).join("")}
      </div>
      <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-top:2px;">
        ${[
          { k: "all", lbl: L("全部视图", "All Tabs") },
          ...(hasOverview() ? [{ k: "overview", lbl: L("总览", "Overview") }] : []),
          { k: "tree", lbl: L("分支树", "Tree") },
          { k: "compare", lbl: L("对比", "Compare") },
          { k: "ops", lbl: L("队列/墓地", "Ops") },
        ].map((t) => `<button type="button" class="filter-pill ${ui.hlFilterTab === t.k ? "active" : ""}" data-hl-ftab="${t.k}">${t.lbl}</button>`).join("")}
      </div>`;

    const textHtml = filteredText.length ? `
      <div class="hl-drawer-panel">
        ${filteredText.slice().reverse().map((h) => {
          const c = hlColorOf(h.color);
          const dotsHtml = !ui.staticMode ? HL_COLORS.map((dc) => `
            <button type="button" class="hl-dot c-${dc} ${c === dc ? "active" : ""}" style="width:14px;height:14px;" data-hld-recolor="${esc(h.id)}" data-hld-color="${dc}" title="${esc(hlColorLabel(dc))}"></button>
          `).join("") : "";
          return `
            <div class="hl-summary-item hl-${c}" data-hld-card="${esc(h.id)}">
              <div class="hl-summary-head">
                <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                  <span class="pill hl-pill hl-${c}">${esc(hlColorLabel(c))}</span>
                  <span class="pill pill-muted">${esc(hlLocationLabel(h))}</span>
                </div>
                <span class="mono" style="font-size:10px;color:var(--text-3);">${esc(fmtRelative(h.created_at))}</span>
              </div>
              <div class="hl-summary-quote" data-hld-jump="${esc(h.id)}" title="${L("点击自动回跳定位到原文", "Click to jump to source mark")}">“${esc(h.quote)}”</div>
              ${h.note ? `<div class="hl-summary-note">💬 ${esc(h.note)}</div>` : ""}
              <div class="hl-summary-acts">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm btn-ghost" data-hld-jump="${esc(h.id)}">📍 ${L("定位回跳", "Jump")}</button>
                  ${dotsHtml ? `<div class="hl-dot-row">${dotsHtml}</div>` : ""}
                </div>
                ${!ui.staticMode ? `
                  <div style="display:flex;gap:5px;">
                    <button type="button" class="btn btn-sm btn-ghost" data-hld-edit-note="${esc(h.id)}">✏️ ${L("批注", "Note")}</button>
                    <button type="button" class="btn btn-sm btn-rose" data-hld-del="${esc(h.id)}">🗑️</button>
                  </div>` : ""}
              </div>
            </div>`;
        }).join("")}
      </div>` : `<div style="font-size:12px;color:var(--text-3);">${textHls.length ? L("当前筛选条件下无划词高亮。", "No text highlights match this filter.") : L("暂无划词高亮 — 在任意正文、表格或抽屉中拖选文字，点击色点或「💬 加批注」即可保存。", "No text highlights yet — drag-select any readable text to highlight or annotate.")}</div>`;

    $("drawer-content").innerHTML = `
      <div class="drawer-actions">
        <button type="button" class="btn btn-primary btn-sm" id="btn-copy-hl-md" ${totalCnt === 0 ? "disabled" : ""}>📋 ${L("复制全部高亮摘要", "Copy Highlights MD")}</button>
        ${hlBranches.length > 0 ? `<button type="button" class="btn btn-amber btn-sm" id="btn-focus-hl-branches">⭐ ${L(`树中聚焦 ${hlBranches.length} 支重点`, `Focus ${hlBranches.length} Branch(es)`)}</button>` : ""}
      </div>

      <div class="d-section">
        <div class="d-sec-title">⭐ ${L("重点高亮分支与节点", "Highlighted Branches & Nodes")} (${hlBranches.length + hlNodes.length})</div>
        ${entityHtml}
      </div>

      <div class="d-section">
        <div class="d-sec-title">🖍️ ${L("文本划词高亮与批注", "Text Highlights & Notes")} (${textHls.length})</div>
        ${textHls.length ? colorFilterHtml : ""}
        ${textHtml}
      </div>
    `;

    const copyBtn = $("btn-copy-hl-md");
    if (copyBtn) {
      copyBtn.addEventListener("click", async () => {
        const md = buildHighlightsMarkdown();
        try {
          await navigator.clipboard.writeText(md);
          showToast(L("已复制高亮摘要 Markdown", "Copied highlights summary"));
        } catch {
          showToast(L("复制失败，请检查剪贴板权限", "Copy failed"));
        }
      });
    }
    const focusTreeFn = () => {
      ui.branchFilter = "highlighted";
      closeDrawer();
      if (ui.activeTab !== "tree") switchTab("tree");
      else renderTreeTab();
    };
    const focusBtn = $("btn-focus-hl-branches");
    if (focusBtn) focusBtn.addEventListener("click", focusTreeFn);
    $("drawer-content").querySelectorAll("[data-hld-focus-tree]").forEach((btn) => btn.addEventListener("click", focusTreeFn));
    $("drawer-content").querySelectorAll("[data-hld-open-branch]").forEach((btn) => {
      btn.addEventListener("click", () => openBranchDrawer(btn.dataset.hldOpenBranch));
    });
    $("drawer-content").querySelectorAll("[data-hld-open-node]").forEach((btn) => {
      btn.addEventListener("click", () => openNodeDrawer(btn.dataset.hldOpenNode));
    });
    $("drawer-content").querySelectorAll("[data-hld-clear-branch]").forEach((btn) => {
      btn.addEventListener("click", () => toggleBranchHighlight(btn.dataset.hldClearBranch, { highlighted: false }));
    });
    $("drawer-content").querySelectorAll("[data-hld-clear-node]").forEach((btn) => {
      btn.addEventListener("click", () => toggleNodeHighlight(btn.dataset.hldClearNode, { highlighted: false }));
    });
    $("drawer-content").querySelectorAll("[data-hl-fcolor]").forEach((btn) => {
      btn.addEventListener("click", () => { ui.hlFilterColor = btn.dataset.hlFcolor; openHighlightsDrawer(); });
    });
    $("drawer-content").querySelectorAll("[data-hl-ftab]").forEach((btn) => {
      btn.addEventListener("click", () => { ui.hlFilterTab = btn.dataset.hlFtab; openHighlightsDrawer(); });
    });
    $("drawer-content").querySelectorAll("[data-hld-jump]").forEach((el) => {
      el.addEventListener("click", () => {
        const h = textHls.find((x) => x.id === el.dataset.hldJump);
        if (h) jumpToTextHighlight(h);
      });
    });
    $("drawer-content").querySelectorAll("[data-hld-recolor]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await postJson(
          `/api/highlights/${encodeURIComponent(btn.dataset.hldRecolor)}`,
          { color: btn.dataset.hldColor, expected_rev: getRev() },
          { method: "PATCH", okMsg: L("已切换高亮颜色", "Highlight color updated") }
        );
      });
    });
    $("drawer-content").querySelectorAll("[data-hld-edit-note]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const hid = btn.dataset.hldEditNote;
        const h = textHls.find((x) => x.id === hid);
        const card = $("drawer-content").querySelector(`[data-hld-card="${CSS.escape(hid)}"]`);
        if (!h || !card || card.querySelector(".hld-inline-edit")) return;
        const form = document.createElement("form");
        form.className = "hld-inline-edit";
        form.style.cssText = "display:flex;gap:6px;margin-top:4px;";
        form.innerHTML = `
          <input type="text" class="hl-pop-note-input" style="min-width:0;flex:1;" value="${esc(h.note || "")}" placeholder="${L("输入批注...", "Enter note...")}" maxlength="500" />
          <button type="submit" class="btn btn-sm btn-primary">${L("保存", "Save")}</button>
          <button type="button" class="btn btn-sm btn-ghost hld-cancel">${L("取消", "Cancel")}</button>`;
        card.appendChild(form);
        const inp = form.querySelector("input");
        form.querySelector(".hld-cancel").addEventListener("click", () => form.remove());
        form.addEventListener("submit", async (e) => {
          e.preventDefault();
          await postJson(
            `/api/highlights/${encodeURIComponent(hid)}`,
            { note: inp.value.trim(), expected_rev: getRev() },
            { method: "PATCH", okMsg: L("已更新批注", "Annotation updated") }
          );
        });
        inp.focus();
      });
    });
    $("drawer-content").querySelectorAll("[data-hld-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await postJson(
          `/api/highlights/${encodeURIComponent(btn.dataset.hldDel)}`,
          { expected_rev: getRev() },
          { method: "DELETE", okMsg: L("已删除划词高亮", "Highlight deleted") }
        );
      });
    });

    openDrawerShell();
  }

  function buildDrawerToc(drawerEl) {
    if (!drawerEl) return;
    const targets = [...drawerEl.querySelectorAll("[data-toc-label]")];
    if (targets.length < 3) return;
    targets.forEach((el, idx) => {
      if (!el.id) el.id = `dsec-${idx}`;
    });
    const nav = document.createElement("nav");
    nav.className = "drawer-toc";
    nav.setAttribute("aria-label", L("抽屉章节导航", "Drawer section navigation"));
    nav.innerHTML = targets.map((el) => `
      <button type="button" class="drawer-toc-btn" data-toc-target="${esc(el.id)}">${esc(el.dataset.tocLabel)}</button>
    `).join("");
    drawerEl.prepend(nav);
    nav.querySelectorAll("[data-toc-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = document.getElementById(btn.dataset.tocTarget);
        if (!target) return;
        if (target.tagName === "DETAILS") target.open = true;
        const tocH = nav.offsetHeight || 38;
        const top = Math.max(0, target.offsetTop - tocH - 12);
        drawerEl.scrollTo({ top, behavior: "smooth" });
      });
    });
  }

  function getBranchBeliefs(branchId) {
    return getBeliefs().filter((bel) => Array.isArray(bel.branch_ids) && bel.branch_ids.includes(branchId));
  }

  function beliefStatusBadge(status) {
    const map = {
      supported:  { zh: "✓ 已支持", en: "✓ Supported",  cls: "pill-done" },
      weakened:   { zh: "⚠ 证据动摇", en: "⚠ Weakened", cls: "pill-queued" },
      refuted:    { zh: "✗ 已证伪", en: "✗ Refuted",    cls: "pill-failed" },
      superseded: { zh: "↪ 已替代", en: "↪ Superseded", cls: "pill-paused" },
      hypothesis: { zh: "🔬 待验证", en: "🔬 Hypothesis", cls: "pill-planned" },
    };
    const info = map[status] || map.hypothesis;
    return { label: L(info.zh, info.en), cls: info.cls };
  }

  function getSessions() {
    return (ui.payload && Array.isArray(ui.payload.sessions)) ? ui.payload.sessions : [];
  }

  function getEvents() {
    return (ui.payload && Array.isArray(ui.payload.recent_events)) ? ui.payload.recent_events : [];
  }

  function getNodeMap() {
    const m = new Map();
    for (const n of getNodes()) m.set(n.id, n);
    return m;
  }

  function getDiscoveredMap() {
    const m = new Map();
    for (const d of getDiscoveredNodes()) m.set(d.id, d);
    return m;
  }

  function getBranchMap() {
    const m = new Map();
    for (const b of getBranches()) m.set(b.id, b);
    return m;
  }

  function getSessionMap() {
    const m = new Map();
    for (const s of getSessions()) {
      if (s && s.session_id) m.set(s.session_id, s);
    }
    return m;
  }

  function plainName(n) {
    if (!n) return "";
    return n.plain_name || n.short_label || n.title || n.id;
  }

  function normBranchStatus(status) {
    if (!status) return "planned";
    return status === "done" ? "completed" : status;
  }

  function isGraveNode(n) {
    return Boolean(n && (n.is_graveyard || n.status === "invalidated"));
  }

  function isPartialNode(n) {
    const pm = getMeta().primary_metric;
    const m = (n && n.metrics) || {};
    const comp = m[pm.completed_key || "completed"];
    const total = m[pm.denominator_key || "total"];
    if (isNum(comp) && isNum(total) && comp > 0 && comp < total) return true;
    return Boolean(n && (n.confidence === "partial" || n.status === "running"));
  }

  function isSmallSampleNode(n) {
    const meta = getMeta();
    const threshold = Number(meta.small_sample_threshold || 0);
    const denomKey = meta.primary_metric.denominator_key || "total";
    const total = (n && n.metrics) ? n.metrics[denomKey] : null;
    if (n && n.confidence === "smoke") return true;
    return threshold > 0 && isNum(total) && total > 0 && total < threshold;
  }

  function getBaselineNode() {
    const nodes = getNodes();
    const ns = getNorthStar();
    if (ns.baseline_id) {
      const hit = nodes.find((n) => n.id === ns.baseline_id);
      if (hit) return hit;
    }
    return nodes.find((n) => n.is_baseline) || null;
  }

  function effectiveDenom(node) {
    const pm = getMeta().primary_metric;
    if (pm.kind !== "ratio") return null;
    const m = (node && node.metrics) || {};
    const comp = m[pm.completed_key || "completed"];
    const total = m[pm.denominator_key || "total"];
    if (isNum(comp) && comp > 0 && isNum(total) && comp < total) return comp;
    return isNum(total) && total > 0 ? total : null;
  }

  function primaryScore(node) {
    const pm = getMeta().primary_metric;
    const m = (node && node.metrics) || {};
    const num = m[pm.numerator_key];
    if (!isNum(num)) return null;
    if (pm.kind === "scalar") return num;
    const denom = effectiveDenom(node);
    if (!denom) return null;
    return pm.format === "percent" ? (num / denom) * 100 : (num / denom);
  }

  function fmtPrimaryShort(node) {
    const pm = getMeta().primary_metric;
    const m = (node && node.metrics) || {};
    const num = m[pm.numerator_key];
    if (!isNum(num)) return "—";
    if (pm.kind === "scalar") {
      return `${Number.isInteger(num) ? num : num.toFixed(2)}${pm.unit || ""}`;
    }
    const denom = effectiveDenom(node);
    return denom !== null ? `${num}/${denom}` : String(num);
  }

  function fmtPrimaryLabel(node) {
    const pm = getMeta().primary_metric;
    const m = (node && node.metrics) || {};
    const num = m[pm.numerator_key];
    if (!isNum(num)) return "—";
    if (pm.kind === "scalar") {
      return `${Number.isInteger(num) ? num : num.toFixed(2)}${pm.unit || ""}`;
    }
    const denom = effectiveDenom(node);
    const val = primaryScore(node);
    if (denom === null || val === null) return String(num);
    const total = m[pm.denominator_key || "total"];
    const rateStr = pm.format === "percent" ? `${val.toFixed(1)}%` : `${val.toFixed(2)}${pm.unit || ""}`;
    const partial = isPartialNode(node) && isNum(total) && denom < total;
    if (partial) {
      return `${num}/${denom} (${rateStr} · ${L(`已跑 ${denom}/${total}`, `${denom}/${total} run`)})`;
    }
    return `${num}/${denom} (${rateStr})`;
  }

  function fmtSecondaryVal(node, sec) {
    const m = (node && node.metrics) || {};
    const v = m[sec.key];
    if (!isNum(v)) return "—";
    const dec = typeof sec.decimals === "number" ? sec.decimals : 1;
    const numStr = v === 0 && sec.prefix === "$" ? "0" : v.toFixed(dec);
    return `${sec.prefix || ""}${numStr}${sec.suffix || ""}`;
  }

  function fmtSecondarySummary(node, limit = 2) {
    const secs = getMeta().secondary_metrics.slice(0, limit);
    return secs
      .map((sec) => {
        const v = node && node.metrics ? node.metrics[sec.key] : null;
        return isNum(v) ? fmtSecondaryVal(node, sec) : null;
      })
      .filter(Boolean);
  }

  function getOutcomeBadge(node) {
    const zhToEn = {
      "运行中": "Running",
      "已完成": "Done",
      "已阻断": "Blocked",
      "失败": "Failed",
      "已暂停": "Paused",
      "排队中": "Queued",
      "计划中": "Planned",
      "已作废": "Invalidated",
    };
    if (node && node.outcome_badge && node.outcome_badge.text) {
      const tone = node.outcome_badge.tone || "muted";
      const rawTxt = node.outcome_badge.text;
      const text = isEn() ? (zhToEn[rawTxt] || rawTxt) : rawTxt;
      return { text, cls: `pill-${tone}` };
    }
    const st = node && node.status;
    const sm = NODE_STATUS_META[st] || NODE_STATUS_META.paused;
    return { text: nodeStatusLabel(st || "paused"), cls: sm.pill };
  }

  function formatBranchRationale(b) {
    return (b && (b.rationale || b.trigger)) || "";
  }

  function formatBranchChanges(b) {
    return (b && (b.changes || b.key_change)) || "";
  }

  function parseFindingItem(item) {
    if (item && typeof item === "object") {
      const tag = String(item.tag || "").trim();
      const headline = String(item.headline || item.title || item.summary || "").trim();
      const detail = String(item.detail || item.body || item.text || item.evidence || "").trim();
      if (!headline && !detail) return null;
      return { tag, headline, detail };
    }
    if (typeof item === "string") {
      const s = item.trim();
      if (!s) return null;
      const m = s.match(/^【([^】]{1,16})】\s*(.+)$/);
      if (m) {
        const tag = m[1].trim();
        const rest = m[2].trim();
        const sepIdx = rest.search(/[：:]/);
        if (sepIdx > 0 && sepIdx <= 42) {
          return {
            tag,
            headline: rest.slice(0, sepIdx).trim(),
            detail: rest.slice(sepIdx + 1).trim(),
          };
        }
        return { tag, headline: rest, detail: "" };
      }
      return { tag: "", headline: "", detail: s };
    }
    return null;
  }

  function findingToText(item) {
    const p = parseFindingItem(item);
    if (!p) return "";
    const prefix = p.tag ? `【${p.tag}】` : "";
    if (p.headline && p.detail) return `${prefix}${p.headline}：${p.detail}`;
    return `${prefix}${p.headline || p.detail}`;
  }

  function parseFindingLineInput(line) {
    const s = String(line || "").trim();
    if (!s) return null;
    const m = s.match(/^【([^】]{1,16})】\s*(.+)$/);
    if (m) {
      const tag = m[1].trim();
      const rest = m[2].trim();
      const sepIdx = rest.search(/[：:]/);
      if (sepIdx > 0) {
        const hl = rest.slice(0, sepIdx).trim();
        const dt = rest.slice(sepIdx + 1).trim();
        return dt ? { tag, headline: hl, detail: dt } : { tag, headline: hl };
      }
      return { tag, headline: rest };
    }
    return s;
  }

  function getBranchFindings(b) {
    if (!b) return [];
    const raw = Array.isArray(b.findings) ? b.findings : (Array.isArray(b.key_details) ? b.key_details : []);
    return raw.filter((x) => parseFindingItem(x) !== null);
  }

  function getBranchExecutionNotes(b) {
    if (!b || !Array.isArray(b.execution_notes)) return [];
    return b.execution_notes.filter((x) => typeof x === "string" && x.trim()).map((x) => x.trim());
  }

  function getBranchPurpose(b) {
    if (!b) return "";
    const p = typeof b.purpose === "string" ? b.purpose.trim() : "";
    return p || formatBranchRationale(b) || String(b.subtitle || "").trim() || "";
  }

  function getBranchTakeaway(b) {
    if (!b) return "";
    const t = typeof b.takeaway === "string" ? b.takeaway.trim() : "";
    if (t) return t;
    const findings = getBranchFindings(b);
    if (!findings.length) return "";
    const first = parseFindingItem(findings[0]);
    if (!first) return "";
    if (first.headline) return first.tag ? `【${first.tag}】${first.headline}` : first.headline;
    return first.detail || "";
  }

  function findingTagTone(tag) {
    const t = String(tag || "").trim().toLowerCase();
    if (!t) return "slate";
    if (["证伪", "风险", "失败", "警示", "falsified", "risk"].includes(t)) return "rose";
    if (["结论", "突破", "验证", "conclusion", "confirmed"].includes(t)) return "emerald";
    if (["决策", "变轨", "方案", "decision", "pivot"].includes(t)) return "sky";
    if (["根因", "归因", "root", "cause"].includes(t)) return "amber";
    if (["机制", "规律", "mechanism", "insight"].includes(t)) return "indigo";
    return "slate";
  }

  function renderFindingsList(findings, { compact = false } = {}) {
    const parsed = (Array.isArray(findings) ? findings : []).map(parseFindingItem).filter(Boolean);
    if (!parsed.length) return "";
    return `
      <ul class="detail-list finding-list ${compact ? "is-compact" : ""}">
        ${parsed.map((f) => {
          const tone = findingTagTone(f.tag);
          if (f.tag || f.headline) {
            return `
              <li class="finding-item has-struct">
                ${f.tag ? `<span class="finding-tag ft-${tone}">${esc(f.tag)}</span>` : ""}
                <div class="finding-body">
                  ${f.headline ? `<strong class="finding-hl">${esc(f.headline)}</strong>` : ""}${f.headline && f.detail ? `<span class="finding-sep">：</span>` : ""}${f.detail ? `<span class="finding-dt">${esc(f.detail)}</span>` : ""}
                </div>
              </li>`;
          }
          return `<li class="finding-item is-plain"><span class="finding-dt">${esc(f.detail)}</span></li>`;
        }).join("")}
      </ul>`;
  }

  function collectNodeChain(rootId) {
    const parentsOf = new Map();
    for (const n of getNodes()) parentsOf.set(n.id, Array.isArray(n.parents) ? n.parents.slice() : []);
    const up = new Set([rootId]);
    const q = [rootId];
    while (q.length) {
      const cur = q.shift();
      for (const p of parentsOf.get(cur) || []) {
        if (!up.has(p)) { up.add(p); q.push(p); }
      }
    }
    return up;
  }

  function collectBranchDescendants(branchId) {
    const childrenMap = new Map();
    for (const b of getBranches()) {
      if (b.parent_id) {
        if (!childrenMap.has(b.parent_id)) childrenMap.set(b.parent_id, []);
        childrenMap.get(b.parent_id).push(b.id);
      }
    }
    const desc = new Set();
    const stack = [...(childrenMap.get(branchId) || [])];
    while (stack.length) {
      const cur = stack.pop();
      if (desc.has(cur)) continue;
      desc.add(cur);
      for (const ch of childrenMap.get(cur) || []) stack.push(ch);
    }
    return desc;
  }

  function switchTab(tabName) {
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
  }

  /* ---------- Header & Global Error ---------- */
  function renderHeader() {
    const meta = getMeta();
    const st = (ui.payload && ui.payload.state) || {};
    const live = ui.payload && ui.payload.live;
    const ghosts = (ui.payload && ui.payload.ghost_queues) || [];
    const discovered = getDiscoveredNodes();
    const queues = (ui.payload && ui.payload.queues) || [];
    const graveCount = getNodes().filter(isGraveNode).length;
    const sessions = getSessions();
    const activeSessions = sessions.filter((s) => s.status === "active");
    const hasStaleSession = activeSessions.some((s) => s.is_stale);

    const displayTitle = meta.title || st.title || meta.project || st.project || "Experiment Cockpit";
    $("app-title").textContent = displayTitle;
    document.title = displayTitle;

    const ovBtn = $("tab-btn-overview");
    if (ovBtn) {
      ovBtn.style.display = hasOverview() ? "inline-flex" : "none";
      ovBtn.textContent = meta.tab_labels.overview || DEFAULT_META.tab_labels.overview;
    }
    $("tab-btn-tree").textContent = meta.tab_labels.tree || DEFAULT_META.tab_labels.tree;
    $("tab-btn-compare").textContent = meta.tab_labels.compare || DEFAULT_META.tab_labels.compare;
    $("tab-label-ops").textContent = meta.tab_labels.ops || DEFAULT_META.tab_labels.ops;

    const glossBtn = $("btn-glossary");
    if (glossBtn) glossBtn.style.display = getGlossary().length > 0 ? "flex" : "none";
    const hlBtn = $("btn-highlights");
    const hlBadge = $("hl-count-badge");
    if (hlBtn) {
      const hlTotal = getHighlightedBranches().length + getHighlightedNodes().length + getTextHighlights().length;
      hlBtn.classList.toggle("has-hl", hlTotal > 0);
      const lblEl = hlBtn.querySelector(".hl-btn-label");
      if (lblEl) lblEl.textContent = L("★ 重点收藏", "★ Starred Focus");
      if (hlBadge) {
        hlBadge.style.display = hlTotal > 0 ? "inline-flex" : "none";
        hlBadge.textContent = String(hlTotal);
      }
    }
    const langBtn = $("btn-lang");
    if (langBtn) langBtn.style.display = meta.hide_lang_toggle ? "none" : "flex";

    if (!ui.refreshing) {
      $("refresh-label").textContent = meta.refresh_button_label || L("同步", "Sync");
    }

    const sessPill = $("btn-sessions");
    if (sessPill) {
      sessPill.style.display = activeSessions.length > 0 ? "inline-flex" : "none";
    }
    $("sessions-pill-text").textContent = L(`${activeSessions.length} 活跃会话`, `${activeSessions.length} Active`);
    $("sessions-stale-dot").style.display = hasStaleSession ? "inline-block" : "none";

    const topNewBtn = $("btn-top-new-branch");
    if (topNewBtn) topNewBtn.style.display = ui.staticMode ? "none" : "inline-flex";

    const staticPill = $("static-pill");
    if (ui.staticMode) {
      staticPill.style.display = "inline-flex";
      const expAt = ui.payload && ui.payload.exported_at ? fmtClock(ui.payload.exported_at) : "";
      staticPill.textContent = expAt ? L(`静态快照 · ${expAt}`, `Snapshot · ${expAt}`) : L("静态快照", "Snapshot");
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
    fresh.className = "freshness mono";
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

  /* ---------- Server-Computed Research Diagnostics (Single Source of Truth in labtree/memory.py) ---------- */
  function getServerDiagnostics() {
    const d = ui.payload && ui.payload.diagnostics;
    return (d && typeof d === "object") ? d : null;
  }

  function getExplorationAxes() {
    const diag = getServerDiagnostics();
    if (diag && Array.isArray(diag.axes_defs) && diag.axes_defs.length) {
      return diag.axes_defs.map((a) => ({
        id: String(a.id || "").trim().toLowerCase(),
        label: String(a.label || a.id),
        en: String(a.en || a.label || a.id),
        desc: String(a.desc || ""),
      }));
    }
    const raw = ui.payload && ui.payload.state && ui.payload.state.exploration_axes;
    const fallback = [
      { id: "model",     label: "模型架构",   en: "Model / Arch",      desc: "Backbone, architecture, or scale changes" },
      { id: "data",      label: "数据与特征", en: "Data / Features",   desc: "Dataset filtering, augmentation, or mixing" },
      { id: "objective", label: "目标与损失", en: "Objective / Loss",  desc: "Loss function, reward shaping, or regularization" },
      { id: "hparam",    label: "超参与预算", en: "Hyperparams",       desc: "Learning rate, batch size, token/time budgets" },
      { id: "strategy",  label: "策略与编排", en: "Strategy / Policy", desc: "Routing, prompting, decoding, or search policy" },
      { id: "infra",     label: "工程与系统", en: "Infra / Systems",   desc: "Runtime stability, concurrency, or sandbox fixes" },
      { id: "eval",      label: "评测与口径", en: "Eval / Metrics",    desc: "Held-out splits, leak audits, statistical gates" },
    ];
    const list = (Array.isArray(raw) && raw.length) ? raw : fallback;
    return list.filter((a) => a && a.id).map((a) => ({
      id: String(a.id).trim().toLowerCase(),
      label: String(a.label || a.id),
      en: String(a.en || a.label || a.id),
      desc: String(a.desc || ""),
    }));
  }

  function axisLabelById(axisId) {
    const k = String(axisId || "").trim().toLowerCase();
    const hit = getExplorationAxes().find((a) => a.id === k);
    return hit ? L(hit.label, hit.en) : k;
  }

  /* ① SGD Signal-to-Noise Badge (Zero fabricated p/std; preserves effectiveDenom) */
  function resolveNodeSignal(node) {
    if (!node) return null;
    const pm = getMeta().primary_metric;
    const compKey = pm.completed_key || "completed";
    const m = node.metrics || {};
    const comp = m[compKey];
    const st = String(node.status || "");
    const sig = (node.signal && typeof node.signal === "object") ? node.signal : null;
    if (sig && sig.tier) {
      return { ...sig, tier: String(sig.tier).toLowerCase() };
    }
    if (isGraveNode(node)) return { tier: "invalidated", verdict: node.graveyard_reason || L("已作废", "Invalidated") };
    if ((st === "planned" || st === "queued" || st === "paused") && (!isNum(comp) || comp <= 0) && primaryScore(node) === null) {
      return null;
    }
    const nVal = effectiveDenom(node);
    if (st === "failed" || st === "blocked") {
      return { tier: "falsified", n: nVal, verdict: node.confidence_label || L("未过门控 / 阻断", "Blocked / Failed") };
    }
    if (isPartialNode(node) || isSmallSampleNode(node)) {
      return { tier: "noisy_probe", n: nVal, verdict: L("小样本或进行中，暂不宜直接拍板", "Small/in-flight probe; do not over-index") };
    }
    if (activeCaveats(node).length > 0) {
      return { tier: "directional", n: nVal, verdict: activeCaveats(node)[0] };
    }
    if (primaryScore(node) !== null) {
      return { tier: "confirmed", n: nVal, verdict: node.confidence_label || L("完整实测样本", "Full verified run") };
    }
    return null;
  }

  function renderSignalPill(node, opts = {}) {
    const sig = resolveNodeSignal(node);
    if (!sig) return "";
    const metaMap = {
      confirmed:   { icon: "●", zh: "已确证", en: "Confirmed" },
      directional: { icon: "◐", zh: "趋势",   en: "Directional" },
      noisy_probe: { icon: "◔", zh: "探针",   en: "Probe" },
      falsified:   { icon: "✕", zh: "未过门控", en: "Falsified" },
      invalidated: { icon: "✕", zh: "已作废", en: "Invalidated" },
    };
    const info = metaMap[sig.tier] || metaMap.directional;
    let suffix = "";
    if (!opts.compact) {
      if (sig.p_value !== undefined && sig.p_value !== null && sig.p_value !== "") {
        suffix = ` p=${sig.p_value}`;
      } else if (isNum(sig.n) && sig.n > 0) {
        suffix = ` n=${sig.n}`;
      }
    }
    const tipParts = [
      sig.verdict || "",
      isNum(sig.n) ? `n=${sig.n}${sig.n_units ? ` ${sig.n_units}` : ""}` : "",
      sig.delta ? `Δ=${sig.delta}` : "",
      sig.std ? `std=${sig.std}` : "",
      (sig.p_value !== undefined && sig.p_value !== null && sig.p_value !== "") ? `${sig.test_name ? `${sig.test_name} ` : ""}p=${sig.p_value}` : "",
      sig.ci_95 ? `95%CI=${sig.ci_95}` : "",
    ].filter(Boolean);
    return `<span class="snr-pill snr-${esc(sig.tier)} mono" title="${esc(tipParts.join(" · "))}">${info.icon} ${L(info.zh, info.en)}${esc(suffix)}</span>`;
  }

  /* Server-backed exploration coverage reader (single source of truth in labtree/memory.py) */
  function getCoverageDiagnostics() {
    const diag = getServerDiagnostics();
    if (diag && diag.coverage && Array.isArray(diag.coverage.axes)) {
      const cov = diag.coverage;
      const axes = cov.axes.map((ax) => ({
        ...ax,
        dots: Array.isArray(ax.dots) ? ax.dots : [],
      }));
      return {
        hasAxes: Boolean(cov.has_axes || cov.has_axes_tagged || Number(cov.tagged_branches || 0) > 0),
        tagged: Number(cov.tagged_branches || 0),
        totalBranches: Number(cov.total_branches || getBranches().length),
        covered: Number(cov.covered_count ?? cov.covered ?? 0),
        totalAxes: Number(cov.total_axes || axes.length),
        collinear: axes.filter((a) => a.status === "collinear"),
        blank: axes.filter((a) => a.status === "blank"),
        axes,
      };
    }
    const defs = getExplorationAxes().map((ad) => ({
      ...ad, total: 0, completed: 0, running: 0, planned: 0, positive: 0, diminishing: 0, share: 0, status: "blank", dots: [],
    }));
    return { hasAxes: false, tagged: 0, totalBranches: getBranches().length, covered: 0, totalAxes: defs.length, collinear: [], blank: defs, axes: defs };
  }

  /* ③ AdamW Step-Plan Ranking (NO fake decimal ROI shown in UI; plain-language tier only!) */
  function computeStepPlanVerdict(branch) {
    const sp = (branch && branch.step_plan && typeof branch.step_plan === "object") ? branch.step_plan : null;
    if (!sp) return { score: -1, tier: "missing", label: L("待补录", "TBD"), pillCls: "pill-muted" };
    const gs = isNum(sp.gain_score) ? sp.gain_score : null;
    const cs = isNum(sp.cost_score) ? sp.cost_score : null;
    if (gs === null || cs === null) {
      return { score: 0, tier: "missing", label: L("待补录", "TBD"), pillCls: "pill-muted" };
    }
    const rf = sp.risk_level === "high" ? 2.5 : (sp.risk_level === "medium" ? 1.6 : 1.0);
    const internalRank = gs / Math.sqrt(Math.max(1, cs) * rf);
    if (internalRank >= 2.2) return { score: internalRank, tier: "high", label: L("高性价比优先", "High Value"), pillCls: "pill-done" };
    if (internalRank >= 1.3) return { score: internalRank, tier: "probe", label: L("先小步探路", "Small Probe First"), pillCls: "pill-running" };
    return { score: internalRank, tier: "defer", label: L("高风险暂缓", "High Risk · Defer"), pillCls: "pill-queued" };
  }

  function renderStepPlanGatesHtml(branch, nodeMap) {
    const sp = (branch && branch.step_plan && typeof branch.step_plan === "object") ? branch.step_plan : {};
    const anchorRaw = String(sp.rollback_anchor || "").trim();
    const anchorToken = anchorRaw.split(/[\s/(（·]+/)[0];
    const anchorNode = anchorToken && nodeMap.has(anchorToken) ? nodeMap.get(anchorToken) : null;
    const anchorHtml = anchorRaw
      ? (anchorNode
        ? `<button type="button" class="parent-link-chip" data-open-node="${esc(anchorNode.id)}" style="margin-top:2px;">⚓ ${esc(anchorRaw)}</button>`
        : `<div class="step-gate-v">${esc(anchorRaw)}</div>`)
      : `<div class="step-gate-v is-missing">${L("待补录", "TBD")}</div>`;

    const gateCell = (k, val) => `
      <div class="step-gate-box">
        <span class="step-gate-k">${k}</span>
        ${val ? `<div class="step-gate-v">${esc(val)}</div>` : `<div class="step-gate-v is-missing">${L("待补录", "TBD")}</div>`}
      </div>`;

    return `
      <div class="step-gates-4">
        ${gateCell(L("① 预热探针", "① Warmup Probe"), sp.warmup_probe)}
        ${gateCell(L("② 全量步长", "② Full Step"), sp.full_step)}
        ${gateCell(L("③ 止损红线", "③ Stop-Loss Gate"), sp.stop_loss_gate)}
        <div class="step-gate-box">
          <span class="step-gate-k">${L("④ 回滚锚点", "④ Rollback Anchor")}</span>
          ${anchorHtml}
        </div>
      </div>`;
  }

  /* ② Momentum Chain (Auto parent -> child trajectory) */
  function computeMomentumChain(branchId) {
    const bMap = getBranchMap();
    const chain = [];
    const seen = new Set();
    let cur = bMap.get(branchId);
    while (cur && !seen.has(cur.id)) {
      seen.add(cur.id);
      chain.unshift(cur);
      cur = cur.parent_id ? bMap.get(cur.parent_id) : null;
    }
    const negSet = new Set();
    for (const bel of getBeliefs()) {
      if (bel.status === "refuted" || bel.status === "weakened") {
        (bel.branch_ids || []).forEach((bid) => negSet.add(bid));
      }
    }
    let posCnt = 0;
    let negCnt = 0;
    const hops = chain.map((b) => {
      const st = normBranchStatus(b.status);
      let dir = "neutral";
      if (st === "failed" || st === "abandoned" || negSet.has(b.id)) { dir = "neg"; negCnt += 1; }
      else if (st === "completed") { dir = "pos"; posCnt += 1; }
      return { id: b.id, title: b.title || b.id, status: st, dir };
    });
    let label = L("◎ 初始探索段", "◎ Initial Exploration");
    let tone = "pill-muted";
    if (hops.length >= 2) {
      if (posCnt >= 2 && negCnt === 0) { label = L("↗ 持续正向加速", "↗ Positive Momentum"); tone = "pill-done"; }
      else if (negCnt >= 2 && posCnt === 0) { label = L("━ 停滞归零警戒", "━ Diminishing / Stalled"); tone = "pill-failed"; }
      else if (posCnt >= 1 && negCnt >= 1) { label = L("⇄ 震荡变轨", "⇄ Oscillating Pivot"); tone = "pill-queued"; }
    }
    return { hops, label, tone };
  }

  /* Server-backed Pre-Flight & Hygiene readers (never surface pre-flight alerts on completed/abandoned/failed branches) */
  function getAllPreflightWarnings() {
    const diag = getServerDiagnostics();
    const list = (diag && Array.isArray(diag.preflight)) ? diag.preflight : [];
    const bMap = getBranchMap();
    return list.filter((w) => {
      if (!w || !w.branch_id) return false;
      const br = bMap.get(w.branch_id);
      if (!br) return false;
      const st = normBranchStatus(br.status);
      return st === "running" || st === "planned" || st === "paused";
    });
  }

  function getBranchPreflightWarnings(branch) {
    if (!branch) return [];
    const st = normBranchStatus(branch.status);
    if (st === "completed" || st === "abandoned" || st === "failed") return [];
    return getAllPreflightWarnings().filter((w) => w.branch_id === branch.id);
  }

  function getHygieneItems() {
    const diag = getServerDiagnostics();
    return (diag && Array.isArray(diag.hygiene)) ? diag.hygiene : [];
  }

  function isDiagPanelOpen() {
    return ui.diagOpen === true;
  }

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
    if (filterKey === "p0") return b.priority === "P0" && st !== "abandoned" && st !== "failed";
    if (filterKey === "running") return st === "running";
    if (filterKey === "pending") return st === "planned" || st === "paused";
    if (filterKey === "completed") return st === "completed";
    if (filterKey === "negative") return st === "failed" || st === "abandoned";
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

  async function copyResearchBrief() {
    const text = _cachedBriefText || await fetchResearchBrief(2400);
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      showToast(L("📋 已复制研究简报（≤500 token，可直接粘贴给 Agent / 团队）", "📋 Copied research brief to clipboard"));
    } catch (_err) {
      showToast(L("复制失败：请检查浏览器剪贴板权限", "Copy failed: check clipboard permissions"));
    }
  }

  /* ---------- TAB 0: 接手必读 / 项目总览 ---------- */
  function _ovToneColors(tone) {
    const map = {
      sky:     { stroke: "var(--sky)",     fill: "var(--sky-bg)",     text: "var(--pill-run-text)" },
      emerald: { stroke: "var(--emerald)", fill: "var(--emerald-bg)", text: "var(--pill-done-text)" },
      amber:   { stroke: "var(--amber)",   fill: "var(--amber-bg)",   text: "var(--pill-p0-text)" },
      rose:    { stroke: "var(--rose)",    fill: "var(--rose-bg)",    text: "var(--pill-fail-text)" },
      indigo:  { stroke: "var(--indigo)",  fill: "var(--indigo-bg)",  text: "var(--pill-plan-text)" },
      champ:   { stroke: "var(--emerald)", fill: "var(--emerald-bg)", text: "var(--pill-done-text)" },
      done:    { stroke: "var(--emerald)", fill: "var(--emerald-bg)", text: "var(--pill-done-text)" },
      neg:     { stroke: "var(--rose)",    fill: "var(--rose-bg)",    text: "var(--pill-fail-text)" },
      warn:    { stroke: "var(--amber)",   fill: "var(--amber-bg)",   text: "var(--pill-p0-text)" },
      plan:    { stroke: "var(--indigo)",  fill: "var(--indigo-bg)",  text: "var(--pill-plan-text)" },
    };
    return map[tone] || { stroke: "var(--border-strong)", fill: "var(--surface-sub)", text: "var(--text-strong)" };
  }

  function _svgWrapLines(text, maxChars) {
    const s = String(text || "").trim();
    if (!s) return [];
    // Tokenize into ASCII words/numbers (never split mid-word like $4.75 or K=14 or initial.patch) and individual CJK/space chars
    const tokens = s.match(/[A-Za-z0-9_$%.:=+\-/]+|\s+|[^\sA-Za-z0-9_$%.:=+\-/]/g) || [s];
    const tokenW = (tok) => {
      let w = 0;
      for (const ch of tok) w += ch.charCodeAt(0) > 127 ? 1 : 0.56;
      return w;
    };
    const out = [];
    let cur = "";
    let weight = 0;
    for (const tok of tokens) {
      if (!cur && /^\s+$/.test(tok)) continue;
      const w = tokenW(tok);
      if (cur && weight + w > maxChars && out.length < 2) {
        out.push(cur.trimEnd());
        cur = /^\s+$/.test(tok) ? "" : tok;
        weight = /^\s+$/.test(tok) ? 0 : w;
      } else {
        cur += tok;
        weight += w;
      }
    }
    if (cur.trim()) out.push(cur.trimEnd());
    return out.slice(0, 3);
  }

  function renderSingleOverviewDiagram(diag, idx) {
    if (!diag || typeof diag !== "object") return "";
    const kind = diag.kind || "flow";
    const mkId = `ov-arr-${idx}`;
    const mkLoopId = `ov-arr-loop-${idx}`;
    let svgInner = "";
    let W = 1080;
    let H = 200;

    if (kind === "flow") {
      const nodes = Array.isArray(diag.nodes) ? diag.nodes : [];
      if (!nodes.length) return "";
      const hasLoop = Boolean(diag.loop_back && typeof diag.loop_back === "object");
      H = hasLoop ? 228 : 168;
      const padX = 24;
      const gap = 30;
      const cardW = Math.floor((W - padX * 2 - gap * (nodes.length - 1)) / nodes.length);
      const cardH = 118;
      const cardY = 24;

      const cardsHtml = nodes.map((nd, i) => {
        const x = padX + i * (cardW + gap);
        const tc = _ovToneColors(nd.tone);
        const titleLines = _svgWrapLines(nd.title || "", Math.max(8, Math.floor((cardW - 22) / 13)));
        const subLines = _svgWrapLines(nd.sub || "", Math.max(10, Math.floor((cardW - 22) / 11)));
        const arrowHtml = i < nodes.length - 1
          ? `<line x1="${x + cardW + 3}" y1="${cardY + cardH / 2}" x2="${x + cardW + gap - 5}" y2="${cardY + cardH / 2}" stroke="var(--sky)" stroke-width="2" marker-end="url(#${mkId})" />`
          : "";
        return `
          <g>
            <rect x="${x}" y="${cardY}" width="${cardW}" height="${cardH}" rx="12" fill="var(--card)" stroke="${tc.stroke}" stroke-width="1.6" />
            <rect x="${x}" y="${cardY}" width="${cardW}" height="24" rx="12" fill="${tc.fill}" />
            <rect x="${x}" y="${cardY + 14}" width="${cardW}" height="10" fill="${tc.fill}" />
            <text x="${x + 10}" y="${cardY + 16}" fill="${tc.text}" font-size="10.5" font-weight="700" class="mono">${esc(nd.step || `STEP ${i + 1}`)}</text>
            ${nd.metric ? `<text x="${x + cardW - 10}" y="${cardY + 16}" text-anchor="end" fill="${tc.text}" font-size="10" font-weight="650" class="mono">${esc(nd.metric)}</text>` : ""}
            ${titleLines.map((ln, li) => `<text x="${x + 11}" y="${cardY + 46 + li * 16}" fill="var(--text-strong)" font-size="13" font-weight="700">${esc(ln)}</text>`).join("")}
            ${subLines.map((ln, li) => `<text x="${x + 11}" y="${cardY + 48 + titleLines.length * 16 + li * 14}" fill="var(--text-2)" font-size="11">${esc(ln)}</text>`).join("")}
          </g>
          ${arrowHtml}`;
      }).join("");

      let loopHtml = "";
      if (hasLoop) {
        const fromIdx = typeof diag.loop_back.from === "number" ? diag.loop_back.from : (nodes.length - 1);
        const toIdx = typeof diag.loop_back.to === "number" ? diag.loop_back.to : 0;
        const fromX = padX + fromIdx * (cardW + gap) + cardW / 2;
        const toX = padX + toIdx * (cardW + gap) + cardW / 2;
        const yBot = cardY + cardH + 44;
        const midX = (fromX + toX) / 2;
        const lbl = diag.loop_back.label || "";
        const lblW = Math.min(540, Math.max(180, lbl.length * 11 + 26));
        loopHtml = `
          <path d="M ${fromX} ${cardY + cardH + 2} L ${fromX} ${yBot - 12} Q ${fromX} ${yBot} ${fromX - 12} ${yBot} L ${toX + 12} ${yBot} Q ${toX} ${yBot} ${toX} ${yBot - 12} L ${toX} ${cardY + cardH + 8}" fill="none" stroke="var(--emerald)" stroke-width="2" stroke-dasharray="6 4" marker-end="url(#${mkLoopId})" />
          ${lbl ? `
            <rect x="${midX - lblW / 2}" y="${yBot - 12}" width="${lblW}" height="22" rx="11" fill="var(--bg-elev)" stroke="var(--emerald-border)" stroke-width="1.2" />
            <text x="${midX}" y="${yBot + 3}" text-anchor="middle" fill="var(--pill-done-text)" font-size="11" font-weight="650">${esc(lbl)}</text>
          ` : ""}`;
      }
      svgInner = cardsHtml + loopHtml;
    } else if (kind === "compare_flow") {
      const lanes = Array.isArray(diag.lanes) ? diag.lanes : [];
      if (!lanes.length) return "";
      const laneH = 122;
      const laneGap = 16;
      H = lanes.length * laneH + (lanes.length - 1) * laneGap + 24;
      const padX = 18;
      const railW = 148;
      const outW = 168;
      const flowStart = padX + railW + 18;
      const flowEnd = W - padX - outW - 22;

      svgInner = lanes.map((lane, lIdx) => {
        const y0 = 12 + lIdx * (laneH + laneGap);
        const ltc = _ovToneColors(lane.tone || (lIdx === 0 ? "slate" : "emerald"));
        const nodes = Array.isArray(lane.nodes) ? lane.nodes : [];
        const gap = 22;
        const nCount = Math.max(1, nodes.length);
        const cardW = Math.floor((flowEnd - flowStart - gap * (nCount - 1)) / nCount);
        const cardH = 84;
        const cardY = y0 + (laneH - cardH) / 2;
        const midY = cardY + cardH / 2;

        const stepsHtml = nodes.map((nd, i) => {
          const x = flowStart + i * (cardW + gap);
          const ntc = _ovToneColors(nd.tone || lane.tone);
          const tLines = _svgWrapLines(nd.title || "", Math.max(7, Math.floor((cardW - 16) / 12.2)));
          const sLines = _svgWrapLines(nd.sub || "", Math.max(9, Math.floor((cardW - 16) / 10.2)));
          const arr = i < nodes.length - 1
            ? `<line x1="${x + cardW + 2}" y1="${midY}" x2="${x + cardW + gap - 5}" y2="${midY}" stroke="${ltc.stroke}" stroke-width="1.8" marker-end="url(#${mkId})" />`
            : `<line x1="${x + cardW + 2}" y1="${midY}" x2="${flowEnd + 16}" y2="${midY}" stroke="${ltc.stroke}" stroke-width="1.8" marker-end="url(#${mkId})" />`;
          return `
            <rect x="${x}" y="${cardY}" width="${cardW}" height="${cardH}" rx="9" fill="var(--card)" stroke="${ntc.stroke}" stroke-width="1.4" />
            ${tLines.map((ln, li) => `<text x="${x + 9}" y="${cardY + 24 + li * 15}" fill="var(--text-strong)" font-size="12" font-weight="700">${esc(ln)}</text>`).join("")}
            ${sLines.map((ln, li) => `<text x="${x + 9}" y="${cardY + 27 + tLines.length * 15 + li * 13}" fill="var(--text-2)" font-size="10.2">${esc(ln)}</text>`).join("")}
            ${arr}`;
        }).join("");

        const out = lane.outcome || {};
        const otc = _ovToneColors(out.tone || lane.tone);
        const outX = flowEnd + 22;
        const outLines = _svgWrapLines(out.label || "", 12);
        const outSubLines = _svgWrapLines(out.sub || "", 14);
        const laneTitleLines = _svgWrapLines(lane.label || "", 10);

        return `
          <g>
            <rect x="${padX}" y="${y0}" width="${W - padX * 2}" height="${laneH}" rx="12" fill="var(--surface-sub)" stroke="${ltc.stroke}" stroke-opacity="0.45" stroke-width="1.2" />
            <rect x="${padX + 10}" y="${cardY}" width="${railW - 10}" height="${cardH}" rx="9" fill="${ltc.fill}" stroke="${ltc.stroke}" stroke-width="1.4" />
            ${lane.badge ? `<text x="${padX + 20}" y="${cardY + 18}" fill="${ltc.text}" font-size="10" font-weight="700" class="mono">${esc(lane.badge)}</text>` : ""}
            ${laneTitleLines.map((ln, li) => `<text x="${padX + 20}" y="${cardY + 38 + li * 16}" fill="var(--text-strong)" font-size="12.5" font-weight="700">${esc(ln)}</text>`).join("")}
            ${stepsHtml}
            <rect x="${outX}" y="${cardY}" width="${outW}" height="${cardH}" rx="9" fill="${otc.fill}" stroke="${otc.stroke}" stroke-width="1.6" />
            ${outLines.map((ln, li) => `<text x="${outX + outW / 2}" y="${cardY + 31 + li * 16}" text-anchor="middle" fill="${otc.text}" font-size="12.2" font-weight="750">${esc(ln)}</text>`).join("")}
            ${outSubLines.map((ln, li) => `<text x="${outX + outW / 2}" y="${cardY + 34 + outLines.length * 16 + li * 13}" text-anchor="middle" fill="var(--text-2)" font-size="10.2">${esc(ln)}</text>`).join("")}
          </g>`;
      }).join("");
    } else if (kind === "timeline") {
      const steps = Array.isArray(diag.steps) ? diag.steps : [];
      if (!steps.length) return "";
      const edgePad = 92;
      const lineY = 66;
      const span = W - edgePad * 2;
      const stepRoom = steps.length > 1 ? (span / (steps.length - 1)) - 12 : span;
      const computed = steps.map((st, i) => {
        const cx = steps.length === 1 ? W / 2 : (edgePad + (span * i) / (steps.length - 1));
        const edgeRoom = Math.min(cx, W - cx) * 2 - 16;
        const maxSubChars = Math.max(9, Math.floor(Math.min(edgeRoom, stepRoom) / 10.8));
        const subLines = _svgWrapLines(st.sub || "", maxSubChars);
        return { st, cx, subLines };
      });
      const maxLines = Math.max(1, ...computed.map((c) => c.subLines.length));
      H = 148 + Math.max(0, maxLines - 2) * 14;
      const trackHtml = steps.length > 1
        ? `<line x1="${edgePad}" y1="${lineY}" x2="${W - edgePad}" y2="${lineY}" stroke="var(--border-strong)" stroke-width="2.5" stroke-dasharray="4 3" />`
        : "";
      const nodesHtml = computed.map(({ st, cx, subLines }, i) => {
        const tc = _ovToneColors(st.tone || "sky");
        const r = st.active ? 16 : 13.5;
        return `
          <g>
            ${st.metric ? `
              <rect x="${cx - 58}" y="10" width="116" height="24" rx="12" fill="${tc.fill}" stroke="${tc.stroke}" stroke-width="1.3" />
              <text x="${cx}" y="26" text-anchor="middle" fill="${tc.text}" font-size="11.5" font-weight="750" class="mono">${esc(st.metric)}</text>
            ` : ""}
            <circle cx="${cx}" cy="${lineY}" r="${r + 4}" fill="${tc.fill}" />
            <circle cx="${cx}" cy="${lineY}" r="${r}" fill="var(--bg-elev)" stroke="${tc.stroke}" stroke-width="${st.active ? 2.8 : 2}" />
            <text x="${cx}" y="${lineY + 3.5}" text-anchor="middle" fill="${tc.text}" font-size="9.5" font-weight="750" class="mono">${esc(st.gen || `${i + 1}`)}</text>
            <text x="${cx}" y="${lineY + 34}" text-anchor="middle" fill="var(--text-strong)" font-size="12.2" font-weight="700">${esc(st.label || "")}</text>
            ${subLines.map((ln, li) => `<text x="${cx}" y="${lineY + 50 + li * 14}" text-anchor="middle" fill="var(--text-2)" font-size="10.5">${esc(ln)}</text>`).join("")}
          </g>`;
      }).join("");
      svgInner = trackHtml + nodesHtml;
    }

    if (!svgInner) return "";
    return `
      <div class="panel ov-diagram-panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>${diag.icon ? `${esc(diag.icon)} ` : "🧭 "}${esc(diag.title || L("系统机制与演进图", "System Architecture & Flow"))}</span>
            ${diag.subtitle ? `<span class="panel-hint">${esc(diag.subtitle)}</span>` : ""}
          </div>
          ${diag.badge ? `<span class="pill pill-p0">${esc(diag.badge)}</span>` : ""}
        </div>
        <div class="ov-card-body">
          <div class="ov-svg-wrap">
            <svg class="ov-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(diag.title || "Flow diagram")}">
              <defs>
                <marker id="${mkId}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--sky)" />
                </marker>
                <marker id="${mkLoopId}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--emerald)" />
                </marker>
              </defs>
              ${svgInner}
            </svg>
          </div>
          ${diag.caption ? `<div class="ov-diagram-caption">${esc(diag.caption)}</div>` : ""}
        </div>
      </div>`;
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
    const msIcon = { achieved: "✅", active: "🔥", planned: "📋" };

    const gridHtml = ui.charterCollapsed ? "" : `
      <div class="ov-charter-grid">
        <div class="charter-quad q-motivation">
          <div class="cq-head">
            <span class="cq-label">🎯 ${L("立项动机 Motivation", "Motivation")}</span>
            ${motPts.length ? `<span class="pill pill-muted mono">${motPts.length} ${L("条痛点", "pts")}</span>` : ""}
          </div>
          ${mot.headline ? `<div class="cq-headline">${esc(mot.headline)}</div>` : `<div class="cq-empty">${L("待负责人补充", "TBD")}</div>`}
          ${visMotPts.length ? `
            <ul class="cq-list">
              ${visMotPts.map((pt) => `<li class="cq-item"><span class="cq-bullet">•</span><span class="cq-item-body">${esc(pt)}</span></li>`).join("")}
            </ul>` : ""}
          ${mot.source ? `<div class="cq-source">${L("来源：", "Source: ")}${esc(mot.source)}</div>` : ""}
        </div>

        <div class="charter-quad q-survey">
          <div class="cq-head">
            <span class="cq-label">🔍 ${L("前期调研 Survey", "Prior Survey")}</span>
            ${surItems.length ? `<span class="pill pill-muted mono">${surItems.length} ${L("项实证", "items")}</span>` : ""}
          </div>
          ${sur.headline ? `<div class="cq-headline">${esc(sur.headline)}</div>` : ""}
          ${visSur.length ? `
            <ul class="cq-list">
              ${visSur.map((it) => `
                <li class="cq-item">
                  <span class="cq-bullet">▸</span>
                  <span class="cq-item-body">
                    ${it.topic ? `<span class="cq-item-topic">${esc(it.topic)}</span>：` : ""}${esc(it.finding || "")}
                    ${it.takeaway ? `<span class="cq-takeaway"> → ${esc(it.takeaway)}</span>` : ""}
                  </span>
                </li>`).join("")}
            </ul>` : `<div class="cq-empty">${L("待负责人补充前期调研", "Survey TBD")}</div>`}
        </div>

        <div class="charter-quad q-consensus">
          <div class="cq-head">
            <span class="cq-label">🤝 ${L("团队共识与铁律 Consensus", "Consensus & Guardrails")}</span>
            ${conRules.length ? `<span class="pill pill-p0 mono">${lockedCnt}/${conRules.length} ${L("锁定", "locked")}</span>` : ""}
          </div>
          ${con.headline ? `<div class="cq-headline">${esc(con.headline)}</div>` : ""}
          ${visRules.length ? `
            <ul class="cq-list">
              ${visRules.map((r) => {
                const isEv = r && r.status === "evolving";
                return `
                  <li class="cq-item">
                    <span class="cq-tag ${isEv ? "is-evolving" : "is-locked"}">${isEv ? L("演进", "Evolving") : L("🔒 锁定", "🔒 Locked")}</span>
                    <span class="cq-item-body">${r.title ? `<span class="cq-item-topic">${esc(r.title)}</span>：` : ""}${esc(r.detail || "")}</span>
                  </li>`;
              }).join("")}
            </ul>` : `<div class="cq-empty">${L("待补充团队共识", "Consensus TBD")}</div>`}
        </div>

        <div class="charter-quad q-goals">
          <div class="cq-head">
            <span class="cq-label">🏁 ${L("阶段目标与非目标 Goals", "Goals & Non-Goals")}</span>
            ${msList.length ? `<span class="pill pill-done mono">${msList.length} ${L("里程碑", "milestones")}</span>` : ""}
          </div>
          ${goals.north_star ? `<div class="cq-headline">${esc(goals.north_star)}</div>` : ""}
          ${visMs.length ? `
            <ul class="cq-list">
              ${visMs.map((m) => {
                const st = (m && m.status) || "planned";
                return `
                  <li class="cq-item">
                    <span class="cq-tag is-${esc(st)}">${msIcon[st] || "📋"} ${esc(m.horizon || st)}</span>
                    <span class="cq-item-body"><span class="cq-item-topic">${esc(m.target || "")}</span>${m.metric ? ` · <span class="cq-takeaway">${esc(m.metric)}</span>` : ""}</span>
                  </li>`;
              }).join("")}
            </ul>` : ""}
          ${visNg.length ? `
            <div class="cq-nongoals">
              <b>🚫 ${L("非目标：", "Non-Goals: ")}</b>${esc(visNg.join("；"))}
            </div>` : ""}
        </div>
      </div>`;

    return `
      <div class="panel ov-charter-panel ${ui.charterCollapsed ? "is-collapsed" : ""}" id="ov-charter-panel">
        <div class="ov-charter-head">
          <div class="ov-charter-title">
            <span>📌 ${L("立项前置 · 动机 / 调研 / 共识 / 目标", "Project Charter · Motivation / Survey / Consensus / Goals")}</span>
            ${ch.updated_at ? `<span class="period-chip">${L("更新于", "Updated")} ${esc(ch.updated_at)}</span>` : ""}
          </div>
          <div class="ov-charter-actions">
            ${(!ui.charterCollapsed && hasMore) ? `
              <button type="button" class="btn btn-sm btn-ghost" id="btn-charter-more">
                ${showAll ? L("▴ 收紧摘要", "▴ Compact") : L("▾ 展开全部要点", "▾ Show All Items")}
              </button>` : ""}
            ${!ui.staticMode ? `<button type="button" class="btn btn-sm btn-ghost" id="btn-edit-charter">✏️ ${L("编辑立项前置", "Edit Charter")}</button>` : ""}
            <button type="button" class="btn btn-sm btn-ghost" id="btn-toggle-charter">
              ${ui.charterCollapsed ? L("▾ 展开", "▾ Show") : L("▴ 收起", "▴ Hide")}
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
    const bulletsHtml = (Array.isArray(sec.bullets) && sec.bullets.length)
      ? `<ul class="detail-list">${sec.bullets.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
    const formulaHtml = sec.formula_box
      ? `<div class="ov-formula">${esc(sec.formula_box)}</div>` : "";
    const tableHtml = sec.table ? renderComparisonTable(sec.table, { wide: true, hideTitle: true }) : "";
    const calloutHtml = sec.callout
      ? `<div class="ov-callout ${sec.callout_tone ? `is-${esc(sec.callout_tone)}` : ""}">${esc(sec.callout)}</div>` : "";

    return `
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>${sec.icon ? `${esc(sec.icon)} ` : ""}${esc(sec.title || "")}</span>
            ${sec.subtitle ? `<span class="panel-hint">${esc(sec.subtitle)}</span>` : ""}
          </div>
          ${sec.badge ? `<span class="pill pill-muted">${esc(sec.badge)}</span>` : ""}
        </div>
        <div class="ov-card-body">
          ${sec.summary ? `<div style="font-size:12.5px;color:var(--text-body);line-height:1.55;">${esc(sec.summary)}</div>` : ""}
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
    const ov = getOverview();
    if (!ov) {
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

    const heroHtml = `
      <div class="ov-hero">
        <div class="ov-hero-main">
          <div class="hero-eyebrow">${esc(ov.eyebrow || L("🧭 零背景算法工程师接手必读", "🧭 Research Onboarding Brief"))}</div>
          <h1 class="ov-hero-title">${esc(ov.headline || ns.p0_question || meta.title)}</h1>
          ${ov.summary ? `<div class="ov-hero-summary">${esc(ov.summary)}</div>` : ""}
          <div class="ov-quick-actions">
            <button type="button" class="btn btn-primary" data-ov-jump="tree">🌳 ${L("进入实验分支树 →", "Open Branch Tree →")}</button>
            <button type="button" class="btn btn-ghost" data-ov-jump="compare">📊 ${L("看全量指标对比", "Compare Runs")}</button>
            <button type="button" class="btn btn-ghost" data-ov-jump="ops">🖥️ ${L("集群拓扑 & 墓地", "Ops & Graveyard")}</button>
            ${glossary.length ? `<button type="button" class="btn btn-ghost" id="btn-ov-glossary">📖 ${L(`术语词典 (${glossary.length} 词)`, `Glossary (${glossary.length})`)}</button>` : ""}
            <button type="button" class="btn btn-ghost" id="btn-ov-brief">📋 ${L("预览交接简报", "Handoff Brief")}</button>
            ${(!ov.charter && !ui.staticMode) ? `<button type="button" class="btn btn-ghost" id="btn-edit-charter">📌 ${L("补充立项前置", "Add Project Charter")}</button>` : ""}
          </div>
        </div>
        ${champ ? `
          <div class="ov-champ-card" ${champ.node_id ? `data-ov-open-node="${esc(champ.node_id)}" style="cursor:pointer;" title="${L("点击查看当前冠军节点详情", "Inspect current champion run")}"` : ""}>
            <div>
              <div class="ov-champ-k">${esc(champ.kicker || L("🏆 当前推荐线上 / 主线冠军", "🏆 Current Champion Run"))}</div>
              <div class="ov-champ-val mono">${esc(champ.metric || "")}</div>
              <div style="font-size:12.5px;font-weight:650;color:var(--text);margin-top:3px;">${esc(champ.name || "")}</div>
            </div>
            ${champ.detail ? `<div class="ov-champ-sub">${esc(champ.detail)}</div>` : ""}
            ${champ.caveat ? `<div class="ov-callout" style="padding:6px 9px;font-size:11px;">${esc(champ.caveat)}</div>` : ""}
          </div>` : ""}
      </div>`;

    const charterHtml = renderOverviewCharter(ov);

    const diagramsHtml = diagrams.length
      ? `<div class="ov-diagram-grid">${diagrams.map((d, i) => renderSingleOverviewDiagram(d, i)).join("")}</div>` : "";

    const dm = ov.decision_matrix && typeof ov.decision_matrix === "object" ? ov.decision_matrix : null;
    const decisionHtml = dm ? `
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>🎯 ${esc(dm.title || L("下一步三选一决策矩阵", "Next-Step Decision Matrix"))}</span>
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
            <span class="ov-fold-title">📐 ${L("核心架构细则、评测口径与防线说明", "Detailed Architecture, Metrics & Guardrails")}</span>
            <span class="ov-fold-sub">${esc(foldedSections.map((s) => s.title || "").filter(Boolean).join(" · "))}</span>
          </div>
          <span class="ov-fold-chev mono">${foldedSections.length} ${L("项 · 点击展开", "cards · Toggle")} ▾</span>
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
            <span class="ov-fold-title">🗂️ ${esc(ds.title || L("评测集与训练池全图", "Datasets & Evaluation Splits"))}</span>
            <span class="ov-fold-sub">${esc(ds.subtitle || L(`共 ${dsRows} 个核心数据集与评测口径`, `${dsRows} datasets & splits`))}</span>
          </div>
          <span class="ov-fold-chev mono">${ds.badge ? `${esc(ds.badge)} · ` : ""}${L("点击展开", "Toggle")} ▾</span>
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
            <span class="ov-fold-title">🛠️ ${esc(ov.handoff_title || L("可复现工程入口（代码仓 / 脚本 / 冠军权重）", "Reproducible Entrypoints (Repos / Scripts / Checkpoints)"))}</span>
            <span class="ov-fold-sub">${L(`含 ${handoff.length} 个实测档案入口，展开后支持一键复制路径与命令`, `${handoff.length} verified paths & scripts with 1-click copy`)}</span>
          </div>
          <span class="ov-fold-chev mono">${handoff.length} ${L("项 · 点击展开", "items · Toggle")} ▾</span>
        </summary>
        <div class="ov-fold-body">
          <div class="ov-handoff-grid">
            ${handoff.map((item, idx) => `
              <div class="ov-copy-card">
                <div class="ov-copy-head">
                  <span class="ov-copy-label">${esc(item.label || L("入口", "Entry"))}</span>
                  ${item.copy_value ? `<button type="button" class="copy-mini-btn" data-ov-copy="${idx}">📋 ${L("复制", "Copy")}</button>` : ""}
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
            <span class="ov-fold-title">📖 ${L("高频内部术语速查", "Key Project Glossary")}</span>
            <span class="ov-fold-sub">${L(`全站带虚线下划线的术语均可悬停直看释义 · 共 ${glossary.length} 条（快捷键 g）`, `Hover any dotted term across the site for instant definition · ${glossary.length} terms (press g)`)}</span>
          </div>
          <span class="ov-fold-chev mono">${glossary.length} ${L("词 · 点击展开", "terms · Toggle")} ▾</span>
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
            <span class="ov-fold-title">🧭 ${L("探索效率与风控脉冲（覆盖维度 / 预检避坑 / 健康清理）", "Exploration & Risk Pulse (Coverage / Pre-flight / Hygiene)")}</span>
            <span class="ov-fold-sub mono">${L(`覆盖维度 ${covOv.covered}/${covOv.totalAxes} · 预检提醒 ${pfOv.length} · 待清理 ${hygOv.length}`, `Coverage ${covOv.covered}/${covOv.totalAxes} · Pre-flight ${pfOv.length} · Hygiene ${hygOv.length}`)}</span>
          </div>
          <span class="ov-fold-chev mono">${L("点击展开", "Toggle")} ▾</span>
        </summary>
        <div class="ov-fold-body">
          <div class="ov-pulse-grid">
            <div class="ov-pulse-tile">
              <span class="ov-pulse-k">🧭 ${L("探索覆盖维度", "Exploration Coverage")}</span>
              <span class="ov-pulse-v mono">${covOv.covered}/${covOv.totalAxes} ${L("维已实测", "axes tested")}</span>
              <span class="ov-pulse-sub">${L("集中：", "Focused: ")}${esc(colOvTxt)} · ${L("未探索：", "Unexplored: ")}${esc(blkOvTxt)}</span>
            </div>
            <div class="ov-pulse-tile">
              <span class="ov-pulse-k">🔭 ${L("预检避坑与健康清理", "Pre-Flight & Hygiene")}</span>
              <span class="ov-pulse-v mono">${pfOv.length} ${L("条提醒", "alerts")} · ${hygOv.length} ${L("条待清", "hygiene")}</span>
              <span class="ov-pulse-sub">${hygOv.length ? esc(hygOv[0].title) : L("看板数据健康，无高危清理项", "Board hygiene is clean")}</span>
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;">
            <button type="button" class="btn btn-sm btn-primary" id="btn-ov-open-diag">🧭 ${L("前往分支树打开完整诊断面板 →", "Open Full Diagnostics in Branch Tree →")}</button>
          </div>
        </div>
      </details>`;

    const hasFolds = Boolean(foldedSectionsHtml || datasetHtml || handoffHtml || glossaryPreviewHtml || optPulseFoldHtml);
    const foldBarHtml = hasFolds ? `
      <div class="ov-fold-bar">
        <span>📑 ${L("深度技术明细默认折叠以保持首屏清爽 · 悬停任意带蓝色虚线的术语即可查看白话释义", "Deep technical details are collapsed by default · Hover dotted terms anywhere for instant definitions")}</span>
        <button type="button" class="btn btn-sm btn-ghost" id="btn-ov-toggle-all">
          ${ui.ovAllExpanded ? L("▴ 折叠次级明细", "▴ Collapse Details") : L("▾ 展开全部深度明细", "▾ Expand All Details")}
        </button>
      </div>` : "";

    container.innerHTML = `<div class="ov-wrap">${heroHtml}${charterHtml}${diagramsHtml}${openSectionsHtml}${decisionHtml}${foldBarHtml}${foldedSectionsHtml}${datasetHtml}${handoffHtml}${glossaryPreviewHtml}${optPulseFoldHtml}</div>`;

    const chToggle = $("btn-toggle-charter");
    if (chToggle) {
      chToggle.addEventListener("click", () => {
        ui.charterCollapsed = !ui.charterCollapsed;
        renderOverviewTab();
      });
    }
    const chMore = $("btn-charter-more");
    if (chMore) {
      chMore.addEventListener("click", () => {
        ui.charterShowAll = !ui.charterShowAll;
        renderOverviewTab();
      });
    }
    const chEdit = $("btn-edit-charter");
    if (chEdit) {
      chEdit.addEventListener("click", () => openCharterFormDrawer());
    }

    container.querySelectorAll("[data-ov-jump]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.ovJump));
    });
    container.querySelectorAll("[data-ov-open-node]").forEach((el) => {
      el.addEventListener("click", () => openNodeDrawer(el.dataset.ovOpenNode));
    });
    container.querySelectorAll("[data-open-node]").forEach((el) => {
      el.addEventListener("click", () => openNodeDrawer(el.dataset.openNode));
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
        ovToggleAll.textContent = ui.ovAllExpanded ? L("▴ 折叠次级明细", "▴ Collapse Details") : L("▾ 展开全部深度明细", "▾ Expand All Details");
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
        switchTab("tree");
      });
    }

    annotateGlossaryTerms(container);
    applyTextHighlights(container, { tab: "overview", scope_kind: "tab", scope_id: "" });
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
    const diagAlertCnt = preflightAll.length + hygieneAll.length;
    const diagOpenNow = isDiagPanelOpen();

    const heroQuestion = ns.p0_question || story.hero_question || meta.title || L("实验分支总览", "Experiment Branch Tree");
    const heroSub = ns.hero_sub || story.hero_sub || (story.hero_question && ns.p0_question && ns.p0_question !== story.hero_question ? story.hero_question : "");
    const liveSpotlightHtml = renderSpotlightCard(resolveSpotlight());

    if (heroSlot) {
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
      `;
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
      { key: "negative",  label: L("🚫 失败 / 放弃", "🚫 Failed / Abandoned"), cnt: branches.filter((b) => branchMatchesFilter(b, "negative")).length },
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
      ctrlLeft.innerHTML = `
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
      diagSlot.innerHTML = renderTreeDiagPanel(coverage, preflightAll, hygieneAll, nodeMap);
    }

    // Active unadopted discovered runs banner
    let syncBannerHtml = "";
    if (discovered.length > 0) {
      const discItems = discovered.slice(0, 6).map((d) => {
        const targetBr = d.suggested_branch_id && branchMap.get(d.suggested_branch_id);
        const prog = fmtPrimaryShort(d);
        return `
          <div class="sync-chip">
            <span class="dot dot-${esc(d.status || "running")}"></span>
            <span class="sync-chip-text" title="${esc(d.title || d.plain_name || d.id)}">
              <b>${esc(plainName(d))}</b>${prog !== "—" ? ` · ${esc(prog)}` : ""}${targetBr ? ` → ${esc(targetBr.title)}` : ""}
            </span>
            ${!ui.staticMode ? `<button type="button" class="btn btn-sm btn-amber" data-adopt-discovered="${esc(d.id)}">${L("纳入", "Adopt")}</button>` : ""}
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
            ${!ui.staticMode && discovered.length > 1 ? `<button type="button" class="btn btn-sm btn-amber" id="btn-tree-adopt-all">${L(`一键全部纳入 (${discovered.length})`, `Adopt All (${discovered.length})`)}</button>` : ""}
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
            ${renderBranchCard(branch, depth, nodeMap, sessionMap, missingParent, isFiltered, kids.length, isCollapsed, Boolean(qTrim), density, isAncestorCtx, branchAlertMap)}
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
      treeBodyHtml = `
        <div class="panel" style="padding:36px 20px;text-align:center;color:var(--text-3);">
          ${qTrim
            ? L(`未找到匹配「${esc(qTrim)}」的实验分支`, `No branches match "${esc(qTrim)}"`)
            : L(`当前筛选条件下暂无实验分支${!ui.staticMode ? " — 点击右上角「+ 新建」记下新假设" : ""}`, `No branches match this filter${!ui.staticMode ? " — click + New to add a hypothesis" : ""}`)}
        </div>`;
    } else {
      treeBodyHtml = `
        <div class="tree-viewport">
          <div class="tree-zoom-sizer">
            <div class="tree-forest ${density === "bird" ? "is-bird" : (density === "compact" ? "is-compact" : "")}">
              ${roots.map((r) => renderTreeNode(r, 0)).join("")}
            </div>
          </div>
        </div>`;
    }

    const filterCountNote = ((ui.branchFilter !== "all" || ui.axisFilter) && !qTrim && ancestorCtxIds.size > 0)
      ? `<span class="mono" style="color:var(--pill-run-text);">${L(`命中 ${directMatched.length} 支（含 ${ancestorCtxIds.size} 支上下文祖先）`, `${directMatched.length} matched (+${ancestorCtxIds.size} ancestor context)`)}</span>`
      : `<span>${density === "bird" ? L("🔭 鸟瞰模式：一屏看清全局发散拓扑与核心指标 · 点任意卡片看全量对照表与证据", "🔭 Bird's-eye mode: full tree at a glance · click any card to inspect details") : (density === "compact" ? L("紧凑模式：展示主指标与实验节点，可切「完整」展开所有内联表", "Compact mode: KPIs & runs inline · switch to Detailed for full tables") : L("完整模式：已展开全部内联对照表，可切「🔭 鸟瞰」一屏俯瞰拓扑", "Detailed mode: full tables inline · switch to Bird for 1-screen overview"))}</span>`;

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
    const footHtml = `
      <div class="story-foot">
        <span>${L(`点击分支卡片查看详情与记录实验 · 按 <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">m</kbd> 开记忆体检 · 按 <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">?</kbd> 看快捷键`, `Click any branch card to inspect or log runs · press <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">m</kbd> for Memory & Reflect · <kbd class="kbd-key" style="padding:0 4px;font-size:10px;">?</kbd> for shortcuts`)}</span>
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
      btn.addEventListener("click", () => openSessionsDrawer());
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
        await postJson(
          "/api/node/adopt-all",
          { expected_rev: getRev() },
          { okMsg: L(`已一键纳入全部未纳管实验`, `Batch-adopted all discovered runs`) }
        );
      });
    }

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
        openNodeDrawer(el.dataset.openNode);
      });
    });
    container.querySelectorAll("[data-inspect-branch]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        openBranchDrawer(el.dataset.inspectBranch);
      });
    });
    container.querySelectorAll("[data-fork-branch]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openBranchFormDrawer({ mode: "create", defaultParentId: btn.dataset.forkBranch });
      });
    });
    container.querySelectorAll("[data-edit-branch]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openBranchFormDrawer({ mode: "edit", branchId: btn.dataset.editBranch });
      });
    });
    container.querySelectorAll("[data-delete-branch]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openBranchDeleteDrawer(btn.dataset.deleteBranch);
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
        await postJson(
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
      btn.addEventListener("click", () => switchTab(btn.dataset.jumpTab));
    });
    container.querySelectorAll("[data-toggle-branch-hl]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await toggleBranchHighlight(btn.dataset.toggleBranchHl);
      });
    });
    annotateGlossaryTerms(canvasSlot);
    applyTextHighlights(canvasSlot, { tab: "tree", scope_kind: "tab", scope_id: "" });
  }

  function renderBirdKpi(b, nodeMap) {
    const tbl = b && b.comparison_table;
    if (tbl && Array.isArray(tbl.rows) && tbl.rows.length > 0) {
      const cols = Array.isArray(tbl.columns) ? tbl.columns : [];
      const deltaCol = typeof tbl.delta_col === "number"
        ? tbl.delta_col
        : cols.findIndex((c) => /Δ|delta|变化|增益|差值|结论/i.test(String(c)));
      const hlRow = tbl.rows.find((r) => r && !Array.isArray(r) && r.highlight) || tbl.rows[0];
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
            ${deltaVal ? `<span class="cmp-delta ${tone} mono">${esc(deltaVal)}</span>` : ""}
          </div>`;
      }
    }
    const ids = Array.isArray(b.node_ids) ? b.node_ids : [];
    for (const nid of ids) {
      const n = nodeMap.get(nid);
      if (!n) continue;
      const sc = fmtPrimaryShort(n);
      if (sc !== "—") {
        const badge = getOutcomeBadge(n);
        return `
          <div class="bird-kpi-line" data-inspect-branch="${esc(b.id)}" title="${esc(`${plainName(n)} · ${sc}`)}">
            <span class="bird-kpi-metric mono">
              <span class="bird-kpi-label">${esc(plainName(n))}</span>
              <span class="bird-kpi-val">${esc(sc)}</span>
            </span>
            <span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>
          </div>`;
      }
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
    const hlRow = tbl.rows.find((r) => r && !Array.isArray(r) && r.highlight) || tbl.rows[0];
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

  function renderBranchCard(b, depth, nodeMap, sessionMap, missingParent, isFiltered, childCount = 0, isCollapsed = false, isSearchHit = false, density = "detailed", isAncestorCtx = false, branchAlertMap = null) {
    const st = normBranchStatus(b.status);
    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
    const depthCls = isFiltered ? "is-filtered" : (depth === 0 ? "depth-0" : (depth === 1 ? "depth-1" : "depth-2"));
    const findings = getBranchFindings(b);
    const viewKind = b.view_kind || "summary";
    const isBirdMode = density === "bird";
    const isCompactMode = density === "compact";
    const isP0Main = b.priority === "P0" && st !== "abandoned" && st !== "failed";
    const isHlBranch = Boolean(b.highlighted);
    const hlColor = hlColorOf(b.highlight_color);

    if (isBirdMode) {
      const birdBadges = [];
      if (isHlBranch) birdBadges.push(`<span class="pill hl-pill hl-${hlColor}" title="${esc(b.highlight_note || L("重点高亮分支", "Highlighted branch"))}">★</span>`);
      if (st === "running") {
        birdBadges.push(`<span class="pill pill-running"><span class="dot dot-running" style="width:5.5px;height:5.5px;"></span>${L("进行中", "Run")}</span>`);
      } else {
        birdBadges.push(`<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`);
      }
      if (isP0Main) birdBadges.push(`<span class="pill pill-p0">P0</span>`);
      if (b.period) birdBadges.push(`<span class="period-chip">${esc(b.period)}</span>`);

      const birdActionsHtml = `
        <div class="bc-actions">
          ${!ui.staticMode ? `<button type="button" class="bc-act-btn hl-star-btn ${isHlBranch ? `is-on hl-${hlColor}` : ""}" data-toggle-branch-hl="${esc(b.id)}" title="${isHlBranch ? L("取消收藏", "Unstar branch") : L("收藏为重点", "Star branch")}">${isHlBranch ? "★" : "☆"}</button>` : ""}
          ${!ui.staticMode ? `
            <button type="button" class="bc-act-btn fork" data-fork-branch="${esc(b.id)}" title="${L("从此分支分叉新实验", "Fork child branch")}">+</button>
            <button type="button" class="bc-act-btn" data-edit-branch="${esc(b.id)}" title="${L("编辑分支", "Edit branch")}">✎</button>
          ` : ""}
        </div>`;

      const birdKpiHtml = renderBirdKpi(b, nodeMap);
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
          ${missingParent ? `<div class="parent-ref-chip">↖ ${esc(missingParent.title)}</div>` : ""}
          <div class="bc-top-row">
            <div class="bc-badges">${birdBadges.join("")}</div>
            ${birdActionsHtml}
          </div>
          <div class="bc-head-main" data-inspect-branch="${esc(b.id)}" title="${esc(birdTip || L("点击打开分支完整详情、数据表与一手证据", "Click to open full branch drawer"))}">
            <h2 class="bc-title">${esc(b.title || b.id)}</h2>
          </div>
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
    if (st === "running") {
      badges.push(`<span class="pill pill-running"><span class="dot dot-running" style="width:6px;height:6px;"></span>${L("进行中", "Running")}</span>`);
    } else {
      badges.push(`<span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>`);
    }
    if (b.priority === "P0" && st !== "abandoned" && st !== "failed") {
      badges.push(`<span class="pill pill-p0">${L("P0 主线", "P0 Main")}</span>`);
    } else if (b.priority === "P1" && st !== "abandoned" && st !== "failed") {
      badges.push(`<span class="pill pill-muted">P1</span>`);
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

    const actionsHtml = `
      <div class="bc-actions">
        ${!ui.staticMode ? `<button type="button" class="bc-act-btn hl-star-btn ${isHlBranch ? `is-on hl-${hlColor}` : ""}" data-toggle-branch-hl="${esc(b.id)}" title="${isHlBranch ? L("取消收藏", "Unstar branch") : L("收藏为重点", "Star branch")}">${isHlBranch ? "★" : "☆"}</button>` : ""}
        ${!ui.staticMode ? `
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
    const cardTableOpen = !isCompactMode || ui.expandedTables.has(`card:${b.id}`);
    const protoChipsHtml = isCompactMode ? "" : renderProtocolChips(b.protocol, 4);

    if (hasCmpTable && !cardTableOpen) {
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
        protoChipsHtml,
        renderBranchNodePills(b, nodeMap),
      ].filter(Boolean).join("");
    } else {
      dataBlockHtml = renderBranchSummary(b, nodeMap, findings) + protoChipsHtml;
    }

    if ((viewKind !== "summary" || hasCmpTable) && (findings.length > 0 || execNotes.length > 0) && !isCompactMode) {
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
        ${missingParent ? `<div class="parent-ref-chip">↖ ${L("承自：", "From: ")}${esc(missingParent.title)}</div>` : ""}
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
        ${whyHtml}
        ${dataBlockHtml}
        ${collapsibleDetailsHtml}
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
          foot = `${L("较锚点", "vs anchor")} ${diff >= 0 ? "+" : ""}${diff.toFixed(1)}${unit}${secSummary ? ` · ${secSummary}` : ""}`;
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

  function classifyDeltaTone(text, explicitTone) {
    if (explicitTone === "pos" || explicitTone === "neg" || explicitTone === "warn" || explicitTone === "zero") {
      return explicitTone;
    }
    const s = String(text || "").trim();
    if (!s || s === "—" || s === "-" || s === "0" || /^([+-]?0(\.0+)?\s*(%|pp|步|次|题|B)?|±0)$/i.test(s)) {
      return "zero";
    }
    if (/^(PASS|✓|✅|突破|通过|达标|持平略优)/i.test(s)) return "pos";
    if (/^(FAIL|✗|❌|OOM|越红线|阻断|止损|回退)/i.test(s)) return "neg";
    if (/^(WARN|⚠|高方差|待验)/i.test(s)) return "warn";
    if (/^\+/.test(s)) return "pos";
    if (/^[-−]/.test(s)) return "neg";
    return "zero";
  }

  function renderComparisonTable(tbl, opts = {}) {
    if (!tbl || typeof tbl !== "object") return "";
    const cols = Array.isArray(tbl.columns) ? tbl.columns : [];
    const allRows = Array.isArray(tbl.rows) ? tbl.rows : [];
    if (!cols.length || !allRows.length) return "";

    const compact = Boolean(opts.compact);
    const wide = Boolean(opts.wide);
    const toggleKey = opts.toggleKey || "";
    const cardRows = compact && typeof tbl.card_rows === "number" && tbl.card_rows > 0 ? tbl.card_rows : allRows.length;
    const isExpanded = !compact || !toggleKey || ui.expandedTables.has(toggleKey);
    const visibleRows = isExpanded ? allRows : allRows.slice(0, cardRows);
    const hasMore = compact && toggleKey && allRows.length > cardRows;

    const deltaCol = typeof tbl.delta_col === "number"
      ? tbl.delta_col
      : cols.findIndex((c) => /Δ|delta|变化|增益|差值|结论/i.test(String(c)));

    const rowsHtml = visibleRows.map((rawRow) => {
      const isObj = rawRow && !Array.isArray(rawRow) && typeof rawRow === "object";
      const cells = isObj ? (Array.isArray(rawRow.cells) ? rawRow.cells : []) : (Array.isArray(rawRow) ? rawRow : []);
      const hl = isObj && Boolean(rawRow.highlight);
      const sub = isObj && Boolean(rawRow.sub);
      const tone = isObj ? rawRow.tone : null;
      const nodeId = isObj && rawRow.node_id ? String(rawRow.node_id) : "";
      const rowCls = [
        hl ? "cmp-row-hl" : "",
        sub ? "cmp-row-sub" : "",
        tone ? `tone-${esc(tone)}` : "",
      ].filter(Boolean).join(" ");

      const tds = cols.map((_, idx) => {
        const val = cells[idx] !== undefined && cells[idx] !== null ? String(cells[idx]) : "—";
        if (idx === 0) {
          const rowDesc = isObj && typeof rawRow.desc === "string" && rawRow.desc.trim() ? rawRow.desc.trim() : "";
          if (rowDesc) {
            return `<td><div class="cmp-row-name">${esc(val)}</div><div class="cmp-row-desc">${esc(rowDesc)}</div></td>`;
          }
          return `<td>${esc(val)}</td>`;
        }
        const isShortNum = val.length <= 14 && !/\s/.test(val) && !/[\u4e00-\u9fff]/.test(val);
        if (idx === deltaCol && deltaCol > 0) {
          const dTone = classifyDeltaTone(val, tone);
          return `<td class="mono${isShortNum ? " cmp-num" : ""}"><span class="cmp-delta ${dTone}">${esc(val)}</span></td>`;
        }
        return `<td class="${isShortNum ? "mono cmp-num" : "mono"}">${esc(val)}</td>`;
      }).join("");

      return `<tr class="${rowCls}" ${nodeId ? `data-open-node="${esc(nodeId)}" title="${L("点击查看节点详情", "Click to inspect node")}"` : ""}>${tds}</tr>`;
    }).join("");

    const headBar = (tbl.title || tbl.subtitle) && !opts.hideTitle
      ? `<div class="cmp-head-bar">
          ${tbl.title ? `<span class="cmp-title">${esc(tbl.title)}</span>` : ""}
          ${tbl.subtitle ? `<span class="cmp-sub">${esc(tbl.subtitle)}</span>` : ""}
        </div>`
      : "";

    const statsNote = tbl.stats_note || tbl.note || "";
    const expandBtn = hasMore
      ? `<button type="button" class="cmp-expand-btn" data-toggle-cmp-table="${esc(toggleKey)}">
          ${isExpanded ? L(`▴ 收起对照明细`, `▴ Collapse rows`) : L(`▾ 展开全部 ${allRows.length} 行对照明细`, `▾ Show all ${allRows.length} rows`)}
        </button>`
      : "";

    const denseCard = compact && cols.length >= 5;
    return `
      <div class="cmp-block">
        ${headBar}
        <div class="cmp-table-wrap">
          <table class="cmp-table${wide ? " is-wide" : ""}${denseCard ? " is-dense-card" : ""}">
            <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
        ${statsNote ? `<div class="cmp-stats-note mono">${esc(statsNote)}</div>` : ""}
        ${expandBtn}
      </div>`;
  }

  function renderProtocolChips(proto, maxItems = 4) {
    if (!proto || typeof proto !== "object") return "";
    const entries = Object.entries(proto).filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== "");
    if (!entries.length) return "";
    return `
      <div class="proto-chips">
        ${entries.slice(0, maxItems).map(([k, v]) => `
          <span class="proto-chip"><span>${esc(k)}</span><b class="mono">${esc(v)}</b></span>
        `).join("")}
      </div>`;
  }

  function renderProtocolGrid(proto) {
    if (!proto || typeof proto !== "object") return "";
    const entries = Object.entries(proto).filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== "");
    if (!entries.length) return "";
    return `
      <div class="kv-grid">
        ${entries.map(([k, v]) => `
          <span class="kv-k">${esc(k)}</span>
          <div class="kv-v mono" style="font-size:11.5px;">${esc(v)}</div>
        `).join("")}
      </div>`;
  }

  function renderBranchNodePills(b, nodeMap) {
    const ids = Array.isArray(b.node_ids) ? b.node_ids : [];
    const pills = ids.map((id) => {
      const n = nodeMap.get(id);
      if (!n) return "";
      const sm = NODE_STATUS_META[n.status] || NODE_STATUS_META.paused;
      const sc = fmtPrimaryShort(n);
      return `
        <button type="button" class="card-node-pill" data-open-node="${esc(n.id)}" title="${esc(n.title || n.id)}">
          <span class="dot ${sm.dot}" style="width:6px;height:6px;"></span>
          <span>${esc(plainName(n))}</span>
          ${sc !== "—" ? `<span class="mono">${esc(sc)}</span>` : ""}
        </button>`;
    }).filter(Boolean).join("");
    return pills ? `<div class="card-node-strip">${pills}</div>` : "";
  }

  /* ---------- TAB 2: 指标对比（Master Matrices + Cohort Filter + Scatter & Scorecard） ---------- */
  function getCohortEntries() {
    const counts = new Map();
    for (const n of getNodes()) {
      const c = typeof n.cohort === "string" ? n.cohort.trim() : "";
      if (!c) continue;
      counts.set(c, (counts.get(c) || 0) + 1);
    }
    return Array.from(counts.entries()).map(([name, count]) => ({ name, count }));
  }

  function filterNodesByCohort(nodes) {
    if (!ui.compareCohort || ui.compareCohort === "all") return nodes;
    return nodes.filter((n) => (n.cohort || "").trim() === ui.compareCohort);
  }

  function resolveCohortBaseline(nodes) {
    const globalBase = getBaselineNode();
    if (!ui.compareCohort || ui.compareCohort === "all") return globalBase;
    if (globalBase && (globalBase.cohort || "").trim() === ui.compareCohort) return globalBase;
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
    const matrices = getComparisonMatrices();
    const guideHtml = renderComparisonGuide();
    if (!matrices.length && !guideHtml) {
      slot.innerHTML = "";
      return;
    }
    slot.innerHTML = `
      <div class="compare-matrices">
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
      el.addEventListener("click", () => openNodeDrawer(el.dataset.openNode));
    });
    annotateGlossaryTerms(slot);
    applyTextHighlights($("view-compare"), { tab: "compare", scope_kind: "tab", scope_id: "" });
  }

  function renderCohortBar() {
    const bar = $("compare-cohort-bar");
    if (!bar) return;
    const cohorts = getCohortEntries();
    if (cohorts.length < 2) {
      ui.compareCohort = "all";
      bar.style.display = "none";
      bar.innerHTML = "";
      return;
    }
    if (ui.compareCohort !== "all" && !cohorts.some((c) => c.name === ui.compareCohort)) {
      ui.compareCohort = "all";
    }
    bar.style.display = "flex";
    const totalN = getNodes().length;
    bar.innerHTML = `
      <span class="cohort-bar-label">🧪 ${L("评测口径切片（同口径对齐）", "Benchmark Cohort")}</span>
      <button type="button" class="cohort-pill ${ui.compareCohort === "all" ? "active" : ""}" data-cohort="all">
        <span>${L("全部口径", "All Cohorts")}</span>
        <span class="cnt mono">${totalN}</span>
      </button>
      ${cohorts.map((c) => `
        <button type="button" class="cohort-pill ${ui.compareCohort === c.name ? "active" : ""}" data-cohort="${esc(c.name)}">
          <span>${esc(c.name)}</span>
          <span class="cnt mono">${c.count}</span>
        </button>
      `).join("")}
    `;
    bar.querySelectorAll("[data-cohort]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ui.compareCohort = btn.dataset.cohort;
        renderCohortBar();
        renderScatter();
        renderScorecard();
      });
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

    const yScaleBtn = $("btn-scatter-yscale");
    if (yScaleBtn) {
      const isPct = meta.primary_metric.kind === "ratio" && meta.primary_metric.format === "percent";
      yScaleBtn.style.display = isPct ? "inline-flex" : "none";
      yScaleBtn.textContent = ui.scatterYAuto ? L("Y轴: 自适应", "Y: Auto") : "Y: 0–100%";
      yScaleBtn.classList.toggle("active", ui.scatterYAuto);
    }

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
    const primCls = primDelta === null || Math.abs(primDelta) < 0.0001 ? "zero" : (primGood ? "pos" : "neg");

    // Params diff
    const pA = { ...(a.hyperparams || {}), ...(a.params || {}) };
    const pB = { ...(b.hyperparams || {}), ...(b.params || {}) };
    if (a.seed !== undefined || b.seed !== undefined) { pA.seed = a.seed ?? "—"; pB.seed = b.seed ?? "—"; }
    if (a.git_commit || b.git_commit) { pA.git_commit = a.git_commit || "—"; pB.git_commit = b.git_commit || "—"; }
    const paramKeys = [...new Set([...Object.keys(pA), ...Object.keys(pB)])];

    // Failure modes
    const fmA = (Array.isArray(a.failure_modes) ? a.failure_modes : []).map((x) => typeof x === "string" ? x : `${x.label || ""}${x.count ? ` (${x.count})` : ""}`);
    const fmB = (Array.isArray(b.failure_modes) ? b.failure_modes : []).map((x) => typeof x === "string" ? x : `${x.label || ""}${x.count ? ` (${x.count})` : ""}`);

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
                <tr class="${primDelta !== null && Math.abs(primDelta) >= 0.0001 ? "is-changed" : ""}">
                  <td><b>${esc(pm.label)}</b></td>
                  <td class="mono">${esc(fmtPrimaryLabel(a))}</td>
                  <td class="mono">${esc(fmtPrimaryLabel(b))}</td>
                  <td class="mono">${primDelta !== null ? `<span class="cmp-delta ${primCls}">${primDelta > 0 ? "+" : ""}${primDelta.toFixed(2)}${esc(primUnit)}</span>` : "—"}</td>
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
                      <td class="mono">${d !== null ? `${d > 0 ? "+" : ""}${Number.isInteger(d) ? d : d.toFixed(3)}` : "—"}</td>
                    </tr>`;
                }).join("")}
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
      $("btn-diff-clear").onclick = () => { ui.diffIds = []; renderCompareDiffPanel(); renderScorecard(); };
    }
  }

  function renderScatter() {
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
      $("scatter-count").textContent = L("0 个实测点", "0 runs plotted");
      svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#64748b" font-size="12">${L("当前项目未配置次级指标轴（secondary_metrics）", "No secondary metric axis configured (secondary_metrics)")}</text>`;
      return;
    }

    const xKey = secDef.key;
    const pts = [];
    for (const n of allNodes) {
      if (isGraveNode(n) && !ui.scatterShowGrave) continue;
      const y = primaryScore(n);
      const x = n.metrics ? n.metrics[xKey] : null;
      if (y === null || !isNum(x)) continue;
      pts.push({ node: n, x, y, smoke: isSmallSampleNode(n) || isPartialNode(n), grave: isGraveNode(n) });
    }

    $("scatter-count").textContent = L(
      `${pts.length} 个实测点（口径内共 ${allNodes.length} 节点，其余缺 ${secDef.label}）`,
      `${pts.length}/${allNodes.length} runs plotted`
    );

    if (!pts.length) {
      svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#64748b" font-size="12">${L(`暂无同时含${esc(pm.label)}与${esc(secDef.label)}的实测点`, `No runs with both ${esc(pm.label)} and ${esc(secDef.label)}`)}</text>`;
      return;
    }

    const xs = pts.map((p) => p.x);
    const rawMinX = Math.min(...xs);
    const rawMaxX = Math.max(...xs);
    let domMinX, domMaxX;
    if (pts.length >= 2 && rawMinX > 0 && rawMinX > rawMaxX * 0.4) {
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
    if (isPercentY && !ui.scatterYAuto) {
      domMinY = 0;
      domMaxY = 100;
    } else {
      const rawMinY = Math.min(...ys);
      const rawMaxY = Math.max(...ys);
      const spanY = Math.max(rawMaxY - rawMinY, Math.abs(rawMaxY) * 0.12, isPercentY ? 5 : 0.05);
      domMinY = isPercentY ? Math.max(0, rawMinY - spanY * 0.18) : (rawMinY >= 0 ? Math.max(0, rawMinY - spanY * 0.18) : rawMinY - spanY * 0.18);
      domMaxY = isPercentY ? Math.min(100, rawMaxY + spanY * 0.18) : (rawMaxY + spanY * 0.18);
      if (domMaxY <= domMinY) domMaxY = domMinY + 1;
    }

    const sx = (v) => pad.l + ((v - domMinX) / ((domMaxX - domMinX) || 1)) * pw;
    const sy = (v) => pad.t + ph - ((v - domMinY) / ((domMaxY - domMinY) || 1)) * ph;

    let gridHtml = "";
    const yTickCount = 4;
    for (let i = 0; i <= yTickCount; i++) {
      const yv = domMinY + ((domMaxY - domMinY) * i) / yTickCount;
      const yy = sy(yv);
      const yLbl = isPercentY ? `${yv.toFixed(0)}%` : `${yv.toFixed(yv < 10 ? 1 : 0)}${pm.unit || ""}`;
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
      const decUse = tightX ? Math.max(1, xDec) : (xv < 10 ? xDec : 0);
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
      if (by !== null) {
        const yy = sy(by);
        const byStr = isPercentY ? `${by.toFixed(0)}%` : `${by.toFixed(1)}${pm.unit || ""}`;
        const bText = `${meta.baseline_label} ${plainName(base)} ${byStr}`;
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
      if (isNum(bx)) {
        const xx = sx(bx);
        baseHtml += `<line x1="${xx}" y1="${pad.t}" x2="${xx}" y2="${H - pad.b}" stroke="var(--emerald)" stroke-opacity="0.24" stroke-dasharray="3 4" />`;
      }
    }

    const xBetterLow = secDef.higher_is_better === false;
    const yBetterHigh = pm.higher_is_better !== false;
    let paretoPool = pts.filter((p) => !p.grave && !p.smoke);
    if (!paretoPool.length) paretoPool = pts.filter((p) => !p.grave);
    const distinctCohorts = new Set(
      paretoPool.map((p) => String((p.node && p.node.cohort) || "").trim()).filter(Boolean)
    );
    const allowParetoLine = distinctCohorts.size <= 1;

    let frontierHtml = "";
    if (allowParetoLine) {
      paretoPool.sort((a, b) => (xBetterLow ? a.x - b.x : b.x - a.x) || (yBetterHigh ? b.y - a.y : a.y - b.y));
      const frontier = [];
      let bestY = yBetterHigh ? -Infinity : Infinity;
      for (const p of paretoPool) {
        const improved = yBetterHigh ? (p.y > bestY + 0.01) : (p.y < bestY - 0.01);
        if (improved) { frontier.push(p); bestY = p.y; }
      }
      if (frontier.length >= 2) {
        const poly = frontier.map((p) => `${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(" ");
        frontierHtml = `<polyline points="${poly}" fill="none" stroke="rgba(52,211,153,0.55)" stroke-width="1.6" stroke-dasharray="5 3" />`;
      }
    } else {
      const leg = $("scatter-legend-items");
      if (leg) {
        leg.innerHTML = `
          <span class="legend-item"><span style="color:var(--emerald)">●</span> ${L("完整样本", "Full Eval")}</span>
          <span class="legend-item"><span style="color:var(--sky)">○</span> ${esc(smallLabel)} / ${L("进行中", "Live")}</span>
          <span class="legend-item"><span style="color:var(--rose)">✕</span> ${L("已作废", "Graveyard")}</span>
          <span class="legend-item" style="color:var(--pill-p0-text);">⚠ ${L("多口径混展已隐藏帕累托连线 · 选单一评测口径显示", "Mixed cohorts: select a single cohort to draw Pareto frontier")}</span>
        `;
      }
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
        <g class="sc-pt" data-node-id="${esc(p.node.id)}" style="cursor:pointer;">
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
      g.addEventListener("mouseenter", (e) => {
        if (!n) return;
        const secLines = secs.map((s) => `${s.label}: ${fmtSecondaryVal(n, s)}`).join(" · ");
        tip.innerHTML = `
          <div style="font-weight:700;margin-bottom:4px;display:flex;align-items:center;gap:5px;flex-wrap:wrap;">${n.highlighted ? `<span class="pill hl-pill hl-${hlColorOf(n.highlight_color)}">★</span>` : ""}${esc(plainName(n))} <span class="code-tag">${esc(n.id)}</span> ${renderSignalPill(n, { compact: true })}</div>
          ${n.highlighted && n.highlight_note ? `<div style="margin-bottom:4px;font-size:10.5px;color:var(--pill-p0-text);">★ ${esc(n.highlight_note)}</div>` : ""}
          <div style="color:var(--text-2);" class="mono">
            ${esc(pm.label)}: <b style="color:var(--text)">${esc(fmtPrimaryLabel(n))}</b>
            ${secLines ? `<br/>${esc(secLines)}` : ""}
          </div>
          ${n.confidence_label ? `<div style="margin-top:4px;font-size:10.5px;color:var(--text-body);">${esc(n.confidence_label)}</div>` : ""}
          ${isGraveNode(n) && n.graveyard_reason ? `<div style="margin-top:3px;font-size:10.5px;color:var(--pill-fail-text);">🪦 ${esc(n.graveyard_reason)}</div>` : ""}
        `;
        tip.classList.add("show");
        moveTooltip(e);
      });
      g.addEventListener("mousemove", moveTooltip);
      g.addEventListener("mouseleave", () => tip.classList.remove("show"));
      g.addEventListener("click", () => openNodeDrawer(id));
    });
  }

  function moveTooltip(e) {
    const tip = $("scatter-tooltip");
    tip.style.left = `${Math.min(window.innerWidth - 280, e.clientX + 14)}px`;
    tip.style.top = `${Math.min(window.innerHeight - 135, e.clientY - 12)}px`;
  }

  function renderScorecard() {
    const meta = getMeta();
    const pm = meta.primary_metric;
    const secs = meta.secondary_metrics || [];
    const compKey = pm.completed_key || "completed";
    const totalKey = pm.denominator_key || "total";
    const nodeMap = getNodeMap();
    const cohortNodes = filterNodesByCohort(getNodes());
    const base = resolveCohortBaseline(cohortNodes);
    const baseScore = primaryScore(base);

    const isEmptyPlaceholder = (n) => {
      if (primaryScore(n) !== null) return false;
      const st = String(n.status || "");
      if (st !== "paused" && st !== "planned" && st !== "queued") return false;
      const comp = n.metrics?.[compKey];
      return !isNum(comp) || comp <= 0;
    };

    let list = cohortNodes.filter((n) => {
      if (ui.scFilter === "valid") return !isGraveNode(n) && !isSmallSampleNode(n) && !isEmptyPlaceholder(n);
      if (ui.scFilter === "small") return !isGraveNode(n);
      return true;
    });
    if (!list.length && ui.compareCohort !== "all" && ui.scFilter === "valid") {
      list = cohortNodes.filter((n) => !isGraveNode(n));
    }

    const sortSec = secs.find((s) => s.key === ui.scSort);
    const allScores = list.map((n) => primaryScore(n)).filter(isNum);
    const maxScore = (pm.kind === "ratio" && pm.format === "percent") ? 100 : Math.max(1, ...allScores, baseScore || 0);

    const isAuxDomain = (n) => Boolean(n && typeof n.metric_kind === "string" && n.metric_kind.trim());

    list.sort((a, b) => {
      if (isGraveNode(a) !== isGraveNode(b)) return isGraveNode(a) ? 1 : -1;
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
      const grave = isGraveNode(n);
      const small = isSmallSampleNode(n);
      const partial = isPartialNode(n);
      const badge = getOutcomeBadge(n);

      let refNode = null;
      if (n.control_id && nodeMap.has(n.control_id) && n.control_id !== n.id) {
        refNode = nodeMap.get(n.control_id);
      } else if (base && n.id !== base.id && (!n.cohort || !base.cohort || n.cohort === base.cohort)) {
        refNode = base;
      }
      const refScore = primaryScore(refNode);

      const hasExplicitCtrl = Boolean(n.control_id && refNode && refNode.id === n.control_id);
      let deltaStr = "";
      if (score !== null && refNode && refScore !== null && !grave && (!small || hasExplicitCtrl) && !partial) {
        const d = score - refScore;
        const good = pm.higher_is_better === false ? (d < 0) : (d > 0);
        const cls = Math.abs(d) < 0.0001 ? "zero" : (good ? "pos" : "neg");
        const unit = pm.format === "percent" ? "pp" : (pm.unit || "");
        const dec = pm.format === "percent" ? 1 : (Math.abs(d) < 10 ? 3 : 1);
        const ctrlShort = (refNode && (refNode.short_label || refNode.name)) ? plainName(refNode) : n.control_id;
        const refTag = (n.control_id && (!base || n.control_id !== base.id))
          ? `<span class="sc-delta-ref" title="${L("对照基准：", "vs ")}${esc(n.control_id)}">vs ${esc(ctrlShort.length > 16 ? n.control_id : ctrlShort)}</span>` : "";
        deltaStr = `<span class="sc-delta-wrap"><span class="metric-delta mono ${cls}">${d > 0 ? "+" : ""}${d.toFixed(dec)}${unit}</span>${refTag}</span>`;
      } else if (partial && denom && isNum(m[totalKey]) && denom < m[totalKey]) {
        deltaStr = `<span class="metric-delta mono" style="color:var(--sky);">${L("进度", "Run")} ${denom}/${m[totalKey]}</span>`;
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
        badges.push(`<span class="pill pill-plan" title="${L("非主解题榜口径", "Auxiliary pipeline metric")}">🏷️ ${esc(n.metric_kind)}</span>`);
      }
      const snrHtml = renderSignalPill(n);
      if (snrHtml) badges.push(snrHtml);
      badges.push(`<span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>`);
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
                ${n.is_baseline ? `<span title="${esc(meta.baseline_label)}">👑</span>` : ""}
                ${n.priority === "P0" && !grave ? `<span class="pill pill-p0">P0</span>` : ""}
                ${ui.compareCohort === "all" && n.cohort ? `<span class="cohort-tag">${esc(n.cohort)}</span>` : ""}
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
      tbody.innerHTML = list.map((n) => renderSingleRow(n, false)).join("");
    }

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
      tr.addEventListener("click", () => openNodeDrawer(tr.dataset.nodeId));
    });
    applyTextHighlights($("view-compare"), { tab: "compare", scope_kind: "tab", scope_id: "" });
  }

  /* ---------- TAB 3: 远端队列 & 墓地 ---------- */
  function renderOpsTab() {
    const container = $("view-ops");
    const meta = getMeta();
    const queues = (ui.payload && ui.payload.queues) || [];
    const ghosts = (ui.payload && ui.payload.ghost_queues) || [];
    const discovered = getDiscoveredNodes();
    const graveNodes = getNodes().filter(isGraveNode);
    const nodeMap = getNodeMap();
    const branchMap = getBranchMap();

    const unregTotal = ghosts.length + discovered.length;
    const ghostHeaderPill = unregTotal > 0
      ? `<span class="pill pill-invalidated">🚨 ${L(`${unregTotal} 项待纳管（${discovered.length} 新实验 · ${ghosts.length} 幽灵队列）`, `${unregTotal} unadopted (${discovered.length} ${discovered.length === 1 ? "run" : "runs"} · ${ghosts.length} ${ghosts.length === 1 ? "ghost" : "ghosts"})`)}</span>`
      : `<span class="pill pill-done">✓ ${L("已全部纳管 · 0 未登记项", "All tracked · 0 unregistered")}</span>`;

    const queueCardsHtml = queues.length ? queues.map((q) => {
      const sm = NODE_STATUS_META[q.status] || NODE_STATUS_META.paused;
      const done = isNum(q.progress_done) ? q.progress_done : null;
      const total = isNum(q.progress_total) ? q.progress_total : null;
      const pct = (done !== null && total && total > 0) ? Math.min(100, Math.round((done / total) * 100)) : 0;
      const linked = Array.isArray(q.linked_node_ids) ? q.linked_node_ids : [];
      const pidTxt = q.pid ? `PID ${q.pid} (${q.pid_alive ? L("存活", "alive") : L("已退出", "exited")})` : L("无活进程", "no process");

      return `
        <div class="queue-card status-${esc(q.status || "paused")}">
          <div class="qc-top">
            <div class="qc-title">
              <span class="dot ${sm.dot}"></span>
              <span>${esc(q.label || q.queue_id)}</span>
            </div>
            <span class="pill ${sm.pill}">${nodeStatusLabel(q.status || "paused")}</span>
          </div>
          <div style="font-size:12.5px;color:var(--text);">${esc(q.current_task || q.detail || L("等待调度", "Waiting"))}</div>
          ${total ? `
            <div style="display:flex;align-items:center;gap:9px;">
              <div class="slim-track"><div class="slim-fill" style="width:${pct}%;background:${sm.color};"></div></div>
              <span class="mono" style="font-size:11.5px;color:var(--text-2);white-space:nowrap;">${done !== null ? done : 0}/${total}</span>
            </div>` : ""}
          <div class="qc-kv">
            <span class="qc-k">${L("进程/端口", "PID / Ports")}</span>
            <span class="qc-v mono">${esc(pidTxt)}${q.ports ? ` · ${L("端口", "ports")} ${esc(q.ports)}` : ""}</span>
            <span class="qc-k">${L("远端路径", "Path")}</span>
            <span class="qc-v mono" style="font-size:11px;">${esc(q.path || "—")}</span>
            <span class="qc-k">${L("核实时间", "Verified")}</span>
            <span class="qc-v mono" ${q.updated_at ? `data-live-ts="${esc(q.updated_at)}"` : ""}>${esc(fmtVerifiedTime(q.updated_at))}</span>
          </div>
          ${linked.length ? `
            <div class="qc-links">
              ${linked.map((id) => {
                const ln = nodeMap.get(id);
                return `<button type="button" class="node-link-btn" data-open-node="${esc(id)}">${esc(ln ? plainName(ln) : id)} <span class="mono" style="opacity:0.75;">(${esc(id)})</span></button>`;
              }).join("")}
            </div>` : ""}
        </div>
      `;
    }).join("") : `<div style="padding:18px;color:var(--text-3);font-size:12.5px;">${L(`暂无远端队列缓存 — 点击右上角「${esc(meta.refresh_button_label)}」执行只读探测`, `No live queue cache yet — click "${esc(meta.refresh_button_label)}" to run a read-only probe`)}</div>`;

    const discoveredZoneHtml = discovered.length ? `
      <div class="ghost-zone">
        ${!ui.staticMode && discovered.length > 1 ? `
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
              ${!ui.staticMode ? `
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
            ${!ui.staticMode ? `
              <div style="display:flex;gap:7px;">
                <button type="button" class="btn btn-sm btn-rose" data-claim-ghost="${idx}">+ ${L("一键纳管", "Adopt")}</button>
                <button type="button" class="btn btn-sm" data-ignore-ghost="${idx}">${L("忽略", "Ignore")}</button>
              </div>` : ""}
          </div>
        `).join("")}
      </div>` : "";

    const mythCardsHtml = graveNodes.length ? graveNodes.map((n) => {
      const ovt = n.old_vs_truth && typeof n.old_vs_truth === "object" ? n.old_vs_truth : null;
      const misleading = (ovt && ovt.misleading) || n.pivot_badge || L(`${plainName(n)}（旧口径结果）`, `${plainName(n)} (legacy result)`);
      const truth = (ovt && ovt.truth) || n.graveyard_reason || L("已作废，不参与当前主线对比", "Invalidated; excluded from main comparisons");

      return `
        <article class="myth-card" data-open-node="${esc(n.id)}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="display:flex;align-items:center;gap:7px;min-width:0;">
              <span class="plain-title">${esc(plainName(n))}</span>
              <span class="code-tag">${esc(n.id)}</span>
            </div>
            <span class="pill pill-invalidated">🪦 ${L("已作废", "Invalidated")}</span>
          </div>
          <div class="myth-box">
            <div class="myth-old"><b>❌ ${L("旧假象：", "Old Myth: ")}</b>${esc(misleading)}</div>
            <div class="myth-truth"><b>✓ ${L("真相：", "Verified Truth: ")}</b>${esc(truth)}</div>
          </div>
          <div class="myth-foot mono">
            <span>${L("来源", "Source")} ${esc(n.session_id || "—")}</span>
            <span style="color:var(--text-2);">${L("点击查看详情或恢复", "Inspect or restore")} →</span>
          </div>
        </article>
      `;
    }).join("") : `<div style="padding:18px;color:var(--text-3);font-size:12.5px;">${L("墓地为空", "Graveyard is empty")}</div>`;

    const hints = getLedgerHints();
    const hintsPanelHtml = hints.length ? `
      <div class="panel" id="ops-hints-panel">
        <div class="panel-head">
          <div class="panel-title">
            <span>📜 ${L("外部记录线索（只读参考）", "External Ledger Hints (Read-Only)")}</span>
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
              ${!ui.staticMode ? `<button type="button" class="btn btn-sm btn-ghost" data-ops-branch-hint="${idx}">${L("+ 建分支", "+ Branch")}</button>` : ""}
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
              <span>🖥️ ${esc(cs.title || L("集群拓扑与最近核查快照（离线归档）", "Cluster Topology & Verified Snapshot"))}</span>
              ${cs.subtitle ? `<span class="panel-hint">${esc(cs.subtitle)}</span>` : ""}
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${cs.snapshot_at ? `<span class="pill pill-queued mono">📸 ${L("快照时间", "Snapshot")} ${esc(cs.snapshot_at)}</span>` : ""}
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
              <span>${esc(meta.remote_label)} ${L("活态队列详情", "Live Queues")}</span>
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
            <span>🪦 ${L("已作废与旧口径墓地（解惑卡片）", "Invalidated Runs & Graveyard (Myth-Busters)")}</span>
            <span class="panel-hint">${L(`隔离旧协议与不可比口径，防止误与当前${meta.baseline_label}混比`, `Isolates legacy traps so they never silently poison ${meta.baseline_label} comparisons`)}</span>
          </div>
          <span class="pill pill-muted mono">${L(`${graveNodes.length} 项`, `${graveNodes.length} items`)}</span>
        </div>
        <div class="grave-grid">${mythCardsHtml}</div>
      </div>
      ${hintsPanelHtml}
    `;

    container.querySelectorAll("[data-ops-branch-hint]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const hint = hints[Number(btn.dataset.opsBranchHint)];
        if (!hint) return;
        const allBr = getBranches();
        openBranchFormDrawer({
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

    container.querySelectorAll("[data-open-node]").forEach((el) => {
      el.addEventListener("click", () => openNodeDrawer(el.dataset.openNode));
    });
    const opsAdoptAll = $("btn-ops-adopt-all");
    if (opsAdoptAll) {
      opsAdoptAll.addEventListener("click", async () => {
        await postJson(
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
        await postJson(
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
        if (g) openGhostDrawer(g);
      });
    });
    container.querySelectorAll("[data-ignore-ghost]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const g = ghosts[Number(btn.dataset.ignoreGhost)];
        if (g) {
          await postJson(
            "/api/node/update",
            { action: "ignore_ghost", ghost_id: g.id, path: g.path, expected_rev: getRev() },
            { okMsg: L(`已忽略 ${g.id}`, `Ignored ${g.id}`) }
          );
        }
      });
    });
    applyTextHighlights(container, { tab: "ops", scope_kind: "tab", scope_id: "" });
  }

  /* ---------- Drawer Shell & CAS Conflict Recovery Banner ---------- */
  function openDrawerShell() {
    $("drawer-backdrop").classList.add("open");
    $("drawer").classList.add("open");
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
    $("drawer").classList.remove("open");
    $("drawer").setAttribute("aria-hidden", "true");
    document.querySelectorAll(".sc-row.is-selected").forEach((r) => r.classList.remove("is-selected"));
    if (ui.pendingExternalSync && !ui.staticMode) {
      syncLatestState({ silent: true, reason: "post_edit" });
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
        <b>⚠️ ${L(`并发版本冲突（当前最新 rev=${esc(newRev)}）`, `Revision Conflict (latest rev=${esc(newRev)})`)}</b>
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
      .map((aid) => `<span class="axis-mini-chip">🧭 ${esc(axisLabelById(aid))}</span>`)
      .join("");
    const branchMom = computeMomentumChain(b.id);
    const branchPreflight = getBranchPreflightWarnings(b);
    const isTerminalBranch = st === "completed" || st === "abandoned" || st === "failed";
    const showOptSection = Boolean(b.step_plan || (!isTerminalBranch && (b.preflight || branchPreflight.length)) || branchMom.hops.length >= 2 || st === "running" || st === "planned");
    const stepVerdict = computeStepPlanVerdict(b);
    const spObj = (b.step_plan && typeof b.step_plan === "object") ? b.step_plan : null;

    const isHlBranch = Boolean(b.highlighted);
    const bHlColor = hlColorOf(b.highlight_color);
    $("drawer-title-row").innerHTML = `
      ${isHlBranch ? `<span class="pill hl-pill hl-${bHlColor}">★ ${L("重点", "Focus")}</span>` : ""}
      <span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>
      ${b.priority === "P0" ? `<span class="pill pill-p0">${L("P0 主线", "P0 Main")}</span>` : ""}
      ${b.period ? `<span class="period-chip">📅 ${esc(b.period)}</span>` : ""}
      ${branchAxesChips}
      <span style="font-size:15px;font-weight:700;">${esc(b.title || b.id)}</span>
      <span class="code-tag">${esc(b.id)}</span>
    `;
    $("drawer-subtitle").textContent = b.subtitle || `${L("视图", "View")}: ${b.view_kind || "summary"}`;

    const linkedIds = Array.isArray(b.node_ids) ? b.node_ids : [];
    const linkedRowsHtml = linkedIds.map((nid) => {
      const n = nodeMap.get(nid);
      if (!n) return "";
      const badge = getOutcomeBadge(n);
      const sc = primaryScore(n);
      let deltaTxt = "—";
      const refNode = (n.control_id && nodeMap.has(n.control_id) && n.control_id !== n.id)
        ? nodeMap.get(n.control_id)
        : (base && n.id !== base.id && (!n.cohort || !base.cohort || n.cohort === base.cohort) ? base : null);
      const refScore = primaryScore(refNode);
      const hasExplicitCtrl = Boolean(n.control_id && refNode && refNode.id === n.control_id);
      if (sc !== null && refNode && refScore !== null && (!isSmallSampleNode(n) || hasExplicitCtrl) && !isPartialNode(n)) {
        const d = sc - refScore;
        const unit = pm.format === "percent" ? "pp" : (pm.unit || "");
        const vsHint = (n.control_id && (!base || n.control_id !== base.id)) ? ` (${n.control_id})` : "";
        deltaTxt = `${d >= 0 ? "+" : ""}${d.toFixed(1)}${unit}${vsHint}`;
      } else if (n.is_baseline) {
        deltaTxt = meta.baseline_label;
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
      return `
        <tr data-branch-open-node="${esc(n.id)}" style="cursor:pointer;">
          <td>${n.highlighted ? `<span class="pill hl-pill hl-${hlColorOf(n.highlight_color)}" style="margin-right:4px;">★</span>` : ""}<span style="font-weight:600;">${esc(plainName(n))}</span> <span class="code-tag">${esc(n.id)}</span></td>
          <td class="mono" style="font-weight:700;">${esc(fmtPrimaryShort(n))}</td>
          <td class="mono" style="color:var(--text-2);">${esc(deltaTxt)}</td>
          <td><span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span></td>
        </tr>
        ${secStr ? `<tr data-branch-open-node="${esc(n.id)}" style="cursor:pointer;"><td colspan="4" class="mono" style="font-size:10.5px;color:var(--text-3);padding-top:0;">${esc(secStr)}</td></tr>` : ""}
      `;
    }).join("");

    const branchBeliefs = getBranchBeliefs(b.id);
    const beliefsHtml = branchBeliefs.length
      ? `<div class="belief-list">
          ${branchBeliefs.map((bel) => {
            const bdg = beliefStatusBadge(bel.status);
            const supNodes = Array.isArray(bel.supporting_nodes) ? bel.supporting_nodes : [];
            const conNodes = Array.isArray(bel.contradicting_nodes) ? bel.contradicting_nodes : [];
            const proofN = typeof bel.proof_count === "number" ? bel.proof_count : supNodes.length;
            return `
              <div class="belief-card status-${esc(bel.status || "hypothesis")}">
                <div class="belief-head">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span class="pill ${bdg.cls}">${bdg.label}</span>
                    <span class="code-tag mono">proof ×${esc(proofN)}</span>
                    <span class="code-tag mono">${esc(bel.id)}</span>
                  </div>
                  ${typeof bel.confidence === "number" ? `<span class="mono" style="font-size:10.5px;color:var(--text-3);">conf ${Math.round(bel.confidence * 100)}%</span>` : ""}
                </div>
                <div class="belief-claim">${esc(bel.claim)}</div>
                ${(supNodes.length || conNodes.length) ? `
                  <div class="belief-evidence-row">
                    ${supNodes.map((nid) => `<button type="button" class="belief-node-chip is-sup" data-branch-open-node="${esc(nid)}" title="${L("支持证据节点", "Supporting evidence node")}">+ ${esc(nid)}</button>`).join("")}
                    ${conNodes.map((nid) => `<button type="button" class="belief-node-chip is-con" data-branch-open-node="${esc(nid)}" title="${L("反驳证据节点", "Contradicting evidence node")}">− ${esc(nid)}</button>`).join("")}
                  </div>
                ` : ""}
              </div>`;
          }).join("")}
        </div>`
      : `<div style="font-size:12px;color:var(--text-3);">${L("暂无结构化研究信念（可通过下方快速记录或 CLI/MCP 沉淀）", "No structured research beliefs yet")}</div>`;

    const relatedTargets = new Set([b.id, ...linkedIds, ...branchBeliefs.map((bel) => bel.id)]);
    const branchEvents = getEvents()
      .filter((ev) => relatedTargets.has(ev.target_id) || ev.branch_id === b.id)
      .slice(-15)
      .reverse();

    let expectedRev = getRev();

    $("drawer-content").innerHTML = `
      ${!ui.staticMode ? `
        <div class="drawer-actions">
          <button type="button" class="btn btn-sm ${isHlBranch ? "btn-amber" : "btn-ghost"}" id="btn-bi-highlight">${isHlBranch ? `★ ${L("已高亮", "Highlighted")}` : `⭐ ${L("重点高亮", "Highlight")}`}</button>
          <button type="button" class="btn btn-primary btn-sm" id="btn-bi-edit">✏️ ${L("编辑分支", "Edit Branch")}</button>
          <button type="button" class="btn btn-sm" id="btn-bi-fork">+ ${L("分叉子分支", "Fork Child")}</button>
          <button type="button" class="btn btn-indigo btn-sm" id="btn-bi-session">👥 ${L("认领 / 交接", "Claim / Handoff")}</button>
          <button type="button" class="btn btn-rose btn-sm" id="btn-bi-delete">🗑️ ${L("删除", "Delete")}</button>
        </div>` : ""}
      ${renderEntityHighlightBar("branch", b)}

      ${takeaway ? `
        <div class="drawer-takeaway-card status-${esc(st)}" data-toc-label="${L("核心结论", "Takeaway")}">
          <div class="drawer-takeaway-k">💡 ${L("一句话核心结论", "Decisive Takeaway")}</div>
          <div class="drawer-takeaway-v">${esc(takeaway)}</div>
        </div>` : ""}

      <div class="d-section" data-toc-label="${L("目的", "Purpose")}">
        <div class="d-sec-title">🎯 ${L("实验目的、改动与判定门槛", "Purpose, Changes & Decision Gate")}</div>
        <div class="kv-grid">
          <span class="kv-k">🎯 ${L("实验目的", "Purpose")}</span><div class="kv-v" style="font-weight:600;color:var(--text-strong);">${purpose ? esc(purpose) : `<span style="color:var(--text-3)">—</span>`}</div>
          ${(rationale && rationale !== purpose) ? `<span class="kv-k">${L("触发背景", "Rationale")}</span><div class="kv-v">${esc(rationale)}</div>` : ""}
          <span class="kv-k">${L("核心改动", "Key Changes")}</span><div class="kv-v">${changes ? esc(changes) : `<span style="color:var(--text-3)">—</span>`}</div>
          <span class="kv-k">${L("判定门槛", "Decision Gate")}</span><div class="kv-v">${b.decision_gate ? esc(stripLeadingLabel(b.decision_gate, "判定门槛")) : `<span style="color:var(--text-3)">—</span>`}</div>
          ${b.hygiene_status === "parked_intentional" ? `<span class="kv-k">${L("状态说明", "Hygiene")}</span><div class="kv-v"><span class="pill pill-muted">⏸️ ${L("有意暂缓（已豁免僵尸衰减误报）", "Intentionally Parked (Decay Exempt)")}</span></div>` : ""}
        </div>
      </div>

      ${showOptSection ? `
        <div class="d-section" data-toc-label="${L("门控避坑", "Gates & Traps")}">
          <div class="d-sec-title">🧭 ${L("动量脉络、止损门控与前瞻避坑", "Momentum, Step Gates & Pre-Flight")}</div>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="pill ${branchMom.tone}">${esc(branchMom.label)}</span>
            <div class="mom-trail">
              ${branchMom.hops.map((h, idx) => `${idx > 0 ? "<span>→</span>" : ""}<button type="button" class="mom-hop" data-drawer-inspect-branch="${esc(h.id)}">${esc(h.title.length > 22 ? `${h.title.slice(0, 21)}…` : h.title)}</button>`).join("")}
            </div>
          </div>
          ${(spObj || st === "running" || st === "planned") ? `
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11.5px;color:var(--text-2);">
              <span class="pill ${stepVerdict.pillCls}">${esc(stepVerdict.label)}</span>
              <span>🎯 ${esc((spObj && spObj.expected_gain) || L("待补录", "TBD"))}</span>
              <span>·</span>
              <span>💰 ${esc((spObj && spObj.cost_estimate) || L("待补录", "TBD"))}</span>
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

      ${(b.comparison_table || (Array.isArray(b.extra_tables) && b.extra_tables.length)) ? `
        <div class="d-section" data-toc-label="${L("数据对照", "Tables")}">
          <div class="d-sec-title">📊 ${L("实验数据对照表（完整明细）", "Controlled Experimental Results")}</div>
          ${b.comparison_table ? renderComparisonTable(b.comparison_table, { compact: false }) : ""}
          ${Array.isArray(b.extra_tables) ? b.extra_tables.map((t) => renderComparisonTable(t, { compact: false })).join("") : ""}
        </div>` : ""}

      ${Array.isArray(b.dynamics) && b.dynamics.length ? `
        <div class="d-section" data-toc-label="${L("步级演化", "Dynamics")}">
          <div class="d-sec-title">📈 ${L("训练与验证步级演化", "Training & Stage Dynamics")}</div>
          ${b.dynamics.map((dyn) => {
            const vals = Array.isArray(dyn.spark_values) ? dyn.spark_values.filter(isNum) : [];
            const labels = Array.isArray(dyn.spark_labels) ? dyn.spark_labels : [];
            let sparkHtml = "";
            if (vals.length >= 2) {
              const W = 420, H = 56, pl = 18, pr = 18, pt = 14, pb = 14;
              const minV = Math.min(...vals);
              const maxV = Math.max(...vals);
              const span = (maxV - minV) || 1;
              const pts = vals.map((v, i) => {
                const x = pl + ((W - pl - pr) * i) / (vals.length - 1);
                const y = pt + (H - pt - pb) * (1 - (v - minV) / span);
                return { x, y, v, lbl: labels[i] || `#${i}` };
              });
              const poly = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
              sparkHtml = `
                <svg class="dyn-spark-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
                  <polyline points="${poly}" fill="none" stroke="var(--sky)" stroke-width="2" />
                  ${pts.map((p) => `
                    <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3.2" fill="var(--emerald)" />
                    <text x="${p.x.toFixed(1)}" y="${(p.y - 6).toFixed(1)}" text-anchor="middle" fill="var(--text-strong)" font-size="9" class="mono">${esc(p.v)}${esc(dyn.spark_unit || "")}</text>
                    <text x="${p.x.toFixed(1)}" y="${H - 2}" text-anchor="middle" fill="var(--text-3)" font-size="8.5" class="mono">${esc(p.lbl)}</text>
                  `).join("")}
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
        </div>` : ""}

      ${Array.isArray(b.case_studies) && b.case_studies.length ? `
        <div class="d-section" data-toc-label="${L("一手案例", "Cases")}">
          <div class="d-sec-title">🔎 ${L("典型案例归因与一手原始证据", "Representative Cases & Firsthand Evidence")}</div>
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
                      <span>📄 ${esc(cs.evidence_title || L("查看一手原始证据（Diff / 日志切片）", "View Firsthand Raw Evidence"))}</span>
                      <span class="mono" style="font-size:10px;opacity:0.8;">▾</span>
                    </summary>
                    <pre class="case-evidence-pre mono">${esc(cs.evidence_code)}</pre>
                    ${cs.evidence_note ? `<div class="case-evidence-note">${esc(cs.evidence_note)}</div>` : ""}
                  </details>
                ` : ""}
              </div>
            `).join("")}
          </div>
        </div>` : ""}

      ${b.protocol && typeof b.protocol === "object" && Object.keys(b.protocol).length ? `
        <div class="d-section" data-toc-label="${L("协议超参", "Protocol")}">
          <div class="d-sec-title">⚙️ ${L("实验协议、超参与算力成本", "Experimental Protocol & Cost")}</div>
          ${renderProtocolGrid(b.protocol)}
        </div>` : ""}

      <div class="d-section" data-toc-label="${L("关联节点", "Runs")}">
        <div class="d-sec-title" style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <span>${L("关联实验对比（同口径配对对照）", "Linked Experiment Runs")}</span>
        </div>
        ${linkedRowsHtml ? `
          <div class="card-metric-table-wrap">
            <table class="card-metric-table">
              <thead>
                <tr>
                  <th>${L("实验节点", "Run")}</th>
                  <th>${esc(pm.label)}</th>
                  <th>${L(`相对${meta.baseline_label}`, `vs ${meta.baseline_label}`)}</th>
                  <th>${L("结果", "Outcome")}</th>
                </tr>
              </thead>
              <tbody>${linkedRowsHtml}</tbody>
            </table>
          </div>
        ` : `<div style="font-size:12px;color:var(--text-3);">${L("该分支暂未关联实验节点", "No runs logged to this branch yet")}</div>`}
        ${!ui.staticMode ? `
          <details class="form-adv-fold" id="branch-log-run-fold" style="margin-top:6px;">
            <summary><span>➕ ${L("快速记录一次实验运行 (+ Log Run)", "+ Log Run to This Branch")}</span><span class="mono" style="font-size:10px;">▾</span></summary>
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
                  <label>${esc(pm.label)} (${esc(pm.key || "value")})</label>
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
                <button type="submit" class="btn btn-sm btn-primary">💾 ${L("记录并关联到本分支", "Log Run")}</button>
              </div>
            </form>
          </details>
        ` : ""}
      </div>

      <div class="d-section" data-toc-label="${L("研究信念", "Beliefs")}">
        <div class="d-sec-title">${L(`研究信念 / 演化观察 (${branchBeliefs.length})`, `Research Beliefs (${branchBeliefs.length})`)}</div>
        ${beliefsHtml}
        ${!ui.staticMode ? `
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
        <div class="d-sec-title">${L(`关键发现（只记改变决策的结论 · ${findings.length}）`, `Key Findings — Decision-Changing Only (${findings.length})`)}</div>
        ${findings.length ? renderFindingsList(findings) : `<div style="font-size:12px;color:var(--text-3);">${L("暂无关键发现", "No key findings yet")}</div>`}
        ${!ui.staticMode ? `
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
            <span>📋 ${L("过程记录与执行细节", "Execution Notes & Audit Details")}</span>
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

    $("drawer-content").querySelectorAll("[data-branch-open-node]").forEach((row) => {
      row.addEventListener("click", () => openNodeDrawer(row.dataset.branchOpenNode));
    });
    $("drawer-content").querySelectorAll("[data-open-node]").forEach((row) => {
      row.addEventListener("click", () => openNodeDrawer(row.dataset.openNode));
    });
    $("drawer-content").querySelectorAll("[data-drawer-inspect-branch]").forEach((btn) => {
      btn.addEventListener("click", () => openBranchDrawer(btn.dataset.drawerInspectBranch));
    });

    if (!ui.staticMode) {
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
            if (sv !== "" && Number.isFinite(Number(sv))) metrics[pm.key || "value"] = Number(sv);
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
          const res = await postJson("/api/run/log", body, {
            okMsg: L("已记录实验运行并关联到分支", "Run logged to branch"),
          });
          if (res && res.ok) openBranchDrawer(b.id);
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
            const res = await postJson(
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
            if (res && res.ok) openBranchDrawer(b.id);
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
            const res = await postJson(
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
            if (res && res.ok) openBranchDrawer(b.id);
          };
          await submitBelief(expectedRev);
        };
      }
    }

    buildDrawerToc($("drawer-content"));
    annotateGlossaryTerms($("drawer-content"));
    applyTextHighlights($("drawer-content"), { tab: ui.activeTab, scope_kind: "branch_drawer", scope_id: b.id });
    openDrawerShell();
  }

  /* ---------- Drawer Mode: Sessions & Handoffs ---------- */
  async function openSessionsDrawer({ defaultBranchId = null } = {}) {
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "sessions";

    // Open drawer shell IMMEDIATELY so user sees instant feedback before network fetch completes!
    $("drawer-title-row").innerHTML = `
      <span class="pill pill-planned">👥 ${L("多会话协作与交接", "Sessions & Handoffs")}</span>
    `;
    $("drawer-subtitle").textContent = L("正在拉取最新会话与审计事件...", "Loading active sessions & audit events...");
    $("drawer-content").innerHTML = `<div class="d-section" style="padding:20px;text-align:center;color:var(--text-3);">${L("加载中...", "Loading...")}</div>`;
    openDrawerShell();

    if (!ui.staticMode) {
      try {
        const resp = await fetch("/api/sessions?limit=50", { cache: "no-store" });
        if (resp.ok) {
          const sRes = await resp.json();
          if (ui.payload && Array.isArray(sRes.sessions)) {
            ui.payload.sessions = sRes.sessions;
            ui.payload.recent_events = sRes.recent_events || [];
            if (typeof sRes.rev === "number") ui.payload.rev = sRes.rev;
            renderHeader();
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
      <span class="pill pill-planned">👥 ${L("多会话协作与交接", "Sessions & Handoffs")}</span>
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
            ${!ui.staticMode && isAct ? `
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
        <div class="d-sec-title">${L(`会话列表 (${sessions.length})`, `Sessions (${sessions.length})`)}</div>
        <div style="display:flex;flex-direction:column;gap:8px;">${sessionsHtml}</div>
      </div>

      ${!ui.staticMode ? `
        <div class="d-section">
          <div class="d-sec-title">${L("认领 / 续约会话", "Claim / Renew Session")}</div>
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
                <option value="human">human</option>
                <option value="cli">cli</option>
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
              <button type="submit" class="btn btn-primary btn-sm">✋ ${L("认领 / 心跳续约", "Claim / Heartbeat")}</button>
            </div>
          </form>
        </div>

        <div class="d-section">
          <div class="d-sec-title">${L("结构化交接", "Structured Handoff")}</div>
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
              <button type="submit" class="btn btn-indigo btn-sm">🤝 ${L("提交结构化交接", "Submit Handoff")}</button>
            </div>
          </form>
        </div>
      ` : ""}

      <div class="d-section">
        <div class="d-sec-title">${L("变更时间线 (session_events.jsonl)", "Audit Timeline (session_events.jsonl)")}</div>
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

    if (!ui.staticMode) {
      $("drawer-content").querySelectorAll("[data-release-session]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sid = btn.dataset.releaseSession;
          const res = await postJson(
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
        const res = await postJson(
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
        const res = await postJson(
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
    if (ui.staticMode) return;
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
      <span class="pill pill-planned">📌 ${L("编辑立项前置", "Edit Project Charter")}</span>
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
            <label>🎯 ${L("立项动机一句话（Motivation Headline）", "Motivation Headline")}</label>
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
            <label>🔍 ${L("前期调研结论摘要（Survey Headline）", "Prior Survey Headline")}</label>
            <input name="sur_headline" value="${esc(sur.headline || "")}" placeholder="${L("前期业界或内部调研的核心判断", "Core takeaway from literature or prior runs")}" />
          </div>
          <div class="field full">
            <label>${L("调研条目（每行一条，格式：调研对象 | 关键发现 | 对本项目的启发）", "Survey Items (one per line: Topic | Finding | Takeaway)")}</label>
            <textarea name="sur_items" style="min-height:82px;" placeholder="${L("调研对象 | 关键事实 | 启发", "Topic | Key fact | Takeaway")}">${esc(surItemsTxt)}</textarea>
          </div>

          <div class="field full">
            <label>🤝 ${L("团队共识与铁律摘要（Consensus Headline）", "Team Consensus & Rules Headline")}</label>
            <input name="con_headline" value="${esc(con.headline || "")}" placeholder="${L("已拍板的团队约定与不可突破红线", "Locked evaluation protocols and non-negotiable rules")}" />
          </div>
          <div class="field full">
            <label>${L("共识条款（每行一条，格式：locked 或 evolving | 共识短标题 | 一句话说明）", "Consensus Rules (locked|evolving | Title | Detail)")}</label>
            <textarea name="con_rules" style="min-height:86px;" placeholder="${L("locked | 严禁联网评测 | 全程 --network=none 防泄漏", "locked | Offline eval only | Enforce --network=none")}">${esc(conRulesTxt)}</textarea>
          </div>

          <div class="field full">
            <label>🏁 ${L("终局北极星目标（North-Star Goal）", "North-Star Goal")}</label>
            <input name="goal_north_star" value="${esc(goals.north_star || "")}" placeholder="${L("一句话定义终局交付形态", "One-line definition of target deliverable")}" />
          </div>
          <div class="field full">
            <label>${L("阶段里程碑（每行一条，格式：短期/中期/终局 | achieved/active/planned | 目标 | 量化验收标准）", "Milestones (Horizon | achieved/active/planned | Target | Metric)")}</label>
            <textarea name="goal_milestones" style="min-height:76px;" placeholder="${L("短期 | active | 完成首轮烟测 | 达标门控", "Short-term | active | Finish pilot sweep | Gate metric")}">${esc(msTxt)}</textarea>
          </div>
          <div class="field full">
            <label>🚫 ${L("明确非目标（Non-Goals，每行一条）", "Explicit Non-Goals (one per line)")}</label>
            <textarea name="goal_non_goals" style="min-height:60px;" placeholder="${L("明确暂不做的边界项", "Out-of-scope items for this phase")}">${esc(ngTxt)}</textarea>
          </div>

          <div class="field full" style="margin-top:4px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <button type="submit" class="btn btn-primary">💾 ${L("保存立项前置", "Save Project Charter")}</button>
              <button type="button" class="btn btn-ghost" id="btn-cancel-charter-form">${L("取消", "Cancel")}</button>
            </div>
            <div class="safety-note" style="margin-top:6px;">🛡️ ${L("仅更新本地 state.json (overview.charter) 并记录审计日志，绝不触碰远端机器", "Updates local state.json (overview.charter) & audit log only; never touches remote hosts")}</div>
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

      const res = await postJson(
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
        renderAll();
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
    if (ui.staticMode) return;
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
              ${[["running", L("🔥 进行中", "🔥 Running")], ["planned", L("📋 未进行", "📋 Planned")], ["paused", L("⏸️ 已暂停", "⏸️ Paused")], ["completed", L("✅ 已完赛", "✅ Done")], ["failed", L("❌ 已失败", "❌ Failed")], ["abandoned", L("🚫 已放弃", "🚫 Abandoned")]].map(([k, lbl]) => `
                <option value="${k}" ${curStatus === k ? "selected" : ""}>${lbl}</option>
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
            <label>🎯 ${L("实验目的与关键改动（为什么要做 + 改了什么？）", "Purpose & Key Changes (Why + What changed?)")}</label>
            <input name="purpose" value="${esc(initPurpose)}" placeholder="${L("例：验证降低学习率至 1e-4 能否缓解后期过拟合", "e.g. Test if lr=1e-4 reduces late-epoch overfitting")}" />
            <input name="changes" value="${esc(initChanges)}" style="margin-top:6px;" placeholder="${L("关键变量改动（例：lr 3e-4 → 1e-4，其余超参固定）", "Key variable diff (e.g. lr 3e-4 -> 1e-4, all else fixed)")}" />
          </div>

          <details class="field full form-adv-fold" ${editing ? "open" : ""}>
            <summary>
              <span>⚙️ ${L("高级选项（结论 / 发现 / 维度 / 视图 / 关联节点）", "Advanced Options (Takeaway / Findings / Axes / View / Runs)")}</span>
              <span class="mono" style="font-size:10px;">▾</span>
            </summary>
            <div class="form-adv-body">
              <div class="field full">
                <label>${L("副标题（样本量 / 定位）", "Subtitle (sample size / scope)")}</label>
                <input name="subtitle" value="${esc(initSub)}" placeholder="${L("例：3 seeds · 50 epochs", "e.g. 3 seeds · 50 epochs")}" />
              </div>
              <div class="field full">
                <label>💡 ${L("一句话核心结论 (takeaway)", "One-Line Decisive Takeaway")}</label>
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
                <label>📋 ${L("过程记录与执行细节（默认折叠）", "Execution Notes & Audit Details (folded)")}</label>
                <textarea name="execution_notes" style="min-height:56px;" placeholder="${L("例：commit SHA / 集群队列 / 核验记录", "e.g. commit SHA / queue logs / audit checks")}">${esc(curExecNotes)}</textarea>
              </div>
              <div class="field full">
                <label>${L("判定门槛 (decision_gate)", "Decision Gate (Go / No-Go criteria)")}</label>
                <input name="decision_gate" value="${esc(initGate)}" placeholder="${L("例：若优于基线 ≥2% 则全量验证，否则止损", "e.g. Scale up if beats baseline by >=2%, else stop")}" />
              </div>
              <div class="field">
                <label>${L("卡片视图 (view_kind)", "Card View Style")}</label>
                <select name="view_kind">
                  ${[["summary", L("摘要 + 关键发现", "Summary + Findings")], ["comparison_table", L("对照数据表", "Comparison Table")], ["baseline_bars", L("横向柱状对比", "Baseline Bars")], ["smoke_list", L("紧凑清单", "Smoke List")], ["matrix_2x2", L("2×2 因子矩阵", "2×2 Matrix")], ["metric_table", L("多指标表", "Metric Table")]].map(([k, lbl]) => `
                    <option value="${k}" ${curViewKind === k ? "selected" : ""}>${lbl}</option>
                  `).join("")}
                </select>
              </div>
              <div class="field">
                <label>${L("清理策略 (hygiene_status)", "Hygiene Policy")}</label>
                <select name="hygiene_status">
                  <option value="" ${curHygiene !== "parked_intentional" ? "selected" : ""}>${L("常规活跃", "Active (Normal)")}</option>
                  <option value="parked_intentional" ${curHygiene === "parked_intentional" ? "selected" : ""}>⏸️ ${L("有意暂缓（免僵尸提醒）", "Intentionally Parked")}</option>
                </select>
              </div>
              <div class="field full">
                <label>${L("探索维度 / 轴标签（点击多选）", "Exploration Axes (multi-select)")}</label>
                <div class="parent-picker" id="branch-axes-picker">
                  ${allAxesDefs.map((ax) => `
                    <span class="pp-chip ${curAxes.has(ax.id) ? "selected" : ""}" data-aid="${esc(ax.id)}" title="${esc(ax.desc || "")}">🧭 ${esc(L(ax.label, ax.en))}</span>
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
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <button type="submit" class="btn btn-primary">${editing ? L("💾 保存分支修改", "💾 Save Changes") : L("🌱 创建分支", "🌱 Create Branch")}</button>
              <button type="button" class="btn btn-ghost" id="btn-cancel-branch-form">${L("取消", "Cancel")}</button>
            </div>
            <div class="safety-note" style="margin-top:6px;">🛡️ ${L("仅更新本地 state.json（CAS 并发校验），绝不影响远端运行进程", "Updates local state.json only (CAS rev checked); never touches remote jobs")}</div>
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

      const res = await postJson(endpoint, body, {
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
        renderAll();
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
    if (ui.staticMode) return;
    const bMap = getBranchMap();
    const target = bMap.get(branchId);
    if (!target) return;

    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "branch_delete";

    const directKids = getBranches().filter((b) => b.parent_id === branchId);
    const allDesc = collectBranchDescendants(branchId);
    const parentObj = target.parent_id ? bMap.get(target.parent_id) : null;
    const st = normBranchStatus(target.status);
    const bm = BRANCH_STATUS_META[st] || BRANCH_STATUS_META.planned;
    let formExpectedRev = getRev();

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-invalidated">🗑️ ${L("删除实验分支", "Delete Branch")}</span>
      <span style="font-size:15px;font-weight:700;">${esc(target.title)}</span>
    `;
    $("drawer-subtitle").textContent = L("确认移除方式（仅操作本地看板，不触碰远端实验）", "Choose how to remove this branch (local cockpit state only; never affects remote runs)");

    $("drawer-content").innerHTML = `
      <div class="d-section">
        <div class="d-sec-title">${L("待删除分支", "Target Branch")}</div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="pill ${bm.pill}">${branchStatusLabel(st)}</span>
          <span style="font-weight:600;">${esc(target.title)}</span>
          <span class="code-tag">${esc(target.id)}</span>
        </div>
        ${target.subtitle ? `<div style="font-size:12px;color:var(--text-2);">${esc(target.subtitle)}</div>` : ""}
      </div>

      <form id="branch-delete-form" class="d-section">
        ${directKids.length > 0 ? `
          <div class="d-sec-title">${L(`该分支下有 ${directKids.length} 个直接子分支（共 ${allDesc.size} 个后代）`, `Has ${directKids.length} direct child(ren) (${allDesc.size} descendant(s) total)`)}</div>
          <label class="radio-option">
            <input type="radio" name="del_mode" value="reparent" checked />
            <div>
              <div style="font-weight:600;color:var(--text);">${L("仅删此分支，子分支安全上挂（推荐）", "Delete this branch only & reparent children (Recommended)")}</div>
              <div style="font-size:11.5px;color:var(--text-2);">
                ${L(
                  `将「${directKids.map((k) => esc(k.title)).join("、")}」自动上挂到「${esc(parentObj ? parentObj.title : "顶层根分支")}」，不丢失子树。`,
                  `Automatically re-attach "${directKids.map((k) => esc(k.title)).join(", ")}" to "${esc(parentObj ? parentObj.title : "top-level root")}" without losing subtrees.`
                )}
              </div>
            </div>
          </label>
          <label class="radio-option">
            <input type="radio" name="del_mode" value="cascade" />
            <div>
              <div style="font-weight:600;color:var(--pill-fail-text);">${L("连同子分支一起级联删除", "Cascade delete with all child branches")}</div>
              <div style="font-size:11.5px;color:var(--text-2);">
                ${L(
                  `一并从看板移除此分支及全部 ${allDesc.size} 个子分支（共删除 ${allDesc.size + 1} 条）。`,
                  `Remove this branch and all ${allDesc.size} descendant(s) (${allDesc.size + 1} total).`
                )}
              </div>
            </div>
          </label>
        ` : `
          <div style="font-size:12.5px;color:var(--text-2);">${L("该分支无子分支，可直接移除。", "This branch has no child branches and can be removed directly.")}</div>
          <input type="hidden" name="del_mode" value="reparent" />
        `}

        <div class="safety-note" style="margin-top:4px;">
          🛡️ ${L("仅从本地看板 <code>state.json</code> 移除分支记录，绝不影响远端进程或原始数据文件。", "Removes branch record from local <code>state.json</code> only; never touches remote jobs or raw files.")}
        </div>

        <div style="display:flex;align-items:center;gap:8px;margin-top:6px;">
          <button type="submit" class="btn btn-rose">🗑️ ${L("确认删除", "Confirm Delete")}</button>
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
      const res = await postJson(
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
        renderAll();
      }
    }

    $("branch-delete-form").onsubmit = async (e) => {
      e.preventDefault();
      await submitDelete(formExpectedRev);
    };

    openDrawerShell();
  }

  /* ---------- Drawer Mode: Node Inspect & Local Intent ---------- */
  function formatConfigDiff(diff) {
    if (!diff) return `<span style="color:var(--text-3)">${L("无差异说明", "None recorded")}</span>`;
    if (typeof diff === "string") return `<span>${esc(diff)}</span>`;
    if (Array.isArray(diff)) {
      return `<div class="diff-chips">${diff.map((x) => `<span class="diff-chip mono">${esc(x)}</span>`).join("")}</div>`;
    }
    if (typeof diff === "object") {
      const entries = Object.entries(diff);
      if (!entries.length) return `<span style="color:var(--text-3)">${L("无", "None")}</span>`;
      return `<div class="diff-chips">${entries.map(([k, v]) => `<span class="diff-chip mono">${esc(k)}=${esc(typeof v === "object" ? JSON.stringify(v) : v)}</span>`).join("")}</div>`;
    }
    return `<span>${esc(String(diff))}</span>`;
  }

  function buildContextCopyText(n) {
    const meta = getMeta();
    const pm = meta.primary_metric;
    const secs = meta.secondary_metrics || [];
    const ns = getNorthStar();
    const nodeMap = getNodeMap();
    const m = n.metrics || {};
    const rem = n.remote || {};
    const up = collectNodeChain(n.id);
    const upChain = [...up].filter((id) => id !== n.id).map((id) => {
      const p = nodeMap.get(id);
      if (!p) return id;
      const pScore = primaryScore(p) !== null ? ` ${fmtPrimaryLabel(p)}` : "";
      return `${plainName(p)}[${p.id}](${p.status}${pScore})`;
    });
    const graves = getNodes().filter(isGraveNode).map((g) => `- ${plainName(g)}[${g.id}]: ${g.graveyard_reason || L("已作废", "Invalidated")}`);
    const diffStr = typeof n.config_diff === "object" && n.config_diff !== null
      ? JSON.stringify(n.config_diff) : (n.config_diff || "—");
    const secStr = secs.map((s) => `${s.label}=${fmtSecondaryVal(n, s)}`).join(", ");

    return [
      L(`【${meta.project} 实验对齐上下文 · ${plainName(n)} (${n.id})】`, `[${meta.project} Run Context · ${plainName(n)} (${n.id})]`),
      `${L("- 当前 P0 主问题：", "- P0 Question: ")}${ns.p0_question || "—"}`,
      `${L("- 最近变轨：", "- Latest Pivot: ")}${ns.latest_pivot || "—"}`,
      L(
        `- 聚焦节点：${plainName(n)} (${n.id}) | 状态=${n.status} | 优先级=${n.priority || "normal"}`,
        `- Focus Run: ${plainName(n)} (${n.id}) | status=${n.status} | priority=${n.priority || "normal"}`
      ),
      n.pivot_badge ? `${L("- 因果触发：", "- Trigger: ")}${n.pivot_badge}` : null,
      upChain.length ? `${L("- 上游链路：", "- Lineage: ")}${upChain.join(" → ")} → ${n.id}` : null,
      n.hypothesis ? `${L("- 假设：", "- Hypothesis: ")}${n.hypothesis}` : null,
      `${L("- 配置改动：", "- Config Diff: ")}${diffStr}`,
      `${L("- 实测指标：", "- Metrics: ")}${pm.label}=${fmtPrimaryLabel(n)}${secStr ? `, ${secStr}` : ""} (${n.confidence_label || ""})`,
      rem.path ? `${L("- 远端定位：", "- Location: ")}${rem.host || meta.remote_label} ${rem.path}${rem.ports ? ` (ports ${rem.ports})` : ""}${rem.pid ? ` (PID ${rem.pid})` : ""}` : null,
      n.live_detail ? `${L("- 最新实时输出：", "- Live Detail: ")}${n.live_detail}` : null,
      (n.caveats && n.caveats.length) ? `${L("- 注意/风险：", "- Caveats: ")}${n.caveats.join(L("；", "; "))}` : null,
      graves.length ? `${L("- 已作废红线（切勿混比）：", "- Graveyard Warnings (DO NOT compare):")}\n${graves.join("\n")}` : null,
    ].filter(Boolean).join("\n");
  }

  async function copyText(text, successMsg) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      showToast(successMsg);
    } catch {
      showToast(L("复制失败，请手动选中复制", "Copy failed; please select and copy manually"));
    }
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
      ${isHlNode ? `<span class="pill hl-pill hl-${nHlColor}">★ ${L("重点", "Focus")}</span>` : ""}
      <span style="font-size:15.5px;font-weight:700;">${esc(plainName(n))}</span>
      <span class="code-tag">${esc(n.id)}</span>
      <span class="pill ${esc(badge.cls)}">${esc(badge.text)}</span>
      ${n.is_baseline ? `<span class="pill pill-base">👑 ${esc(meta.baseline_label)}</span>` : ""}
      ${n.priority === "P0" && !grave ? `<span class="pill pill-p0">🔥 P0</span>` : ""}
      ${n.cohort ? `<span class="cohort-tag">${esc(n.cohort)}</span>` : ""}
    `;
    $("drawer-subtitle").textContent = n.title || n.id;

    const parentChips = (n.parents || []).length
      ? (n.parents || []).map((pid) => {
          const pn = nodeMap.get(pid);
          return `<button type="button" class="parent-link-chip" data-jump-parent="${esc(pid)}">↖ ${esc(pn ? plainName(pn) : pid)} <span class="mono" style="opacity:0.75;">(${esc(pid)})</span></button>`;
        }).join(" ")
      : `<span style="color:var(--text-3)">${L("起点 / 无上游", "Root / No parent")}</span>`;

    const metricsSummary = [
      `${pm.label}: ${fmtPrimaryLabel(n)}`,
      isNum(m.passed_raw) && m.passed_raw !== m[pm.numerator_key] ? `${L("含快照", "Raw")}: ${m.passed_raw}/${isNum(m[totalKey]) ? m[totalKey] : "—"}` : null,
      isNum(m[compKey]) && isNum(m[totalKey]) ? `${L("进度", "Progress")}: ${m[compKey]}/${m[totalKey]}` : null,
      ...secs.map((s) => isNum(m[s.key]) ? `${s.label}: ${fmtSecondaryVal(n, s)}` : null),
      m.extra ? `${L("补充", "Extra")}: ${m.extra}` : null,
    ].filter(Boolean).join("  |  ");

    $("drawer-content").innerHTML = `
      <div class="drawer-actions">
        ${!ui.staticMode ? `<button type="button" class="btn btn-sm ${isHlNode ? "btn-amber" : "btn-ghost"}" id="btn-node-highlight">${isHlNode ? `★ ${L("已高亮", "Highlighted")}` : `⭐ ${L("重点高亮", "Highlight")}`}</button>` : ""}
        <button type="button" class="btn btn-primary" id="btn-copy-ctx">📋 ${L("复制对齐上下文", "Copy Run Context")}</button>
        ${!ui.staticMode && !grave ? `
          <button type="button" class="btn btn-amber btn-sm" id="btn-quick-p0">${n.priority === "P0" ? L("取消 P0", "Unset P0") : L("🔥 设为 P0", "🔥 Set P0")}</button>
          <button type="button" class="btn btn-emerald btn-sm" id="btn-quick-base">${n.is_baseline ? L(`已是${esc(meta.baseline_label)}`, `Current ${esc(meta.baseline_label)}`) : L(`👑 设为${esc(meta.baseline_label)}`, `👑 Set ${esc(meta.baseline_label)}`)}</button>
        ` : ""}
      </div>
      ${renderEntityHighlightBar("node", n)}

      <div class="d-section" data-toc-label="${L("因果假设", "Hypothesis")}">
        <div class="d-sec-title">${L("因果与假设", "Lineage & Hypothesis")}</div>
        <div class="kv-grid">
          <span class="kv-k">${L("上游来源", "Parent(s)")}</span><div class="kv-v">${parentChips}</div>
          <span class="kv-k">${L("变轨触发", "Trigger")}</span><div class="kv-v">${n.pivot_badge ? esc(n.pivot_badge) : `<span style="color:var(--text-3)">—</span>`}</div>
          <span class="kv-k">${L("研究假设", "Hypothesis")}</span><div class="kv-v">${n.hypothesis ? esc(n.hypothesis) : `<span style="color:var(--text-3)">—</span>`}</div>
          <span class="kv-k">${L("配置差异", "Config Diff")}</span><div class="kv-v">${formatConfigDiff(n.config_diff)}</div>
        </div>
      </div>

      <div class="d-section" data-toc-label="${L("实测指标", "Metrics")}">
        <div class="d-sec-title">${L("实测指标与统计口径", "Measured Metrics & Protocol")}</div>
        <div class="mono" style="font-size:12px;line-height:1.65;">${esc(metricsSummary || L("暂无实测指标", "No measured metrics yet"))}</div>
        ${(() => {
          const sig = resolveNodeSignal(n);
          const snrHtml = renderSignalPill(n);
          if (!snrHtml) return "";
          return `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">${snrHtml}${sig && sig.verdict ? `<span style="font-size:11.5px;color:var(--text-body);">${esc(sig.verdict)}</span>` : ""}</div>`;
        })()}
        ${n.control_id && nodeMap.has(n.control_id) ? (() => {
          const ctrl = nodeMap.get(n.control_id);
          const sc = primaryScore(n);
          const cs = primaryScore(ctrl);
          let diffBadge = "";
          if (sc !== null && cs !== null) {
            const d = sc - cs;
            const unit = pm.format === "percent" ? "pp" : (pm.unit || "");
            const tone = Math.abs(d) < 0.05 ? "zero" : ((pm.higher_is_better === false ? d < 0 : d > 0) ? "pos" : "neg");
            diffBadge = `<span class="cmp-delta ${tone} mono">${d >= 0 ? "+" : ""}${d.toFixed(2)}${unit}</span>`;
          }
          return `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:11.5px;color:var(--text-2);">
            <span>${L("配对对照基线：", "Paired Control: ")}</span>
            <button type="button" class="parent-link-chip" data-jump-parent="${esc(ctrl.id)}">${esc(plainName(ctrl))} (${esc(ctrl.id)}: ${esc(fmtPrimaryShort(ctrl))})</button>
            ${diffBadge}
          </div>`;
        })() : ""}
        ${n.stats && typeof n.stats === "object" && Object.keys(n.stats).length ? `
          <div class="stat-grid">
            ${Object.entries(n.stats).map(([k, v]) => `
              <div class="stat-tile">
                <span class="stat-k">${esc(k)}</span>
                <span class="stat-v mono">${esc(v)}</span>
              </div>
            `).join("")}
          </div>` : ""}
        ${n.confidence_label ? `<div style="font-size:11.5px;color:var(--text-2);">${L("可信度：", "Confidence: ")}<span style="color:var(--text)">${esc(n.confidence_label)}</span></div>` : ""}
        ${grave && n.graveyard_reason ? `<div class="card-grave-reason">🪦 ${L("作废原因：", "Invalidation Reason: ")}${esc(n.graveyard_reason)}</div>` : ""}
        ${(() => {
          const filteredCavs = activeCaveats(n);
          return filteredCavs.length ? `
          <div style="display:flex;flex-direction:column;gap:4px;">
            ${filteredCavs.map((c) => `<div style="font-size:11.5px;color:var(--pill-queue-text);background:var(--amber-bg);border:1px solid var(--amber-border);border-radius:5px;padding:4px 8px;">• ${esc(c)}</div>`).join("")}
          </div>` : "";
        })()}
      </div>

      ${Array.isArray(n.breakdowns) && n.breakdowns.length ? `
        <div class="d-section" data-toc-label="${L("子集拆解", "Slices")}">
          <div class="d-sec-title">📊 ${L("分榜单 / 分语言 / 子集拆解", "Per-Suite & Slice Breakdown")}</div>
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
        </div>` : ""}

      ${(() => {
        const mergedParams = { ...(n.hyperparams || {}), ...(n.params || {}) };
        const hasMetaChips = Boolean(n.external_url || n.git_commit || n.seed !== undefined || n.group || n.command);
        if (!Object.keys(mergedParams).length && !hasMetaChips) return "";
        return `
        <div class="d-section" data-toc-label="${L("超参溯源", "Params & Git")}">
          <div class="d-sec-title">⚙️ ${L("超参、代码版本与外部追踪", "Params, Reproducibility & Tracker Links")}</div>
          ${hasMetaChips ? `
            <div class="meta-chip-row">
              ${n.external_url ? `<a class="ext-url-chip" href="${esc(n.external_url)}" target="_blank" rel="noopener noreferrer">↗ ${L("打开外部实验页", "Open External Run")}</a>` : ""}
              ${n.git_commit ? `<span class="git-sha-chip mono ${n.git_dirty ? "is-dirty" : ""}" title="${n.git_dirty ? L("工作区有未提交改动", "Dirty working tree") : L("干净提交", "Clean commit")}">git ${esc(n.git_commit)}${n.git_dirty ? " · dirty" : ""}</span>` : ""}
              ${(n.seed !== undefined && n.seed !== null && n.seed !== "") ? `<span class="pill pill-muted mono">seed=${esc(n.seed)}</span>` : ""}
              ${n.group ? `<span class="pill pill-planned mono">group=${esc(n.group)}</span>` : ""}
            </div>` : ""}
          ${n.command ? `<div class="live-log mono" style="margin-top:6px;">$ ${esc(n.command)}</div>` : ""}
          ${Object.keys(mergedParams).length ? renderProtocolGrid(mergedParams) : ""}
        </div>`;
      })()}

      ${Array.isArray(n.failure_modes) && n.failure_modes.length ? `
        <div class="d-section" data-toc-label="${L("误差诊断", "Failures")}">
          <div class="d-sec-title">🔍 ${L("失败模式与误差诊断", "Failure Modes & Diagnostics")}</div>
          <div class="fm-list">
            ${n.failure_modes.map((fm) => {
              if (typeof fm === "string") return `<div class="fm-item">${esc(fm)}</div>`;
              return `<div class="fm-item"><b>${esc(fm.label || "")}</b>${fm.count ? ` <span class="mono">(${esc(fm.count)})</span>` : ""}${fm.detail ? `：${esc(fm.detail)}` : ""}</div>`;
            }).join("")}
          </div>
        </div>` : ""}

      ${Array.isArray(n.artifacts) && n.artifacts.length ? `
        <div class="d-section" data-toc-label="${L("复现资产", "Artifacts")}">
          <div class="d-sec-title">📦 ${L("可复现资产与权重路径", "Reproducible Artifacts & Checkpoints")}</div>
          <div class="art-list">
            ${n.artifacts.map((art, idx) => {
              if (typeof art === "string") {
                return `
                  <div class="art-item">
                    <div class="art-path-row">
                      <div class="art-path mono">${esc(art)}</div>
                      <button type="button" class="copy-mini-btn" data-copy-art="${idx}">📋 ${L("复制", "Copy")}</button>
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
                    ${art.path ? `<button type="button" class="copy-mini-btn" data-copy-art="${idx}">📋 ${L("复制", "Copy")}</button>` : ""}
                  </div>
                </div>`;
            }).join("")}
          </div>
        </div>` : ""}

      <div class="d-section" data-toc-label="${L("远端定位", "Remote")}">
        <div class="d-sec-title">${L("远端执行与会话定位", "Execution & Session Location")}</div>
        <div class="kv-grid">
          <span class="kv-k">${L("宿主 / 端口", "Host / Ports")}</span>
          <div class="kv-v mono">${esc(rem.host || "—")}${rem.ports ? ` · :${esc(rem.ports)}` : ""}${rem.pid ? ` · PID ${esc(rem.pid)}` : ""}</div>
          <span class="kv-k">${L("远端路径", "Path")}</span>
          <div class="kv-v mono" style="font-size:11px;color:var(--text-2);display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
            <span style="word-break:break-all;">${esc(rem.path || rem.queue_dir || "—")}</span>
            ${(rem.path || rem.queue_dir) ? `<button type="button" class="copy-mini-btn" id="btn-copy-remote-path">📋 ${L("复制", "Copy")}</button>` : ""}
          </div>
          <span class="kv-k">${L("发起会话", "Session")}</span>
          <div class="kv-v mono" style="font-size:11.5px;">${esc(n.session_id || "—")}</div>
          <span class="kv-k">${L("远端核实", "Verified")}</span>
          <div class="kv-v mono" style="font-size:11.5px;" ${n.remote_updated_at ? `data-live-ts="${esc(n.remote_updated_at)}"` : ""}>${esc(fmtVerifiedTime(n.remote_updated_at))}</div>
        </div>
        ${n.live_detail ? `<div class="live-log mono">${esc(n.live_detail)}</div>` : ""}
      </div>

      <details class="d-section drawer-fold" data-toc-label="${L("本地管理", "Edit")}">
        <summary class="drawer-fold-sum">
          <span>${L("本地意图管理", "Local Run Management")}${ui.staticMode ? L("（静态快照只读）", " (Read-Only Snapshot)") : ""}</span>
          <span class="pill pill-muted">${L("修改状态 / 备注 / 墓地 ▾", "Edit / Graveyard ▾")}</span>
        </summary>
        <div class="drawer-fold-body">
        <form id="edit-node-form" class="form-grid">
          <div class="field">
            <label>${L("状态", "Status")}</label>
            <select name="status" ${ui.staticMode ? "disabled" : ""}>
              ${["running", "queued", "completed", "done", "paused", "stopped", "planned", "blocked", "failed", "invalidated"].map((k) => {
                return `<option value="${k}" ${n.status === k ? "selected" : ""}>${nodeStatusLabel(k)} (${k})</option>`;
              }).join("")}
            </select>
          </div>
          <div class="field">
            <label>${L("优先级", "Priority")}</label>
            <select name="priority" ${ui.staticMode ? "disabled" : ""}>
              ${["P0", "P1", "baseline", "normal", "low"].map((p) =>
                `<option value="${p}" ${(n.priority || "normal") === p ? "selected" : ""}>${p}</option>`
              ).join("")}
            </select>
          </div>
          <div class="field">
            <label>${L("大白话短名", "Display Name")}</label>
            <input name="plain_name" value="${esc(n.plain_name || "")}" ${ui.staticMode ? "disabled" : ""} />
          </div>
          <div class="field">
            <label>${L("所属阶段", "Stage")}</label>
            <select name="stage" ${ui.staticMode ? "disabled" : ""}>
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
            <input name="pivot_badge" value="${esc(n.pivot_badge || "")}" ${ui.staticMode ? "disabled" : ""} />
          </div>
          <div class="field full">
            <label>${L("假设说明", "Hypothesis")}</label>
            <textarea name="hypothesis" ${ui.staticMode ? "disabled" : ""}>${esc(n.hypothesis || "")}</textarea>
          </div>
          <div class="field full">
            <label>${L("备注", "Notes")}</label>
            <textarea name="notes" style="min-height:46px;" ${ui.staticMode ? "disabled" : ""}>${esc(n.notes || "")}</textarea>
          </div>
          ${!ui.staticMode ? `
          <div class="field full">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:2px;">
              <button type="submit" class="btn btn-primary">💾 ${L("保存本地修改", "Save Local Edits")}</button>
              <span class="safety-note">🛡️ ${L("仅更新本地看板意图，不影响远端运行进程", "Updates local cockpit state only; never affects running jobs")}</span>
            </div>
          </div>` : ""}
        </form>

        ${!ui.staticMode ? `
        <div class="grave-box">
          ${!grave ? `
            <div class="field" style="gap:6px;">
              <label style="color:var(--pill-fail-text);">🪦 ${L("移入作废墓地（隔离脏数据 / 证伪口径，自动扫描受影响信念）", "Move to Graveyard (isolate invalid run & check affected beliefs)")}</label>
              <input id="grave-reason-input" value="${esc(n.graveyard_reason || "")}" placeholder="${L("作废原因 *（例：验证集泄露 / 容器超时拼凑）", "Invalidation reason * (e.g. data leak / stitched retries)")}" />
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
                <input id="grave-myth-input" placeholder="${L("旧假象（可选，如：看似 84%）", "Old Myth (optional)")}" />
                <input id="grave-truth-input" placeholder="${L("核实真相（可选，如：实际仅 72%）", "Verified Truth (optional)")}" />
              </div>
              <div style="display:flex;justify-content:flex-end;">
                <button type="button" class="btn btn-rose btn-sm" id="btn-move-grave">🪦 ${L("移入墓地", "Move to Graveyard")}</button>
              </div>
            </div>
          ` : `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <span class="grave-status-txt" style="font-size:11.5px;color:var(--pill-fail-text);">${L("当前节点位于作废墓地", "This run is currently in Graveyard")}</span>
              <button type="button" class="btn btn-emerald btn-sm" id="btn-restore-grave">♻️ ${L("移出墓地恢复", "Restore from Graveyard")}</button>
            </div>
          `}
        </div>` : ""}
        </div>
      </details>
    `;

    $("btn-copy-ctx").onclick = () => copyText(buildContextCopyText(n), L(`已复制 ${plainName(n)} (${n.id}) 对齐上下文`, `Copied context for ${plainName(n)} (${n.id})`));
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

    if (!ui.staticMode) {
      const runQuickNodeAction = async (buildBody, okMsg, revOverride = null) => {
        const revToUse = revOverride !== null ? revOverride : getRev();
        const body = buildBody(revToUse);
        const res = await postJson("/api/node/update", body, {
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
        const res = await postJson(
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
        if (res && res.ok) openNodeDrawer(n.id);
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
          const res = await postJson(
            "/api/run/invalidate",
            { id: n.id, reason, myth, truth, expected_rev: getRev() },
            { okMsg: L(`已将 ${n.id} 移入作废墓地`, `Moved ${n.id} to Graveyard`) }
          );
          if (res && res.ok && Array.isArray(res.affected_beliefs) && res.affected_beliefs.length > 0) {
            const ids = res.affected_beliefs.map((b) => b.id).join(", ");
            showToast(L(`⚠️ 注意：${res.affected_beliefs.length} 条活跃信念仍引用了 ${n.id} (${ids})`, `⚠️ ${res.affected_beliefs.length} active belief(s) still cite ${n.id}: ${ids}`));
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
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "ghost";

    const stages = getStages().filter((s) => !s.collapsed_by_default);
    const defaultStage = stages.length ? stages[stages.length - 1].id : "";
    const allNodes = getNodes();
    const branches = getBranches();

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-invalidated">🚨 ${L("未登记远端队列", "Unregistered Ghost Queue")}</span>
      <span class="mono" style="font-size:14px;font-weight:700;">${esc(ghost.id)}</span>
    `;
    $("drawer-subtitle").textContent = L("一键纳管为本地看板正式节点并补一句因果", "Adopt this discovered queue as a tracked run and record its hypothesis");

    $("drawer-content").innerHTML = `
      <div class="d-section">
        <div class="d-sec-title">${L("远端探测信息", "Probed Queue Details")}</div>
        <div class="kv-grid">
          <span class="kv-k">${L("目录标识", "Directory ID")}</span><div class="kv-v mono">${esc(ghost.id)}</div>
          <span class="kv-k">${L("远端路径", "Path")}</span><div class="kv-v mono" style="font-size:11px;color:var(--text-2);">${esc(ghost.path || "—")}</div>
          <span class="kv-k">${L("状态 / PID", "Status / PID")}</span><div class="kv-v mono">${esc(ghost.status || "unknown")}${ghost.pid ? ` · PID ${esc(ghost.pid)} (${ghost.pid_alive ? L("存活", "alive") : L("已退", "exited")})` : ""}</div>
          <span class="kv-k">${L("摘要", "Summary")}</span><div class="kv-v">${esc(ghost.summary || "—")}</div>
        </div>
      </div>

      <div class="d-section">
        <div class="d-sec-title">${L("纳管配置", "Adoption Config")}</div>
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
            <button type="submit" class="btn btn-primary">✅ ${L("确认纳管为正式节点", "Adopt as Tracked Run")}</button>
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
      const res = await postJson(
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
    if (initialTab) ui.memoryTab = initialTab;
    ui.selectedNodeId = null;
    ui.selectedBranchId = null;
    ui.drawerMode = "memory";

    $("drawer-title-row").innerHTML = `
      <span class="pill pill-planned">🧠 ${L("研究记忆与体检", "Memory & Reflect")}</span>
      <span style="font-size:15px;font-weight:700;">Beliefs · Recall · Reflect</span>
    `;
    $("drawer-subtitle").textContent = L("跨会话科研信念库、多信号召回检索与零 LLM 体检审计", "Evidence-backed beliefs, BM25+DAG recall search, and zero-LLM reflection audit");

    const renderShell = (bodyHtml) => {
      $("drawer-content").innerHTML = `
        <div class="mem-tabs" role="tablist">
          <button type="button" class="mem-tab ${ui.memoryTab === "beliefs" ? "active" : ""}" data-mem-tab="beliefs">🧠 ${L("研究信念", "Beliefs")} (${getBeliefs().length})</button>
          <button type="button" class="mem-tab ${ui.memoryTab === "recall" ? "active" : ""}" data-mem-tab="recall">🔍 ${L("记忆召回", "Recall")}</button>
          <button type="button" class="mem-tab ${ui.memoryTab === "reflect" ? "active" : ""}" data-mem-tab="reflect">🩺 ${L("零 LLM 体检", "Reflect")}</button>
        </div>
        <div id="memory-tab-body" style="display:flex;flex-direction:column;gap:10px;">${bodyHtml}</div>
      `;
      $("drawer-content").querySelectorAll("[data-mem-tab]").forEach((btn) => {
        btn.addEventListener("click", () => openMemoryDrawer(btn.dataset.memTab));
      });
    };

    if (ui.memoryTab === "beliefs") {
      const renderBeliefsBody = (beliefs) => {
        const bListHtml = beliefs.length ? beliefs.map((bel) => {
          const bdg = beliefStatusBadge(bel.status);
          const supNodes = Array.isArray(bel.supporting_nodes) ? bel.supporting_nodes : [];
          const conNodes = Array.isArray(bel.contradicting_nodes) ? bel.contradicting_nodes : [];
          return `
            <div class="belief-card status-${esc(bel.status || "hypothesis")}">
              <div class="belief-head">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="pill ${bdg.cls}">${bdg.label}</span>
                  <span class="code-tag mono">proof ×${esc(bel.proof_count || 0)}</span>
                  <span class="code-tag mono">${esc(bel.id)}</span>
                </div>
                <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                  ${typeof bel.confidence === "number" ? `<span class="mono" style="font-size:10.5px;color:var(--text-3);">conf ${Math.round(bel.confidence * 100)}%</span>` : ""}
                  ${!ui.staticMode ? `
                    <select class="btn btn-sm btn-ghost" data-belief-status="${esc(bel.id)}" aria-label="${L("修改信念状态", "Change belief status")}" style="height:22px;padding:0 5px;font-size:10.5px;">
                      ${["hypothesis", "supported", "weakened", "refuted", "superseded"].map((stOpt) => `<option value="${stOpt}" ${bel.status === stOpt ? "selected" : ""}>${esc(stOpt)}</option>`).join("")}
                    </select>
                    <button type="button" class="btn btn-sm btn-ghost" data-belief-delete="${esc(bel.id)}" title="${L("删除此信念", "Delete belief")}" style="height:22px;padding:0 6px;font-size:10.5px;color:var(--pill-fail-text);">✕</button>
                  ` : ""}
                </div>
              </div>
              <div class="belief-claim">${esc(bel.claim)}</div>
              ${(supNodes.length || conNodes.length) ? `
                <div class="belief-evidence-row">
                  ${supNodes.map((nid) => `<button type="button" class="belief-node-chip is-sup" data-mem-open-node="${esc(nid)}">+ ${esc(nid)}</button>`).join("")}
                  ${conNodes.map((nid) => `<button type="button" class="belief-node-chip is-con" data-mem-open-node="${esc(nid)}">− ${esc(nid)}</button>`).join("")}
                </div>` : ""}
            </div>`;
        }).join("") : `<div style="font-size:12px;color:var(--text-3);padding:12px;">${L("暂无研究信念", "No research beliefs recorded yet")}</div>`;

        renderShell(`
          <div class="d-section">
            <div class="d-sec-title">${L(`研究信念库 (${beliefs.length})`, `Evidence-Backed Beliefs (${beliefs.length})`)}</div>
            <div class="belief-list">${bListHtml}</div>
          </div>
          ${!ui.staticMode ? `
            <div class="d-section">
              <div class="d-sec-title">${L("记录新研究信念", "Record New Belief")}</div>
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
            const res = await postJson("/api/belief/upsert", { id: bid, status: sel.value, expected_rev: getRev() }, { okMsg: L("信念状态已更新", "Belief status updated") });
            if (res && res.ok) openMemoryDrawer("beliefs");
          });
        });
        $("drawer-content").querySelectorAll("[data-belief-delete]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const bid = btn.dataset.beliefDelete;
            const res = await postJson("/api/belief/delete", { id: bid, expected_rev: getRev() }, { okMsg: L("已删除信念", "Belief deleted") });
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
            const res = await postJson("/api/belief/upsert", { claim, status: fd.get("status") || "hypothesis", expected_rev: getRev() }, { okMsg: L("已记录研究信念", "Belief saved") });
            if (res && res.ok) openMemoryDrawer("beliefs");
          };
        }
      };

      const initialBeliefs = getBeliefs();
      renderBeliefsBody(initialBeliefs);
      openDrawerShell();
      if (!ui.staticMode) {
        try {
          const resp = await fetch("/api/beliefs", { cache: "no-store" });
          if (resp.ok) {
            const data = await resp.json();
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
            const resp = await fetch(`/api/recall?q=${encodeURIComponent(qStr)}&max_chars=3600`, { cache: "no-store" });
            if (resp.ok) {
              const data = await resp.json();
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
            <button type="submit" class="btn btn-sm btn-primary">🔍 ${L("召回", "Recall")}</button>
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
          const resp = await fetch("/api/reflect?max_chars=4800", { cache: "no-store" });
          if (resp.ok) {
            const data = await resp.json();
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
            <div class="d-sec-title" style="margin:0;">🩺 ${L("零 LLM 科研体检报告", "Zero-LLM Reflection Packet")}</div>
            <button type="button" class="btn btn-sm btn-ghost" id="btn-mem-copy-reflect">📋 ${L("复制", "Copy")}</button>
          </div>
          <pre class="mem-pre mono" id="mem-reflect-pre">${esc(rendered)}</pre>
        </div>
      `);
      if ($("btn-mem-copy-reflect")) {
        $("btn-mem-copy-reflect").onclick = () => copyText(rendered, L("已复制体检报告", "Copied reflection packet"));
      }
    }
  }

  /* ---------- Network & Render Orchestration ---------- */
  function initDefaultTabFromPayload() {
    if (ui.tabInitialized) return;
    ui.tabInitialized = true;
    const defTab = getMeta().default_tab;
    if (defTab === "overview" && hasOverview()) {
      ui.activeTab = "overview";
    }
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
      const resp = await fetch("/api/state", { cache: "no-store" });
      if (!resp.ok) return false;
      const nextPayload = await resp.json();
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
    if (ui.staticMode || !ui.autoSync || ui.refreshing || ui.syncChecking) return;
    if (!force && document.hidden) return;
    const nowMs = Date.now();
    if (!force && nowMs - ui.lastSyncCheckAt < 1500) return;
    ui.syncChecking = true;
    ui.lastSyncCheckAt = nowMs;
    try {
      const resp = await fetch("/api/health", { cache: "no-store" });
      if (!resp.ok) return;
      const health = await resp.json();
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

  async function loadState() {
    if (window.__STATIC_SNAPSHOT__) {
      ui.staticMode = true;
      ui.payload = window.__STATIC_SNAPSHOT__;
      recordPayloadVersion(ui.payload);
      initLangFromPayload();
      initDefaultTabFromPayload();
      updateAutoSyncLabel();
      renderAll();
      return;
    }
    try {
      const resp = await fetch("/api/state", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      ui.payload = await resp.json();
      ui.staticMode = Boolean(ui.payload.static_mode);
      recordPayloadVersion(ui.payload);
      initLangFromPayload();
      initDefaultTabFromPayload();
      updateAutoSyncLabel();
      renderAll();
    } catch (err) {
      showToast(`${L("加载状态失败：", "Failed to load state: ")}${err.message}`);
    }
  }

  async function triggerRefresh() {
    if (ui.staticMode || ui.refreshing) return;
    const meta = getMeta();
    ui.refreshing = true;
    ui.dismissedError = null;
    $("btn-refresh").disabled = true;
    $("refresh-icon").className = "spin";
    $("refresh-icon").textContent = "⟳";
    $("refresh-label").textContent = L("拉取中...", "Refreshing...");

    try {
      const resp = await fetch("/api/refresh", { method: "POST" });
      const res = await resp.json();
      if (res.data) {
        ui.payload = res.data;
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
      if (ui.drawerMode === "node" && ui.selectedNodeId) openNodeDrawer(ui.selectedNodeId);
    } catch (err) {
      showToast(L(`刷新请求失败：${err.message}`, `Refresh request failed: ${err.message}`));
    } finally {
      ui.refreshing = false;
      $("btn-refresh").disabled = false;
      $("refresh-icon").className = "";
      $("refresh-icon").textContent = "🔄";
      $("refresh-label").textContent = getMeta().refresh_button_label || DEFAULT_META.refresh_button_label;
    }
  }

  async function postJson(endpoint, body, opts = {}) {
    if (ui.staticMode) return null;
    const { okMsg = L("已保存", "Saved"), onConflict = null, method = "POST" } = opts;
    try {
      const resp = await fetch(endpoint, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const res = await resp.json();

      if (resp.status === 409 && res && res.conflict) {
        if (res.data) {
          ui.payload = res.data;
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
        ui.payload = res.data;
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
    renderHeader();
    if (ui.activeTab === "overview" && hasOverview()) {
      renderOverviewTab();
    }
    renderTreeTab();
    if (ui.activeTab === "compare") {
      renderCompareControls();
      renderScatter();
      renderScorecard();
    } else if (ui.activeTab === "ops") {
      renderOpsTab();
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
  if ($("btn-tools-menu")) {
    $("btn-tools-menu").addEventListener("click", (e) => {
      e.stopPropagation();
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

  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  $("btn-sessions").addEventListener("click", () => openSessionsDrawer());
  if ($("btn-sessions-menu")) $("btn-sessions-menu").addEventListener("click", () => { closeToolsMenu(); openSessionsDrawer(); });
  if ($("btn-memory")) $("btn-memory").addEventListener("click", () => { closeToolsMenu(); openMemoryDrawer(); });
  if ($("btn-top-new-branch")) {
    $("btn-top-new-branch").addEventListener("click", () => {
      if (ui.staticMode) return;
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
    if (!ui.staticMode) window.location.href = "/api/export";
  });

  if ($("btn-scatter-yscale")) {
    $("btn-scatter-yscale").addEventListener("click", () => {
      ui.scatterYAuto = !ui.scatterYAuto;
      renderCompareControls();
      renderScatter();
    });
  }
  $("btn-scatter-grave").addEventListener("click", () => {
    ui.scatterShowGrave = !ui.scatterShowGrave;
    renderScatter();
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
      closeToolsMenu();
      if ($("hl-mark-pop") && $("hl-mark-pop").classList.contains("show")) {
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
    if (inField || e.metaKey || e.ctrlKey || e.altKey) return;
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
    } else if (e.key === "h" || e.key === "H") {
      e.preventDefault();
      if (ui.drawerMode === "highlights") closeDrawer();
      else openHighlightsDrawer();
    } else if (e.key === "m" || e.key === "M") {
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
      switchTab("ops");
    } else if (e.key === "4") {
      if (hasOverview()) switchTab("overview");
    } else if (e.key === "t" || e.key === "T") {
      applyTheme(ui.theme === "dark" ? "light" : "dark");
    } else if ((e.key === "l" || e.key === "L") && !getMeta().hide_lang_toggle) {
      applyLang(ui.lang === "en" ? "zh" : "en");
    } else if (e.key === "d" || e.key === "D") {
      e.preventDefault();
      ui.diagOpen = !isDiagPanelOpen();
      if (ui.activeTab !== "tree") switchTab("tree");
      else renderTreeTab();
    } else if (e.key === "c" || e.key === "C") {
      openBriefModal(true);
    } else if (e.key === "r" || e.key === "R") {
      triggerRefresh();
    } else if ((e.key === "n" || e.key === "N") && !ui.staticMode) {
      e.preventDefault();
      const branches = getBranches();
      openBranchFormDrawer({ mode: "create", defaultParentId: branches.length ? branches[0].id : null });
    } else if (e.key === "=" || e.key === "+") {
      if (ui.activeTab === "tree") setTreeZoom(ui.zoom + 0.1);
    } else if (e.key === "-") {
      if (ui.activeTab === "tree") setTreeZoom(ui.zoom - 0.1);
    }
  });

  document.addEventListener("mouseover", (e) => {
    const tipEl = e.target && e.target.closest ? e.target.closest(".term-tip") : null;
    if (tipEl) showTermTooltip(tipEl);
  });
  document.addEventListener("mouseout", (e) => {
    const tipEl = e.target && e.target.closest ? e.target.closest(".term-tip") : null;
    if (tipEl && tipEl === _activeTermEl) hideTermTooltip();
  });
  document.addEventListener("focusin", (e) => {
    const tipEl = e.target && e.target.closest ? e.target.closest(".term-tip") : null;
    if (tipEl) showTermTooltip(tipEl);
  });
  document.addEventListener("focusout", (e) => {
    const tipEl = e.target && e.target.closest ? e.target.closest(".term-tip") : null;
    if (tipEl && tipEl === _activeTermEl) hideTermTooltip();
  });
  document.addEventListener("mousedown", (e) => {
    if (e.target && e.target.closest) {
      if (!e.target.closest("#hl-mark-pop") && !e.target.closest("mark.user-hl")) hideMarkPop();
    }
  });
  document.addEventListener("click", (e) => {
    const markEl = e.target && e.target.closest ? e.target.closest("mark.user-hl") : null;
    if (markEl && markEl.dataset.hlId) {
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed) {
        e.stopPropagation();
        e.preventDefault();
        showMarkPopover(markEl);
      }
    }
  }, true);
  document.addEventListener("click", (e) => {
    const tipEl = e.target && e.target.closest ? e.target.closest(".term-tip") : null;
    if (tipEl && tipEl.dataset.glossTerm) {
      e.stopPropagation();
      hideTermTooltip();
      openGlossaryModal(true, tipEl.dataset.glossTerm);
    }
  });
  window.addEventListener("scroll", (e) => {
    hideTermTooltip();
    if ($("hl-mark-pop") && $("hl-mark-pop").classList.contains("show")) {
      if (Date.now() - _markPopOpenedAt < 450) return;
      if (e.target && e.target.closest && e.target.closest("#hl-mark-pop")) return;
      const activeEl = document.activeElement;
      if (activeEl && activeEl.closest && activeEl.closest("#hl-mark-pop")) return;
      hideMarkPop();
    }
  }, true);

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
    if (ui.payload) {
      renderHeader();
      document.querySelectorAll("[data-live-ts]").forEach((el) => {
        if (el.dataset.liveTs) el.textContent = fmtVerifiedTime(el.dataset.liveTs);
      });
    }
  }, 30000);

  initTheme();
  initAutoSync();
  loadState();
})();
