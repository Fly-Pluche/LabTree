"""Canonical cockpit state schema, validation helpers, and lossless V3 -> V4 migration."""
from __future__ import annotations

import copy
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse

from .paths import repo_data_parts

SCHEMA_VERSION = 2
DIRECTIVE_KINDS = frozenset({"approve", "park", "reject", "note"})
DIRECTIVE_STATUSES = frozenset({"open", "resolved"})
DIRECTIVE_TARGET_KINDS = frozenset({"project", "branch", "node"})
GIT_DIFF_STATUSES = ("clean", "ok", "incomplete_untracked", "truncated", "unavailable")
REPORT_KINDS = frozenset({"html", "md", "pdf", "csv", "json", "image", "file"})
REPORT_ROLES = frozenset({"primary", "secondary"})
_REPORT_EXTENSIONS = {
    ".html": "html", ".htm": "html", ".md": "md", ".markdown": "md", ".pdf": "pdf",
    ".csv": "csv", ".tsv": "csv", ".json": "json", ".jsonl": "json",
    **{ext: "image" for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")},
}
_GENERIC_REPORT_NAMES = {"report", "index", "summary", "final_report", "output", "readme", "result", "results"}
_REPORT_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_UNSAFE_REPORT_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\\]")

BRANCH_STATUSES = frozenset({
    "running",
    "completed",
    "paused",
    "planned",
    "failed",
    "stopped",
    "withdrawn",
    "abandoned",
    "invalidated",
})
NODE_STATUSES = frozenset({
    "running",
    "queued",
    "completed",
    "done",
    "stopped",
    "paused",
    "planned",
    "blocked",
    "failed",
    "withdrawn",
    "invalidated",
})
EVAL_SCOPES = frozenset({"full", "local", "partial", "unknown"})
EVAL_MODES = frozenset({"real", "simulated", "unknown"})
SESSION_HARNESSES = frozenset({"codex", "antigravity", "claude_code", "cursor", "human", "cli", "mcp", "sdk", "auto_ingest"})
SESSION_STATUSES = frozenset({"active", "idle", "handed_off", "closed"})
PRIORITY_VALUES = frozenset({"P0", "P1", "baseline", "normal", "low"})
BRANCH_PRIORITY_VALUES = frozenset({"P0", "P1", "normal", "low"})
VIEW_KINDS = frozenset({"baseline_bars", "smoke_list", "matrix_2x2", "metric_table", "comparison_table", "ablation", "summary"})
BELIEF_STATUSES = frozenset({"hypothesis", "supported", "weakened", "refuted", "superseded"})
BELIEF_EVIDENCE_KINDS = frozenset({"support", "contradict", "note"})
MEMORY_EVENT_KINDS = frozenset({"action", "observation", "decision", "caveat", "pivot"})
SIGNAL_TIERS = frozenset({"confirmed", "directional", "noisy_probe", "falsified", "invalidated"})
HYGIENE_STATUSES = frozenset({"active", "parked_intentional"})
PREFLIGHT_STATUSES = frozenset({"clear", "caution", "blocked"})
RISK_LEVELS = frozenset({"low", "medium", "high"})
CHARTER_RULE_STATUSES = frozenset({"locked", "evolving"})
CHARTER_MILESTONE_STATUSES = frozenset({"achieved", "active", "planned"})
HIGHLIGHT_COLORS = frozenset({"amber", "emerald", "sky", "rose"})
HIGHLIGHT_SCOPE_KINDS = frozenset({"tab", "branch_drawer", "node_drawer", "glossary"})
HIGHLIGHT_TABS = frozenset({"overview", "tree", "compare", "ops", "cluster"})
FINDING_TAGS = frozenset({"结论", "根因", "证伪", "决策", "边界", "机制", "风险"})

# Universal default exploration axes (domain-neutral; configurable via state.exploration_axes).
DEFAULT_EXPLORATION_AXES: tuple[dict[str, str], ...] = (
    {"id": "model", "label": "模型与架构", "en": "Model / Arch", "desc": "Model architecture, checkpoint, or capacity change"},
    {"id": "data", "label": "数据与输入", "en": "Data / Input", "desc": "Dataset curation, augmentation, filtering, or sampling"},
    {"id": "objective", "label": "目标与损失", "en": "Objective / Loss", "desc": "Loss function, reward shaping, optimizer, or regularization"},
    {"id": "hparam", "label": "超参与预算", "en": "Hyperparams / Budget", "desc": "Learning rate, schedule, context/compute budget, or batch size"},
    {"id": "strategy", "label": "策略与管线", "en": "Strategy / Pipeline", "desc": "Routing, decoding, inference pipeline, or multi-stage workflow"},
    {"id": "infra", "label": "工程与稳定性", "en": "Infra / Stability", "desc": "Runtime reliability, timeouts, parallelism, or memory guardrails"},
    {"id": "eval", "label": "评测与校准", "en": "Eval / Calibration", "desc": "Benchmarks, held-out splits, statistical gates, or error audits"},
)

# Backward-compatible axis metadata for existing projects using legacy v0.2 axis IDs.
LEGACY_EXPLORATION_AXES: dict[str, dict[str, str]] = {
    "base_model": {"id": "base_model", "label": "基座模型", "en": "Base Model", "desc": "底层预训练/微调基座更换与规模跃迁"},
    "algorithm": {"id": "algorithm", "label": "训练算法", "en": "Algorithm", "desc": "优化器、损失函数、KL 约束与更新配方"},
    "protocol": {"id": "protocol", "label": "推理协议与预算", "en": "Protocol / Budget", "desc": "步数上限、输出截断、多阶段协作与采样协议"},
    "policy": {"id": "policy", "label": "路由与协同策略", "en": "Policy / Routing", "desc": "选审策略、动态路由阈值与子代理分工"},
}

ID_CLEAN_RE = re.compile(r"[^A-Za-z0-9._-]+")
LONE_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def strip_surrogates(val: Any) -> str:
    """Remove any unpaired UTF-16 surrogate code points so UTF-8 JSON persistence never fails."""
    if val is None:
        return ""
    return LONE_SURROGATE_RE.sub("", str(val))


_BRACKET_PAIRS: tuple[tuple[str, str], ...] = (("(", ")"), ("（", "）"), ("[", "]"), ("【", "】"))


def smart_short_label(val: Any, *, max_len: int = 32, fallback: str = "") -> str:
    """Shorten a display label cleanly without breaking words or leaving unclosed brackets."""
    s = re.sub(r"\s+", " ", strip_surrogates(val)).strip()
    if not s:
        return strip_surrogates(fallback).strip()
    if len(s) <= max_len:
        return s

    cut = s[:max_len]
    # If truncation landed inside an unclosed opening bracket, drop the dangling fragment.
    for opener, closer in _BRACKET_PAIRS:
        if cut.count(opener) > cut.count(closer):
            idx = cut.rfind(opener)
            if idx >= 4:
                cut = cut[:idx].rstrip(" ·-—:|/,;")

    if len(cut) >= max_len:
        # Avoid chopping the middle of an ASCII token when a clean separator exists nearby.
        trimmed = s[: max(1, max_len - 1)]
        if s[max_len - 1 : max_len].isascii() and s[max_len - 1 : max_len].isalnum():
            sep = max(trimmed.rfind(" "), trimmed.rfind("·"), trimmed.rfind("/"), trimmed.rfind("-"))
            if sep >= max_len // 2:
                trimmed = trimmed[:sep]
        for opener, closer in _BRACKET_PAIRS:
            if trimmed.count(opener) > trimmed.count(closer):
                idx = trimmed.rfind(opener)
                if idx >= 4:
                    trimmed = trimmed[:idx]
        trimmed = trimmed.rstrip(" ·-—:|/,;([（【")
        if trimmed:
            return f"{trimmed}…"
    cleaned = cut.rstrip(" ·-—:|/,;([（【")
    return cleaned or strip_surrogates(fallback).strip() or s[:max_len]


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_iso_ts(val: Any) -> float | None:
    if not isinstance(val, str) or not val.strip():
        return None
    try:
        s = val.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def norm_path_key(val: Any) -> str:
    if not isinstance(val, str):
        return ""
    return val.strip().rstrip("/")


def normalize_str_list(val: Any, field_name: str = "list") -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        return [ln.strip() for ln in val.splitlines() if ln.strip()]
    if isinstance(val, list):
        out: list[str] = []
        for item in val:
            if not isinstance(item, str):
                raise ValueError(f"Every item in {field_name} must be a string")
            s = item.strip()
            if s:
                out.append(s)
        return out
    raise ValueError(f"{field_name} must be a list of strings")


def _check_report_segments(path: str) -> None:
    if _UNSAFE_REPORT_CHARS.search(path) or ".." in path.split("/"):
        raise ValueError("Report path contains unsafe characters or traversal")


def _relative_report_path(raw: str, repo_root: Path | str | None) -> str:
    # Validate before stripping whitespace or parsing URLs, which can discard controls.
    _check_report_segments(raw)
    raw = raw.strip()
    if raw.startswith("file://"):
        url = urlparse(raw)
        if repo_root is None or url.netloc not in ("", "localhost") or not url.path.startswith("/"):
            raise ValueError("Report file URL must be local and inside the repo root")
        raw = unquote(url.path)
    decoded = unquote(raw)
    _check_report_segments(raw)
    _check_report_segments(decoded)
    try:
        root = Path(repo_root).resolve() if repo_root is not None else None
        if raw.startswith("/"):
            if root is None:
                raise ValueError("Report path must be relative to repo root")
            # Lexical containment first (also allow unresolved alias of repo_root such as /tmp -> /private/tmp).
            raw_path = Path(raw)
            try:
                raw = raw_path.relative_to(root).as_posix()
            except ValueError:
                raw_root = Path(repo_root).expanduser().absolute()
                raw = raw_path.relative_to(raw_root).as_posix()
        clean = PurePosixPath(raw).as_posix()
        # Check the actual persisted path as well, since truncation can expose '..'.
        for candidate in {clean, clean[:500]}:
            for path in {candidate, unquote(candidate)}:
                _check_report_segments(path)
                relative = PurePosixPath(path)
                if not relative.parts or relative.is_absolute() or _REPORT_SCHEME.match(relative.as_posix()):
                    raise ValueError("Report path must be a non-empty relative path without a URL scheme")
                if root is not None:
                    resolved = (root / relative).resolve()
                    if root not in resolved.parents:
                        raise ValueError("Report path escapes repo root")
    except (OSError, RuntimeError) as exc:
        raise ValueError("Could not resolve report path inside repo root") from exc
    return clean[:500]


def normalize_report_item(item: Any, *, repo_root: Path | str | None = None) -> dict[str, str]:
    if isinstance(item, str):
        left, sep, right = item.partition("=")
        if sep and left.strip() and "/" not in left and not left.strip().startswith("file:"):
            item = {"title": left, "path": right}
        else:
            item = {"path": item}
    if not isinstance(item, dict) or not isinstance(item.get("path"), str):
        raise ValueError("Report must be a string or object with a non-empty path")
    path = _relative_report_path(strip_surrogates(item["path"]), repo_root)
    p = PurePosixPath(path)
    kind = strip_surrogates(item.get("kind")).strip()
    if kind not in REPORT_KINDS:
        kind = _REPORT_EXTENSIONS.get(p.suffix.lower(), "file")
    title = strip_surrogates(item.get("title")).strip()
    if not title:
        title = p.name
        if p.stem.lower() in _GENERIC_REPORT_NAMES and p.parent.name:
            parent = p.parent
            while parent.name.lower() in {"reports", "final_report"} and parent.parent.name:
                parent = parent.parent
            title = f"{parent.name} / {p.name}"
    summary = strip_surrogates(item.get("summary")).strip()
    report = {"title": title[:160], "path": path, "kind": kind, "summary": summary[:400]}
    role = item.get("role")
    if isinstance(role, str):
        role = strip_surrogates(role).strip().lower()
        if role in REPORT_ROLES:
            report["role"] = role
    return report


def _normalize_reports(
    val: Any, field_name: str, repo_root: Path | str | None, *, tolerant: bool,
) -> list[dict[str, str]]:
    if val is None:
        return []
    items = val if isinstance(val, list) else [val]
    reports: dict[str, dict[str, str]] = {}
    for item in items:
        try:
            report = normalize_report_item(item, repo_root=repo_root)
        except ValueError as exc:
            if tolerant:
                continue
            raise ValueError(f"Invalid {field_name}: {exc}") from exc
        reports.setdefault(report["path"], report)
    return list(reports.values())


def normalize_reports_list(
    val: Any, field_name: str = "reports", *, repo_root: Path | str | None = None,
) -> list[dict[str, str]]:
    return _normalize_reports(val, field_name, repo_root, tolerant=False)


def _load_reports(record: dict[str, Any]) -> None:
    if "reports" in record:
        record["reports"] = _normalize_reports(record["reports"], "reports", None, tolerant=True)


def normalize_branch_status(status: Any, *, default: str = "planned") -> str:
    if status is None:
        return default
    if not isinstance(status, str):
        raise ValueError(f"Invalid branch status: {status!r}")
    s = status.strip()
    if not s:
        return default
    if s == "done":
        s = "completed"
    if s not in BRANCH_STATUSES:
        raise ValueError(f"Invalid branch status: {status!r}")
    return s


def normalize_node_tier(value: Any) -> str:
    if value is None:
        return "milestone"
    if value not in ("milestone", "raw"):
        raise ValueError(f"Invalid node tier: {value!r}")
    return value


def normalize_directive_record(item: dict[str, Any], default_stamp: str) -> dict[str, Any]:
    out = {"id": str(item.get("id") or f"dir_{uuid.uuid4().hex[:12]}").strip(),
           "created_at": item.get("created_at") or default_stamp, "resolved_at": item.get("resolved_at")}
    for key, allowed, default in (("kind", DIRECTIVE_KINDS, "note"),
                                  ("target_kind", DIRECTIVE_TARGET_KINDS, "project"),
                                  ("status", DIRECTIVE_STATUSES, "open")):
        value = item.get(key, default)
        if not isinstance(value, str) or value not in allowed:
            raise ValueError(f"Invalid directive {key}: {value!r}")
        out[key] = value
    for key in ("target_id", "text", "author", "resolution_note"):
        out[key] = strip_surrogates(item.get(key) or "").strip()
    if not out["id"] or not out["text"]:
        raise ValueError("Directive id and text must be nonempty")
    return out


def normalize_node_status(status: Any, *, default: str = "planned") -> str:
    if status is None:
        return default
    if not isinstance(status, str):
        raise ValueError(f"Invalid node status: {status!r}")
    s = status.strip()
    if not s:
        return default
    if s not in NODE_STATUSES:
        raise ValueError(f"Invalid node status: {status!r}")
    return s


def normalize_belief_status(status: Any, *, default: str = "hypothesis") -> str:
    if status is None:
        return default
    if not isinstance(status, str):
        raise ValueError(f"Invalid belief status: {status!r}")
    s = status.strip().lower()
    if not s:
        return default
    if s == "falsified":
        s = "refuted"
    if s not in BELIEF_STATUSES:
        raise ValueError(f"Invalid belief status: {status!r}; allowed: {sorted(BELIEF_STATUSES)}")
    return s


def normalize_axes(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        raw_list = [p.strip() for p in re.split(r"[,;\n]+", val) if p.strip()]
    elif isinstance(val, list):
        raw_list = [str(x).strip() for x in val if isinstance(x, str) and str(x).strip()]
    else:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw_list:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def normalize_hygiene_status(val: Any) -> str | None:
    if val is None:
        return None
    if not isinstance(val, str):
        return None
    s = val.strip().lower()
    return s if s in HYGIENE_STATUSES else None


def normalize_signal(val: Any) -> dict[str, Any] | None:
    if not isinstance(val, dict):
        return None
    out: dict[str, Any] = {}
    tier = str(val.get("tier") or "").strip().lower()
    if tier in SIGNAL_TIERS:
        out["tier"] = tier
    raw_n = val.get("n")
    if isinstance(raw_n, (int, float)) and not isinstance(raw_n, bool) and raw_n >= 0:
        out["n"] = int(raw_n) if float(raw_n).is_integer() else float(raw_n)
    for k in ("n_units", "delta", "std", "ci_95", "test_name", "verdict"):
        v = val.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()
        elif v is None and k in val:
            out[k] = None
    pv = val.get("p_value")
    if isinstance(pv, (int, float)) and not isinstance(pv, bool) and 0.0 <= float(pv) <= 1.0:
        out["p_value"] = round(float(pv), 6)
    elif isinstance(pv, str) and pv.strip():
        out["p_value"] = pv.strip()
    elif pv is None and "p_value" in val:
        out["p_value"] = None
    return out or None


def normalize_step_plan(val: Any) -> dict[str, Any] | None:
    if not isinstance(val, dict):
        return None
    out: dict[str, Any] = {}
    for k in ("expected_gain", "cost_estimate", "risk_note", "warmup_probe", "full_step", "stop_loss_gate", "rollback_anchor"):
        v = val.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()
    for sk in ("gain_score", "cost_score"):
        sv = val.get(sk)
        if isinstance(sv, (int, float)) and not isinstance(sv, bool):
            clamped = max(1, min(5, int(round(float(sv)))))
            out[sk] = clamped
    rl = str(val.get("risk_level") or "").strip().lower()
    if rl in RISK_LEVELS:
        out["risk_level"] = rl
    return out or None


def normalize_preflight(val: Any) -> dict[str, Any] | None:
    if not isinstance(val, dict):
        return None
    out: dict[str, Any] = {}
    st = str(val.get("status") or "").strip().lower()
    if st in PREFLIGHT_STATUSES:
        out["status"] = st
    traps = val.get("checked_traps")
    if isinstance(traps, list):
        out["checked_traps"] = [str(x).strip() for x in traps if isinstance(x, str) and str(x).strip()]
    warns = val.get("warnings")
    if isinstance(warns, list):
        clean_w: list[dict[str, Any]] = []
        for w in warns:
            if not isinstance(w, dict):
                continue
            note = str(w.get("note") or "").strip()
            ref_id = str(w.get("ref_id") or "").strip()
            if not note and not ref_id:
                continue
            sev = str(w.get("severity") or "warn").strip().lower()
            if sev not in ("warn", "blocker", "info"):
                sev = "warn"
            rk = str(w.get("ref_kind") or "belief").strip().lower()
            if rk not in ("graveyard", "belief", "branch", "node"):
                rk = "belief"
            clean_w.append({"ref_id": ref_id, "ref_kind": rk, "severity": sev, "note": note})
        out["warnings"] = clean_w
    return out or None


def normalize_exploration_axes(val: Any) -> list[dict[str, str]]:
    if not isinstance(val, list):
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in val:
        if not isinstance(item, dict):
            continue
        aid = str(item.get("id") or "").strip().lower()
        if not aid or aid in seen:
            continue
        seen.add(aid)
        out.append({
            "id": aid,
            "label": str(item.get("label") or aid).strip(),
            "en": str(item.get("en") or item.get("label") or aid).strip(),
            "desc": str(item.get("desc") or "").strip(),
        })
    return out


def normalize_charter(val: Any) -> dict[str, Any] | None:
    """Normalize optional Project Charter (motivation / survey / consensus / goals) block."""
    if not isinstance(val, dict):
        return None
    out: dict[str, Any] = {}
    upd = val.get("updated_at")
    if isinstance(upd, str) and upd.strip():
        out["updated_at"] = upd.strip()

    # 1. Motivation
    raw_mot = val.get("motivation")
    if isinstance(raw_mot, dict):
        mot: dict[str, Any] = {}
        hl = str(raw_mot.get("headline") or "").strip()
        if hl:
            mot["headline"] = hl
        pts = raw_mot.get("points")
        if isinstance(pts, str):
            pts_list = [ln.strip() for ln in pts.splitlines() if ln.strip()]
        elif isinstance(pts, list):
            pts_list = [str(x).strip() for x in pts if isinstance(x, str) and str(x).strip()]
        else:
            pts_list = []
        if pts_list:
            mot["points"] = pts_list
        src = str(raw_mot.get("source") or "").strip()
        if src:
            mot["source"] = src
        if mot:
            out["motivation"] = mot

    # 2. Survey
    raw_sur = val.get("survey")
    if isinstance(raw_sur, dict):
        sur: dict[str, Any] = {}
        hl = str(raw_sur.get("headline") or "").strip()
        if hl:
            sur["headline"] = hl
        raw_items = raw_sur.get("items")
        items_clean: list[dict[str, str]] = []
        if isinstance(raw_items, list):
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                topic = str(it.get("topic") or "").strip()
                finding = str(it.get("finding") or "").strip()
                takeaway = str(it.get("takeaway") or "").strip()
                if topic or finding or takeaway:
                    items_clean.append({"topic": topic, "finding": finding, "takeaway": takeaway})
        if items_clean:
            sur["items"] = items_clean
        if sur:
            out["survey"] = sur

    # 3. Consensus
    raw_con = val.get("consensus")
    if isinstance(raw_con, dict):
        con: dict[str, Any] = {}
        hl = str(raw_con.get("headline") or "").strip()
        if hl:
            con["headline"] = hl
        raw_rules = raw_con.get("rules")
        rules_clean: list[dict[str, str]] = []
        if isinstance(raw_rules, list):
            for r in raw_rules:
                if not isinstance(r, dict):
                    continue
                title = str(r.get("title") or "").strip()
                detail = str(r.get("detail") or "").strip()
                st = str(r.get("status") or "locked").strip().lower()
                if st not in CHARTER_RULE_STATUSES:
                    st = "locked"
                if title or detail:
                    rules_clean.append({"title": title, "detail": detail, "status": st})
        if rules_clean:
            con["rules"] = rules_clean
        if con:
            out["consensus"] = con

    # 4. Goals & Non-Goals
    raw_goals = val.get("goals")
    if isinstance(raw_goals, dict):
        goals: dict[str, Any] = {}
        ns = str(raw_goals.get("north_star") or "").strip()
        if ns:
            goals["north_star"] = ns
        raw_ms = raw_goals.get("milestones")
        ms_clean: list[dict[str, str]] = []
        if isinstance(raw_ms, list):
            for m in raw_ms:
                if not isinstance(m, dict):
                    continue
                horizon = str(m.get("horizon") or "").strip()
                target = str(m.get("target") or "").strip()
                metric = str(m.get("metric") or "").strip()
                st = str(m.get("status") or "planned").strip().lower()
                if st not in CHARTER_MILESTONE_STATUSES:
                    st = "planned"
                if horizon or target or metric:
                    ms_clean.append({"horizon": horizon, "target": target, "metric": metric, "status": st})
        if ms_clean:
            goals["milestones"] = ms_clean
        raw_ng = raw_goals.get("non_goals")
        if isinstance(raw_ng, str):
            ng_list = [ln.strip() for ln in raw_ng.splitlines() if ln.strip()]
        elif isinstance(raw_ng, list):
            ng_list = [str(x).strip() for x in raw_ng if isinstance(x, str) and str(x).strip()]
        else:
            ng_list = []
        if ng_list:
            goals["non_goals"] = ng_list
        if goals:
            out["goals"] = goals

    has_any = any(k in out for k in ("motivation", "survey", "consensus", "goals"))
    return out if has_any else None


def normalize_glossary_diagram(val: Any) -> dict[str, Any] | None:
    """Normalize optional mini SVG diagram spec on a glossary entry (flow | compare_flow)."""
    if not isinstance(val, dict):
        return None
    kind = str(val.get("kind") or "flow").strip().lower()
    if kind not in ("flow", "compare_flow"):
        return None
    out: dict[str, Any] = {"kind": kind}
    caption = str(val.get("caption") or "").strip()
    if caption:
        out["caption"] = caption
    if kind == "flow":
        raw_nodes = val.get("nodes")
        nodes: list[dict[str, str]] = []
        if isinstance(raw_nodes, list):
            for nd in raw_nodes:
                if not isinstance(nd, dict):
                    continue
                title = str(nd.get("title") or "").strip()
                sub = str(nd.get("sub") or "").strip()
                if not title and not sub:
                    continue
                rec: dict[str, str] = {"title": title}
                if sub:
                    rec["sub"] = sub
                for opt in ("step", "badge", "tone", "metric"):
                    ov = str(nd.get(opt) or "").strip()
                    if ov:
                        rec[opt] = ov
                nodes.append(rec)
        if not nodes:
            return None
        out["nodes"] = nodes
        fb = val.get("feedback") if isinstance(val.get("feedback"), dict) else val.get("loop_back")
        if isinstance(fb, dict):
            fb_clean: dict[str, Any] = {}
            lbl = str(fb.get("label") or "").strip()
            if lbl:
                fb_clean["label"] = lbl
            for idx_k in ("from", "to"):
                iv = fb.get(idx_k)
                if isinstance(iv, int) and not isinstance(iv, bool):
                    fb_clean[idx_k] = iv
            tone = str(fb.get("tone") or "").strip()
            if tone:
                fb_clean["tone"] = tone
            if fb_clean:
                out["feedback"] = fb_clean
    else:
        raw_lanes = val.get("lanes")
        lanes: list[dict[str, Any]] = []
        if isinstance(raw_lanes, list):
            for ln in raw_lanes:
                if not isinstance(ln, dict):
                    continue
                label = str(ln.get("label") or "").strip()
                raw_ln_nodes = ln.get("nodes")
                ln_nodes: list[dict[str, str]] = []
                if isinstance(raw_ln_nodes, list):
                    for nd in raw_ln_nodes:
                        if not isinstance(nd, dict):
                            continue
                        t = str(nd.get("title") or "").strip()
                        s = str(nd.get("sub") or "").strip()
                        if not t and not s:
                            continue
                        rec = {"title": t}
                        if s:
                            rec["sub"] = s
                        tone = str(nd.get("tone") or "").strip()
                        if tone:
                            rec["tone"] = tone
                        ln_nodes.append(rec)
                if not label and not ln_nodes:
                    continue
                lane_rec: dict[str, Any] = {"label": label, "nodes": ln_nodes}
                for opt in ("badge", "tone"):
                    ov = str(ln.get(opt) or "").strip()
                    if ov:
                        lane_rec[opt] = ov
                raw_out = ln.get("outcome")
                if isinstance(raw_out, dict):
                    o_clean: dict[str, str] = {}
                    for ok in ("label", "sub", "tone"):
                        ov = str(raw_out.get(ok) or "").strip()
                        if ov:
                            o_clean[ok] = ov
                    if o_clean:
                        lane_rec["outcome"] = o_clean
                lanes.append(lane_rec)
        if not lanes:
            return None
        out["lanes"] = lanes
    return out


def normalize_glossary_item(item: Any) -> dict[str, Any] | None:
    """Normalize a glossary entry (backward-compatible with {term, full, category, desc})."""
    if not isinstance(item, dict):
        return None
    term = str(item.get("term") or "").strip()
    desc = str(item.get("desc") or "").strip()
    if not term and not desc:
        return None
    out: dict[str, Any] = {
        "term": term,
        "full": str(item.get("full") or "").strip(),
        "category": str(item.get("category") or "").strip(),
        "desc": desc,
    }
    raw_scope = str(item.get("scope") or "").strip().lower()
    if raw_scope in ("project", "general"):
        out["scope"] = raw_scope
    raw_aliases = item.get("aliases")
    if isinstance(raw_aliases, str):
        aliases = [x.strip() for x in raw_aliases.split(",") if x.strip()]
    elif isinstance(raw_aliases, list):
        aliases = [str(x).strip() for x in raw_aliases if isinstance(x, str) and str(x).strip()]
    else:
        aliases = []
    if aliases:
        seen_a: set[str] = set()
        dedup_a: list[str] = []
        for a in aliases:
            ak = a.lower()
            if ak != term.lower() and ak not in seen_a:
                seen_a.add(ak)
                dedup_a.append(a)
        if dedup_a:
            out["aliases"] = dedup_a
    for k in ("short", "example", "pitfall"):
        v = str(item.get(k) or "").strip()
        if v:
            out[k] = v
    raw_rel = item.get("related")
    if isinstance(raw_rel, str):
        rels = [x.strip() for x in raw_rel.split(",") if x.strip()]
    elif isinstance(raw_rel, list):
        rels = [str(x).strip() for x in raw_rel if isinstance(x, str) and str(x).strip()]
    else:
        rels = []
    if rels:
        seen_r: set[str] = set()
        dedup_r: list[str] = []
        for r in rels:
            rk = r.lower()
            if rk != term.lower() and rk not in seen_r:
                seen_r.add(rk)
                dedup_r.append(r)
        if dedup_r:
            out["related"] = dedup_r
    diag = normalize_glossary_diagram(item.get("diagram"))
    if diag is not None:
        out["diagram"] = diag
    return out


def normalize_belief_record(belief: dict[str, Any], default_stamp: str) -> dict[str, Any]:
    """Normalize a Research Belief record while preserving unknown forward-compatible fields."""
    out = copy.deepcopy(belief)
    out["id"] = str(out.get("id") or "").strip()
    out["claim"] = str(out.get("claim") or "").strip()
    try:
        out["status"] = normalize_belief_status(out.get("status"), default="hypothesis")
    except ValueError:
        out["status"] = "hypothesis"

    raw_conf = out.get("confidence")
    if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool):
        out["confidence"] = round(max(0.0, min(1.0, float(raw_conf))), 3)
    else:
        default_conf = {
            "hypothesis": 0.5,
            "supported": 0.8,
            "weakened": 0.4,
            "refuted": 0.1,
            "superseded": 0.2,
        }.get(out["status"], 0.5)
        out["confidence"] = default_conf

    def _clean_ids(val: Any) -> list[str]:
        if not isinstance(val, list):
            return []
        seen: set[str] = set()
        res: list[str] = []
        for item in val:
            if isinstance(item, str):
                s = item.strip()
                if s and s not in seen:
                    seen.add(s)
                    res.append(s)
        return res

    out["branch_ids"] = _clean_ids(out.get("branch_ids"))
    out["supporting_nodes"] = _clean_ids(out.get("supporting_nodes"))
    out["contradicting_nodes"] = _clean_ids(out.get("contradicting_nodes"))
    out["tags"] = _clean_ids(out.get("tags"))

    raw_ev = out.get("evidence_log")
    ev_clean: list[dict[str, Any]] = []
    if isinstance(raw_ev, list):
        for item in raw_ev:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "note").strip().lower()
            if kind not in BELIEF_EVIDENCE_KINDS:
                kind = "note"
            entry: dict[str, Any] = {
                "ts": str(item.get("ts") or default_stamp),
                "kind": kind,
                "note": str(item.get("note") or "").strip(),
            }
            if isinstance(item.get("node_id"), str) and item["node_id"].strip():
                entry["node_id"] = item["node_id"].strip()
            if isinstance(item.get("session_id"), str) and item["session_id"].strip():
                entry["session_id"] = item["session_id"].strip()
            ev_clean.append(entry)
    out["evidence_log"] = ev_clean

    raw_proof = out.get("proof_count")
    support_ev_n = sum(1 for e in ev_clean if e.get("kind") == "support")
    min_proof = max(len(out["supporting_nodes"]), support_ev_n)
    if isinstance(raw_proof, int) and not isinstance(raw_proof, bool) and raw_proof >= 0:
        out["proof_count"] = max(raw_proof, min_proof)
    else:
        out["proof_count"] = min_proof

    sup = out.get("superseded_by")
    out["superseded_by"] = str(sup).strip() if isinstance(sup, str) and sup.strip() else None
    out["created_at"] = str(out.get("created_at") or default_stamp)
    out["updated_at"] = str(out.get("updated_at") or default_stamp)
    return out


def branch_parents(branch: dict[str, Any]) -> list[str]:
    if not isinstance(branch, dict):
        return []
    primary = branch.get("parent_id")
    raw_parents = branch.get("parent_ids")
    parents = raw_parents if isinstance(raw_parents, list) else []
    return list(dict.fromkeys(p.strip() for p in [primary, *parents] if isinstance(p, str) and p.strip()))


def would_create_cycle(
    branches: list[dict[str, Any]], branch_id: str, new_parent_id: str | list[str] | None,
) -> bool:
    by_id = {str(b["id"]): b for b in branches if isinstance(b, dict) and b.get("id")}
    return _parent_chain_reaches(by_id, branch_id, new_parent_id)


def _parent_chain_reaches(
    by_id: dict[str, dict[str, Any]], branch_id: str, new_parents: str | list[str] | None,
) -> bool:
    stack = [new_parents] if isinstance(new_parents, str) else list(new_parents or [])
    visited: set[str] = set()
    while stack:
        cur = stack.pop()
        if cur == branch_id:
            return True
        if cur not in visited and cur in by_id:
            visited.add(cur)
            stack.extend(branch_parents(by_id[cur]))
    return False


def normalize_eval_scope(val: Any) -> str | None:
    if val is None:
        return None
    s = strip_surrogates(val).strip().lower()
    if not s:
        return None
    if s in ("full", "overall", "end_to_end", "e2e", "global", "whole", "complete"):
        return "full"
    if s in ("local", "subset", "slice", "component", "module", "smoke", "micro", "subtask"):
        return "local"
    if s in ("partial", "in_flight", "interim", "truncated"):
        return "partial"
    if s in ("unknown", "unspecified"):
        return "unknown"
    return s[:40]


def normalize_eval_mode(val: Any) -> str | None:
    if val is None:
        return None
    s = strip_surrogates(val).strip().lower()
    if not s:
        return None
    if s in ("real", "actual", "production", "prod", "online", "live", "hardware", "field"):
        return "real"
    if s in ("simulated", "sim", "simulation", "offline", "synthetic", "replay", "mock", "emulator"):
        return "simulated"
    if s in ("unknown", "unspecified"):
        return "unknown"
    return s[:40]


def normalize_finding_item(item: Any) -> str | dict[str, Any] | None:
    """Normalize a single branch finding: accepts either legacy plain string or structured {tag, headline, detail}."""
    if item is None:
        return None
    if isinstance(item, str):
        s = strip_surrogates(item).strip()
        return s if s else None
    if isinstance(item, dict):
        tag = strip_surrogates(item.get("tag")).strip()[:16]
        headline = strip_surrogates(
            item.get("headline") or item.get("title") or item.get("summary")
        ).strip()[:160]
        detail = strip_surrogates(
            item.get("detail") or item.get("body") or item.get("text") or item.get("evidence")
        ).strip()[:600]
        if not headline and not detail:
            return None
        if not headline:
            if not tag:
                return detail
            headline = detail[:80]
            detail = detail[80:].strip() if len(detail) > 80 else ""
        default_tag = "结论" if re.search(r"[\u4e00-\u9fff]", headline + detail) else "Result"
        rec: dict[str, Any] = {
            "tag": tag or default_tag,
            "headline": headline,
        }
        if detail:
            rec["detail"] = detail
        raw_ev_nodes = item.get("evidence_nodes") if item.get("evidence_nodes") is not None else item.get("node_ids")
        if isinstance(raw_ev_nodes, list):
            ev_nodes = [strip_surrogates(x).strip()[:64] for x in raw_ev_nodes if isinstance(x, str) and strip_surrogates(x).strip()]
            if ev_nodes:
                rec["evidence_nodes"] = list(dict.fromkeys(ev_nodes))
        elif isinstance(raw_ev_nodes, str) and raw_ev_nodes.strip():
            rec["evidence_nodes"] = [raw_ev_nodes.strip()[:64]]
        raw_rp = item.get("report_path")
        if isinstance(raw_rp, str) and strip_surrogates(raw_rp).strip():
            try:
                rec["report_path"] = _relative_report_path(strip_surrogates(raw_rp), None)
            except ValueError:
                pass
        return rec
    return None


def normalize_findings_list(val: Any, field_name: str = "findings") -> list[str | dict[str, str]]:
    """Normalize branch findings list (supports mixed str and structured {tag, headline, detail} dicts)."""
    if val is None:
        return []
    if isinstance(val, str):
        return [
            strip_surrogates(ln).strip()
            for ln in val.splitlines()
            if strip_surrogates(ln).strip()
        ]
    if isinstance(val, list):
        out: list[str | dict[str, str]] = []
        for idx, item in enumerate(val):
            if item is None:
                continue
            if not isinstance(item, (str, dict)):
                raise ValueError(f"{field_name}[{idx}] must be a string or structured finding object")
            norm = normalize_finding_item(item)
            if norm is not None:
                out.append(norm)
        return out
    raise ValueError(f"{field_name} must be a list or newline-delimited string")


def finding_to_text(item: Any) -> str:
    """Render a finding (str or structured dict) into concise plain text for search/brief/recall."""
    if isinstance(item, str):
        return strip_surrogates(item).strip()
    if isinstance(item, dict):
        tag = strip_surrogates(item.get("tag")).strip()
        hl = strip_surrogates(item.get("headline") or item.get("title") or item.get("summary")).strip()
        dt = strip_surrogates(item.get("detail") or item.get("body") or item.get("text")).strip()
        has_cjk = bool(re.search(r"[\u4e00-\u9fff]", tag or (hl + dt)))
        if tag:
            prefix = f"【{tag}】" if has_cjk else f"[{tag}] "
        else:
            prefix = ""
        sep = "：" if has_cjk else ": "
        if hl and dt:
            return f"{prefix}{hl}{sep}{dt}"
        return f"{prefix}{hl or dt}"
    return strip_surrogates(item).strip()


def sync_branch_aliases(branch: dict[str, Any]) -> dict[str, Any]:
    """Canonicalize legacy V3 keys (trigger/key_change/key_details) into V4 keys and drop duplicate mirrors."""
    rationale = branch.get("rationale")
    trigger = branch.get("trigger")
    if isinstance(rationale, str) and strip_surrogates(rationale).strip():
        r_val = strip_surrogates(rationale).strip()
    elif isinstance(trigger, str) and strip_surrogates(trigger).strip():
        r_val = strip_surrogates(trigger).strip()
    else:
        r_val = strip_surrogates(rationale or trigger or "").strip()
    branch["rationale"] = r_val
    branch.pop("trigger", None)

    changes = branch.get("changes")
    key_change = branch.get("key_change")
    if isinstance(changes, str) and strip_surrogates(changes).strip():
        c_val = strip_surrogates(changes).strip()
    elif isinstance(key_change, str) and strip_surrogates(key_change).strip():
        c_val = strip_surrogates(key_change).strip()
    else:
        c_val = strip_surrogates(changes or key_change or "").strip()
    branch["changes"] = c_val
    branch.pop("key_change", None)

    raw_findings = branch.get("findings")
    raw_details = branch.get("key_details")
    chosen = raw_findings if isinstance(raw_findings, list) else raw_details
    try:
        f_list = normalize_findings_list(chosen, "findings")
    except ValueError:
        f_list = []
    branch["findings"] = copy.deepcopy(f_list)
    branch.pop("key_details", None)
    return branch


def normalize_highlight_color(val: Any, default: str = "amber") -> str:
    s = str(val or "").strip().lower()
    return s if s in HIGHLIGHT_COLORS else default


def normalize_highlight_record(item: Any, default_stamp: str) -> dict[str, Any] | None:
    """Normalize a reader-style text highlight / annotation entry."""
    if not isinstance(item, dict):
        return None
    quote = strip_surrogates(item.get("quote")).strip()
    if len(quote) < 2:
        return None
    quote = quote[:600]
    raw_id = strip_surrogates(item.get("id")).strip()
    hid = ID_CLEAN_RE.sub("_", raw_id).strip("._-")[:48] if raw_id else f"hl_{uuid.uuid4().hex[:8]}"
    if not hid:
        hid = f"hl_{uuid.uuid4().hex[:8]}"
    tab = strip_surrogates(item.get("tab") or "tree").strip().lower()
    if tab not in HIGHLIGHT_TABS:
        tab = "tree"
    scope_kind = strip_surrogates(item.get("scope_kind") or "tab").strip().lower()
    if scope_kind not in HIGHLIGHT_SCOPE_KINDS:
        scope_kind = "tab"
    scope_id = strip_surrogates(item.get("scope_id")).strip()[:120]
    prefix = strip_surrogates(item.get("prefix"))[-64:]
    suffix = strip_surrogates(item.get("suffix"))[:64]
    color = normalize_highlight_color(item.get("color"), default="amber")
    note = strip_surrogates(item.get("note")).strip()[:500]
    author = strip_surrogates(item.get("author") or "user").strip()[:48] or "user"
    created_at = strip_surrogates(item.get("created_at") or default_stamp).strip() or default_stamp
    return {
        "id": hid,
        "tab": tab,
        "scope_kind": scope_kind,
        "scope_id": scope_id,
        "quote": quote,
        "prefix": prefix,
        "suffix": suffix,
        "color": color,
        "note": note,
        "author": author,
        "created_at": created_at,
    }


def normalize_ablation_spec(raw: Any) -> dict[str, Any] | None:
    """Keep display metadata and node references only. Scores belong to the nodes."""
    if not isinstance(raw, dict) or not raw:
        return None

    def text(value: Any) -> str:
        return strip_surrogates(value).strip() if isinstance(value, str) else ""

    def clean_values(value: Any) -> Any:
        if isinstance(value, dict):
            return {strip_surrogates(k): clean_values(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean_values(v) for v in value]
        return strip_surrogates(value) if isinstance(value, str) else value

    out: dict[str, Any] = {}
    if control := text(raw.get("control_id")):
        out["control_id"] = control[:128]
    max_rows = raw.get("card_max_rows")
    if isinstance(max_rows, int) and not isinstance(max_rows, bool):
        out["card_max_rows"] = max(2, min(6, max_rows))
    if title := text(raw.get("waterfall_title")):
        out["waterfall_title"] = title[:120]
    if isinstance(raw.get("locked"), list):
        locked = [s for item in raw["locked"] if (s := text(item))]
        if locked:
            out["locked"] = locked[:12]

    for field, required in (("factors", ("key",)), ("rows", ("node_id",)),
                            ("missing_cells", ("label",)), ("waterfall", ("from", "to"))):
        if not isinstance(raw.get(field), list):
            continue
        for item in raw[field]:
            if not isinstance(item, dict):
                continue
            entry: dict[str, Any] = {k: text(item.get(k)) for k in required}
            if not all(entry.values()):
                continue
            if field == "factors":
                entry["label"] = text(item.get("label")) or entry["key"]
            elif field == "missing_cells":
                if reason := text(item.get("reason")):
                    entry["reason"] = reason
            else:
                for k in ("label", "note"):
                    if value := text(item.get(k)):
                        entry[k] = value
            if field == "rows":
                if isinstance(item.get("is_control"), bool):
                    entry["is_control"] = item["is_control"]
                if stat := text(item.get("stat")):
                    entry["stat"] = stat[:120]
            if field in ("rows", "missing_cells") and isinstance(item.get("values"), dict):
                entry["values"] = clean_values(item["values"])
            out.setdefault(field, []).append(entry)
            if field == "missing_cells" and len(out[field]) >= 12:
                break
    return out or None


def _normalize_branch_record(branch: dict[str, Any], default_stamp: str) -> dict[str, Any]:
    out = copy.deepcopy(branch)
    _load_reports(out)
    out.setdefault("id", "")
    parents = out["parent_ids"] = branch_parents(out)
    out["parent_id"] = parents[0] if parents else None
    out["branch_rev"] = int(out.get("branch_rev") or 1)
    out["title"] = str(out.get("title") or out.get("id") or "Untitled").strip()
    out["subtitle"] = str(out.get("subtitle") or "").strip()

    raw_status = out.get("status")
    try:
        out["status"] = normalize_branch_status(raw_status, default="planned")
    except ValueError:
        out["status"] = "planned"

    prio = str(out.get("priority") or "normal").strip()
    out["priority"] = prio if prio in BRANCH_PRIORITY_VALUES else "normal"

    vk = str(out.get("view_kind") or "summary").strip()
    out["view_kind"] = vk if vk in VIEW_KINDS else "summary"
    if "ablation" in out:
        spec = normalize_ablation_spec(out.pop("ablation"))
        if spec:
            out["ablation"] = spec

    sync_branch_aliases(out)
    out["decision_gate"] = strip_surrogates(out.get("decision_gate") or "").strip()

    if "purpose" in out:
        pv = strip_surrogates(out.get("purpose")).strip()[:260]
        if pv:
            out["purpose"] = pv
        else:
            out.pop("purpose", None)
    if "takeaway" in out:
        tv = strip_surrogates(out.get("takeaway")).strip()[:320]
        if tv:
            out["takeaway"] = tv
        else:
            out.pop("takeaway", None)
    for opt_txt_key, max_len in (
        ("hypothesis", 400),
        ("prior_bottleneck", 400),
        ("decision", 320),
        ("stop_reason", 320),
        ("withdrawal_reason", 320),
        ("repro_entrypoint", 500),
        ("continue_criteria", 320),
        ("stop_criteria", 320),
        ("confirmed_at", 64),
    ):
        if opt_txt_key in out:
            tv = strip_surrogates(out.get(opt_txt_key)).strip()[:max_len]
            if tv:
                out[opt_txt_key] = tv
            else:
                out.pop(opt_txt_key, None)
    for opt_list_key in ("limitations", "required_materials"):
        if opt_list_key in out:
            raw_lv = out.get(opt_list_key)
            if isinstance(raw_lv, list):
                lv = [strip_surrogates(x).strip()[:300] for x in raw_lv if isinstance(x, str) and strip_surrogates(x).strip()]
            elif isinstance(raw_lv, str):
                lv = [strip_surrogates(ln).strip()[:300] for ln in raw_lv.splitlines() if strip_surrogates(ln).strip()]
            else:
                lv = []
            if lv:
                out[opt_list_key] = lv
            else:
                out.pop(opt_list_key, None)
    if "execution_notes" in out:
        raw_en = out.get("execution_notes")
        if isinstance(raw_en, list):
            en_list = [strip_surrogates(x).strip() for x in raw_en if isinstance(x, str) and strip_surrogates(x).strip()]
        elif isinstance(raw_en, str):
            en_list = [strip_surrogates(ln).strip() for ln in raw_en.splitlines() if strip_surrogates(ln).strip()]
        else:
            en_list = []
        if en_list:
            out["execution_notes"] = en_list
        else:
            out.pop("execution_notes", None)

    nids = out.get("node_ids")
    out["node_ids"] = [str(x).strip() for x in nids if isinstance(x, str) and str(x).strip()] if isinstance(nids, list) else []

    hl = out.get("highlight_node_id")
    out["highlight_node_id"] = str(hl).strip() if isinstance(hl, str) and hl.strip() else None
    out["highlight_note"] = strip_surrogates(out.get("highlight_note")).strip()
    if "highlighted" in out or "highlight_color" in out:
        out["highlighted"] = bool(out.get("highlighted"))
        if out.get("highlight_color") is not None or out["highlighted"]:
            out["highlight_color"] = normalize_highlight_color(out.get("highlight_color"), default="amber")

    if "matrix" not in out or (out["matrix"] is not None and not isinstance(out["matrix"], dict)):
        out["matrix"] = None

    if "comparison_table" in out and out["comparison_table"] is not None and not isinstance(out["comparison_table"], dict):
        out["comparison_table"] = None
    if "extra_tables" in out:
        raw_et = out["extra_tables"]
        out["extra_tables"] = [t for t in raw_et if isinstance(t, dict)] if isinstance(raw_et, list) else []
    if "protocol" in out and out["protocol"] is not None and not isinstance(out["protocol"], dict):
        out["protocol"] = None
    if "period" in out:
        p = out.get("period")
        out["period"] = str(p).strip() if isinstance(p, str) and p.strip() else ""
    if "dynamics" in out:
        raw_dyn = out["dynamics"]
        if isinstance(raw_dyn, list):
            out["dynamics"] = [d for d in raw_dyn if isinstance(d, dict)]
        elif isinstance(raw_dyn, dict):
            out["dynamics"] = [raw_dyn]
        else:
            out["dynamics"] = []
    if "case_studies" in out:
        raw_cs = out["case_studies"]
        out["case_studies"] = [c for c in raw_cs if isinstance(c, dict)] if isinstance(raw_cs, list) else []

    if "axes" in out or "intervention_axis" in out:
        raw_axes = out.get("axes") if out.get("axes") is not None else out.get("intervention_axis")
        out["axes"] = normalize_axes(raw_axes)
        out.pop("intervention_axis", None)
    if "step_plan" in out:
        out["step_plan"] = normalize_step_plan(out.get("step_plan"))
    if "preflight" in out:
        out["preflight"] = normalize_preflight(out.get("preflight"))
    if "hygiene_status" in out:
        hs = normalize_hygiene_status(out.get("hygiene_status"))
        if hs:
            out["hygiene_status"] = hs
        else:
            out.pop("hygiene_status", None)

    owner = out.get("owner_session_id")
    out["owner_session_id"] = str(owner).strip() if isinstance(owner, str) and owner.strip() else None
    out["created_at"] = str(out.get("created_at") or default_stamp)
    out["updated_at"] = str(out.get("updated_at") or default_stamp)
    return out


COMPARISON_FIELDS = ("cohort", "control_id", "eval_scope", "eval_mode", "environment",
                     "eval_method", "budget", "sample_size", "denominator_label", "metric_kind")


def comparison_metadata(source: dict[str, Any]) -> dict[str, Any]:
    """Select the evaluation conditions that may accompany imported measurements."""
    out = {k: copy.deepcopy(source[k]) for k in COMPARISON_FIELDS if source.get(k) is not None}
    _normalize_comparison_fields(out)
    out.pop("environment", None)
    return out


def _normalize_comparison_fields(out: dict[str, Any]) -> None:
    if "cohort" in out:
        c = out.get("cohort")
        out["cohort"] = str(c).strip() if isinstance(c, str) and c.strip() else None
    if "control_id" in out:
        cid = out.get("control_id")
        out["control_id"] = str(cid).strip() if isinstance(cid, str) and cid.strip() else None
    if "eval_scope" in out:
        es = normalize_eval_scope(out.get("eval_scope"))
        if es:
            out["eval_scope"] = es
        else:
            out.pop("eval_scope", None)
    if "eval_mode" in out or "environment" in out:
        em = normalize_eval_mode(out.get("eval_mode") if out.get("eval_mode") is not None else out.get("environment"))
        if em:
            out["eval_mode"] = em
        else:
            out.pop("eval_mode", None)
    if "sample_size" in out:
        ss = out.get("sample_size")
        if isinstance(ss, (int, float)) and not isinstance(ss, bool) and ss >= 0:
            out["sample_size"] = int(ss) if float(ss).is_integer() else float(ss)
        else:
            out.pop("sample_size", None)
    if "budget" in out:
        bv = out.get("budget")
        if isinstance(bv, dict):
            out["budget"] = {strip_surrogates(k).strip()[:64]: bv[k] for k in bv if str(k).strip()}
            if not out["budget"]:
                out.pop("budget", None)
        elif isinstance(bv, (int, float)) and not isinstance(bv, bool):
            out["budget"] = str(bv)
        elif isinstance(bv, str) and strip_surrogates(bv).strip():
            out["budget"] = strip_surrogates(bv).strip()[:200]
        else:
            out.pop("budget", None)
    for opt_nk, max_len in (
        ("eval_method", 260),
        ("denominator_label", 120),
        ("withdrawal_reason", 320),
        ("stop_reason", 320),
        ("confirmed_at", 64),
        ("metric_kind", 80),
    ):
        if opt_nk in out:
            nv = strip_surrogates(out.get(opt_nk)).strip()[:max_len]
            if nv:
                out[opt_nk] = nv
            else:
                out.pop(opt_nk, None)


def _normalize_node_record(node: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(node)
    _load_reports(out)
    out["tier"] = normalize_node_tier(out.get("tier"))
    for field in ("dataset_path", "item_results_path"):
        if out.get(field) is not None:
            repo_data_parts(out[field])
        out.setdefault(field, None)
    if out.get("git_diff_status") not in (None, *GIT_DIFF_STATUSES):
        raise ValueError("Invalid git_diff_status")
    for field in ("git_diff_hash", "git_diff_status", "params_hash", "dataset_hash", "item_results_hash", "fact_snapshot"):
        out.setdefault(field, None)
    out.setdefault("fact_sealed", False)
    out.setdefault("fact_mutated", False)
    out.setdefault("fact_mutation_count", 0)
    out.setdefault("parents", [])
    if not isinstance(out["parents"], list):
        out["parents"] = []
    out.setdefault("caveats", [])
    if not isinstance(out["caveats"], list):
        out["caveats"] = []
    out.setdefault("metrics", {})
    if not isinstance(out["metrics"], dict):
        out["metrics"] = {}
    out.setdefault("remote", {})
    if not isinstance(out["remote"], dict):
        out["remote"] = {}
    if not isinstance(out.get("retries"), int):
        out["retries"] = 0
    if out.get("is_graveyard"):
        out["status"] = "invalidated"
    _normalize_comparison_fields(out)
    if "stats" in out and out["stats"] is not None and not isinstance(out["stats"], dict):
        out["stats"] = None
    if "breakdowns" in out:
        raw_bd = out["breakdowns"]
        out["breakdowns"] = [b for b in raw_bd if isinstance(b, dict)] if isinstance(raw_bd, list) else []
    if "hyperparams" in out and out["hyperparams"] is not None and not isinstance(out["hyperparams"], dict):
        out["hyperparams"] = None
    if "params" in out:
        if isinstance(out["params"], dict):
            if out.get("hyperparams") is None:
                out["hyperparams"] = copy.deepcopy(out["params"])
        else:
            out.pop("params", None)
    if "git_commit" in out:
        gc = strip_surrogates(out.get("git_commit")).strip()[:64]
        if gc:
            out["git_commit"] = gc
        else:
            out.pop("git_commit", None)
    if "git_dirty" in out:
        if out["git_dirty"] is None:
            out.pop("git_dirty", None)
        else:
            out["git_dirty"] = bool(out["git_dirty"])
    if "command" in out:
        cmd = strip_surrogates(out.get("command")).strip()[:500]
        if cmd:
            out["command"] = cmd
        else:
            out.pop("command", None)
    if "external_url" in out:
        eu = strip_surrogates(out.get("external_url")).strip()[:500]
        if eu and (eu.startswith("http://") or eu.startswith("https://")):
            out["external_url"] = eu
        else:
            out.pop("external_url", None)
    if "seed" in out:
        sv = out.get("seed")
        if sv is None or sv == "":
            out.pop("seed", None)
        elif isinstance(sv, bool):
            out.pop("seed", None)
        elif isinstance(sv, (int, float)):
            out["seed"] = int(sv) if float(sv).is_integer() else sv
        else:
            ss = strip_surrogates(sv).strip()[:40]
            if ss:
                out["seed"] = ss
            else:
                out.pop("seed", None)
    if "group" in out:
        grp = strip_surrogates(out.get("group")).strip()[:80]
        if grp:
            out["group"] = grp
        else:
            out.pop("group", None)
    if "timestamp" in out:
        ts = strip_surrogates(out.get("timestamp")).strip()[:64]
        if ts:
            out["timestamp"] = ts
        else:
            out.pop("timestamp", None)
    if "failure_modes" in out:
        raw_fm = out["failure_modes"]
        out["failure_modes"] = [x for x in raw_fm if isinstance(x, (str, dict))] if isinstance(raw_fm, list) else []
    if "artifacts" in out:
        raw_art = out["artifacts"]
        out["artifacts"] = [x for x in raw_art if isinstance(x, (str, dict))] if isinstance(raw_art, list) else []
    if "signal" in out:
        out["signal"] = normalize_signal(out.get("signal"))
    if "highlighted" in out or "highlight_color" in out or "highlight_note" in out:
        out["highlighted"] = bool(out.get("highlighted"))
        if out.get("highlight_color") is not None or out["highlighted"]:
            out["highlight_color"] = normalize_highlight_color(out.get("highlight_color"), default="amber")
        if "highlight_note" in out:
            out["highlight_note"] = strip_surrogates(out.get("highlight_note")).strip()[:240]
    return out


def normalize_state(
    raw: dict[str, Any],
    default_project: str = "project",
    default_title: str = "Experiment Cockpit",
) -> dict[str, Any]:
    """Normalize legacy and current state. SCHEMA_VERSION = 2 is the on-disk
    format number, independent of the historical V3/V4 product names.
    """
    if not isinstance(raw, dict):
        raise ValueError("state.json root must be a JSON object")

    state = copy.deepcopy(raw)
    stamp = str(state.get("updated_at") or now_iso())

    state["schema_version"] = SCHEMA_VERSION
    raw_rev = state.get("rev")
    state["rev"] = raw_rev if isinstance(raw_rev, int) and not isinstance(raw_rev, bool) and raw_rev >= 1 else 1
    state["project"] = str(state.get("project") or default_project).strip() or default_project
    state["title"] = str(state.get("title") or default_title).strip() or default_title
    state["updated_at"] = stamp

    north_star = state.get("north_star")
    if not isinstance(north_star, dict):
        north_star = {}
    story = state.get("story")
    if isinstance(story, dict):
        if story.get("hero_question") and not north_star.get("p0_question"):
            north_star["p0_question"] = story["hero_question"]
        if story.get("hero_sub") and not north_star.get("hero_sub"):
            north_star["hero_sub"] = story["hero_sub"]
        if story.get("active_node_id") and not north_star.get("active_node_id"):
            north_star["active_node_id"] = story["active_node_id"]
        if story.get("queued_hint") and not north_star.get("queued_hint"):
            north_star["queued_hint"] = story["queued_hint"]
    north_star.setdefault("p0_question", "")
    north_star.setdefault("hero_sub", "")
    north_star.setdefault("latest_pivot", "")
    north_star.setdefault("falsification", "")
    north_star.setdefault("baseline_id", "")
    north_star.setdefault("active_node_id", "")
    north_star.setdefault("queued_hint", "")
    north_star.setdefault("metric_label", "")
    state["north_star"] = north_star

    stages = state.get("stages")
    state["stages"] = stages if isinstance(stages, list) else []

    state.setdefault("branch_rev_high_water", {})
    state["directives"] = [normalize_directive_record(d, stamp) for d in state.get("directives") or []]
    raw_branches = state.get("branches")
    if isinstance(raw_branches, list):
        state["branches"] = [
            _normalize_branch_record(b, stamp)
            for b in raw_branches
            if isinstance(b, dict)
        ]
    else:
        state["branches"] = []

    raw_nodes = state.get("nodes")
    if isinstance(raw_nodes, list):
        state["nodes"] = [
            _normalize_node_record(n)
            for n in raw_nodes
            if isinstance(n, dict)
        ]
    else:
        state["nodes"] = []

    raw_sessions = state.get("sessions")
    state["sessions"] = raw_sessions if isinstance(raw_sessions, list) else []

    raw_beliefs = state.get("beliefs")
    if isinstance(raw_beliefs, list):
        state["beliefs"] = [
            normalize_belief_record(b, stamp)
            for b in raw_beliefs
            if isinstance(b, dict) and str(b.get("claim") or "").strip()
        ]
    else:
        state["beliefs"] = []

    raw_ignored = state.get("ignored_ghosts")
    state["ignored_ghosts"] = [
        str(x).strip() for x in raw_ignored if isinstance(x, str) and str(x).strip()
    ] if isinstance(raw_ignored, list) else []

    raw_matrices = state.get("comparison_matrices")
    if isinstance(raw_matrices, list):
        state["comparison_matrices"] = [m for m in raw_matrices if isinstance(m, dict)]
    elif "comparison_matrices" in state:
        state["comparison_matrices"] = []

    if isinstance(state.get("overview"), dict):
        _load_reports(state["overview"])
    if "overview" in state and state["overview"] is not None and not isinstance(state["overview"], dict):
        state["overview"] = None
    elif isinstance(state.get("overview"), dict) and "charter" in state["overview"]:
        norm_ch = normalize_charter(state["overview"].get("charter"))
        if norm_ch is not None:
            state["overview"]["charter"] = norm_ch
        else:
            state["overview"].pop("charter", None)
    if "glossary" in state:
        raw_gl = state.get("glossary")
        if isinstance(raw_gl, list):
            clean_gl: list[dict[str, Any]] = []
            for g in raw_gl:
                ng = normalize_glossary_item(g)
                if ng is not None:
                    clean_gl.append(ng)
            state["glossary"] = clean_gl
        else:
            state["glossary"] = []
    if "cluster_snapshot" in state and state["cluster_snapshot"] is not None and not isinstance(state["cluster_snapshot"], dict):
        state["cluster_snapshot"] = None
    if "methodology_warnings" in state:
        raw_mw = state.get("methodology_warnings")
        state["methodology_warnings"] = [w for w in raw_mw if isinstance(w, (str, dict))] if isinstance(raw_mw, list) else []
    if "comparison_guide" in state and state["comparison_guide"] is not None and not isinstance(state["comparison_guide"], dict):
        state["comparison_guide"] = None
    if "exploration_axes" in state:
        state["exploration_axes"] = normalize_exploration_axes(state.get("exploration_axes"))

    raw_hls = state.get("highlights")
    if isinstance(raw_hls, list):
        clean_hls: list[dict[str, Any]] = []
        seen_hl: set[str] = set()
        for h in raw_hls:
            nh = normalize_highlight_record(h, stamp)
            if nh is not None and nh["id"] not in seen_hl:
                seen_hl.add(nh["id"])
                clean_hls.append(nh)
        state["highlights"] = clean_hls
    else:
        state["highlights"] = []

    return state


def prepare_state_for_disk(state: dict[str, Any]) -> dict[str, Any]:
    """Return a clean canonical copy for state.json persistence.

    - Resets ephemeral runtime lists (`sessions`, `ignored_ghosts`) to empty `[]` on disk
      (live entries are persisted in gitignored `runtime.json` so heartbeats never dirty `state.json`,
      while keeping `list` keys intact for v0.1/v0.2 backward compatibility).
    - Strips redundant V3 write aliases (`story`, branch `trigger`/`key_change`/`key_details`)
      while read-side `migrate_v3_to_v4()` keeps 100% backward compatibility with older files.
    """
    out = copy.deepcopy(state)
    out["sessions"] = []
    out["ignored_ghosts"] = []
    if not out.get("branch_rev_high_water"):
        out.pop("branch_rev_high_water", None)
    out.pop("story", None)
    for b in out.get("branches") or []:
        if not isinstance(b, dict):
            continue
        b.pop("trigger", None)
        b.pop("key_change", None)
        b.pop("key_details", None)
    return out


# Historical public entry point.
migrate_v3_to_v4 = normalize_state
