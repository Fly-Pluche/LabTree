---
name: labtree-cockpit
description: Onboard any experiment repository into LabTree's zero-dependency visual experiment branch tree & research memory cockpit (zero .md pollution, zero manual forms), and sync branches, runs, beliefs, and multi-session handoffs via LabTree CLI, Python SDK, or stdio MCP.
---

# LabTree Visual Experiment Cockpit

Organize scattered training scripts, evaluation JSONs, CSV sweeps, and multi-session agent changes into a single **divergent experiment branch tree** (`http://127.0.0.1:8765`) that humans scan in 10 seconds and coding agents align with in under 500 tokens.

**Core Principles: Zero manual forms · Zero `.md` repo pollution · 100% read-only remote SSH.**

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

### 2. Initialize `.experiments/` (Zero `.md` Pollution)
```bash
# Ratio / pass-rate benchmark (default):
labtree init --dir /path/to/repo --project <Name> --adapter local_json

# Scalar metric (e.g. validation loss, F1, BLEU, latency):
labtree init --dir /path/to/repo --project <Name> \
  --metric-kind scalar --metric-key val_loss --metric-label "Val Loss" --lower-is-better
```
For read-only remote clusters, select `--adapter ssh_readonly` (see [references/adapter-and-sync-guide.md](references/adapter-and-sync-guide.md)). Never add explanatory `.md` files into the target repository.

### 3. Log or Batch-Import Runs & Structure Branches
- **Batch import** existing CSV/JSONL/summary.json/Hydra `multirun/` outputs:
  ```bash
  labtree import results.csv --branch br_baseline --dir /path/to/repo
  ```
- **Log single runs** from CLI or Python scripts:
  ```bash
  labtree log run_lr1e4 --branch br_lr -m val_loss=0.39 -p lr=1e-4 --seed 42
  ```
- Choose the best `view_kind` per branch: `baseline_bars`, `matrix_2x2`, `smoke_list`, `metric_table`, or `summary`.

### 4. Validate & Launch
```bash
labtree doctor --dir /path/to/repo
labtree open --dir /path/to/repo/.experiments --port 8765 --no-browser
```
Verify `GET /api/health` returns `200 OK`, run `labtree pull` if an adapter is configured, and share the localhost URL.

---

## Workflow B: Multi-Session Agent Sync & Research Memory

Whenever `.experiments/state.json` exists, agents (Codex, Claude Code, Cursor, Antigravity, or CLI scripts) sync via CLI or the 7-tool stdio MCP server (`labtree mcp`):

1. **Align & Recall (≤500 tokens)**:
   - CLI: `labtree brief` / `labtree recall "<topic>" --branch-id <bid>`
   - MCP: `labtree_context(query="...", branch_id="...")`
2. **Claim Active Work (Avoid Collisions)**:
   - CLI: `labtree session claim --session-id "<Agent>:<id>" --branch <bid> --intent "..."`
   - MCP: `labtree_claim(action="claim", session_id="...", branch_ids=[...])`
3. **Persist Runs, Findings, Actions & Beliefs (CAS `expected_rev` + Secret Redaction)**:
   - Log or invalidate runs: `labtree log ...` / `labtree node invalidate ...` / MCP `labtree_run`
   - Update branches & findings: `labtree branch create|update|add-finding ...` / MCP `labtree_branch`
   - Retain events & evolve beliefs: `labtree retain ...` / `labtree belief upsert ...` / MCP `labtree_event`
   - On exit code `2` (CAS conflict), re-read `labtree brief --json` to get the latest `rev` before retrying.
4. **Zero-LLM Reflection & Handoff**:
   - CLI: `labtree reflect` → `labtree session handoff --session-id ... --summary "..." --next-step "..." --close`
   - MCP: `labtree_reflect` → `labtree_claim(action="handoff", ...)`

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
