/* LabTree Web UI Module: js/format.js */
((LT) => {
  "use strict";

  const { L, NODE_STATUS_META, activeCaveats, esc, getBeliefs, getBranchMap, getBranches, getMeta, getNodeMap, getNodes, getNorthStar, isEn, isNum, nodeStatusLabel, ui } = LT;

  // Fixed stroke paths keep icons available in the single-file offline export.
  const iconPaths = {
    compass: "M15 8a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM11 5 9 9l-4 2 2-4Z",
    "git-branch": "M3 2v8m2 2a2 2 0 1 1-4 0 2 2 0 1 1 4 0Zm10-8a2 2 0 1 1-4 0 2 2 0 1 1 4 0Zm-2 2c0 5-8 1-8 6",
    flask: "M5.5 1.5h5M6 2v4l-4 6.5Q1 14.5 3.5 14.5h9Q15 14.5 14 12.5L10 6V2M4.5 9h7",
    server: "M2 2h12v4.5H2zM2 9.5h12V14H2zM4.5 4.3h.2m-.2 7.4h.2",
    user: "M11 4.5a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM2.5 14c0-6 11-6 11 0",
    cpu: "M3 3h10v10H3zM6 6h4v4H6zM6 1v2m4-2v2M6 13v2m4-2v2M1 6h2m-2 4h2m10-4h2m-2 4h2",
    refresh: "M14.5 2v4h-4M14 6a6.3 6.3 0 0 0-11-2m-1.5 10v-4h4M2 10a6.3 6.3 0 0 0 11 2",
    users: "M8 5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0ZM1 14c0-6 9-6 9 0m.5-11.5c3.5 0 3.5 5 0 5m1.5 2.7q3 .5 3 3.8",
    brain: "M8 4c0-4-5-3-5 .5Q0 6 2 9q-1 3 2 3.5C4 16 8 15 8 12V4c0-4 5-3 5 .5Q16 6 14 9q1 3-2 3.5C12 16 8 15 8 12M3 4.5l1.5 1M13 4.5l-1.5 1M5 10q3 0 3-3 0 3 3 3",
    "file-text": "M3 1.5h6L13 5.5v9H3zM9 2v4h4M6 8.5h4M6 11.5h3",
    book: "M8 4Q5 2 1 3v10q4-1 7 1 3-2 7-1V3Q11 2 8 4v10",
    star: "M8 1l2.2 4.5 4.8.7-3.5 3.4.8 4.9L8 12.2l-4.3 2.3.8-4.9L1 6.2l4.8-.7Z",
    download: "M8 1v9m-4-4 4 4 4-4M2 11v3h12v-3",
    zap: "M9 1 2 9h5l-1 6 8-9H9Z",
    sun: "M11 8a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM8 1v1m0 12v1M1 8h1m12 0h1M3 3l1 1m8 8 1 1M3 13l1-1m8-8 1-1",
    moon: "M14.5 9A6.5 6.5 0 0 1 7 1.5 6.6 6.6 0 1 0 14.5 9Z",
    globe: "M15 8a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM1 8h14M8 1q-6 7 0 14 6-7 0-14Z",
    keyboard: "M1 3h14v10H1zM4 6h.1M8 6h.1M12 6h.1M4 8.5h.1M8 8.5h.1M12 8.5h.1M6 11h4",
    check: "M2.5 8 6 11.5 13.5 4",
    alert: "M8 1.5 15 14H1ZM8 6v3m0 2.5v.1",
    pause: "M5 3v10m6-10v10",
    ban: "M15 8a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM3 3l10 10",
    target: "M15 8a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-3.5 0a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0ZM8 8h.1",
    search: "M12 6.8a5.3 5.3 0 1 1-10.6 0 5.3 5.3 0 1 1 10.6 0ZM11 11l3.5 3.5",
    wrench: "M14 3 11 6 9.5 4.5l3-3A4 4 0 0 0 7 6.7L2 12a1.5 1.5 0 0 0 2 2l5.3-5A4 4 0 0 0 14 3Z",
    spark: "M6 2q0 6 5 6-5 0-5 6 0-6-5-6 5 0 5-6ZM13 1v4m-2-2h4",
    external: "M9 2h5v5m0-5L7 9M6 3H2v11h11v-4",
    "chevron-right": "M6 3l5 5-5 5",
    sliders: "M2 5h3m3 0h6M2 11h6m3 0h3M8 5a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0Zm3 6a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0Z",
    message: "M2 2h12v9H7l-5 3ZM5 5.5h6M5 8h4",
    more: "M3 8h.2M8 8h.2M13 8h.2",
    lock: "M3 7h10v7H3ZM5 7V4a3 3 0 0 1 6 0v3M8 10v1",
    edit: "M2 11 11.5 1.5l3 3L5 14H2ZM10 3l3 3",
    plus: "M8 2v12M2 8h12",
    calendar: "M2 3.5h12v11H2ZM5 1.5v4m6-4v4M2 7h12M5 10h.2M8 10h.2",
    pin: "M6 2h4m-3 0L6 7l-2 2v1h8V9l-2-2-1-5M8 10v5",
    paperclip: "M14 7 7.5 13.5a3.5 3.5 0 0 1-5-5L9 2a2.4 2.4 0 0 1 3.4 3.4l-6.2 6.2a1.2 1.2 0 0 1-1.7-1.7L10 4.4",
    shield: "M8 1 14 3v4q0 5-6 8-6-3-6-8V3ZM5.5 8 7 9.5l3.5-3.5",
    chart: "M2 2v12h12M5.5 11V8M9 11V3m3.5 8V6",
    trend: "M1.5 12 6 7.5l3 3L14.5 4M10 4h4.5v4.5",
    lightbulb: "M6 14.5h4M6 11.5q0-1.5-1.5-3a4.6 4.6 0 1 1 7 0Q10 10 10 11.5Z",
    trash: "M2 4h12M6 4V1.5h4V4M3.5 4l.7 10h7.6l.7-10M6.5 7v4m3-4v4",
    copy: "M6 6h8.5v8.5H6ZM2 10V2h8",
    "zoom-in": "M11.7 6.6a5.1 5.1 0 1 1-10.2 0 5.1 5.1 0 1 1 10.2 0ZM10.5 10.5l4 4M4.5 6.6h4.2M6.6 4.5v4.2",
    "zoom-out": "M11.7 6.6a5.1 5.1 0 1 1-10.2 0 5.1 5.1 0 1 1 10.2 0ZM10.5 10.5l4 4M4.5 6.6h4.2",
    "chevron-down": "M3 6l5 5 5-5",
    collapse: "M2 6h4V2m8 4h-4V2M2 10h4v4m8-4h-4v4",
    clock: "M14.5 8a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0ZM8 4v4l3 1.5",
    flag: "M3 15V2q3-1 5 0t5 0v7q-3 1-5 0T3 9",
    archive: "M1.5 2h13v3h-13ZM3 5v9h10V5M6.5 8h3",
    history: "M1.5 2.5V6H5M2 6a6.4 6.4 0 1 1 .5 5M8 5v3l2.5 1.5",
    layers: "M1 5l7-3.5L15 5 8 8.5ZM1 8l7 3.5L15 8M1 11l7 3.5 7-3.5",
    link: "M6 5 8.5 2.5a3.5 3.5 0 1 1 5 5L11 10M5 6 2.5 8.5a3.5 3.5 0 1 0 5 5L10 11M6 10l4-4",
    stop: "M3 3h10v10H3Z",
    close: "M3 3l10 10M3 13 13 3",
    play: "M4 2l10 6-10 6Z",
    box: "M2 4.5 8 1l6 3.5v7L8 15l-6-3.5ZM2 4.5 8 8l6-3.5M8 8v7",
    route: "M5 3a1.7 1.7 0 1 1-3.4 0A1.7 1.7 0 1 1 5 3Zm0 0h6a2.5 2.5 0 0 1 0 5H5a2.5 2.5 0 0 0 0 5h9m-2-2 2 2-2 2",
    info: "M14.5 8a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0ZM8 7v4M8 4.5v.1",
  };

  function ico(name, extraClass = "") {
    if (!Object.hasOwn(iconPaths, name)) return "";
    return `<svg class="lt-ico${extraClass ? " " + esc(extraClass) : ""}" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${iconPaths[name]}"/></svg>`;
  }
  LT.ico = ico;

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

  function isWithdrawnNode(n) {
    return Boolean(n && n.status === "withdrawn");
  }

  function isExcludedNode(n) {
    return isGraveNode(n) || isWithdrawnNode(n);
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

  function primaryMetricKey(pm) {
    if (!pm || typeof pm !== "object") return "passed";
    if (pm.kind === "scalar") {
      return pm.key || pm.numerator_key || "score";
    }
    return pm.numerator_key || "passed";
  }

  function fmtScalarNumber(num) {
    if (!isNum(num)) return "—";
    if (Number.isInteger(num)) return String(num);
    const abs = Math.abs(num);
    if (abs === 0) return "0";
    if (abs < 0.001) return num.toPrecision(3);
    const maxDec = abs < 10 ? 4 : 2;
    return String(Number(num.toFixed(maxDec)));
  }

  function fmtPrimaryDelta(diff, pm, opts = {}) {
    if (!isNum(diff)) return "—";
    const unit = opts.unit !== undefined ? opts.unit : (pm && pm.format === "percent" ? "pp" : ((pm && pm.unit) || ""));
    const abs = Math.abs(diff);
    if (abs === 0) return `0${unit}`;
    const sign = diff > 0 ? "+" : "";
    if (pm && pm.format === "percent") {
      if (abs < 1e-6) return `0${unit}`;
      let dec = typeof opts.decimals === "number" ? opts.decimals : 1;
      if (abs < 0.05 && dec < 2) dec = 2;
      if (abs < 0.005 && dec < 3) dec = 3;
      const fixed = diff.toFixed(dec);
      if (Number(fixed) === 0) return `0${unit}`;
      return `${sign}${fixed}${unit}`;
    }
    if (abs < 1e-4) {
      return `${sign}${diff.toExponential(1)}${unit}`;
    }
    const maxDec = abs < 1 ? 4 : (abs < 10 ? 3 : 2);
    const rounded = Number(diff.toFixed(maxDec));
    if (rounded === 0) return `0${unit}`;
    return `${sign}${String(rounded)}${unit}`;
  }

  function primaryScore(node) {
    const pm = getMeta().primary_metric;
    const m = (node && node.metrics) || {};
    const num = m[primaryMetricKey(pm)];
    if (!isNum(num)) return null;
    if (pm.kind === "scalar") return num;
    const denom = effectiveDenom(node);
    if (!denom) return null;
    return pm.format === "percent" ? (num / denom) * 100 : (num / denom);
  }

  function fmtPrimaryShort(node) {
    const pm = getMeta().primary_metric;
    const m = (node && node.metrics) || {};
    const num = m[primaryMetricKey(pm)];
    if (!isNum(num)) return "—";
    if (pm.kind === "scalar") {
      return `${fmtScalarNumber(num)}${pm.unit || ""}`;
    }
    const denom = effectiveDenom(node);
    return denom !== null ? `${num}/${denom}` : String(num);
  }

  function fmtPrimaryLabel(node) {
    const pm = getMeta().primary_metric;
    const m = (node && node.metrics) || {};
    const num = m[primaryMetricKey(pm)];
    if (!isNum(num)) return "—";
    if (pm.kind === "scalar") {
      return `${fmtScalarNumber(num)}${pm.unit || ""}`;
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

  function fmtSecondaryLabeled(node, limit = 2) {
    const secs = getMeta().secondary_metrics.slice(0, limit);
    return secs
      .map((sec) => {
        const v = node && node.metrics ? node.metrics[sec.key] : null;
        if (!isNum(v)) return null;
        const val = fmtSecondaryVal(node, sec);
        let lbl = String(sec.label || sec.key || "").trim();
        if (sec.suffix && lbl.endsWith(sec.suffix)) lbl = lbl.slice(0, -sec.suffix.length).trim();
        if (sec.prefix === "$" && /\bUSD$/i.test(lbl)) lbl = lbl.replace(/\s*USD$/i, "").trim();
        if (sec.suffix === "m" && /\bmin$/i.test(lbl)) lbl = lbl.replace(/\s*min$/i, "").trim();
        return lbl ? `${lbl} ${val}` : val;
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
      "已停止": "Stopped",
      "已撤回": "Withdrawn",
      "已作废": "Invalidated",
    };
    const enToZh = {
      Running: "运行中",
      Completed: "已完成",
      Done: "已完成",
      Blocked: "已阻断",
      Failed: "失败",
      Paused: "已暂停",
      Queued: "排队中",
      Planned: "计划中",
      Stopped: "已停止",
      Withdrawn: "已撤回",
      Invalidated: "已作废",
    };
    if (node && node.outcome_badge && node.outcome_badge.text) {
      const tone = node.outcome_badge.tone || "muted";
      const rawTxt = node.outcome_badge.text;
      const text = isEn() ? (zhToEn[rawTxt] || rawTxt) : (enToZh[rawTxt] || rawTxt);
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
    const raw = b && (b.changes || b.key_change);
    if (!raw) return "";
    if (Array.isArray(raw)) return raw.map((x) => String(x || "").trim()).filter(Boolean).join(" · ");
    const s = String(raw).trim();
    if (s.startsWith("['") && s.endsWith("']")) {
      const parts = s.slice(2, -2).split(/',\s*'/).map((x) => x.replace(/\\'/g, "'").trim()).filter(Boolean);
      if (parts.length) return parts.join(" · ");
    }
    return s;
  }

  const FINDING_TAG_RE = /^(?:【([^】]{1,16})】|\[([^\]:]{1,16})\])\s*(.+)$/;

  function parseFindingItem(item) {
    if (item && typeof item === "object") {
      const tag = String(item.tag || "").trim();
      const headline = String(item.headline || item.title || item.summary || "").trim();
      const detail = String(item.detail || item.body || item.text || item.evidence || "").trim();
      const rawEv = Array.isArray(item.evidence_nodes) ? item.evidence_nodes : (Array.isArray(item.node_ids) ? item.node_ids : []);
      const evidence_nodes = rawEv.map((x) => String(x || "").trim()).filter(Boolean);
      const report_path = typeof item.report_path === "string" ? item.report_path.trim() : "";
      if (!headline && !detail) return null;
      return { tag, headline, detail, evidence_nodes, report_path };
    }
    if (typeof item === "string") {
      const s = item.trim();
      if (!s) return null;
      const m = s.match(FINDING_TAG_RE);
      if (m) {
        const tag = (m[1] || m[2] || "").trim();
        const rest = m[3].trim();
        const sepIdx = rest.search(/[：:]/);
        if (sepIdx > 0 && sepIdx <= 42) {
          return {
            tag,
            headline: rest.slice(0, sepIdx).trim(),
            detail: rest.slice(sepIdx + 1).trim(),
            evidence_nodes: [],
            report_path: "",
          };
        }
        return { tag, headline: rest, detail: "", evidence_nodes: [], report_path: "" };
      }
      return { tag: "", headline: "", detail: s, evidence_nodes: [], report_path: "" };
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
    const m = s.match(FINDING_TAG_RE);
    if (m) {
      const tag = (m[1] || m[2] || "").trim();
      const rest = m[3].trim();
      const sepIdx = rest.search(/[：:]/);
      if (sepIdx > 0) {
        const hl = rest.slice(0, sepIdx).trim();
        const dt = rest.slice(sepIdx + 1).trim();
        if (hl.length <= 160 && dt.length <= 600) {
          return dt ? { tag, headline: hl, detail: dt } : { tag, headline: hl };
        }
        return s;
      }
      if (rest.length <= 160) {
        return { tag, headline: rest };
      }
      return s;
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
    const nodeMap = getNodeMap();
    const knownNodeIds = [...nodeMap.keys()].filter((id) => id && id.length >= 2);
    const buildEvidenceChips = (f) => {
      const refs = new Set(Array.isArray(f.evidence_nodes) ? f.evidence_nodes.filter((id) => nodeMap.has(id)) : []);
      const combined = `${f.headline || ""} ${f.detail || ""}`;
      for (const nid of knownNodeIds) {
        if (refs.size >= 4) break;
        if (refs.has(nid)) continue;
        const escaped = nid.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const re = new RegExp(`(?<![A-Za-z0-9_-])${escaped}(?![A-Za-z0-9_-])`);
        if (re.test(combined)) refs.add(nid);
      }
      const chips = [...refs].map((nid) => {
        const nd = nodeMap.get(nid);
        return `<button type="button" class="ev-jump-chip mono" data-open-node="${esc(nid)}" title="${L("点击查看原始证据节点", "Inspect evidence run")}: ${esc(nd ? plainName(nd) : nid)}">${ico("paperclip")} ${esc(nid)}</button>`;
      });
      if (f.report_path) {
        const url = !ui.staticMode && resolveReportUrl(f.report_path);
        const label = f.report_path.split("/").pop() || f.report_path;
        if (url) {
          chips.push(`<a class="ev-jump-chip mono" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${ico("file-text")} ${esc(label)}</a>`);
        } else {
          chips.push(`<span class="ev-jump-chip mono is-static" title="${esc(f.report_path)}">${ico("file-text")} ${esc(label)}</span>`);
        }
      }
      return chips.length ? `<span class="finding-ev-chips">${chips.join("")}</span>` : "";
    };
    return `
      <ul class="detail-list finding-list ${compact ? "is-compact" : ""}">
        ${parsed.map((f) => {
          const tone = findingTagTone(f.tag);
          const evHtml = buildEvidenceChips(f);
          if (f.tag || f.headline) {
            return `
              <li class="finding-item has-struct">
                ${f.tag ? `<span class="finding-tag ft-${tone}">${esc(f.tag)}</span>` : ""}
                <div class="finding-body">
                  ${f.headline ? `<strong class="finding-hl">${esc(f.headline)}</strong>` : ""}${f.headline && f.detail ? `<span class="finding-sep">：</span>` : ""}${f.detail ? `<span class="finding-dt">${esc(f.detail)}</span>` : ""}${evHtml}
                </div>
              </li>`;
          }
          return `<li class="finding-item is-plain"><span class="finding-dt">${esc(f.detail)}</span>${evHtml}</li>`;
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
    const lowerBetter = Boolean(getMeta().primary_metric && getMeta().primary_metric.higher_is_better === false);
    if (/^\+/.test(s)) return lowerBetter ? "neg" : "pos";
    if (/^[-−]/.test(s)) return lowerBetter ? "pos" : "neg";
    return "zero";
  }

  function renderComparisonTable(tbl, opts = {}) {
    if (!tbl || typeof tbl !== "object") return "";
    const cols = Array.isArray(tbl.columns) ? tbl.columns : [];
    const allRows = Array.isArray(tbl.rows) ? tbl.rows : [];
    if (!cols.length || !allRows.length) return "";
    const colDefs = cols.map((c) => (c && typeof c === "object"
      ? { key: String(c.key ?? ""), label: String(c.label ?? c.title ?? c.key ?? "") }
      : { key: "", label: String(c ?? "") }));

    const compact = Boolean(opts.compact);
    const wide = Boolean(opts.wide);
    const toggleKey = opts.toggleKey || "";
    const cardRows = compact && typeof tbl.card_rows === "number" && tbl.card_rows > 0 ? tbl.card_rows : allRows.length;
    const isExpanded = !compact || !toggleKey || ui.expandedTables.has(toggleKey);
    const visibleRows = isExpanded ? allRows : allRows.slice(0, cardRows);
    const hasMore = compact && toggleKey && allRows.length > cardRows;

    const deltaCol = typeof tbl.delta_col === "number"
      ? tbl.delta_col
      : colDefs.findIndex((c) => /Δ|delta|变化|增益|差值|结论|较|vs_/i.test(`${c.label} ${c.key}`));

    const rowsHtml = visibleRows.map((rawRow) => {
      const isObj = rawRow && !Array.isArray(rawRow) && typeof rawRow === "object";
      const cells = isObj
        ? (Array.isArray(rawRow.cells)
          ? rawRow.cells
          : colDefs.map((cd) => (cd.key && rawRow[cd.key] !== undefined ? rawRow[cd.key] : rawRow[cd.label])))
        : (Array.isArray(rawRow) ? rawRow : []);
      const hl = isObj && Boolean(rawRow.highlight);
      const sub = isObj && Boolean(rawRow.sub);
      const tone = isObj ? rawRow.tone : null;
      const nodeId = isObj && rawRow.node_id ? String(rawRow.node_id) : "";
      const rowCls = [
        hl ? "cmp-row-hl" : "",
        sub ? "cmp-row-sub" : "",
        tone ? `tone-${esc(tone)}` : "",
      ].filter(Boolean).join(" ");

      const tds = colDefs.map((_, idx) => {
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
            <thead><tr>${colDefs.map((c) => `<th>${esc(c.label)}</th>`).join("")}</tr></thead>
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
    if (isWithdrawnNode(node)) return { tier: "invalidated", verdict: node.withdrawal_reason || L("已撤回", "Withdrawn") };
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
    const nc = LT.getNodeComparability ? LT.getNodeComparability(node) : null;
    if (nc && Array.isArray(nc.missing_fields)) {
      const missingCohort = nc.missing_fields.includes("cohort");
      const missingNWithPeers = nc.missing_fields.includes("sample_size")
        && getNodes().some((x) => {
          const xc = LT.getNodeComparability && LT.getNodeComparability(x);
          return xc && xc.sample_size != null;
        });
      if (missingCohort || missingNWithPeers) {
        return { tier: "noisy_probe", n: nVal, verdict: L("缺少可比口径或样本量，暂不可直接确证", "Missing comparability cohort/sample size; unverified") };
      }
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

  /* Server-backed Step-Plan Ranking (consumes payload.diagnostics.step_plans when present) */
  function computeStepPlanVerdict(branch) {
    const diag = getServerDiagnostics();
    const srv = branch && diag && diag.step_plans && diag.step_plans[branch.id];
    if (srv && typeof srv === "object") {
      return {
        score: isNum(srv.score) ? srv.score : 0,
        tier: String(srv.tier || "tbd"),
        label: L(srv.label || "待补录", srv.en_label || srv.label || "TBD"),
        pillCls: esc(srv.pill_cls || "pill-muted"),
      };
    }
    const sp = (branch && branch.step_plan && typeof branch.step_plan === "object") ? branch.step_plan : null;
    if (!sp) return { score: -1, tier: "missing", label: L("待补录", "TBD"), pillCls: "pill-muted" };
    const gs = isNum(sp.gain_score) ? sp.gain_score : null;
    const cs = isNum(sp.cost_score) ? sp.cost_score : null;
    if (gs === null || cs === null) {
      return { score: 0, tier: "missing", label: L("待补录", "TBD"), pillCls: "pill-muted" };
    }
    const net = gs - cs - (sp.risk_level === "high" ? 1 : 0);
    if (net >= 2) return { score: net + 10, tier: "high", label: L("高性价比 · 优先推进", "High Leverage"), pillCls: "pill-done" };
    if (net >= 0) return { score: net + 10, tier: "mid", label: L("均衡推进", "Balanced"), pillCls: "pill-running" };
    return { score: net + 10, tier: "low", label: L("高成本 / 高风险", "High Cost / Risk"), pillCls: "pill-failed" };
  }

  function renderStepPlanGatesHtml(branch, nodeMap) {
    const sp = (branch && branch.step_plan && typeof branch.step_plan === "object") ? branch.step_plan : {};
    const anchorRaw = String(sp.rollback_anchor || "").trim();
    const anchorToken = anchorRaw.split(/[\s/(（·]+/)[0];
    const anchorNode = anchorToken && nodeMap.has(anchorToken) ? nodeMap.get(anchorToken) : null;
    const anchorHtml = anchorRaw
      ? (anchorNode
        ? `<button type="button" class="parent-link-chip" data-open-node="${esc(anchorNode.id)}" style="margin-top:2px;">${ico("history")} ${esc(anchorRaw)}</button>`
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

  /* Server-backed Momentum Chain (consumes payload.diagnostics.momentum when present) */
  function computeMomentumChain(branchId) {
    const diag = getServerDiagnostics();
    const srv = branchId && diag && diag.momentum && diag.momentum[branchId];
    if (srv && typeof srv === "object") {
      return {
        hops: Array.isArray(srv.hops) ? srv.hops : [],
        label: String(L(srv.label || "待验证", srv.en_label || "Unverified")).replace(/^[↘→↗↱•]\s*/u, ""),
        tone: esc(srv.tone || "pill-planned"),
      };
    }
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
      if (bel.status === "refuted") {
        (bel.branch_ids || []).forEach((bid) => negSet.add(bid));
      }
    }
    let posCnt = 0;
    let negCnt = 0;
    const hops = chain.map((b) => {
      const st = normBranchStatus(b.status);
      if (st === "failed" || st === "abandoned" || negSet.has(b.id)) negCnt += 1;
      else if (st === "completed") posCnt += 1;
      return { id: b.id, title: b.title || b.id };
    });
    const curSt = chain.length ? normBranchStatus(chain[chain.length - 1].status) : "planned";
    if (curSt === "failed" || curSt === "abandoned" || (negCnt >= 2 && posCnt === 0)) {
      return { hops, label: L("负向 / 需变轨", "Negative / Pivot"), tone: "pill-failed" };
    }
    if (curSt === "running") {
      return { hops, label: L("推进中", "In Progress"), tone: "pill-running" };
    }
    if (posCnt >= 2 && negCnt === 0) {
      return { hops, label: L("持续正向", "Sustaining Gain"), tone: "pill-done" };
    }
    if (negCnt >= 1 && posCnt >= 1) {
      return { hops, label: L("变轨修正", "Pivoted"), tone: "pill-queued" };
    }
    return { hops, label: L("待验证", "Unverified"), tone: "pill-planned" };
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

  Object.assign(LT, {
    plainName,
    normBranchStatus,
    isGraveNode,
    isWithdrawnNode,
    isExcludedNode,
    isPartialNode,
    isSmallSampleNode,
    getBaselineNode,
    effectiveDenom,
    primaryMetricKey,
    fmtScalarNumber,
    fmtPrimaryDelta,
    primaryScore,
    fmtPrimaryShort,
    fmtPrimaryLabel,
    fmtSecondaryVal,
    fmtSecondarySummary,
    fmtSecondaryLabeled,
    getOutcomeBadge,
    formatBranchRationale,
    formatBranchChanges,
    FINDING_TAG_RE,
    parseFindingItem,
    findingToText,
    parseFindingLineInput,
    getBranchFindings,
    getBranchExecutionNotes,
    getBranchPurpose,
    getBranchTakeaway,
    findingTagTone,
    renderFindingsList,
    collectNodeChain,
    collectBranchDescendants,
    formatConfigDiff,
    buildContextCopyText,
    classifyDeltaTone,
    renderComparisonTable,
    renderProtocolChips,
    renderProtocolGrid,
    renderBranchNodePills,
    getServerDiagnostics,
    getExplorationAxes,
    axisLabelById,
    resolveNodeSignal,
    renderSignalPill,
    getCoverageDiagnostics,
    computeStepPlanVerdict,
    renderStepPlanGatesHtml,
    computeMomentumChain,
    getAllPreflightWarnings,
    getBranchPreflightWarnings,
    getHygieneItems,
    isDiagPanelOpen,
  });
  function cleanReportPath(value) {
    if (typeof value !== "string" || /[\x00-\x1f\\]/.test(value)) return "";
    const raw = value.trim();
    if (/(^|\/)\.\.(\/|$)/.test(raw)) return "";
    if (/^https?:\/\//i.test(raw)) {
      try { return new URL(raw).hostname ? raw : ""; } catch { return ""; }
    }
    const path = raw.replace(/^(?:\.\/|\/)+/, "");
    return /^[a-z][\w+.-]*:/i.test(path) || path === "." ? "" : path;
  }

  const SERVABLE_REPORT_EXTS = new Set([
    "html", "htm", "css", "js", "json", "jsonl", "csv", "tsv",
    "md", "markdown", "txt", "pdf", "png", "jpg", "jpeg", "webp", "gif", "svg", "woff2", "woff",
  ]);

  function normalizeReportItem(raw, { defaultRole = null, fromOverview = false } = {}) {
    if (typeof raw === "string") {
      if (/^\s*(?:javascript|data|file):/i.test(raw)) return null;
      const pair = raw.match(/^([^/=]+)=(.+)$/);
      raw = pair ? { title: pair[1], path: pair[2] } : { path: raw };
    }
    const path = cleanReportPath(raw?.path);
    if (!path) return null;
    const parts = path.split(/[?#]/)[0].split("/");
    const leaf = parts.at(-1) || "";
    const dot = leaf.lastIndexOf(".");
    const ext = dot > 0 ? leaf.slice(dot + 1).toLowerCase() : "";
    const kinds = { html: "html", htm: "html", pdf: "pdf", md: "md", markdown: "md", csv: "csv", tsv: "csv", json: "json", jsonl: "json" };
    const inferred = /^(png|jpe?g|webp|gif|svg)$/.test(ext) ? "image" : Object.hasOwn(kinds, ext) ? kinds[ext] : "file";
    const kind = String(raw.kind || inferred).trim().toLowerCase();
    const explicit = String(raw.role || "").trim().toLowerCase();
    const valid = role => ["primary", "secondary"].includes(role);
    const role = valid(explicit) ? explicit : fromOverview ? "primary" : valid(defaultRole) ? defaultRole
      : [kind, inferred].some(k => k === "csv" || k === "json") ? "secondary" : "primary";
    return {
      path, title: String(raw.title || "").trim() || parts.slice(-2).join("/") || path,
      kind, role, summary: String(raw.summary || "").trim(),
    };
  }

  function resolveReportUrl(relPath) {
    const path = cleanReportPath(relPath);
    if (!path || /^https?:\/\//i.test(path)) return path;
    const leaf = path.split(/[?#]/)[0].split("/").pop() || "";
    const dot = leaf.lastIndexOf(".");
    const ext = dot > 0 ? leaf.slice(dot + 1).toLowerCase() : "";
    if (!SERVABLE_REPORT_EXTS.has(ext)) return "";
    const metaBase = String(getMeta().report_base_url || "").trim().replace(/\/+$/, "");
    const base = !metaBase.startsWith("/p/") && ui.activeProjectSlug && ui.projects.length
      ? `/p/${encodeURIComponent(ui.activeProjectSlug)}/reports` : metaBase || "/reports";
    if (!/^(?:\/(?!\/)|https?:\/\/)/i.test(base) || /[\\\x00-\x1f]/.test(base)) return "";
    return `${base}/${path.split("/").map(encodeURIComponent).join("/")}`;
  }

  function getEntityReports(entity, { includeArtifacts = false, fromOverview = false } = {}) {
    const items = new Map();
    const add = raw => {
      const item = normalizeReportItem(raw, { fromOverview });
      if (item && !items.has(item.path)) items.set(item.path, item);
    };
    const reports = entity?.reports;
    for (const raw of Array.isArray(reports) ? reports : [reports]) add(raw);
    if (includeArtifacts && Array.isArray(entity?.artifacts)) {
      for (const art of entity.artifacts) {
        const path = typeof art === "string" ? art : art?.path;
        if (typeof path !== "string" || /^(\/|~|http|ssh:)/i.test(path.trim()) || !/\.(html?|pdf|md)$/i.test(path)) continue;
        add({ path, title: art.label, summary: art.note });
      }
    }
    return [...items.values()];
  }

  function sortReportsByPriority(reports) {
    const ranks = new Map(["html", "pdf", "md", "image"].map((kind, i) => [kind, i]));
    const rank = r => r.role === "secondary" ? 5 : ranks.get(r.kind) ?? 4;
    return [...reports].sort((a, b) => rank(a) - rank(b));
  }

  function getOverviewReportGroups() {
    const overview = getEntityReports(LT.getOverview(), { fromOverview: true });
    const reports = new Map(overview.map(r => [r.path, r]));
    const branches = getBranchMap();
    const owners = new Map();
    function collect(entity, branch, nodeId) {
      for (const r of getEntityReports(entity)) {
        if (!reports.has(r.path)) reports.set(r.path, {
          ...r, _branchId: branch?.id, _branchTitle: branch?.title || branch?.id, _nodeId: nodeId,
        });
      }
    }
    for (const b of getBranches()) {
      for (const id of b.node_ids || []) owners.set(id, b);
      collect(b, b);
    }
    const primary = overview.length ? overview.filter(r => r.role !== "secondary")
      : sortReportsByPriority([...reports.values()].filter(r => r.role !== "secondary" && ["html", "pdf"].includes(r.kind))).slice(0, 3);
    for (const node of getNodes()) collect(node, branches.get(node.branch_id) || owners.get(node.id), node.id);
    for (const r of primary) reports.delete(r.path);
    return { primary, archive: [...reports.values()] };
  }

  function getOverviewReports() {
    const { primary, archive } = getOverviewReportGroups();
    return [...primary, ...archive];
  }

  function reportKind(item) {
    return `<span class="report-kind-tag mono">${esc(item.kind.toUpperCase())}</span>`;
  }

  function renderReportChipsHtml(reports, { maxChips = 1, branchId = null } = {}) {
    if (!reports.length) return "";
    const primary = sortReportsByPriority(reports.filter(r => r.role !== "secondary"));
    const chips = primary.slice(0, maxChips).map(item => {
      const url = !ui.staticMode && resolveReportUrl(item.path);
      const title = esc(`${item.title} · ${item.path}`);
      const label = `<span class="report-chip-ico">${ico("file-text")}</span><span class="report-chip-title">${esc(item.title)}</span>${reportKind(item)}`;
      return url ? `<a class="report-chip" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="${title}">${label}</a>`
        : `<span class="report-chip is-static" title="${title}">${label}</span>`;
    });
    const extra = reports.length - chips.length;
    if (extra && branchId) {
      const label = chips.length ? `+${extra}` : `${ico("paperclip")} ${L(`${extra} 份附件`, `${extra} ${extra === 1 ? "file" : "files"}`)}`;
      chips.push(`<button type="button" class="report-more-chip${chips.length ? "" : " is-secondary-only"}" data-inspect-branch="${esc(branchId)}" title="${L("查看全部报告", "View all reports")}">${label}</button>`);
    }
    if (!chips.length) return "";
    return `<div class="bc-reports-row">${chips.join("")}</div>`;
  }

  function renderReportsSectionHtml(reports, { showSourceBranch = false, showRoleBadge = false, muted = false } = {}) {
    if (!reports.length) return "";
    return `<div class="report-card-list${muted ? " is-muted" : ""}">${reports.map(item => {
      const url = !ui.staticMode && resolveReportUrl(item.path);
      return `<div class="report-card">
        <div class="report-info">
          <strong>${esc(item.title)}</strong> ${reportKind(item)}
          ${showRoleBadge && item.role === "secondary" ? `<span class="pill pill-muted">${ico("paperclip")} ${L("附件", "Attachment")}</span>` : ""}
          ${showSourceBranch && item._branchTitle ? `<span class="pill pill-muted">${esc(item._branchTitle)}</span>` : ""}
          ${item.summary ? `<div class="report-card-summary">${esc(item.summary)}</div>` : ""}
          <div class="report-card-path mono">${esc(item.path)}</div>
        </div>
        ${url ? `<a class="btn btn-sm btn-primary report-open-btn" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${ico("external")} ${L("打开报告", "Open Report")}</a>`
          : `<button type="button" class="btn btn-sm btn-ghost" data-copy-report-path="${esc(item.path)}">${ico("copy")} ${L("复制路径", "Copy Path")}</button>`}
      </div>`;
    }).join("")}</div>`;
  }

  Object.assign(LT, {
    normalizeReportItem, resolveReportUrl, getEntityReports, getOverviewReports, getOverviewReportGroups, sortReportsByPriority,
    renderReportChipsHtml, renderReportsSectionHtml,
  });
})(window.LT);
