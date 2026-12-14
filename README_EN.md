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

| Dimension | MLflow / W&B / TensorBoard | Ad-hoc Markdown Notes | **🌳 LabTree v0.3** |
| :--- | :--- | :--- | :--- |
| **Divergent Hypothesis Tree** | Flat run table + scalar curves | Linear walls of text, stale fast | **Horizontal branch tree** (purpose, changes, takeaway, decision gates) |
| **Paused / Unstarted Ideas** | Only logs executed runs | Buried in chat history or TODOs | **First-class `running` / `planned` / `paused` / `abandoned` branches** |
| **Any Metric & Multi-Seed Diff** | Heavy backend & manual queries | Copy-pasting tables | **Scalar (`val_loss` lower-is-better) & ratio metrics, 2-Run Diff, `mean ± std`** |
| **Invalidated Trap Isolation** | Mixed into leaderboard | Forgotten in old commits | **Graveyard myth-busters** ("Old Myth vs Truth" + affected-belief check) |
| **Multi-Agent Research Memory** | No session handoff protocol | Pollutes repo with `.md` files | **Python SDK + CLI + 7-tool `labtree mcp` + `labtree setup` hooks** |
| **Setup & Dependencies** | Servers, DBs, accounts, Node builds | None | **0 runtime dependencies** (Python 3.10+ stdlib + vanilla SPA, macOS/Linux) |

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

# Open the visual cockpit (binds strictly to 127.0.0.1:8765)
labtree open
```

#### ③ In-Browser Researcher Tools
- Expand **`+ Log Run`** inside any Branch Drawer to log metrics, params, seeds, and external tracker links (W&B / MLflow / TensorBoard).
- Use **`Move to Graveyard`** in the Node Drawer to capture Myth vs Truth and surface affected beliefs immediately.
- In **Metric Compare**, check any 2 runs for a **2-Run Side-by-Side Diff** (metrics, params, failure modes), toggle **Group Seeds** for **`mean ± std (n=k)`**, and toggle Scatter Y-axis between **`0–100%`** and **`Auto`**.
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

- **Zero-Dependency Engine (`labtree/`)**: Pure Python 3.10+ stdlib (`http.server`, `fcntl`, `json`, `subprocess`, `csv`, `pathlib`).
- **Single Source of Truth (`labtree/memory.py`)**: Coverage, Pre-flight trap alerts, Hygiene checks, and zero-LLM Reflect packets are computed once on the backend and shared across `/api/state`, `labtree reflect`, MCP, and static exports.
- **Atomic Persistence (`CockpitStore`)**: Exclusive cross-process `flock`, optimistic CAS `expected_rev`, `mkstemp → fsync → os.replace`, and automatic `.experiments/runtime.json` separation for volatile session locks.
- **Single-File Offline Export**: `labtree export --out report.html` generates a fully self-contained interactive HTML snapshot.

---

## 🔌 Native Stdio MCP & One-Command Hook Setup

### 1. Lean 7-Tool Stdio MCP (`labtree mcp`)

To keep agent context compact, v0.3 consolidates `tools/list` into **7 cohesive tools** while maintaining **100% silent backward-compatible dispatch aliases** for all 16 v0.2 tool names:

| MCP Tool | Purpose |
| :--- | :--- |
| **`labtree_context`** | Read research context: `brief`, `recall` (BM25 + DAG + Graveyard warnings), `branches`, or `beliefs` |
| **`labtree_branch`** | Branch tree CRUD: `list`, `create`, `update`, `add_finding`, `delete` |
| **`labtree_run`** | Run lifecycle: `log`, `update`, `invalidate` (with `affected_beliefs`), `adopt`, `adopt_all` |
| **`labtree_claim`** | Multi-session coordination: `claim`, `handoff`, `release`, `list` |
| **`labtree_event`** | Memory & Beliefs: `retain`, `belief_upsert`, `belief_delete`, `belief_list` (auto-redacted) |
| **`labtree_reflect`** | Zero-LLM reflection packet (graveyard leaks, contradictions, pre-flight, hygiene, coverage) |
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

1. **Loopback-Only Binding**: Strictly rejects non-loopback hosts and validates `Origin` on mutating requests (`403` on cross-origin).
2. **100% Read-Only Remote Probes**: No `shell=True`, strict host regex disallowing leading `-`, `--` argument separator, and AST-verified read-only remote probe script (`tests/test_adapters.py`).
3. **Zero Lost Updates**: Cross-process `flock` + optimistic CAS `expected_rev` (HTTP `409` / CLI exit code `2`).
4. **Memory Defense**: Automatic secret redaction before writing state, audit logs, HTML exports, or hook trackers.
5. **URL Validation**: `external_url` strictly accepts `http://` and `https://` only. See [SECURITY.md](SECURITY.md).

---

## 🧪 Testing

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
node --check labtree/web/app.js
```

---

## 🤝 Contributing & License

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) first.

Released under the [MIT License](LICENSE).
