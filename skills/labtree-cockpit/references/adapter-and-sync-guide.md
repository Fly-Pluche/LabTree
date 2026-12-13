# LabTree Adapter Configuration & Cross-Harness Sync Guide

## 1. Declarative `.experiments/project.json` Templates

### A. Local JSON Runs (`local_json`)
Best for local benchmarks, offline evaluations, or synced artifact folders:

```json
{
  "project": "my-project",
  "title": "My Project · Experiment Branch Tree",
  "adapter": "local_json",
  "runs_dir": "../runs",
  "summary_glob": "*/summary.json",
  "external_ledger_path": "../.experiment-ledger/events.jsonl",
  "remote_label": "Local ./runs",
  "refresh_button_label": "刷新本地实测",
  "primary_metric": {
    "kind": "ratio",
    "numerator_key": "passed",
    "denominator_key": "total",
    "completed_key": "completed",
    "format": "percent",
    "label": "Pass Rate",
    "higher_is_better": true
  },
  "secondary_metrics": [
    {
      "key": "avg_sec",
      "label": "耗时 s",
      "axis_label": "平均耗时 (s, 越低越好)",
      "suffix": "s",
      "decimals": 1,
      "higher_is_better": false
    }
  ],
  "small_sample_threshold": 20,
  "small_sample_label": "烟测",
  "baseline_label": "基线"
}
```

### B. Strictly Read-Only SSH Cluster (`ssh_readonly`)
Connects over `ssh -o BatchMode=yes -o ConnectTimeout=8` and executes an AST-audited read-only probe importing only `{json, sys, time, pathlib}`:

```json
{
  "project": "cluster-rl",
  "title": "Cluster RL · Experiment Branch Tree",
  "adapter": "ssh_readonly",
  "ssh_host": "gpu-node-01",
  "remote_runs_dir": "/data/exp/runs",
  "remote_queues_dir": "/data/exp/queues",
  "summary_filename": "summary.json",
  "queue_status_filename": "queue-status.json",
  "timeout_sec": 8,
  "remote_label": "SSH gpu-node-01 (只读)",
  "refresh_button_label": "刷新远端 (只读)"
}
```

### C. Scalar Primary Metric (e.g., direct F1 / Elo / Reward score)
When runs report a precomputed scalar float metric (`kind: "scalar"`) instead of `numerator/denominator`:

```json
"primary_metric": {
  "kind": "scalar",
  "numerator_key": "avg3_pct",
  "format": "scalar",
  "label": "avg@3",
  "unit": "%",
  "higher_is_better": true
}
```

---

## 2. Custom `ProjectAdapter` Skeleton (~35 lines)

Place `my_adapter.py` inside `.experiments/` and set `"adapter": "my_adapter:MyAdapter"` in `project.json`:

```python
from pathlib import Path
from typing import Any
from labtree.adapters.local_json import LocalJsonAdapter

class MyAdapter(LocalJsonAdapter):
    def pull_live(self, state: dict[str, Any]) -> dict[str, Any]:
        # Strictly read-only probe returning queues, node_updates, ghost_queues, discovered_nodes
        return super().pull_live(state)

    def classify_node_outcome(self, node: dict[str, Any]) -> dict[str, str] | None:
        if node.get("priority") == "P0" and node.get("status") == "completed":
            return {"text": "P0 冠军", "tone": "done"}
        return None
```

---

## 3. Cross-Harness Conditional Sync Rules

### Antigravity (`~/.gemini/config/rules/labtree-cockpit.md`)
Uses `trigger: model_decision` so it activates **only** when the active workspace contains `.experiments/state.json` or the user asks to onboard/inspect LabTree.

### Codex (`~/.codex/AGENTS.md`)
Add this minimal conditional block (zero overhead on repos without `.experiments/state.json`):

```markdown
## LabTree 实验分支树联动（条件触发）

- 仅当当前工作区存在 `.experiments/state.json` 时触发；无该文件时忽略本节，切勿在业务仓库新增 `.md` 文档。
- 开工前先运行 `labtree brief` 对齐当前 P0 问题、分支状态与活跃会话（≤500 tokens）。
- 启动新实验或认领分支前，运行 `labtree session claim --session-id "Codex:<short_id>" --harness codex --branch <branch_id> --intent "..."`；沉淀关键变轨/发现用 `labtree branch create` / `labtree branch add-finding`（携带 `--expected-rev` 防并发覆盖）。
- 收尾时运行 `labtree session handoff --session-id "Codex:<short_id>" --branch-id <branch_id> --summary "..." --next-step "..." --close`。
- 若配置了远端 SSH Adapter，严禁修改或终止远端进程，仅可调用只读 `labtree pull`。
```

---

## 4. Handling CAS Conflicts (`exit 2` / HTTP `409`)

When two sessions edit `.experiments/state.json` simultaneously:
1. The second writer receives `ConflictError` (`exit 2` in CLI, `409` in HTTP) along with `current_rev`.
2. Re-run `labtree brief --json` to inspect what the sibling session changed.
3. Re-submit the mutation with `--expected-rev <current_rev>` only if it does not contradict the sibling's update.
