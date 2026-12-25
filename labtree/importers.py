"""Zero-dependency batch importers for LabTree (CSV, TSV, JSONL/NDJSON, summary.json glob, Hydra multirun)."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .schema import COMPARISON_FIELDS, comparison_metadata
from .store import CockpitStore, ValidationError

_ID_CANDIDATES = ("id", "run_id", "node_id", "exp_id", "name", "run")
_STATUS_CANDIDATES = ("status", "state")
_SEED_CANDIDATES = ("seed", "random_seed")
_GROUP_CANDIDATES = ("group", "exp_group", "sweep_group", "variant", "arm")
_URL_CANDIDATES = ("external_url", "url", "wandb_url", "mlflow_url", "run_url")
_BRANCH_CANDIDATES = ("branch_id", "branch")
_NOTES_CANDIDATES = ("notes", "note", "comment", "summary")
_TITLE_CANDIDATES = ("title", "plain_name", "label")
_COMMIT_CANDIDATES = ("git_commit", "commit", "sha")
_COMMAND_CANDIDATES = ("command", "cmd")
_PARAM_PREFIXES = ("param.", "params.", "hp.", "hparam.", "cfg.", "config.")
_METRIC_PREFIXES = ("metric.", "metrics.", "eval.", "val_", "test_", "train_")
_RUN_FIELDS = frozenset((*COMPARISON_FIELDS, "is_baseline", "config_diff", "params", "hyperparams"))
_RESERVED_META = frozenset(
    _ID_CANDIDATES
    + _STATUS_CANDIDATES
    + _SEED_CANDIDATES
    + _GROUP_CANDIDATES
    + _URL_CANDIDATES
    + _BRANCH_CANDIDATES
    + _NOTES_CANDIDATES
    + _TITLE_CANDIDATES
    + _COMMIT_CANDIDATES
    + _COMMAND_CANDIDATES
    + ("timestamp", "created_at", "updated_at", "stage", "parents", "caveats")
) | _RUN_FIELDS


def _coerce_scalar(raw: Any) -> Any:
    if raw is None or isinstance(raw, (int, float, bool)):
        return raw
    s = str(raw).strip()
    if s == "" or s.lower() in ("null", "none", "nan", "~"):
        return None
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    try:
        if re.fullmatch(r"[+-]?\d+", s):
            return int(s)
        return float(s)
    except ValueError:
        return s


def _decode_object(value: Any) -> Any:
    """Allow JSON objects in CSV cells, keeping plain text budgets intact."""
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def _run_fields(row: dict[str, Any], *, mapped: set[str] | None = None) -> dict[str, Any]:
    """Read declared comparison inputs separately from automatically detected metrics."""
    raw = {
        k.lower(): v for k, v in row.items()
        if k.lower() in _RUN_FIELDS and not (mapped and k in mapped)
        and v is not None and not (isinstance(v, str) and not v.strip())
    }
    if "sample_size" in raw:
        raw["sample_size"] = _coerce_scalar(raw["sample_size"])
    if "budget" in raw:
        raw["budget"] = _decode_object(raw["budget"])
    out = comparison_metadata(raw)
    if isinstance(raw.get("config_diff"), str):
        out["config_diff"] = raw["config_diff"].strip()
    baseline = _coerce_scalar(raw.get("is_baseline"))
    if isinstance(baseline, (bool, int)) and baseline in (0, 1):
        out["is_baseline"] = bool(baseline)
    for alias in ("hyperparams", "params"):
        params = _decode_object(raw.get(alias))
        if isinstance(params, dict):
            out.setdefault("params", {}).update({
                str(k): v if isinstance(v, (dict, list)) else _coerce_scalar(v)
                for k, v in params.items() if v is not None
            })
    return out


def parse_simple_yaml(text: str) -> Any:
    """Minimal zero-dependency YAML parser for Hydra config.yaml & overrides.yaml."""
    lines = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, stripped))
    if not lines:
        return {}

    # Pure YAML list (e.g., Hydra overrides.yaml)
    if all(s.startswith("- ") for _, s in lines):
        return [_coerce_scalar(s[2:].strip()) for _, s in lines]

    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for indent, content in lines:
        if content.startswith("- "):
            # Skip inline list elements in nested dicts safely
            continue
        if ":" not in content:
            continue
        key, val_str = content.split(":", 1)
        key = key.strip().strip("\"'")
        val_str = val_str.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        cur = stack[-1][1]
        if val_str == "":
            child: dict[str, Any] = {}
            cur[key] = child
            stack.append((indent, child))
        else:
            # Strip trailing inline comment when outside quotes
            if " #" in val_str and not (val_str.startswith('"') or val_str.startswith("'")):
                val_str = val_str.split(" #", 1)[0].strip()
            cur[key] = _coerce_scalar(val_str)
    return root


def _flatten_dict(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        full = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            out.update(_flatten_dict(v, full))
        elif not isinstance(v, list):
            out[full] = v
    return out


def _pick_col(headers: list[str], explicit: str | None, candidates: tuple[str, ...]) -> str | None:
    if explicit:
        return explicit if explicit in headers else None
    low_map = {h.lower(): h for h in headers}
    for c in candidates:
        if c in low_map:
            return low_map[c]
    return None


def _row_to_run_record(
    row: dict[str, Any],
    *,
    row_idx: int,
    default_prefix: str,
    id_col: str | None = None,
    metric_cols: list[str] | None = None,
    param_cols: list[str] | None = None,
    seed_col: str | None = None,
    group_col: str | None = None,
    url_col: str | None = None,
    status_col: str | None = None,
    default_branch: str | None = None,
) -> dict[str, Any]:
    headers = list(row.keys())
    c_id = _pick_col(headers, id_col, _ID_CANDIDATES)
    c_status = _pick_col(headers, status_col, _STATUS_CANDIDATES)
    c_seed = _pick_col(headers, seed_col, _SEED_CANDIDATES)
    c_group = _pick_col(headers, group_col, _GROUP_CANDIDATES)
    c_url = _pick_col(headers, url_col, _URL_CANDIDATES)
    c_branch = _pick_col(headers, None, _BRANCH_CANDIDATES)
    c_notes = _pick_col(headers, None, _NOTES_CANDIDATES)
    c_title = _pick_col(headers, None, _TITLE_CANDIDATES)
    c_commit = _pick_col(headers, None, _COMMIT_CANDIDATES)
    c_cmd = _pick_col(headers, None, _COMMAND_CANDIDATES)

    used_meta = {c for c in (c_id, c_status, c_seed, c_group, c_url, c_branch, c_notes, c_title, c_commit, c_cmd) if c}

    rid = str(row.get(c_id) or "").strip() if c_id else ""
    if not rid:
        rid = f"{default_prefix}_{row_idx:03d}"

    metrics: dict[str, Any] = {}
    if isinstance(row.get("metrics"), dict):
        for mk, mv in row["metrics"].items():
            val = _coerce_scalar(mv)
            if val is not None:
                metrics[str(mk)] = val
    explicit_m = set(metric_cols or [])
    explicit_p = set(param_cols or [])
    mapped = (used_meta | explicit_m | explicit_p) - {"params", "hyperparams"}
    fields = _run_fields(row, mapped=mapped)
    params = fields.pop("params", {})

    for k, raw_v in row.items():
        if k in used_meta or k in ("metrics", "params", "hyperparams"):
            continue
        if k.lower() in _RESERVED_META and k not in explicit_m and k not in explicit_p:
            continue
        val = _coerce_scalar(raw_v)
        if val is None:
            continue
        low_k = k.lower()
        if explicit_m or explicit_p:
            if k in explicit_m:
                metrics[k] = val
            elif k in explicit_p:
                params[k] = val
            continue
        if any(low_k.startswith(pref) for pref in _PARAM_PREFIXES):
            clean_k = k.split(".", 1)[1] if "." in k else k
            params[clean_k] = val
        elif any(low_k.startswith(pref) for pref in _METRIC_PREFIXES):
            clean_k = k.split(".", 1)[1] if low_k.startswith(("metric.", "metrics.")) else k
            metrics[clean_k] = val
        elif isinstance(val, (int, float)) and not isinstance(val, bool):
            metrics[k] = val
        else:
            params[k] = val

    rec: dict[str, Any] = {
        **fields,
        "id": rid,
        "status": str(row.get(c_status) or "completed").strip() if c_status else "completed",
        "metrics": metrics,
        "params": params,
    }
    for key in ("timestamp", "stage", "parents", "caveats"):
        col = _pick_col(headers, None, (key,))
        if not col or row[col] in (None, ""):
            continue
        value = row[col]
        if key in ("parents", "caveats"):
            if isinstance(value, str):
                value = re.split(r"[,;]" if key == "parents" else r"[;\r\n]", value)
            if isinstance(value, list):
                rec[key] = [str(v).strip() for v in value if str(v).strip()]
        else:
            rec[key] = str(value).strip()
    if c_title and row.get(c_title):
        rec["title"] = str(row[c_title]).strip()
        rec["plain_name"] = str(row[c_title]).strip()
    if c_seed and row.get(c_seed) not in (None, ""):
        rec["seed"] = _coerce_scalar(row[c_seed])
    if c_group and row.get(c_group) not in (None, ""):
        rec["group"] = str(row[c_group]).strip()
    if c_url and row.get(c_url) not in (None, ""):
        u = str(row[c_url]).strip()
        if u.startswith(("http://", "https://")):
            rec["external_url"] = u
    if c_notes and row.get(c_notes) not in (None, ""):
        rec["notes"] = str(row[c_notes]).strip()
    if c_commit and row.get(c_commit) not in (None, ""):
        rec["git_commit"] = str(row[c_commit]).strip()
    if c_cmd and row.get(c_cmd) not in (None, ""):
        rec["command"] = str(row[c_cmd]).strip()
    bid = (str(row.get(c_branch) or "").strip() if c_branch else "") or (default_branch or "")
    if bid:
        rec["branch_id"] = bid
    return rec


def _parse_csv(path: Path, **opts: Any) -> list[dict[str, Any]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        for idx, row in enumerate(reader, start=1):
            if not row or all(v is None or str(v).strip() == "" for v in row.values()):
                continue
            records.append(_row_to_run_record(row, row_idx=idx, default_prefix=path.stem, **opts))
    return records


def _parse_jsonl(path: Path, **opts: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for idx, raw in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        obj = json.loads(line)
        if not isinstance(obj, dict):
            continue
        records.append(_row_to_run_record(obj, row_idx=idx, default_prefix=path.stem, **opts))
    return records


def _parse_hydra_dir(root: Path, hydra_dirs: list[Path], *, default_branch: str | None = None) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for idx, run_dir in enumerate(hydra_dirs, start=1):
        hydra_meta = run_dir / ".hydra"
        params: dict[str, Any] = {}
        cfg_file = hydra_meta / "config.yaml"
        if cfg_file.is_file():
            parsed_cfg = parse_simple_yaml(cfg_file.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(parsed_cfg, dict):
                params.update(_flatten_dict(parsed_cfg))
        ov_file = hydra_meta / "overrides.yaml"
        overrides: list[str] = []
        if ov_file.is_file():
            parsed_ov = parse_simple_yaml(ov_file.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(parsed_ov, list):
                for item in parsed_ov:
                    s = str(item).strip()
                    if s:
                        overrides.append(s)
                        if "=" in s:
                            ok, ov = s.split("=", 1)
                            params[ok.lstrip("+~").strip()] = _coerce_scalar(ov.strip())

        metrics: dict[str, Any] = {}
        fields: dict[str, Any] = {}
        for mname in ("metrics.json", "summary.json", "results.json", "eval_summary.json"):
            mf = run_dir / mname
            if mf.is_file():
                try:
                    mobj = json.loads(mf.read_text(encoding="utf-8", errors="ignore"))
                    if isinstance(mobj, dict):
                        fields = _run_fields(mobj)
                        params = {**fields.pop("params", {}), **params}
                        src_m = mobj.get("metrics") if isinstance(mobj.get("metrics"), dict) else mobj
                        for mk, mv in src_m.items():
                            if src_m is mobj and mk.lower() in _RUN_FIELDS:
                                continue
                            if isinstance(mv, (int, float)) and not isinstance(mv, bool):
                                metrics[str(mk)] = mv
                except (OSError, json.JSONDecodeError):
                    pass
                break

        rel_id = str(run_dir.relative_to(root)).replace("/", "_").strip("._-") or f"hydra_{idx:03d}"
        rec: dict[str, Any] = {
            **fields,
            "id": f"hydra_{rel_id}" if rel_id.isdigit() else rel_id,
            "title": " ".join(overrides[:3]) if overrides else rel_id,
            "plain_name": " ".join(overrides[:2])[:48] if overrides else rel_id,
            "status": "completed",
            "metrics": metrics,
            "params": params,
            "notes": f"Hydra overrides: {', '.join(overrides)}" if overrides else "",
        }
        if "seed" in params:
            rec["seed"] = params["seed"]
        if default_branch:
            rec["branch_id"] = default_branch
        records.append(rec)
    return records


def _parse_json_glob(
    root: Path, glob_pattern: str, *, errors: list[str], **opts: Any,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    literal = root / glob_pattern
    files = [literal] if literal.is_file() else sorted(p for p in root.glob(glob_pattern) if p.is_file())
    for idx, fpath in enumerate(files, start=1):
        try:
            obj = json.loads(fpath.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{fpath}: {exc}")
            continue
        if isinstance(obj, list):
            prefix = "_".join(fpath.relative_to(root).with_suffix("").parts)
            if prefix in ("summary", "metrics", "results"):
                prefix = f"{fpath.parent.name}_{prefix}"
            if len(prefix) > 52 or re.search(r"[^a-zA-Z0-9_.-]", prefix):
                # Keep a distinct suffix after the store sanitizes and truncates run IDs.
                digest = hashlib.sha256(prefix.encode()).hexdigest()[:10]
                prefix = f"{prefix[:40]}_{digest}"
            for sub_idx, item in enumerate(obj, start=1):
                if isinstance(item, dict):
                    records.append(_row_to_run_record(item, row_idx=sub_idx, default_prefix=prefix, **opts))
        elif isinstance(obj, dict):
            row = dict(obj)
            if not any(k in row for k in _ID_CANDIDATES):
                row["id"] = fpath.parent.name if fpath.stem in ("summary", "metrics", "results") else fpath.stem
            records.append(_row_to_run_record(row, row_idx=idx, default_prefix=fpath.parent.name or "run", **opts))
    return records


def import_runs(
    store: CockpitStore,
    source: str | Path,
    *,
    branch_id: str | None = None,
    id_col: str | None = None,
    metric_cols: list[str] | None = None,
    param_cols: list[str] | None = None,
    seed_col: str | None = None,
    group_col: str | None = None,
    url_col: str | None = None,
    status_col: str | None = None,
    glob_pattern: str | None = None,
    tier: str | None = None,
    dry_run: bool = False,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Import experiment runs from CSV/TSV, JSONL/NDJSON, JSON summary globs, or Hydra multirun/."""
    src_str = str(source).strip()
    src_path = Path(src_str).expanduser()

    opts = {
        "id_col": id_col,
        "metric_cols": metric_cols,
        "param_cols": param_cols,
        "seed_col": seed_col,
        "group_col": group_col,
        "url_col": url_col,
        "status_col": status_col,
        "default_branch": branch_id,
    }

    source_kind = "unknown"
    records: list[dict[str, Any]] = []

    errors: list[str] = []
    if not src_path.exists() and any(ch in str(src_path) for ch in "*?[]"):
        root = Path(src_path.anchor or ".")
        parts = src_path.relative_to(root).parts
        for part in parts:
            if any(ch in part for ch in "*?[]") and not (root / part).is_dir():
                break
            root /= part
        pattern = str(src_path.relative_to(root))
        records = _parse_json_glob(root, pattern, errors=errors, **opts)
        source_kind = "json_glob"
    elif src_path.is_file():
        suf = src_path.suffix.lower()
        if suf in (".csv", ".tsv"):
            source_kind = "csv"
            records = _parse_csv(src_path, **opts)
        elif suf in (".jsonl", ".ndjson"):
            source_kind = "jsonl"
            records = _parse_jsonl(src_path, **opts)
        elif suf == ".json":
            source_kind = "json"
            records = _parse_json_glob(src_path.parent, src_path.name, errors=errors, **opts)
        else:
            raise ValidationError(f"Unsupported file format for import: {src_path.name}")
    elif src_path.is_dir():
        hydra_dirs = [] if glob_pattern else sorted(p.parent for p in src_path.rglob(".hydra") if p.is_dir())
        if hydra_dirs:
            source_kind = "hydra"
            records = _parse_hydra_dir(src_path, hydra_dirs, default_branch=branch_id)
        else:
            source_kind = "json_glob"
            pat = glob_pattern or "**/summary.json"
            records = _parse_json_glob(src_path, pat, errors=errors, **opts)
            if not records and not glob_pattern:
                records = _parse_json_glob(src_path, "**/metrics.json", errors=errors, **opts)
    else:
        raise ValidationError(f"Import source does not exist: {source}")

    if dry_run:
        return {
            "ok": not errors,
            "errors": errors,
            "dry_run": True,
            "source": str(source),
            "source_kind": source_kind,
            "count": len(records),
            "preview": records[:20],
        }

    created_ids: list[str] = []
    updated_ids: list[str] = []
    last_rev = int(store.read_state().get("rev") or 1)
    for rec in records:
        body = dict(rec)
        if tier is not None:
            body["tier"] = tier
        if session_id:
            body["session_id"] = session_id
        body.setdefault("harness", "cli")
        try:
            res = store.log_run(body, include_data=False)
        except (ValueError, KeyError, TypeError) as exc:
            errors.append(f"{rec.get('id')}: {exc}")
            continue
        last_rev = res["rev"]
        nid = res["node"]["id"]
        if res.get("created"):
            created_ids.append(nid)
        else:
            updated_ids.append(nid)

    return {
        "ok": not errors,
        "errors": errors,
        "dry_run": False,
        "source": str(source),
        "source_kind": source_kind,
        "rev": last_rev,
        "count": len(created_ids) + len(updated_ids),
        "created": len(created_ids),
        "updated": len(updated_ids),
        "created_ids": created_ids,
        "updated_ids": updated_ids,
    }
