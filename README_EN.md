<div align="center">

# 🌳 LabTree

**Zero-dependency Research Memory, visual experiment branch tree & multi-agent cockpit.**

*MLflow and W&B plot curves — LabTree is both an interactive **divergent experiment branch tree** (why you pivoted, multi-seed stability, what is running/paused/unstarted, which invalidated runs belong in the Graveyard) and a **zero-dependency Research Memory** (Python SDK + CLI + 7-tool stdio MCP + Codex/Claude Code lifecycle hooks).*

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Platform: macOS & Linux](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-64748b?style=flat-square)](#2-minute-quickstart)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-10b981?style=flat-square)](#why-labtree)
[![Stdio MCP Built-in](https://img.shields.io/badge/MCP-7%20tools%20stdio-6366f1?style=flat-square)](#native-stdio-mcp--one-command-hook-setup)
[![License: MIT](https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square)](LICENSE)
[![Read-Only Remote Safe](https://img.shields.io/badge/remote%20SSH-100%25%20read--only-f59e0b?style=flat-square)](#security--concurrency-guarantees)

[简体中文](README.md) | **English** | [Changelog](CHANGELOG.md) | [Security](SECURITY.md)

<br />

<img src="docs/assets/demo-dark-tree.png" alt="LabTree Dark Mode — Divergent Experiment Branch Tree" width="100%" />

</div>

---

## Why LabTree?

Whether you run classic PyTorch sweeps, LLM benchmarks, RL training, or coordinate multiple **Codex / Claude Code / Cursor / Antigravity** sessions in parallel — real research is never a neat straight line. It diverges into:

- **Active P0 matrices & multi-seed ablations** running on local or remote GPUs,
- **Side-quest probes** paused halfway to yield compute,
- **Planned hypotheses** waiting on upstream decision gates,
- **Abandoned dead ends** that disproved a direction,
- **Invalidated graveyard runs** (data leaks, broken containers, stitched retries) that silently poison comparisons if not explicitly isolated.

| Dimension | MLflow / W&B / TensorBoard | Ad-hoc Markdown Notes | **🌳 LabTree v0.4** |
| :--- | :--- | :--- | :--- |
| **Divergent Hypothesis Tree** | Flat run table + scalar curves | Linear walls of text, stale fast | **Horizontal branch tree** (purpose, changes, 6-step reasoning chain, decision gates) |
| **Paused / Unstarted Ideas** | Only logs executed runs | Buried in chat history or TODOs | **First-class `running` / `planned` / `paused` / `abandoned` branches** |
| **Comparability & Multi-Seed Diff** | Heavy backend & manual queries | Copy-pasting tables, mixed cohorts | **Strict comparability audit, smart cohort picker, 2-Run Diff, `mean ± std`** |
| **Invalidated Trap Isolation** | Mixed into leaderboard | Forgotten in old commits | **Graveyard myth-busters** ("Old Myth vs Truth" + affected-belief check) |
| **Multi-Project & Agent Memory** | No session handoff protocol | Pollutes repo with `.md` files | **Single-port Hub + sandboxed reports + SDK/CLI/7-tool MCP + 20-check `doctor`** |
| **Setup & Dependencies** | Servers, DBs, accounts, Node builds | None | **0 runtime dependencies** (Python 3.10+ stdlib + modular vanilla SPA, macOS/Linux) |

---

## ⚡ 2-Minute Quickstart

> Supports **macOS & Linux** (uses POSIX `fcntl` cross-process file locking; Python ≥ 3.10; zero third-party packages).

### 1. Install & Launch the Zero-Config Demo

```bash
git clone https://github.com/Fly-Pluche/LabTree.git
cd LabTree
pip install -e .

# Explore the interactive demo cockpit (zero external setup)
labtree demo
```

### 2. Initialize in Any Research Repository (Ratio or Scalar Metrics)

```bash
# Read-only triage scan (detects JSON / CSV / Hydra / scripts, writes nothing)
labtree scan --repo /path/to/your-repo

# Option A: Pass-rate / ratio benchmark
labtree init --dir /path/to/your-repo --project MyEval --adapter local_json

# Option B: PyTorch / ML scalar metric (e.g. val_loss, lower is better)
labtree init --dir /path/to/your-repo --project ViT-Loss \
  --metric-kind scalar --metric-key val_loss --metric-label "Val Loss" --lower-is-better
```

> **Zero `.md` pollution & Git-friendly**: `labtree init` creates only `.experiments/{project.json,state.json}`. Volatile session locks and ignored ghosts are automatically stored in `.experiments/runtime.json` (auto-gitignored).

### 3. Three Zero-Friction Ways to Log Experiments

#### ① Python SDK (Zero Dependencies — Drop Straight Into Training Scripts)
```python
import labtree

# One-liner
labtree.log_run(
    "cosine_lr1e4_s42",
    branch="br_lr_sweep",
    metrics={"val_loss": 0.346, "val_acc": 87.8},
    params={"lr": 1e-4, "schedule": "cosine"},
    seed=42,
    group="cosine_lr1e4",
)

# Context manager (auto-captures git_commit, git_dirty, CLI command, status & exceptions)
with labtree.run("cosine_lr1e4_s43", branch="br_lr_sweep", params={"lr": 1e-4}, seed=43, group="cosine_lr1e4") as r:
    r.log(val_loss=0.352, val_acc=87.4)
    r.note("Epoch 50 converged smoothly")
```

#### ② CLI Logger & Batch Importers (CSV / TSV / JSONL / `summary.json` / Hydra `multirun/`)
```bash
# Log a single run
labtree log lr_1e4_s42 -b br_lr_sweep -m val_loss=0.346 -m val_acc=87.8 -p lr=1e-4 --seed 42 --group cosine_lr1e4

# Batch-import existing CSV, JSONL, or Hydra multirun/ outputs
labtree import results.csv --branch br_lr_sweep
labtree import multirun/2026-12-14/ --branch br_lr_sweep --dry-run

# Move a flawed run to Graveyard & immediately flag any active beliefs that cited it
labtree node invalidate --id LEAKED_NORM --reason "Channel stats leaked val split" --myth "0.312" --truth "Clean baseline is 0.442"

# Batch-adopt all unadopted discovered runs in one atomic commit
labtree node adopt --all

# Atomically update Overview / North-Star / Glossary & link local milestone reports
labtree cockpit update --headline "M6 Delivery Summary" --report "Full Report=reports/m6/report.html"

# Run 20-check integrity, anti-bloat, cohort consistency & security audit
labtree doctor

# Manage the single-port multi-project Hub registry & open the cockpit (127.0.0.1:8765)
labtree projects list
labtree open --watch
```

#### ③ Multi-Project Hub, Handoff Audit & Read-Only Guardrails
- **Single-Port Multi-Project Hub**: `labtree open` serves all registered repositories under one loopback port (`127.0.0.1:8765`, scoped `/p/<slug>/...` routes) with a keyboard-accessible project switcher and sandboxed local report preview (`/p/<slug>/reports/<path>`).
- **Handoff Audit & Strict Comparability**: Overview surfaces deterministic **Truth-Sync conflicts** between Overview claims and latest branch state, Latest-vs-Recommended banners, actionable next steps, and missing-field recorder feedback. Metric Compare enforces **comparability gating** on 2-Run Diff, adds a smart cohort picker, multi-seed **`mean ± std (n=k)`**, and Scatter Y-axis **`0–100%` / `Auto`**.
- **Read-Only by Default (`read_only_ui: true`)**: Manual mutation forms stay hidden to keep agent-tracked cockpits clean; click **🔒 Read-Only / ✏️ Edit** in the topbar or append `?edit=1` to unlock inline **`+ Log Run`** and **`Move to Graveyard`**.
- Press **`m`** anywhere to open the **Memory & Reflect Drawer** (Beliefs / Recall / Reflect).

---

## ✨ Visual Tour

### Dual Themes: Midnight Research & Crisp Paper Light Mode (`t` theme, `l` EN/ZH)

<img src="docs/assets/demo-light-tree.png" alt="LabTree Light Paper Theme — Divergent Experiment Branch Tree" width="100%" />

### Pareto Trade-Off Scatter, 2-Run Diff & Multi-Seed Scorecard

<img src="docs/assets/demo-compare.png" alt="LabTree Pareto Trade-Off Scatter and Visual Scorecard" width="100%" />

### Live Queues, Batch Adopt & Graveyard Myth-Busters

<img src="docs/assets/demo-ops-graveyard.png" alt="LabTree Live Queues and Graveyard Myth-Busters" width="100%" />

---

## 🏗️ Architecture

<img src="docs/architecture.svg" alt="LabTree Architecture Diagram" width="100%" />

- **Zero-Dependency Modular Engine (`labtree/`)**: Pure Python 3.10+ stdlib split into cohesive modules (`storage.py`, `projector.py`, `hub.py`, `registry.py`, `handoff_audit.py`, `doctor.py`, `exporter.py`, `ingest.py`, `init.py`, `memory_diagnostics.py`, `memory_renderers.py`) with automatic hot-reload of `adapters/*.py` and `project.json`.
- **Modular Vanilla SPA (`labtree/web/`)**: 5 CSS modules + 12 vanilla JS modules with zero build step, backwards-compatible `/static/{styles.css,app.js}` virtual bundles, and single-file self-contained HTML export (`labtree export --out report.html`).
- **Single Source of Truth (`labtree/memory.py` & `memory_diagnostics.py`)**: Coverage, Pre-flight traps, anti-bloat & cohort hygiene, shell `$` corruption scans, and zero-LLM Reflect packets are computed once on the backend and shared across `/api/state`, `labtree reflect`, `labtree doctor`, MCP, and static exports.
- **Atomic Persistence (`StateStorage` / `CockpitStore`)**: Exclusive cross-process `flock`, optimistic CAS `expected_rev`, `mkstemp → fsync → os.replace`, and automatic `.experiments/runtime.json` separation for volatile session locks.

---

## 🔌 Native Stdio MCP & One-Command Hook Setup

### 1. Lean 7-Tool Stdio MCP (`labtree mcp`)

To keep agent context compact, v0.3 consolidates `tools/list` into **7 cohesive tools** while maintaining **100% silent backward-compatible dispatch aliases** for all 16 v0.2 tool names:

| MCP Tool | Purpose |
| :--- | :--- |
| **`labtree_context`** | Read research context: `brief`, `recall` (BM25 + DAG + Graveyard warnings), `branches`, or `beliefs` |
| **`labtree_branch`** | Branch tree CRUD: `list` (compact), `get` (single full), `create`, `update`, `add_finding`, `delete` |
| **`labtree_run`** | Curated run lifecycle (`<=12` active/branch, same cohort, clean labels): `log`, `update`, `invalidate` (with `affected_beliefs`), `adopt`, `adopt_all` |
| **`labtree_claim`** | Multi-session coordination: `claim`, `handoff`, `release`, `list` |
| **`labtree_event`** | Memory, Beliefs & Cockpit metadata: `retain`, `belief_upsert`, `belief_delete`, `belief_list`, `update_cockpit` (auto-redacted) |
| **`labtree_reflect`** | Zero-LLM reflection packet (graveyard leaks, contradictions, P0 completeness, north-star drift, shell `$` corruptions, pre-flight, coverage) |
| **`labtree_sync`** | Read-only adapter sync (`pull`) or integrity validation (`doctor`) |

Also exposes 3 read-only resources: `labtree://brief`, `labtree://reflect`, and `labtree://state`.

### 2. One-Command Hook & MCP Config Setup

```bash
# Install global Codex write-path hook (~/.codex/hooks.json; zero repo pollution)
labtree setup --codex

# Install global Claude Code write-path hook (~/.claude/settings.json)
labtree setup --claude-code

# Print copy-paste MCP configs for Codex, Claude Code, Cursor & Antigravity
labtree setup --mcp
```

---

## 🔌 Pluggable Adapters & Runnable Examples

| Example | What It Demonstrates | Run Command |
| :--- | :--- | :--- |
| **[`examples/pytorch_scalar_loss`](examples/pytorch_scalar_loss)** | **Scalar `val_loss` (lower is better) + 3-seed grouping + Python SDK (`train_demo.py`) + CSV import (`results.csv`)** | `labtree open --dir examples/pytorch_scalar_loss` |
| **[`examples/local_benchmark`](examples/local_benchmark)** | Local `runs/*/summary.json` sync and unadopted run discovery | `labtree open --dir examples/local_benchmark` |
| **[`examples/ssh_cluster_template`](examples/ssh_cluster_template)** | 100% read-only SSH remote GPU cluster template | `labtree doctor --dir examples/ssh_cluster_template` |

---

## ⌨️ Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `/` | Focus live search (CJK/IME-safe) |
| `1` `2` `3` `4` | Switch tabs (Branch Tree / Metric Compare / Queues & Graveyard / Overview) |
| `m` | Open global **Memory & Reflect Drawer** (Beliefs / Recall / Reflect) |
| `d` | Toggle Diagnostics panel |
| `n` | Create a new branch |
| `c` | Preview & copy `<=500`-token Research Brief |
| `h` / `g` | Open Starred Focus drawer / Project Glossary |
| `r` | Trigger read-only live sync |
| `t` / `l` | Toggle Dark / Light theme or EN / ZH UI |
| `-` `+` `0` | Zoom canvas out / in / reset 100% (no tab conflict) |
| `Esc` / `?` | Close drawer/modal or clear search / open shortcut sheet |

---

## 🛡️ Security & Concurrency Guarantees

1. **Loopback-Only Binding & DNS-Rebinding Defense**: Rejects non-loopback bind hosts, enforces strict loopback `Host` header validation on every request, and validates `Origin`, scoped `X-LabTree-Request`, and `X-LabTree-Project-Uid` on mutating endpoints.
2. **Sandboxed Local Report Serving**: `/reports/<path>` and `/p/<slug>/reports/<path>` enforce step-by-step `O_NOFOLLOW` `dir_fd` traversal/symlink guards, `Content-Security-Policy: sandbox` (without `allow-same-origin`) on HTML/SVG reports, and strict CORS/CORP scoping for report bundles.
3. **100% Read-Only Remote Probes**: No `shell=True`, strict host regex disallowing leading `-`, `--` argument separator, hex-encoded remote probe arguments immune to remote shell splitting/injection, and AST-verified read-only remote probe script (`tests/test_adapters.py`).
4. **Zero Lost Updates**: Cross-process `flock` + optimistic CAS `expected_rev` (HTTP `409` / CLI exit code `2`).
5. **Memory Defense**: Automatic secret redaction across `state.json`, `runtime.json`, `live_cache.json`, `session_events.jsonl`, `labtree init`, external ledger hints, HTML exports, and hook trackers.
6. **URL & Report Path Validation**: `external_url` strictly accepts `http://` and `https://`, and report paths forbid traversal or unsafe schemes. See [SECURITY.md](SECURITY.md).

---

## 🧪 Testing

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
for f in labtree/web/js/*.js labtree/web/js/views/*.js; do node --check "$f"; done
```

---

## 🧰 Fly-Pluche Agentic Coding Toolkit

LabTree is part of the **Fly-Pluche Agentic Coding Toolkit** — a suite of lightweight, zero-bloat open-source tools built for real multi-agent engineering & research workflows:

| Tool | Role in Matrix | One-Line Value Proposition | Repo |
| :--- | :--- | :--- | :--- |
| **[TokXray](https://github.com/Fly-Pluche/TokXray)** | Token & Cache Diagnostics | X-ray where tokens, cache hits, idle MCP schemas, and subagent loops burn quota | `Fly-Pluche/TokXray` |
| **[AgentInbox](https://github.com/Fly-Pluche/AgentInbox)** | Cross-Agent Session Triage | Unified macOS menu bar + TUI inbox showing which Claude/Codex/Antigravity session needs approval or failed | `Fly-Pluche/AgentInbox` |
| **[LabTree](https://github.com/Fly-Pluche/LabTree)** | Research Memory & Branch Tree | Zero-dependency experiment branch tree, counterfactual beliefs, and multi-session handoff cockpit | `Fly-Pluche/LabTree` |
| **[motivation-anchor](https://github.com/Fly-Pluche/motivation-anchor)** | Goal-Drift & Compaction Guardrail | Deterministic L1/L2/L3 intent pins surviving context compaction without deleting core hooks | `Fly-Pluche/motivation-anchor` |
| **[agent-bubbles](https://github.com/Fly-Pluche/agent-bubbles)** | AI Chat UI & Harness Focus HUD | Zero-dependency glassmorphism skins, interactive composer toys, and distraction-free Harness Focus HUD | `Fly-Pluche/agent-bubbles` |

---

## 🤝 Contributing & License

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) first.

Released under the [MIT License](LICENSE).
