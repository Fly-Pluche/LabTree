<div align="center">

# 🌳 LabTree

**Zero-dependency Research Memory, visual experiment branch tree & multi-agent cockpit.**

*MLflow and W&B plot curves — LabTree is both an interactive **divergent experiment branch tree** (why you pivoted, what is running/paused/unstarted, which old numbers belong in the graveyard) and a **zero-dependency Research Memory** (tracking phenomena, outcomes, agent actions, and evolving evidence-backed beliefs via CLI, native stdio MCP, and Codex lifecycle hooks).*

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-10b981?style=flat-square)](#why-labtree)
[![Stdio MCP Built-in](https://img.shields.io/badge/MCP-zero--dep%20stdio-6366f1?style=flat-square)](#native-stdio-mcp-server--codex-write-path-hook)
[![License: MIT](https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square)](LICENSE)
[![Read-Only Remote Safe](https://img.shields.io/badge/remote%20SSH-100%25%20read--only-f59e0b?style=flat-square)](#security--concurrency-guarantees)

[简体中文](README.md) | **English**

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
| **Multi-Agent Research Memory** | Heavy SDKs, no session handoff | Pollutes repo with `.md` files | **`retain / recall / reflect` + evolving Beliefs + `labtree mcp` + Codex Hook** |
| **Setup & Dependencies** | Servers, DBs, cloud accounts, Node builds | None | **0 runtime dependencies** (Python stdlib + vanilla SPA, runs in <1s) |
| **Remote Cluster Safety** | Agents run inside training jobs | Manual SSH copy-paste | **100% read-only SSH probe** (AST-audited, zero writes/signals) |

---

## ⚡ 30-Second Quickstart

### 1. Install (Zero External Dependencies)

```bash
git clone https://github.com/Fly-Pluche/LabTree.git
cd LabTree
pip install -e .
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

## 🧠 Research Memory (v0.2): Beyond Dashboards

While keeping **zero external dependencies, zero databases, and zero background LLM costs**, LabTree v0.2 adds a full research-oriented memory loop (`Retain / Recall / Reflect`):

1. **Evidence-Backed Research Beliefs**: Evolve hypotheses as evidence arrives (`hypothesis` → `supported` → `weakened` → `refuted` / `superseded`) with automatic `proof_count`, `supporting_nodes`, `contradicting_nodes`, and inline UI inspection inside the Branch Drawer.
2. **Multi-Signal Recall (`labtree recall`)**: Zero-dependency **EN + CJK bigram BM25 + branch DAG ancestor/child graph expansion + priority/recency weighting + guaranteed Graveyard safety warnings** within a strict character/token budget.
3. **Zero-LLM Reflection Packet (`labtree reflect`)**: Deterministically flags **beliefs citing invalidated Graveyard runs**, **contradicted/weakened beliefs**, **small-sample caveats**, **orphan causal nodes**, **ready planned branches**, and **unadopted discovered runs** for the active agent or researcher to resolve.
4. **Memory Defense (Write-Path Redaction)**: Automatically scrubs API keys (`sk-`, `ghp_`, `AIzaSy`, `hf_`, `AKIA`), `Bearer` tokens, PEM private keys, and URL passwords before writing `state.json`, `session_events.jsonl`, offline HTML exports, or hook trackers — verified by `labtree doctor`.

---

## 🤖 Built for Multi-Session Agentic Research

When multiple AI coding sessions (Codex, Antigravity, Claude Code, Cursor) work on the same research repo, LabTree acts as both the visual control plane and shared Research Memory:

```bash
# 1. Start of any agent session: load brief (<=500 tokens) or query-focused recall
labtree brief
labtree recall "4K cap" --branch-id br_budget

# 2. Low-friction action/observation/pivot capture (with automatic secret redaction)
labtree retain "Paused guided_smoke via SIGSTOP to free 4 GPUs for P0 2x2 matrix" \
  --kind action --branch-id br_guided --session-id "Codex:budget-runner"

# 3. Create or evolve evidence-backed Research Beliefs
labtree belief upsert \
  --id bel_4k_cap_bottleneck \
  --claim "Removing the 4K thinking cap significantly lifts local 27B pass rate" \
  --branch-id br_budget \
  --evidence-kind support --evidence-node B1_UNLIM_30M \
  --evidence-note "Unlimited·30m reached 46.2% (12/26) vs 28% anchor"

# 4. Claim ownership & record divergent branches / findings (CAS-protected via --expected-rev)
labtree session claim \
  --session-id "Codex:budget-runner" \
  --harness codex \
  --branch br_budget \
  --intent "Running 2x2 local thinking budget calibration"

labtree branch create \
  --title "8K Intermediate Thinking Cap" \
  --parent-id br_budget \
  --status planned \
  --rationale "Check whether 8K cap captures 90% of unlimited gains at half the latency"

labtree branch add-finding \
  --id br_budget \
  --finding "Unlimited 30m reached 46.2% (12/26) vs 28% 4K baseline at $0 cloud cost"

# 5. Sync read-only metrics, run zero-LLM reflection & hand off cleanly
labtree pull
labtree node adopt --id B1_8K_PILOT --branch-id br_budget
labtree reflect

labtree session handoff \
  --session-id "Codex:budget-runner" \
  --branch-id br_budget \
  --summary "26/50 complete, strong positive signal (+18pp)" \
  --next-step "Wait for 50/50 completion, then unlock B2/B3"

# 6. Validate DAG integrity, graveyard belief leaks, secret hygiene & export offline HTML
labtree doctor
labtree export --out report.html
```

---

## 🔌 Native Stdio MCP Server & Codex Write-Path Hook

### 1. Zero-Dependency Stdio MCP (`labtree mcp`)

LabTree includes a stdlib-only JSON-RPC 2.0 stdio MCP server exposing **16 native tools** (`labtree_brief`, `labtree_recall`, `labtree_reflect`, `labtree_retain`, `labtree_belief_*`, `labtree_branch_*`, `labtree_node_adopt`, `labtree_session_*`, `labtree_pull`, `labtree_doctor`) and 3 read-only resources (`labtree://brief`, `labtree://reflect`, `labtree://state`). Every tool accepts an optional `dir` override so one global MCP entry works across all research repos:

```json
{
  "mcpServers": {
    "labtree": {
      "command": "labtree",
      "args": ["mcp"]
    }
  }
}
```

### 2. Official Agent Skill & Codex Write-Path Hook (`skills/labtree-cockpit/`)

LabTree ships with a ready-to-use Agent Skill ([`skills/labtree-cockpit/`](skills/labtree-cockpit)) plus a zero-repo-pollution global **Codex lifecycle hook** ([`skills/labtree-cockpit/hooks/`](skills/labtree-cockpit/hooks)):

```bash
# Install Agent Skill for Antigravity / Codex / Claude Code
cp -R skills/labtree-cockpit ~/.gemini/config/skills/
cp -R skills/labtree-cockpit ~/.codex/skills/

# Idempotently install the global Codex write-path hook (preserves existing hooks.json)
python3 skills/labtree-cockpit/hooks/install_codex_hook.py
# Then run `/hooks` once inside interactive Codex to review and trust the hooks
```

What's inside the skill:
- [`SKILL.md`](skills/labtree-cockpit/SKILL.md): End-to-end onboarding workflow, Research Memory multi-session protocol, read-only SSH safety rules, and clean division of responsibility alongside forensic audit ledgers (`experiment-ledger`).
- [`hooks/labtree_writepath_hook.py`](skills/labtree-cockpit/hooks/labtree_writepath_hook.py): Stdlib-only `<30ms` global hook — injects a compact Research Memory brief on `SessionStart`, tracks real experiment actions silently on `PostToolUse` (recognizing both CLI & MCP syncs, redacting secrets), and reminds at most once on `Stop` with dual anti-loop guards (silent `{}` on non-LabTree repos).
- [`hooks/install_codex_hook.py`](skills/labtree-cockpit/hooks/install_codex_hook.py): Safe idempotent installer (plus [`codex-hooks.example.json`](skills/labtree-cockpit/hooks/codex-hooks.example.json)).
- [`scripts/triage_scan.py`](skills/labtree-cockpit/scripts/triage_scan.py): Zero-dependency read-only scanner for chaotic repos:
  ```bash
  python3 skills/labtree-cockpit/scripts/triage_scan.py --repo /path/to/your-repo
  ```
- [`references/adapter-and-sync-guide.md`](skills/labtree-cockpit/references/adapter-and-sync-guide.md): Declarative `project.json` templates, custom `ProjectAdapter` skeleton, and conditional `AGENTS.md` sync rules.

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
5. **Memory Defense (Write-Path Redaction)**: API keys, tokens, private keys, and URL credentials are automatically redacted before writing `state.json`, `session_events.jsonl`, offline HTML exports, or hook trackers, with a dedicated `secret_hygiene` audit in `labtree doctor`.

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
