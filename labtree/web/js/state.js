/* LabTree Web UI Module: js/state.js */
window.LT = window.LT || {};
((LT) => {
  "use strict";

  const DEFAULT_META = {
    project: "project",
    title: "Experiment Cockpit",
    remote_label: "Live Sync",
    refresh_button_label: "Refresh Live",
    tab_labels: {
      overview: "🧭 Onboarding",
      tree: "🌳 Branch Tree",
      compare: "🧪 Experiments",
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
    stopped:     { label: "已停止", pill: "pill-paused",      dot: "dot-stopped",     color: "#94a3b8" },
    withdrawn:   { label: "已撤回", pill: "pill-invalidated", dot: "dot-invalidated", color: "#f59e0b" },
    invalidated: { label: "已作废", pill: "pill-invalidated", dot: "dot-invalidated", color: "#fb7185" },
  };

  const BRANCH_STATUS_META = {
    running:     { label: "🔥 进行中", pill: "pill-running",     dot: "dot-running" },
    completed:   { label: "✅ 已完赛", pill: "pill-done",        dot: "dot-done" },
    done:        { label: "✅ 已完赛", pill: "pill-done",        dot: "dot-done" },
    paused:      { label: "⏸️ 已暂停", pill: "pill-paused",      dot: "dot-paused" },
    planned:     { label: "📋 未进行", pill: "pill-planned",     dot: "dot-planned" },
    failed:      { label: "❌ 已失败", pill: "pill-failed",      dot: "dot-failed" },
    stopped:     { label: "⏹️ 已停止", pill: "pill-paused",      dot: "dot-stopped" },
    withdrawn:   { label: "↩️ 已撤回", pill: "pill-invalidated", dot: "dot-invalidated" },
    abandoned:   { label: "🚫 已放弃", pill: "pill-abandoned",   dot: "dot-abandoned" },
    invalidated: { label: "🪦 已作废", pill: "pill-invalidated", dot: "dot-invalidated" },
  };

  const ui = {
    payload: null,
    staticMode: false,
    viewMode: "human", // "human" | "harness"
    showRawRuns: false,
    editModeOverride: null,
    projects: [],
    defaultProjectSlug: null,
    activeProjectSlug: null,
    hubMenuOpen: false,
    projectEpoch: 0,
    theme: "dark", // "dark" | "light"
    lang: "en", // "zh" | "en"
    langExplicit: false,
    tabInitialized: false,
    activeTab: "tree", // "overview" | "tree" | "compare" | "ops"
    decisionChoice: null, // Human view only, scoped to this project
    decisionSummary: new URLSearchParams(globalThis.location?.search).get("summary") !== "0",
    decisionSort: "pick", decisionPanel: new URLSearchParams(globalThis.location?.search).get("panel"), liveAll: false,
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
    ovReportArchiveOpen: false,
    ovReportArchiveFilter: "all",
    ...scatterDefaults(),
    scatterX: null,
    scatterShowGrave: false,
    scFilter: "valid", // "valid" | "small" | "all"
    scSort: "primary",
    scGroupSeeds: false,
    expandedSeedGroups: new Set(),
    ...workbenchDefaults(0),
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
    if (!isoStr) return LT.L("未记录", "Never");
    const t = Date.parse(isoStr);
    if (Number.isNaN(t)) return String(isoStr);
    const rawDiffSec = Math.floor((Date.now() - t) / 1000);
    if (rawDiffSec < -45) return "";
    const diffSec = Math.max(0, rawDiffSec);
    if (diffSec < 45) return LT.L("刚刚", "Just now");
    if (diffSec < 3600) return LT.L(`${Math.floor(diffSec / 60)}m 前`, `${Math.floor(diffSec / 60)}m ago`);
    if (diffSec < 86400) return LT.L(`${Math.floor(diffSec / 3600)}h 前`, `${Math.floor(diffSec / 3600)}h ago`);
    return LT.L(`${Math.floor(diffSec / 86400)}d 前`, `${Math.floor(diffSec / 86400)}d ago`);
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
      showToast(LT.L("复制失败，请手动选中复制", "Copy failed; please select and copy manually"));
    }
  }

  /* ---------- Adapter Metadata & Generic Metric Helpers ---------- */
  function getMeta() {
    const raw = (ui.payload && ui.payload.adapter_meta) || {};
    const rawPm = (raw.primary_metric && typeof raw.primary_metric === "object") ? raw.primary_metric : {};
    const mergedPm = { ...DEFAULT_META.primary_metric, ...rawPm };
    if (mergedPm.kind === "scalar") {
      if (!("numerator_key" in rawPm)) delete mergedPm.numerator_key;
      if (!("format" in rawPm)) {
        mergedPm.format = String(mergedPm.unit || "").trim() === "%" ? "percent" : "number";
      }
    }
    return {
      ...DEFAULT_META,
      ...raw,
      tab_labels: { ...DEFAULT_META.tab_labels, ...(raw.tab_labels || {}),
        compare: LT.L("🧪 实验工作台", DEFAULT_META.tab_labels.compare) },
      primary_metric: mergedPm,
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

  function getDirectives() {
    return (ui.payload && ui.payload.state && Array.isArray(ui.payload.state.directives))
      ? ui.payload.state.directives : [];
  }

  function getOpenDirectives() {
    if (ui.payload && Array.isArray(ui.payload.open_directives)) return ui.payload.open_directives;
    return getDirectives().filter((d) => d && d.status === "open");
  }

  function getExecutiveSummary() {
    return (ui.payload && ui.payload.executive_summary && typeof ui.payload.executive_summary === "object")
      ? ui.payload.executive_summary : null;
  }

  function getBranchDirectives(branchId) {
    return getDirectives().filter((d) => d && d.target_kind === "branch" && d.target_id === branchId);
  }

  function getNodeDirectives(nodeId) {
    return getDirectives().filter((d) => d && d.target_kind === "node" && d.target_id === nodeId);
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
    return Boolean(getOverview()) || [...getBranches(), ...getNodes()].some(entity => entity.reports && LT.getEntityReports(entity).length);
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
    return { label: LT.L(info.zh, info.en), cls: info.cls };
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

  function initViewModeFromUrlAndStorage() {
    const params = new URLSearchParams(location.search);
    const v = String(params.get("view") || "").trim().toLowerCase();
    if (v === "harness" || v === "human") {
      ui.viewMode = v;
      return;
    }
    if (["1", "true"].includes(params.get("edit"))) {
      ui.viewMode = "harness";
      return;
    }
    try {
      const saved = localStorage.getItem("labtree_view_mode");
      if (saved === "harness" || saved === "human") {
        ui.viewMode = saved;
        return;
      }
    } catch {}
    ui.viewMode = "human";
  }

  function isHumanMode() {
    return ui.viewMode !== "harness";
  }

  function isHarnessMode() {
    return ui.viewMode === "harness";
  }

  function editModeStorageKey(slug = ui.activeProjectSlug) {
    return slug ? `labtree_edit_mode:${slug}` : "labtree_edit_mode";
  }

  function initEditModeFromUrlAndStorage(slug = ui.activeProjectSlug) {
    ui.editModeOverride = null;
    if (["1", "true"].includes(new URLSearchParams(location.search).get("edit"))) {
      ui.editModeOverride = true;
      return;
    }
    try {
      const value = sessionStorage.getItem(editModeStorageKey(slug));
      if (value === "1" || value === "0") ui.editModeOverride = value === "1";
    } catch {}
  }

  function isReadOnlyUi() {
    if (ui.staticMode) return true;
    return ui.editModeOverride === null ? getMeta().read_only_ui !== false : !ui.editModeOverride;
  }

  function canEditUi() {
    return !isReadOnlyUi();
  }

  function parseInitialProjectSlug() {
    const query = new URLSearchParams(location.search).get("project");
    if (query) return query;
    const match = location.pathname.match(/^\/p\/([^/]+)(?:\/|$)/);
    try { return match ? decodeURIComponent(match[1]) : null; } catch { return null; }
  }

  function apiUrl(endpoint) {
    const ep = endpoint.startsWith("/") ? endpoint : "/" + endpoint;
    const slug = ui.activeProjectSlug;
    if (ep === "/api/projects" || !slug || slug === ui.defaultProjectSlug) return ep;
    return `/p/${encodeURIComponent(slug)}${ep}`;
  }

  // Unlike scatter preferences, analysis choices live only for this project epoch.
  function workbenchDefaults(epoch) {
    return {
      wbEpoch: epoch, wbSelectedIds: [], wbBaselineId: null, wbBaselineReset: false,
      wbDeltaMetric: null, wbTableView: "results", wbSelectedOnly: false,
      wbShowAllConfig: false, diffIds: [],
    };
  }

  function scatterDefaults() {
    return {
      compareCohort: "all", compareCohorts: [], cohortMultiMode: false, cohortUserExplicit: false,
      scatterParetoOnly: false, scatterPinnedIds: [], scatterHiddenIds: [],
      scatterPickerOpen: false, scatterPickerQuery: "", scatterYAuto: null,
    };
  }

  function setCompareCohorts(names) {
    ui.compareCohorts = [...new Set(names)];
    ui.compareCohort = ui.compareCohorts.length > 1 ? "multi" : ui.compareCohorts[0] || "all";
  }

  function scatterPrefsStorageKey(slug = ui.activeProjectSlug) {
    return `labtree_scatter_prefs:${slug || getMeta().project || "default"}`;
  }

  function loadScatterPrefsForActiveProject() {
    Object.assign(ui, scatterDefaults(), workbenchDefaults(ui.projectEpoch));
    try {
      const p = JSON.parse(localStorage.getItem(scatterPrefsStorageKey()));
      if (!p || ![p.cohorts, p.pinnedIds, p.hiddenIds].every(a => Array.isArray(a) && a.every(v => typeof v === "string"))
          || ![p.cohortExplicit, p.multi, p.paretoOnly].every(v => typeof v === "boolean")) return;
      setCompareCohorts(p.cohorts);
      const nodes = getNodeMap();
      const known = ids => [...new Set(ids)].filter(id => nodes.has(id));
      Object.assign(ui, {
        cohortUserExplicit: p.cohortExplicit, cohortMultiMode: p.multi, scatterParetoOnly: p.paretoOnly,
        scatterPinnedIds: known(p.pinnedIds), scatterHiddenIds: known(p.hiddenIds),
      });
    } catch { /* Storage may be unavailable in offline exports. */ }
  }

  function saveScatterPrefsForActiveProject() {
    try {
      localStorage.setItem(scatterPrefsStorageKey(), JSON.stringify({
        cohortExplicit: ui.cohortUserExplicit, cohorts: ui.compareCohorts, multi: ui.cohortMultiMode,
        paretoOnly: ui.scatterParetoOnly, pinnedIds: ui.scatterPinnedIds, hiddenIds: ui.scatterHiddenIds,
      }));
    } catch { /* Keep the in-memory selection. */ }
  }

  function clearScatterPrefsForActiveProject() {
    try { localStorage.removeItem(scatterPrefsStorageKey()); } catch { /* Offline */ }
  }

  Object.assign(LT, {
    workbenchDefaults, scatterDefaults, setCompareCohorts, scatterPrefsStorageKey, loadScatterPrefsForActiveProject,
    saveScatterPrefsForActiveProject, clearScatterPrefsForActiveProject,
    editModeStorageKey, initEditModeFromUrlAndStorage, isReadOnlyUi, canEditUi, parseInitialProjectSlug, apiUrl,
    initViewModeFromUrlAndStorage, isHumanMode, isHarnessMode,
    getDirectives, getOpenDirectives, getExecutiveSummary, getBranchDirectives, getNodeDirectives,
    DEFAULT_META,
    NODE_STATUS_META,
    BRANCH_STATUS_META,
    ui,
    activeCaveats,
    stripLeadingLabel,
    $,
    esc,
    isNum,
    fmtRelative,
    fmtVerifiedTime,
    fmtClock,
    showToast,
    copyText,
    getMeta,
    getRev,
    getNodes,
    getDiscoveredNodes,
    getLedgerHints,
    getStages,
    getStory,
    getNorthStar,
    getBranches,
    getBeliefs,
    getComparisonMatrices,
    getOverview,
    hasOverview,
    getGlossary,
    getClusterSnapshot,
    getMethodologyWarnings,
    getEffectiveDensity,
    getBranchBeliefs,
    beliefStatusBadge,
    getSessions,
    getEvents,
    getNodeMap,
    getDiscoveredMap,
    getBranchMap,
    getSessionMap,
  });
})(window.LT);
