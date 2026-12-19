/* LabTree Web UI Module: js/svg-diagrams.js */
((LT) => {
  "use strict";

  const { L, esc } = LT;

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

  Object.assign(LT, {
    _ovToneColors,
    _glossTextUnits,
    _glossSvgWrap,
    _svgWrapLines,
    renderGlossaryMiniDiagram,
    renderSingleOverviewDiagram,
  });
})(window.LT);
