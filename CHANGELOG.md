# Changelog

All notable changes to **LabTree** are documented in this file.

## [0.4.0] — 2026-12-19

### Added
- **Single-Port Multi-Project Hub & Local Registry**:
  - Manage projects across repositories via `labtree projects list | register | unregister` backed by a cross-process `flock`-protected local registry (`~/.labtree/registry.json`).
  - `labtree open` serves a unified multi-project Hub (`--hub` by default, `--no-hub` for single-project mode) with keyboard-accessible project switcher and `/p/<slug>/...` scoped UI/API routes.
  - Added per-project isolated adapter loading (`labtree/hub.py`), Host-header DNS-rebinding protection, scoped `X-LabTree-Request` CSRF enforcement, and `X-LabTree-Project-Uid` stale-slug conflict protection.
- **Local Report Hierarchy & Sandboxed HTTP Serving**:
  - Attach structured local reports (`role: "primary" | "secondary"`) to Overview, branches, and nodes via CLI (`--report`, `--reports-json`), REST, or MCP (`reports`).
  - Sandboxed `O_NOFOLLOW` `dir_fd` report server at `/reports/<rel_path>` and `/p/<slug>/reports/<rel_path>` preserving relative assets, isolating `.html`/`.htm`/`.svg` under `Content-Security-Policy: sandbox` (without `allow-same-origin`), and scoping `Origin: null` CORS strictly to report-bundle passive assets.
- **Freshness, Comparability & Handoff Audit Engine (`labtree/handoff_audit.py`, `labtree/web/js/handoff.js`)**:
  - Deterministic Overview-vs-branch truth-sync conflict detection, latest-vs-recommended comparison banner, strict node comparability badges & 2-run comparability gating, smart cohort picker, 6-step reasoning chain, and actionable handoff / missing-gap feedback.
  - Default `read_only_ui: true` mode hides manual mutation controls to keep agent-driven cockpits clean, with per-project topbar **Read-Only / Edit** toggle and `?edit=1` unlock.
- **Human-First Anti-Bloat Discipline & 20-Check `labtree doctor`**:
  - Added `branch_bloat`, `cohort_consistency`, `metric_readability`, `label_hygiene`, `text_integrity`, `branch_completeness`, `overview_completeness`, `north_star_freshness`, and `freshness_conflicts` checks, plus `detail_level: full | lite` mode.
  - Added `smart_short_label` hygiene (no broken brackets or mid-word chops), `max_branch_nodes` auto-ingest cap (default `12`), and support for up to 3 configured `secondary_metrics`.
- **Zero-Manual Cockpit Automation & Adapter Hot-Reload**:
  - New `labtree cockpit update` CLI command, `POST /api/cockpit/update`, MCP `labtree_event(action="update_cockpit")`, and compact `labtree_branch(action="list" | "get")` retrieval.
  - Auto-synthesized branch comparison tables (suppressing winners on incomparable nodes), auto-branch creation and `north_star.active_node_id` tracking on `log_run`, shell `$` currency-expansion corruption detection (`scan_shell_corruption`), and automatic hot-reload of `adapters/*.py` and `project.json` without restarting the server.
- **Modular Backend & Vanilla Frontend Architecture**:
  - Decomposed backend into cohesive modules: `storage.py`, `projector.py`, `hub.py`, `registry.py`, `handoff_audit.py`, `doctor.py`, `exporter.py`, `ingest.py`, `init.py`, `paths.py`, `memory_diagnostics.py`, and `memory_renderers.py`.
  - Split monolithic `labtree/web/app.js` and `styles.css` into 5 CSS modules (`web/css/*.css`) and 12 vanilla JS modules (`web/js/*.js`, `web/js/views/*.js`) while preserving `/static/styles.css` & `/static/app.js` virtual bundles and single-file offline HTML export.
- **Upgraded Write-Path Hooks & Skill**:
  - Added ask-before-initialization discipline and zero-touch bootstrap detection in `writepath_hook.py` / `skills/labtree-cockpit/`, plus `shlex.quote` command escaping in hook installers.

### Fixed
- **Security**: Eliminated remote shell quoting/injection risk in `SshReadOnlyAdapter.pull_live` by hex-encoding probe config (`hex_...`, decoded via builtin `bytes.fromhex` with zero extra imports); extended Memory Defense secret redaction to `live_cache.json`, transient refresh errors, `external_hints`, `labtree init`, and `doctor` hygiene scans; hardened `/reports/*` CORS/CORP headers so non-report repo files and mismatching-`Referer` `Origin: null` requests cannot receive `Access-Control-Allow-Origin: null`; validated `finding.report_path` against path traversal.
- **Reliability**: Fixed `AutoIngestWorker` freezing adapter remote/local mode and 60s remote poll floor across hot-reloads; fixed adapter hot-reload recovery after failed `project.json` target module switches and eliminated lock/module churn on unchanged Hub read polls; aligned Hub `/api/export` with bundled UI rendering; rendered offline `finding.report_path` chips as safe static badges; guarded Playwright browser E2E tests for zero-dependency CI matrices.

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
