<div align="center">

# 🌳 LabTree

**Zero-dependency visual experiment branch tree & multi-agent research cockpit.**

*MLflow and W&B plot curves — LabTree shows **why** you pivoted, **which** divergent hypotheses are running/paused/unstarted, **who** owns which queue, and **which** old numbers belong in the graveyard.*

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-10b981?style=flat-square)](#why-labtree)
[![License: MIT](https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square)](LICENSE)
[![Read-Only Remote Safe](https://img.shields.io/badge/remote%20SSH-100%25%20read--only-f59e0b?style=flat-square)](#security--concurrency-guarantees)

**English** | [简体中文](README_CN.md)

<br />

<img src="docs/assets/demo-dark-tree.png" alt="LabTree Dark Mode — Divergent Experiment Branch Tree" width="100%" />

</div>

---

## Why LabTree?

When you run real ML, LLM, or Agentic AI research — especially across **multiple concurrent Codex / Antigravity / Claude Code sessions** and **remote GPU clusters** — experiments don't form a neat linear chain. They diverge into:

- **Active P0 matrices** running on live cluster queues,
- **Side-quest smoke tests** paused halfway through,
- **Unstarted ideas** waiting on an upstream decision gate,
- **Abandoned dead ends** that disproved a hypothesis,
- **Invalidated graveyard numbers** (data leakage, broken containers, stitched reruns) that silently poison future comparisons if forgotten.

Existing tools leave a glaring gap:

| Dimension | MLflow / W&B / TensorBoard | Ad-hoc Markdown Notes | **🌳 LabTree** |
| :--- | :--- | :--- | :--- |
| **Divergent Hypothesis Tree** | Flat run table + scalar curves | Linear walls of text, stale fast | **Interactive horizontal branch tree** (rationale, changes, findings, decision gates) |
| **Paused / Unstarted Ideas** | Only logs executed runs | Buried in chat history or TODOs | **First-class `planned` / `paused` / `abandoned` branches** with inline CRUD |
| **Invalidated Trap Isolation** | Mixed into leaderboard unless manually deleted | Forgotten in old commits | **Dedicated Graveyard myth-busters** ("Old Misleading Claim vs Verified Truth") |
| **Multi-Agent Alignment** | Heavy SDKs, no session handoff | Pollutes repo with `.md` files | **`labtree brief` (≤500 tokens)** + `session claim/handoff` + atomic `flock` + CAS |
| **Setup & Dependencies** | Servers, DBs, cloud accounts, Node builds | None | **0 runtime dependencies** (Python stdlib + vanilla SPA, runs in <1s) |
| **Remote Cluster Safety** | Agents run inside training jobs | Manual SSH copy-paste | **100% read-only SSH probe** (AST-audited, zero writes/signals) |

---

## ⚡ 30-Second Quickstart

### 1. Install (Zero External Dependencies)

```bash
git clone https://github.com/Fly-Pluche/LabTree.git
cd LabTree
pip install --no-build-isolation --no-deps -e .
```

### 2. Launch the Built-in Interactive Demo

Explore a realistic multi-branch research cockpit (including simulated live cluster progress, unadopted run discovery, Pareto trade-off scatter, Graveyard myth-busters, and Dark/Light dual themes) with zero setup:

```bash
labtree demo
```

### 3. Initialize in Any Existing Research Repository

```bash
cd /path/to/your-research-repo
labtree init --project MyResearch --adapter local_json
labtree open
```

> **Zero `.md` pollution**: `labtree init` creates only `.experiments/project.json` and `.experiments/state.json`. It never adds Markdown clutter to your repository.

---

## ✨ Visual Tour

### Dual Themes: Midnight Research & Crisp Paper Light Mode

Press **`t`** anytime (or click `☀️ / 🌙`) to switch between Dark and Light themes. State persists cleanly in `localStorage`.

<img src="docs/assets/demo-light-tree.png" alt="LabTree Light Paper Theme — Divergent Experiment Branch Tree" width="100%" />

### Pareto Trade-Off Scatter & Visual Scorecard

Compare every run across primary and secondary metrics (e.g., Pass Rate vs Cloud USD / GPU-hours / Latency), with automatic baseline vertical ruler, Pareto frontier highlighting, small-sample badges, and toggleable Graveyard overlay.

<img src="docs/assets/demo-compare.png" alt="LabTree Pareto Trade-Off Scatter and Visual Scorecard" width="100%" />

### Live Queues, Unadopted Discovery, Graveyard & External Ledger Hints

Monitor live queues (PID, ports, progress), one-click adopt newly discovered runs from side-chats into any branch, isolate invalidated traps with explicit myth-buster cards, and pull read-only hints from `.experiment-ledger/events.jsonl`.

<img src="docs/assets/demo-ops-graveyard.png" alt="LabTree Live Queues, Graveyard Myth-Busters, and External Hints" width="100%" />

---

## 🏗️ Architecture

<img src="docs/architecture.svg" alt="LabTree Architecture Diagram" width="100%" />

- **Core Engine (`labtree/`)**: Pure Python 3.10+ standard library (`http.server`, `fcntl`, `json`, `subprocess`, `pathlib`).
- **Bundled SPA (`labtree/web/`)**: Single-load vanilla HTML/CSS/JS — zero npm, zero webpack, zero CDN calls. Projects can optionally override files locally under `.experiments/static/`.
- **Atomic Persistence (`CockpitStore`)**: Every mutation acquires an exclusive cross-process `flock` (`.state.lock`), validates optimistic CAS `expected_rev`, writes via `mkstemp → fsync → os.replace`, and appends an audit record to `session_events.jsonl`.
- **Single-File Offline Export**: `labtree export --out report.html` (or clicking **导出 / Export**) bundles HTML + CSS + JS + snapshot JSON into one self-contained interactive file you can share in Slack, email, or PRs.

---

## 🤖 Built for Multi-Session Agentic Research

When multiple AI coding sessions (Codex, Antigravity, Claude Code) work on the same research repo, LabTree acts as the shared visual control plane:

```bash
# 1. Start of any agent session: load the full research picture in <=500 tokens
labtree brief

# 2. Claim ownership of a branch so sibling sessions don't collide
labtree session claim \
  --session-id "Codex:budget-runner" \
  --harness codex \
  --branch br_budget \
  --intent "Running 2x2 local thinking budget calibration"

# 3. Record divergent branches & concrete findings (CAS-protected via --expected-rev)
labtree branch create \
  --title "8K Intermediate Thinking Cap" \
  --parent-id br_budget \
  --status planned \
  --rationale "Check whether 8K cap captures 90% of unlimited gains at half the latency"

labtree branch add-finding \
  --id br_budget \
  --finding "Unlimited 30m reached 46.2% (12/26) vs 28% 4K baseline at $0 cloud cost"

# 4. Sync read-only metrics & adopt newly discovered runs
labtree pull
labtree node adopt --id B1_8K_PILOT --branch-id br_budget

# 5. Structured handoff when wrapping up a session
labtree session handoff \
  --session-id "Codex:budget-runner" \
  --branch-id br_budget \
  --summary "26/50 complete, strong positive signal (+18pp)" \
  --next-step "Wait for 50/50 completion, then unlock B2/B3"

# 6. Validate project.json, DAG acyclicity, node refs & zero-.md hygiene
labtree doctor

# 7. Export self-contained offline HTML report
labtree export --out report.html
```

### 🧠 Official Agent Skill (`skills/labtree-cockpit/`)

LabTree ships with a ready-to-use Agent Skill under [`skills/labtree-cockpit/`](skills/labtree-cockpit) so **Codex, Antigravity, and Claude Code** can triage any messy existing experiment repository in one shot (zero manual form-filling, zero `.md` pollution) and stay synchronized across parallel sessions:

```bash
# Install for Antigravity
cp -R skills/labtree-cockpit ~/.gemini/config/skills/

# Install for Codex / Claude Code (or link into repo `.agents/skills/`)
cp -R skills/labtree-cockpit ~/.codex/skills/
```

What's inside the skill:
- [`SKILL.md`](skills/labtree-cockpit/SKILL.md): End-to-end onboarding workflow, multi-session CLI sync protocol (`brief` → `session claim` → `branch` → `handoff`), read-only SSH safety rules, and clean division of responsibility alongside forensic audit ledgers (`experiment-ledger`).
- [`scripts/triage_scan.py`](skills/labtree-cockpit/scripts/triage_scan.py): Zero-dependency read-only scanner that discovers run summaries, numeric metric keys, training/eval scripts, and external ledger events in any chaotic repo:
  ```bash
  python3 skills/labtree-cockpit/scripts/triage_scan.py --repo /path/to/your-repo
  ```
- [`references/adapter-and-sync-guide.md`](skills/labtree-cockpit/references/adapter-and-sync-guide.md): Declarative `project.json` templates (`local_json`, `ssh_readonly`, `scalar`), custom `ProjectAdapter` skeleton, and conditional `AGENTS.md` sync rules (activates only when `.experiments/state.json` exists).

---

## 🔌 Pluggable Adapters

Configure your adapter declaratively in `.experiments/project.json`:

| Adapter | Config Key | What It Does |
| :--- | :--- | :--- |
| **`local_json`** | `"adapter": "local_json"` | Scans local `runs/*/summary.json`, updates registered nodes, surfaces unadopted runs, and reads `.experiment-ledger/events.jsonl` read-only. |
| **`ssh_readonly`** | `"adapter": "ssh_readonly"` | Probes a remote Linux/GPU box over SSH (`BatchMode=yes`, `ConnectTimeout=8`) using an AST-audited read-only script reading only `summary.json`, `queue-status.json`, and `/proc/<pid>`. |
| **`demo`** | `"adapter": "demo"` | Self-contained research scenario with progressive simulated sync ticks. |
| **`generic`** | `"adapter": "generic"` | Pure manual/CLI branch tree with zero external probes. |
| **Custom** | `"adapter": "my_adapter:MyAdapter"` | Subclass `labtree.ProjectAdapter` in ~40 lines for Slurm, Kubernetes, W&B exports, or bespoke eval harnesses. |

### Runnable Examples

- [`examples/local_benchmark`](examples/local_benchmark): Complete local JSON benchmark setup with an unadopted `LR_WARMUP_PILOT` run ready to sync and adopt:
  ```bash
  labtree open --dir examples/local_benchmark
  ```
- [`examples/ssh_cluster_template`](examples/ssh_cluster_template): Drop-in declarative read-only SSH GPU cluster configuration.

---

## ⌨️ Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `/` | Focus live branch / rationale / node search |
| `1` `2` `3` | Switch tabs (Branch Tree / Metric Compare / Queues & Graveyard) |
| `n` | Create a new branch |
| `r` | Trigger read-only live refresh |
| `t` | Toggle Dark / Light theme |
| `l` | Toggle English / 中文 UI language |
| `c` | Copy `<=500`-token structured research brief to clipboard |
| `-` `+` `0` | Zoom canvas out / in / reset 100% (plus `⌘/Ctrl + Wheel` & drag-to-pan) |
| `Esc` | Close drawer / modal or clear search |
| `?` | Show keyboard shortcut cheat sheet |

---

## 🛡️ Security & Concurrency Guarantees

1. **Loopback-Only Binding**: `labtree open` strictly rejects non-loopback hosts (`0.0.0.0`, external IPs) and validates `Origin` headers on every `POST` mutation (HTTP `403` on cross-origin requests).
2. **100% Read-Only Remote Probes**: `SshReadOnlyAdapter` never uses `shell=True`, strictly validates `ssh_host` against `^[A-Za-z0-9._@-]{1,128}$`, and executes a fixed `READONLY_SSH_PROBE` verified by an AST unit test (`tests/test_adapters.py`) to import only `{json, sys, time, pathlib}` with zero write/signal/exec calls.
3. **Zero Lost Updates Under Concurrency**: Cross-process `flock` + optimistic CAS `expected_rev` (HTTP `409` / CLI exit code `2`) prevents silent overwrites when humans and multiple AI agents edit simultaneously.
4. **DAG Cycle Prevention**: Reparenting a branch onto itself or any descendant is rejected atomically.

---

## 🧪 Testing

```bash
# Run full unit, concurrency, AST security, CLI, API, and browser E2E suite
python3 -m unittest discover -s tests -p "test_*.py" -v

# Syntax-check frontend JS
node --check labtree/web/app.js
```

---

## 🤝 Contributing & License

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) first.

Released under the [MIT License](LICENSE).
