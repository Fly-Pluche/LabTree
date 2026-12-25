---
name: labtree-cockpit
description: Onboard any experiment repository into LabTree's zero-dependency visual experiment branch tree & research memory cockpit (zero .md pollution, zero manual forms), and sync branches, runs, beliefs, and multi-session handoffs via LabTree CLI, Python SDK, or stdio MCP.
---

# LabTree Visual Experiment Cockpit

Organize scattered training scripts, evaluation JSONs, CSV sweeps, and multi-session agent changes into a single **divergent experiment branch tree** (`http://127.0.0.1:8765`) that humans scan in 10 seconds and coding agents align with in under 500 tokens.

**Core Principles: Zero manual forms · Zero `.md` repo pollution · 100% read-only remote SSH.**

> **Human-First Anti-Bloat Discipline**:
> 1. **Separate trials from milestones**. Use `labtree log --tier raw` or `labtree import --tier raw` for sweep trials. When milestones exist, the Human view folds `raw` trials (pure-raw branches still show them), and `labtree doctor`’s `branch_bloat` check counts only active `milestone` nodes (keep at most 12 per branch).
> 2. **Strict same-cohort branching**: Never mix different eval splits, subset sizes (e.g. `15t` vs `N=60`), or offline-surrogate vs live runs in one branch — split into separate branches and tag `cohort`.
> 3. **Plain human-readable metrics & labels**: Prefer intuitive primary metrics (e.g. Pass Rate %, Cost Saved %); for scalar primary metrics, configure 2–3 readable `secondary_metrics` in `project.json` plus `overview.current_champion`, `decision_matrix`, `dataset_map`, and `glossary`. Never leave raw timestamp IDs or broken truncated brackets in `short_label`.
> 4. **Always run `labtree doctor`**: Resolve `branch_bloat`, `cohort_consistency`, `metric_readability`, and `label_hygiene` warnings before handing off.

## Ask Before Initialization

If `.experiments/state.json` exists, go directly to Workflow B. Otherwise, stay silent for routine development and a single throwaway script. At **two or more experiment actions in one turn** (including reruns) or **one result write** (`summary.json`, `metrics.json`, or `queue-status.json`), ask the user whether to initialize `.experiments/` and connect this repo to the LabTree Hub at `http://127.0.0.1:8765`.

Never create `.experiments/` without confirmation. If the user declines or hasn't answered, leave LabTree tracking off. After confirmation, initialize once and handle all logging and updates automatically with zero manual user commands and zero new `.md` tracking files.

---

## Workflow A: Onboard an Existing Experiment Repository

When asked to organize a messy experiment repo into a visual branch tree, follow these 4 read-only-first steps:

### 1. Read-Only Repository Triage
```bash
labtree scan --repo /path/to/repo
```
Inspect the discovered result files (`summary.json`, `metrics.json`, CSV/TSV/JSONL tables, Hydra `multirun/` dirs, scripts, reports) and reconstruct:
1. **North Star**: P0 research question + falsification criteria.
2. **Branch Tree**: root baseline → completed / running / paused / planned / abandoned sub-branches, each with `purpose`, `takeaway`, `rationale`, `changes`, `findings`, and `decision_gate`.
3. **Runs & Metrics**: verified metrics, sample sizes, params, seeds, caveats, and optional `external_url` links (W&B / MLflow / TensorBoard).
4. **Graveyard**: any invalidated run (data leak, broken container, stitched retries, protocol bug) marked `is_graveyard: true` with `old_vs_truth` ("misleading" vs "truth").

### 2. Initialize Only After User Confirmation
```bash
# Ratio / pass-rate benchmark (default):
labtree init --dir /path/to/repo --project <Name> --adapter local_json

# Scalar metric (e.g. validation loss, F1, BLEU, latency):
labtree init --dir /path/to/repo --project <Name> \
  --metric-kind scalar --metric-key val_loss --metric-label "Val Loss" --lower-is-better
```
`labtree init` defaults to `--detail-level lite` for new projects. Choose `--detail-level full` for ongoing presentation updates. Existing projects without `detail_level` in `project.json` retain `full`. For read-only remote clusters, select `--adapter ssh_readonly` (see [references/adapter-and-sync-guide.md](references/adapter-and-sync-guide.md)).

Both modes open a live project summary by default, even without runs. Set the primary metric and its direction once. Let the UI derive the tables from logged runs. Reserve `overview.decision_board` for curated comparisons or approved reports.

### 3. Log or Batch-Import Runs & Structure Branches
- **Batch import** existing CSV/JSONL/summary.json/Hydra `multirun/` outputs:
  ```bash
  labtree import results.csv --branch br_baseline --dir /path/to/repo
  ```
- **Log single runs** from CLI or Python scripts:
  ```bash
  labtree log run_lr1e4 --branch br_lr -m val_loss=0.39 -p lr=1e-4 --seed 42
  ```
- Use `labtree branch create|update --parent-ids <main> <other> ...` for a multi-parent branch DAG (`log --parent-ids` applies only when auto-creating a missing branch; use repeatable `log --parent <node_id>` for run-node lineage). Use `--expected-branch-rev <rev>` for single-branch writes with no parent-edge, shared-node, or `is_baseline` changes.
- Log `--dataset-path <file>` and `--item-results-path <file>` for physical fingerprints. The first `completed`/`done` snapshot with non-empty metrics seals facts immutably, and later metric edits are flagged. When both runs provide valid item results and are comparable with shared items, `labtree diff <a> <b>` reports paired fixes, regressions and McNemar’s test.
- Choose the best `view_kind` per branch: `baseline_bars`, `matrix_2x2`, `smoke_list`, `metric_table`, or `summary`.
- **Curate reports during import.** Reserve `role: "primary"` for human-facing milestone reports and final deliverables. Prefer HTML and put only the top milestone reports in `overview.reports`. Show one version per report on a branch card. Mark duplicate exports, raw CSV/JSON tables, and exploratory Markdown drafts as `role: "secondary"` on the relevant branch or node so they stay in branch drawers and collapsed archives. Keep drafts off the Overview page.
  ```bash
  labtree branch update --id br_lr --reports-json '[{"path":"reports/study.html","role":"primary"},{"path":"reports/data.csv","role":"secondary"}]'
  ```

### 4. Validate & Reuse the Shared Hub
```bash
labtree doctor --dir /path/to/repo
# Start the loopback Hub only if it is not already running.
labtree open --dir /path/to/repo/.experiments --port 8765 --no-browser
```
`labtree init` and `CockpitStore` auto-register real repos in `~/.labtree/registry.json`. Manage entries with `labtree projects list|register|unregister`. One persistent loopback-only Hub serves all projects. New entries appear live in the top-left **Project Switcher** (`/api/projects`) without extra ports or restarts. Verify `GET /api/health` returns `200 OK`, run `labtree pull` if configured, and share `http://127.0.0.1:8765/?project=<slug>`. Use `/p/<slug>/api/...` for project requests.

The default **Human Decision View** shows Champion vs Baseline and one takeaway per branch, folding `raw` trials whenever milestones exist. With `read_only_ui: true`, humans can still approve, park, leave and resolve directives without unlocking edits.

Switch to **🤖 Harness** in the top bar, press `v`, or use `?view=harness` for full engineering details, diagnostics, memory and editing. Unlock edits with **🔒 Read-Only** or open `?edit=1` to enter Harness with editing enabled.

---

## Workflow B: Multi-Session Agent Sync & Research Memory

Whenever `.experiments/state.json` exists, agents (Codex, Claude Code, Cursor, Antigravity, or CLI scripts) sync via CLI or the 7-tool stdio MCP server (`labtree mcp`):

1. **Align & Recall (≤500 tokens)**:
   - **Act on open Human Directives first.** `labtree brief`, `labtree recall` and the `SessionStart` hook surface them at the top.
   - CLI: `labtree brief` / `labtree recall "<topic>" --branch-id <bid>`
   - MCP: `labtree_context(query="...", branch_id="...")`
2. **Claim Active Work (Avoid Collisions)**:
   - CLI: `labtree session claim --session-id "<Agent>:<id>" --branch <bid> --intent "..."`
   - MCP: `labtree_claim(action="claim", session_id="...", branch_ids=[...])`
3. **Track Runs and Keep the Cockpit Current**:
   - **Both modes** — log every completed or aborted run once using the SDK, enabled auto-adoption, `labtree log` or `labtree_run(action="log")`. Reuse the run ID for updates. Invalidate bad results with `labtree node invalidate`. Check the compact receipt.
     - Record raw metrics, evaluation conditions, budget, `cohort`, explicit `control_id`, and a plain sentence in `config_diff`. Include matching `params` keys on both arms, including disabled modules. Attribute a change to one module only under matched conditions. Treat combined changes as a bundle and flag missing evidence.
     - The dashboard computes deltas from completed runs. Skip full-table reads, model calls and report rewrites. Update the delivery snapshot only after confirmation.
     - Branch changes & concise findings: `labtree branch create|update|add-finding` / MCP `labtree_branch` (`list` returns compact summaries; use `action="get", id=<bid>` for one full branch — never dump `state.json`).
     - Key actions & beliefs: `labtree retain` / `labtree belief upsert` / MCP `labtree_event`.
   - **Lite (new project default)** skips routine presentation updates. **Full** (`--detail-level full` or legacy projects with no setting) updates `overview`, `glossary`, `north_star` and `comparison_table` when goals, findings or terminology change. Send incremental patches via `labtree cockpit update --from-file -` or MCP `labtree_event(action="update_cockpit", patch={...})`. Use `overview.upsert_sections`, `overview.upsert_handoffs` and a `glossary` merge to preserve other sessions’ work.
   - **Reports (both modes)** — use `--reports-json` or MCP `reports` to set roles. Mark only human-facing milestone reports and final deliverables as `role: "primary"`, preferably in HTML. Keep only the top milestone reports in `overview.reports`. Never list the same report as `.html`, `.md`, and `.csv` on a branch card or put exploratory drafts on the Overview page. Attach raw CSV/JSON tables, duplicate exports, and exploratory Markdown drafts to the branch or node as `role: "secondary"` for branch drawers and collapsed archives.
     - For links without an explicit role, use `--report "Title=reports/.../report.html"`. Link existing outputs without creating extra tracking files. Sandboxed local HTTP serves them at `/p/<slug>/reports/<rel_path>` or `/reports/<rel_path>`, preserving relative assets and avoiding `file://` errors.
   - **Shell `$` safety**: Never pass `$` currency strings (`$0.307`, `$4.27`) in bash/zsh double quotes; use MCP or `--from-file -` with single-quoted heredocs (`<<'EOF'`). On global CAS conflict (exit `2`), refresh `rev` via `labtree brief --json`; on `--expected-branch-rev` conflict, use `current_branch_rev` from the conflict payload or `labtree branch list --json`.
4. **Reflection, Doctor Gate & Handoff**:
   - Close each completed directive with `labtree directive resolve --id <id>` or `labtree_event(action="directive_resolve", id="...")`. Leave unfinished directives open for the next session.
   - CLI: `labtree reflect` + `labtree doctor` (zero `text_integrity`, `branch_completeness`, `north_star_freshness` warnings) → `labtree session handoff --close`.
   - MCP: `labtree_reflect` → `labtree_claim(action="handoff", ...)`.
   - **Adapter hot-reload**: Edits to `adapters/*.py` or `project.json` reload automatically on the next request/refresh without restarting the server.

### One-Command Hook & MCP Setup
```bash
labtree setup --codex        # Install write-path hook into ~/.codex/hooks.json
labtree setup --claude-code  # Install write-path hook into ~/.claude/settings.json
labtree setup --mcp          # Print ready-to-paste MCP server config snippets
```

---

## Safety Invariants

1. **100% Read-Only Remote SSH**: Remote probes only read summary JSON, queue status JSON, and `/proc/<pid>` — never write remote files or kill/signal remote processes.
2. **Loopback Only**: The local server strictly binds `127.0.0.1` / `localhost`, never `0.0.0.0`.
3. **Never Fabricate Numbers**: Every recorded metric must come from real measurements; unstarted experiments stay `planned` or `queued` with empty metrics.
4. **Offline Sharing**: Use `labtree export --out snapshot.html` to produce a single-file read-only interactive snapshot.
