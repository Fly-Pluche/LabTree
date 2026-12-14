# Changelog

All notable changes to **LabTree** are documented in this file.

## [0.3.0] — 2026-12-14

### Added
- **Day-1 Researcher Write Paths**:
  - Zero-dependency Python SDK: `labtree.log_run(...)`, `with labtree.run(...) as r:` context manager (auto-tracks `git_commit`, `git_dirty`, CLI `command`, status, and exceptions), and `labtree.invalidate_run(...)`.
  - CLI commands: `labtree log` (alias `labtree node create`), `labtree node invalidate`, `labtree node adopt --all`, `labtree import` (CSV, TSV, JSONL/NDJSON, `summary.json` globs, Hydra `multirun/`), `labtree scan`, and `labtree setup --codex | --claude-code | --mcp`.
  - REST endpoints: `GET /api/brief`, `POST /api/run/log`, `POST /api/run/invalidate`, `POST /api/node/adopt-all`.
- **Scalar Metric & Universal ML Support**:
  - `labtree init --metric-kind scalar --metric-key val_loss --lower-is-better --ui-lang en|zh`.
  - Domain-neutral universal exploration axes (`model`, `data`, `objective`, `hparam`, `strategy`, `infra`, `eval`) with seamless legacy axis preservation for v0.2 boards.
  - First-class run metadata fields: `params`, `git_commit`, `git_dirty`, `command`, `external_url` (W&B / MLflow / TensorBoard), `seed`, `group`, `timestamp`.
  - Runnable scalar-metric example in `examples/pytorch_scalar_loss/`.
- **Researcher UX & Web UI Overhaul**:
  - Global **Memory & Reflect Drawer** (`m` hotkey) exposing Beliefs, live Recall search, and zero-LLM Reflect audit directly in the UI.
  - **2-Run Side-by-Side Diff** in Metric Compare (check any 2 runs in Scorecard to diff metrics, params, and failure modes).
  - **Multi-Seed Aggregation** (`mean ± std (n=k)`) for grouped runs in Scorecard, plus **Scatter Y-Axis Auto-fit toggle** (`0–100%` vs `Auto`).
  - Inline **`+ Log Run`** form in Branch Drawer and **`Move to Graveyard`** (with Myth/Truth & `affected_beliefs` alert) in Node Drawer.
  - Streamlined single-row Topbar with compact `⋯` Tools menu; Branch Tree as default landing view; Diagnostics collapsed by default; simplified 4-field `+ New Branch` form with collapsible Advanced Options.
- **Git-Friendly Runtime Split**:
  - Volatile `sessions` and `ignored_ghosts` automatically split into `.experiments/runtime.json` (auto-gitignored) while preserving full read compatibility with legacy inline `state.json`.
- **7-Tool Slim MCP Surface**:
  - `tools/list` consolidated from 16 tools to 7 cohesive tools (`labtree_context`, `labtree_branch`, `labtree_run`, `labtree_claim`, `labtree_event`, `labtree_reflect`, `labtree_sync`), while keeping 100% silent backward-compatible dispatch aliases for all 16 v0.2 tool names.

### Fixed
- **Security**: Hardened `ssh_readonly.py` host regex (rejects leading `-`) and added `--` argument separator before SSH host; switched hook temp tracker to `tempfile.gettempdir()` with `0o700` permissions; fixed queue matching from substring to exact/path-segment match.
- **Correctness**: Fixed scalar metric formatting in `memory.py`; fixed starred nodes missing from `brief()` (`payload["nodes"]`) and guaranteed mandatory Graveyard warnings in `brief()`; fixed `labtree_branch_add_finding` structured dict mangling; unified diagnostics to a single canonical Python engine (`compute_diagnostics`) served in `/api/state` and static exports; surfaced Pre-flight, Hygiene, and Coverage in CLI `labtree reflect`.
- **Frontend UX**: Fixed CJK/IME search input breaking on re-render; resolved `0` hotkey conflict (`1–4` tabs, `0` zoom reset only); removed intrusive global text-selection popup; fixed Bird KPI numeric truncation, `warn-dot-chip` amber styling, abandoned title legibility, drawer TOC wrapping, and light-theme contrast.

## [0.2.0] — 2026-12-13

- Added Research Memory layer: evolving Research Beliefs, EN/CJK BM25 + DAG Recall, zero-LLM Reflect, Memory Defense write-path secret redaction, zero-dependency stdio MCP server, and Codex lifecycle write-path hook.

## [0.1.0] — 2026-12-12

- Initial release: zero-dependency horizontal experiment branch tree cockpit, `local_json` / `ssh_readonly` / `demo` adapters, cross-process `flock` + CAS `expected_rev`, Pareto scatter & scorecard, Graveyard myth-busters, and offline HTML snapshot export.
