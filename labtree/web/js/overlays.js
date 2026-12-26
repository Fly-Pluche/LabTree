/* LabTree Web UI Module: js/overlays.js */
((LT) => {
  "use strict";

  const { $, L, copyText, esc, fmtPrimaryShort, fmtRelative, getBranchMap, getBranches, getGlossary, getMeta, getNodeMap, getNodes, getRev, hasOverview, plainName, renderGlossaryMiniDiagram, showToast, ui } = LT;

  function glossaryScopeBadgeHtml(scope) {
    if (scope === "project") {
      return `<span class="pill gloss-scope-pill is-project">${LT.ico("flag")} ${L("项目自定", "Project Plan")}</span>`;
    }
    if (scope === "general") {
      return `<span class="pill gloss-scope-pill is-general">${LT.ico("book")} ${L("业界通识", "General")}</span>`;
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
      const focused = catsEl.contains(document.activeElement) ? document.activeElement.dataset : null;
      const scopeRowHtml = hasScopes ? `
        <div class="glossary-scope-row">
          <div class="gloss-scope-tabs" role="group" aria-label="${L("术语来源筛选", "Glossary scope filter")}">
            <button type="button" class="gloss-scope-btn ${ui.glossaryScope === "all" ? "active" : ""}" data-gscope="all">${L("全部", "All")} <span class="cnt mono">${items.length}</span></button>
            <button type="button" class="gloss-scope-btn ${ui.glossaryScope === "project" ? "active" : ""}" data-gscope="project">${LT.ico("flag")} ${L("项目代号", "Project codes")} <span class="cnt mono">${projectCnt}</span></button>
            <button type="button" class="gloss-scope-btn ${ui.glossaryScope === "general" ? "active" : ""}" data-gscope="general">${LT.ico("book")} ${L("业界通识", "General Concepts")} <span class="cnt mono">${generalCnt}</span></button>
          </div>
          <span class="gloss-scope-hint">${L("项目代号只适用于本项目", "Project codes are local to this project")}</span>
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
      catsEl.querySelectorAll("[data-gscope], [data-gcat]").forEach(btn => {
        const active = btn.classList.contains("active");
        btn.setAttribute("aria-pressed", String(active));
        if (active && focused && (("gscope" in focused && "gscope" in btn.dataset) ||
            ("gcat" in focused && "gcat" in btn.dataset))) btn.focus({preventScroll:true});
        if (active && btn.parentElement.scrollWidth > btn.parentElement.clientWidth) {
          btn.parentElement.scrollLeft = btn.offsetLeft - (btn.parentElement.clientWidth - btn.offsetWidth) / 2;
        }
      });
      catsEl.querySelectorAll("[data-gscope]").forEach((btn) => {
        btn.addEventListener("click", () => {
          ui.glossaryScope = btn.dataset.gscope || "all";
          ui.glossaryCategory = "all";
          renderGlossaryModalBody();
          bodyEl.scrollTop = 0;
        });
      });
      catsEl.querySelectorAll("[data-gcat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          ui.glossaryCategory = btn.dataset.gcat;
          renderGlossaryModalBody();
          bodyEl.scrollTop = 0;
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
                  ${hasDiag ? `<span class="pill gloss-diag-badge">${LT.ico("chart")} ${L("含图解", "Diagram")}</span>` : ""}
                  ${g.category ? `<span class="pill pill-muted">${esc(g.category)}</span>` : ""}
                </div>
              </div>
              ${g.short ? `<div class="gloss-short">${LT.ico("target")} ${esc(g.short)}</div>` : ""}
              ${showFull ? `<div class="gloss-full">${esc(g.full)}</div>` : ""}
              <div class="gloss-desc">${esc(g.desc || "")}</div>
              ${hasDiag ? renderGlossaryMiniDiagram(g.diagram, idx) : ""}
              ${g.example ? `<div class="gloss-example"><span class="gloss-box-lbl">${LT.ico("lightbulb")} ${L("举个例子", "Example")}</span><span>${esc(g.example)}</span></div>` : ""}
              ${g.pitfall ? `<div class="gloss-pitfall"><span class="gloss-box-lbl">${LT.ico("alert")} ${L("注意 / 演进", "Watch out")}</span><span>${esc(g.pitfall)}</span></div>` : ""}
              ${related.length ? `
                <div class="gloss-related">
                  <span class="gloss-rel-lbl">${LT.ico("link")} ${L("关联术语", "Related")}</span>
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
      ${item.short ? `<div class="term-tooltip-short">${LT.ico("target")} ${esc(item.short)}</div>` : (item.full ? `<div class="term-tooltip-full">${esc(item.full)}</div>` : "")}
      <div class="term-tooltip-desc">${esc(descPreview)}</div>
      <div class="term-tooltip-foot">${hasDiag ? LT.ico("chart") + L(" 查看图解与完整词条", " Open diagram and definition") : L("点击在术语词典中查看完整词条 →", "Click to open in Glossary →")}</div>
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
      overview: L("接手必读", "Overview"),
      tree:     L("分支树", "Branch Tree"),
      compare:  L("指标对比", "Compare"),
      ops:      L("队列/墓地", "Ops"),
      cluster:  L("队列/墓地", "Ops"),
    };
    if (hl.scope_kind === "glossary") return L("术语词典", "Glossary");
    if (hl.scope_kind === "branch_drawer") {
      const br = getBranchMap().get(hl.scope_id);
      return br?.title?.slice(0, 18) || hl.scope_id || L("分支详情", "Branch");
    }
    if (hl.scope_kind === "node_drawer") {
      const nd = getNodeMap().get(hl.scope_id);
      return nd ? plainName(nd).slice(0, 18) : hl.scope_id || L("节点详情", "Node");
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

  const HL_SKIP_SEL = "svg, button, input, textarea, select, .hl-mark-pop, .term-tooltip, .scatter-tooltip, .drawer-toc, .bc-actions, .drawer-actions, .hl-inline-bar, .hl-drawer-panel, .branch-toolbar, .topbar, .glossary-bar";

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
        if (hasNote) mark.title = pl.hl.note;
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

    if (LT.isReadOnlyUi()) {
      markPop.innerHTML = `
        <div class="hl-pop-quote" style="border-left-color:${HL_COLOR_META[curColor].stroke};">${esc(hl.quote)}</div>
        <div style="font-size:11.5px;color:var(--text-body);">${hl.note ? `${LT.ico("message")} ${esc(hl.note)}` : `<span style="color:var(--text-3);">${L("无批注", "No note")}</span>`}</div>`;
      positionFloatingBox(markPop, rect, true);
      return;
    }

    const dotsHtml = HL_COLORS.map((c) => `
      <button type="button" class="hl-dot c-${c} ${curColor === c ? "active" : ""}" data-pop-color="${c}" title="${esc(hlColorLabel(c))}"></button>
    `).join("");

    markPop.innerHTML = `
      <div class="hl-pop-row" style="justify-content:space-between;">
        <div class="hl-dot-row">${dotsHtml}</div>
        <button type="button" class="btn btn-sm btn-rose" id="btn-pop-del-hl" style="height:22px;padding:0 7px;font-size:10.5px;">${LT.ico("trash")} ${L("删除", "Delete")}</button>
      </div>
      <div class="hl-pop-row">
        <input type="text" class="hl-pop-note-input" id="hl-pop-note-input" value="${esc(hl.note || "")}" placeholder="${L("添加或修改批注（回车保存）...", "Edit note (Enter to save)...")}" maxlength="500" />
      </div>
      <div class="hl-pop-row" style="justify-content:space-between;">
        <button type="button" class="btn btn-sm btn-ghost" id="btn-pop-open-drawer" style="height:22px;padding:0 7px;font-size:10.5px;">${LT.ico("edit")} ${L("查看全部高亮", "All highlights")}</button>
        <button type="button" class="btn btn-sm btn-primary" id="btn-pop-save-note" style="height:22px;padding:0 8px;font-size:10.5px;">${L("保存批注", "Save")}</button>
      </div>`;

    markPop.querySelectorAll("[data-pop-color]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const nextC = btn.dataset.popColor;
        hideMarkPop();
        await LT.postJson(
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
      await LT.postJson(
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
        await LT.postJson(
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
    if (LT.isReadOnlyUi() || !branchId) return null;
    const body = { expected_rev: getRev(), ...opts };
    return await LT.postJson(
      `/api/branches/${encodeURIComponent(branchId)}/highlight`,
      body,
      { okMsg: opts.highlighted === false ? L("已取消分支高亮", "Branch unhighlighted") : L("已更新分支重点高亮", "Branch highlight saved") }
    );
  }

  async function toggleNodeHighlight(nodeId, opts = {}) {
    if (LT.isReadOnlyUi() || !nodeId) return null;
    const body = { expected_rev: getRev(), ...opts };
    return await LT.postJson(
      `/api/nodes/${encodeURIComponent(nodeId)}/highlight`,
      body,
      { okMsg: opts.highlighted === false ? L("已取消节点高亮", "Node unhighlighted") : L("已更新节点重点高亮", "Node highlight saved") }
    );
  }

  function renderEntityHighlightBar(kind, item) {
    if (!item || !item.highlighted) return "";
    const color = hlColorOf(item.highlight_color);
    const note = String(item.highlight_note || "").trim();
    if (LT.isReadOnlyUi()) {
      return `
        <div class="hl-inline-bar hl-${color}">
          <span class="pill hl-pill hl-${color}">${LT.ico("star")} ${L("已标亮", "Highlighted")} · ${esc(hlColorLabel(color))}</span>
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
    if (LT.isReadOnlyUi() || !item || !item.highlighted) return;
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
      LT.closeDrawer();
      openGlossaryModal(true, "");
    } else if (hl.scope_kind === "branch_drawer" && hl.scope_id && getBranchMap().has(hl.scope_id)) {
      if (ui.activeTab !== effectiveTab) LT.switchTab(effectiveTab);
      LT.openBranchDrawer(hl.scope_id);
    } else if (hl.scope_kind === "node_drawer" && hl.scope_id && getNodeMap().has(hl.scope_id)) {
      if (ui.activeTab !== effectiveTab) LT.switchTab(effectiveTab);
      LT.openNodeDrawer(hl.scope_id);
    } else {
      LT.closeDrawer();
      if (ui.activeTab !== effectiveTab) LT.switchTab(effectiveTab);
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
    const lines = [L(`# ${title} · 重点高亮与批注汇总`, `# ${title} · Highlights & Notes`), ""];
    if (hlBranches.length || hlNodes.length) {
      lines.push(L("## 重点高亮分支与节点", "## Starred Branches & Runs"));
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
      lines.push(L("## 文本划词高亮与批注", "## Saved Text Highlights & Notes"));
      for (const h of textHls) {
        const loc = hlLocationLabel(h);
        lines.push(`- **[${hlColorLabel(h.color)} · ${loc}]** "${h.quote}"`);
        if (h.note) lines.push(`  - ${L("批注：", "Note: ")}${h.note}`);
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
      <span style="font-size:15.5px;font-weight:700;">${LT.ico("edit")} ${L("重点高亮与批注汇总", "Highlights & Annotations")}</span>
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
                  <span class="pill hl-pill hl-${c}">${LT.ico("star")} ${L("分支", "Branch")} · ${esc(hlColorLabel(c))}</span>
                  <span style="font-weight:650;color:var(--text-strong);">${esc(b.title || b.id)}</span>
                </div>
                <span class="code-tag">${esc(b.id)}</span>
              </div>
              ${b.highlight_note ? `<div class="hl-summary-note">${LT.ico("message")} ${esc(b.highlight_note)}</div>` : ""}
              <div class="hl-summary-acts">
                <div style="display:flex;gap:5px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm btn-ghost" data-hld-focus-tree="1">${LT.ico("star")} ${L("树中聚焦", "Focus Tree")}</button>
                  <button type="button" class="btn btn-sm btn-ghost" data-hld-open-branch="${esc(b.id)}">${L("打开详情 →", "Open →")}</button>
                </div>
                ${LT.canEditUi() ? `<button type="button" class="btn btn-sm btn-ghost" data-hld-clear-branch="${esc(b.id)}">${L("取消高亮", "Clear")}</button>` : ""}
              </div>
            </div>`;
        }).join("")}
        ${hlNodes.map((n) => {
          const c = hlColorOf(n.highlight_color);
          return `
            <div class="hl-summary-item hl-${c}">
              <div class="hl-summary-head">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="pill hl-pill hl-${c}">${LT.ico("star")} ${L("节点", "Node")} · ${esc(hlColorLabel(c))}</span>
                  <span style="font-weight:650;color:var(--text-strong);">${esc(plainName(n))}</span>
                  <span class="mono" style="font-size:11px;color:var(--text-2);">${esc(fmtPrimaryShort(n))}</span>
                </div>
                <span class="code-tag">${esc(n.id)}</span>
              </div>
              ${n.highlight_note ? `<div class="hl-summary-note">${LT.ico("message")} ${esc(n.highlight_note)}</div>` : ""}
              <div class="hl-summary-acts">
                <button type="button" class="btn btn-sm btn-ghost" data-hld-open-node="${esc(n.id)}">${L("打开节点 →", "Open →")}</button>
                ${LT.canEditUi() ? `<button type="button" class="btn btn-sm btn-ghost" data-hld-clear-node="${esc(n.id)}">${L("取消高亮", "Clear")}</button>` : ""}
              </div>
            </div>`;
        }).join("")}
      </div>` : `<div style="font-size:12px;color:var(--text-3);">${L("暂无标亮的分支或节点。点击分支卡片或详情中的星标即可收藏。", "No highlighted branches or nodes yet. Use the star on a branch card or in its details.")}</div>`;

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
          const dotsHtml = LT.canEditUi() ? HL_COLORS.map((dc) => `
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
              ${h.note ? `<div class="hl-summary-note">${LT.ico("message")} ${esc(h.note)}</div>` : ""}
              <div class="hl-summary-acts">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm btn-ghost" data-hld-jump="${esc(h.id)}">${LT.ico("pin")} ${L("定位回跳", "Jump")}</button>
                  ${dotsHtml ? `<div class="hl-dot-row">${dotsHtml}</div>` : ""}
                </div>
                ${LT.canEditUi() ? `
                  <div style="display:flex;gap:5px;">
                    <button type="button" class="btn btn-sm btn-ghost" data-hld-edit-note="${esc(h.id)}">${LT.ico("edit")} ${L("批注", "Note")}</button>
                    <button type="button" class="btn btn-sm btn-rose" data-hld-del="${esc(h.id)}" aria-label="${L("删除批注", "Delete highlight")}">${LT.ico("trash")}</button>
                  </div>` : ""}
              </div>
            </div>`;
        }).join("")}
      </div>` : `<div style="font-size:12px;color:var(--text-3);">${textHls.length ? L("当前筛选条件下无文本高亮。", "No text highlights match this filter.") : L("暂无已保存的文本高亮（可通过星标按钮聚焦分支/节点，或通过 REST API 写入文本批注）。", "No saved text highlights yet (star branches/nodes to focus them, or add text annotations via API).")}</div>`;

    $("drawer-content").innerHTML = `
      <div class="drawer-actions">
        <button type="button" class="btn btn-primary btn-sm" id="btn-copy-hl-md" ${totalCnt === 0 ? "disabled" : ""}>${LT.ico("copy")} ${L("复制全部高亮摘要", "Copy Highlights MD")}</button>
        ${hlBranches.length > 0 ? `<button type="button" class="btn btn-amber btn-sm" id="btn-focus-hl-branches">${LT.ico("star")} ${L(`树中聚焦 ${hlBranches.length} 支重点`, `Focus ${hlBranches.length} Branch(es)`)}</button>` : ""}
      </div>

      <div class="d-section">
        <div class="d-sec-title">${LT.ico("star")} ${L("重点高亮分支与节点", "Highlighted Branches & Nodes")} (${hlBranches.length + hlNodes.length})</div>
        ${entityHtml}
      </div>

      <div class="d-section">
        <div class="d-sec-title">${LT.ico("edit")} ${L("文本划词高亮与批注", "Text Highlights & Notes")} (${textHls.length})</div>
        ${textHls.length ? colorFilterHtml : ""}
        ${textHtml}
      </div>
    `;

    const copyBtn = $("btn-copy-hl-md");
    if (copyBtn) {
      copyBtn.addEventListener("click", () => {
        copyText(
          buildHighlightsMarkdown(),
          L("已复制高亮摘要 Markdown", "Copied highlights summary")
        );
      });
    }
    const focusTreeFn = () => {
      ui.branchFilter = "highlighted";
      LT.closeDrawer();
      if (ui.activeTab !== "tree") LT.switchTab("tree");
      else LT.renderTreeTab();
    };
    const focusBtn = $("btn-focus-hl-branches");
    if (focusBtn) focusBtn.addEventListener("click", focusTreeFn);
    $("drawer-content").querySelectorAll("[data-hld-focus-tree]").forEach((btn) => btn.addEventListener("click", focusTreeFn));
    $("drawer-content").querySelectorAll("[data-hld-open-branch]").forEach((btn) => {
      btn.addEventListener("click", () => LT.openBranchDrawer(btn.dataset.hldOpenBranch));
    });
    $("drawer-content").querySelectorAll("[data-hld-open-node]").forEach((btn) => {
      btn.addEventListener("click", () => LT.openNodeDrawer(btn.dataset.hldOpenNode));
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
        await LT.postJson(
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
          await LT.postJson(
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
        await LT.postJson(
          `/api/highlights/${encodeURIComponent(btn.dataset.hldDel)}`,
          { expected_rev: getRev() },
          { method: "DELETE", okMsg: L("已删除划词高亮", "Highlight deleted") }
        );
      });
    });

    LT.openDrawerShell();
  }

  function initModalControls() {
    const searchIcon = $("glossary-search-input")?.previousElementSibling;
    if (searchIcon) searchIcon.innerHTML = LT.ico("search");

    // The shell resets these translated labels on every open. Replace just the
    // leading decoration, without parsing the translated text as HTML.
    const types = {approve: "check", park: "pause", reject: "ban", note: "message"};
    for (const opt of document.querySelectorAll(".dir-kind-opt")) {
      const label = opt.querySelector("span");
      const icon = LT.ico(types[opt.querySelector("input").value]);
      label.insertAdjacentHTML("beforebegin", icon);
      const refresh = () => {
        const text = label.firstChild;
        if (text?.nodeType === Node.TEXT_NODE) text.data = text.data.replace(/^[\p{Extended_Pictographic}✕]\uFE0F?\s*/u, "");
      };
      refresh();
      new MutationObserver(refresh).observe(label, { childList: true });
    }

    const toast = $("toast");
    toast.setAttribute("role", "status");
    const symbols = new Map([["⚡","zap"], ["📋","copy"], ["✏","edit"], ["🔒","lock"], ["👤","user"],
      ["🤖","cpu"], ["🔄","refresh"], ["⚠","alert"]]);
    function decorate(el) {
      const text = el?.firstChild;
      if (text?.nodeType !== Node.TEXT_NODE) return;
      const prefix = String.fromCodePoint(text.data.codePointAt(0) || 0);
      if (!symbols.has(prefix)) return;
      text.data = text.data.slice(prefix.length).replace(/^\uFE0F?\s*/, "");
      el.insertAdjacentHTML("afterbegin", LT.ico(symbols.get(prefix)));
    }
    new MutationObserver(() => decorate(toast)).observe(toast, { childList: true });
    const errors = $("global-error-slot");
    new MutationObserver(() => decorate(errors.querySelector(".alert-bar > span"))).observe(errors, { childList: true });

    for (const modal of document.querySelectorAll('.kbd-modal-backdrop [role="dialog"]')) {
      const title = modal.querySelector('[id$="-modal-title"]');
      if (title) modal.setAttribute("aria-labelledby", title.id);
      const backdrop = modal.parentElement;
      let opener;
      new MutationObserver(() => {
        if (backdrop.classList.contains("open")) {
          if (modal.contains(document.activeElement)) return;
          opener = document.activeElement?.closest("#tools-menu-wrap") ? $("btn-tools-menu") : document.activeElement;
          const initial = modal.querySelector("#glossary-search-input, #directive-text-input") || modal.querySelector(".drawer-close");
          initial?.focus({preventScroll:true});
        } else if (opener?.isConnected && !document.querySelector(".kbd-modal-backdrop.open")) {
          opener.focus({preventScroll:true});
          opener = null;
        }
      }).observe(backdrop, {attributes:true, attributeFilter:["aria-hidden"]});
      modal.addEventListener("keydown", e => {
        if (e.key !== "Tab") return;
        const items = [...modal.querySelectorAll('button:enabled, input:enabled, textarea:enabled, a[href], [tabindex="0"]')]
          .filter(el => el.getClientRects().length && (el.type !== "radio" || el.checked));
        const edge = e.shiftKey ? items[0] : items.at(-1);
        if (edge && document.activeElement === edge) {
          e.preventDefault();
          (e.shiftKey ? items.at(-1) : items[0]).focus();
        }
      });
    }
  }

  function initOverlayListeners() {
    initModalControls();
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
  }

  Object.assign(LT, {
    glossaryScopeBadgeHtml,
    renderGlossaryModalBody,
    openGlossaryModal,
    GLOSSARY_STOP_WORDS,
    getGlossaryIndex,
    _isAsciiWordChar,
    annotateGlossaryTerms,
    showTermTooltip,
    hideTermTooltip,
    HL_COLORS,
    HL_COLOR_META,
    hlColorOf,
    hlColorLabel,
    getTextHighlights,
    getHighlightedBranches,
    getHighlightedNodes,
    normHlTab,
    hlLocationLabel,
    ensureHlPopovers,
    hideMarkPop,
    HL_SKIP_TAGS,
    HL_SKIP_SEL,
    collectReadableTextNodes,
    unwrapUserHighlights,
    applyTextHighlights,
    positionFloatingBox,
    showMarkPopover,
    toggleBranchHighlight,
    toggleNodeHighlight,
    renderEntityHighlightBar,
    wireEntityHighlightBar,
    jumpToTextHighlight,
    buildHighlightsMarkdown,
    openHighlightsDrawer,
    initOverlayListeners,
  });
})(window.LT);
