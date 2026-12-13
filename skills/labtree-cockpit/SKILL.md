---
name: labtree-cockpit
description: 为任意混乱的实验仓库一键盘点并接入 LabTree 可视化实验分支树作战台（零 .md 污染、零手工填表），并在多会话 Codex / Antigravity 协同研究时通过 labtree CLI 同步分支、关键发现、会话认领与交接。Use when onboarding a messy experiment repo to LabTree, visualizing divergent hypotheses / pivots / graveyard traps, or syncing multi-session experiment state in repos with `.experiments/state.json`.
---

# LabTree Visual Experiment Cockpit

用 **LabTree** 把混乱的实验脚本、散落日志、多会话旁路改动与远端集群状态，收拢为一棵人类一眼看懂、Agent 几百 token 就能对齐的**横向发散实验分支树**（`http://127.0.0.1:8765`）。

**核心原则：零手工填表、零 `.md` 污染、远端 100% 只读。**

---

## 与现有工具的明确分工边界

| 维度 | **`labtree-cockpit`（本技能）** | `experiment-ledger` | `working-state-ledger` |
| :--- | :--- | :--- | :--- |
| **定位** | **实时可视化作战台（Control Plane）** | **不可篡改取证账本（Forensic Archive）** | **短程防失忆约束账本（Guardrails）** |
| **回答的问题** | 我现在在做什么？为什么在这里变轨？哪些分支正在跑/暂停/未开始？谁占着队列？哪些旧数已作废？ | 某条里程碑结论的 SHA-256 证据指纹、前置依赖（`refs`）与事后归因是什么？ | 本轮编码会话不能违背哪些用户硬约束与已踩过的死路？ |
| **数据位置** | `.experiments/{project.json,state.json}` | `.experiment-ledger/events.jsonl` | `.agent-state/ledger.md` |
| **协作方式** | LabTree **只读**读取 `.experiment-ledger/events.jsonl`，在 Tab 3 展示「外部记录线索」，一键转分支；不反向改写账本。 | 仅在重大里程碑、发版口径或需要防篡改取证时记录；不做实时看板。 | 保持 ≤500 tokens 的工程/交互约束，不替代实验树。 |

> **一句话分界**：日常看全局、管分支、盯队列、跨会话交接 → **LabTree**；重大结论需要不可篡改取证链 → **`experiment-ledger`**（两者互补，互不覆盖）。

---

## 场景 A：对已有混乱实验仓库「一键盘点接入」

当用户说“帮我把这个混乱的实验仓库整理进可视化分支树 / 接入 LabTree”时，严格按 5 步自动完成（不要让用户手填表）：

### 第 1 步：只读盘点（零侵入）
从本技能所在目录运行自带的零依赖扫描脚本（相对路径 `scripts/triage_scan.py`）：
```bash
python3 scripts/triage_scan.py --repo /path/to/repo
```
根据输出的 JSON，只读抽样关键结果文件（`summary.json`、报告、训练/评测脚本、已有 `.experiment-ledger/events.jsonl` 或历史对话纪要），还原出：
1. **研究北极星（P0 核心问题 + 证伪条件）**；
2. **发散分支树**（根基线 → 已完赛 / 进行中 / 暂停 / 计划未开始 / 已放弃的各条子分支，每条填清 `rationale` 依据、`changes` 改动、`findings` 关键发现、`decision_gate` 判定门槛）；
3. **关键实验节点**（准确指标、样本量、口径 caveats）；
4. **作废墓地（Graveyard）**（任何因数据泄露、坏容器、双轮拼凑、协议变更而作废的旧数，必须标 `is_graveyard: true` 并写清 `old_vs_truth` 的「旧假象 vs 真相」）。

### 第 2 步：初始化 `.experiments/`（零 `.md` 污染）
```bash
labtree init --dir /path/to/repo --project <ProjectName> --adapter local_json
```
- 如需对接远端只读 SSH 机器，选 `--adapter ssh_readonly` 并配置 `project.json`（详见 [references/adapter-and-sync-guide.md](references/adapter-and-sync-guide.md)）。
- **严禁**在目标业务仓库中新增任何 `.md` 说明文档。

### 第 3 步：写入结构化 `state.json` 并选对卡片视图
优先用 `labtree` CLI 或原子写入 `.experiments/state.json`，按分支性质为每条分支选定最易读的 `view_kind`：
- `baseline_bars`：多方案横向基线对比（自动标出最优与异常高亮）；
- `matrix_2x2`：双因子 2×2 正交消融矩阵；
- `smoke_list`：小样本快筛/烟测对照清单；
- `metric_table`：多维指标精炼对比表；
- `summary`：规划中 / 暂停 / 放弃 / 常规阶段分支。

### 第 4 步：体检校验、启动本机看板并端到端核验
```bash
# 先用 doctor 校验 project.json / 分支树无环 / 节点引用 / 零 .md 卫生
labtree doctor --dir /path/to/repo

# 如 8765 已被占用，自动顺延或显式指定端口（如 --port 8766）
labtree open --dir /path/to/repo/.experiments --port 8765 --no-browser
```
先验证 `GET /api/health` 返回 `200 OK`、如有 Adapter 则执行 `labtree pull` 核验同步无报错，再用内置 `browser` 子代理打开页面确认分支树、对比页、队列与墓地页均无报错、文字无遮挡后，将本机 URL 交付给用户。

---

## 场景 B：多会话协同与 Research Memory（Codex / Antigravity / Claude Code）

只要目标工作区存在 `.experiments/state.json`，任意新开会话都可以把 LabTree 当作**科研向长期记忆（Research Memory）**，通过 **CLI** 或 **零依赖原生 MCP（`labtree mcp`）** 读写现象、行为、演化信念与分支状态：

1. **开场对齐 & 多信号召回（≤500 tokens）**：
   ```bash
   labtree brief --dir <repo>
   # 按主题/分支定向召回（BM25 + 分支树祖先/后代图谱 + 强制注入 Graveyard 避坑警告）
   labtree recall "4K cap" --branch-id <bid> --dir <repo>
   ```
2. **开工认领（防撞车）**：
   ```bash
   labtree session claim --dir <repo> \
     --session-id "<Harness>:<id>" --harness <codex|antigravity|claude_code|cursor|cli|mcp> \
     --branch <branch_id> --intent "简述本会话目标"
   ```
3. **关键动作、演化信念与分支沉淀（自动脱敏 + CAS 防覆盖）**：
   - 记录科研行为/观察/变轨：`labtree retain "暂停队列让路给 P0 矩阵" --kind action --branch-id <bid> --session-id "<Harness>:<id>"`
   - 创建或演化带证据谱系的信念：`labtree belief upsert --id <bel_id> --claim "..." --evidence-kind support --evidence-node <nid> --expected-rev <rev>`
   - 新开假设分支 / 追加发现：`labtree branch create|add-finding --dir <repo> ... --expected-rev <rev>`
   - 拉取只读实测 / 纳管新发现：`labtree pull --dir <repo>` / `labtree node adopt --dir <repo> --id <nid> --branch-id <bid>`
   - 若遇到退出码 `2`（CAS `rev` 冲突），先重新 `labtree brief --json` 拿最新 `rev`，确认无语义冲突后重试。
4. **阶段复盘（零 LLM 反思包）与收尾交接**：
   ```bash
   # 检查引用了作废墓地节点的污染信念、证据动摇的信念、小样本风险与未纳管实验
   labtree reflect --dir <repo>

   labtree session handoff --dir <repo> \
     --session-id "<Harness>:<id>" --branch-id <branch_id> \
     --summary "本轮结论" --next-step "下一步判定" --close
   ```

### 附：零仓库污染的 Codex 自动提醒 Hook 与原生 MCP

- **Codex 写路径 Hook（[`hooks/labtree_writepath_hook.py`](hooks/labtree_writepath_hook.py)）**：装在全局 `~/.codex/hooks/` 下，不向任何业务仓库写文件；对非 LabTree 仓库静默退出 `{}`；在 LabTree 仓库中自动于 `SessionStart` 注入精炼简报、`PostToolUse` 静默追踪实质实验改动、`Stop` 仅在漏同步时精确提醒一次（双重防死循环保护）。一键合并安装：
  ```bash
  python3 hooks/install_codex_hook.py
  # 然后在交互式 Codex 中运行一次 /hooks 确认信任启用
  ```
- **零依赖原生 MCP（`labtree mcp`）**：在任意支持 stdio MCP 的客户端（Codex / Antigravity / Claude Code / Cursor）配置命令 `labtree mcp`，即可直接调用 `labtree_recall`、`labtree_reflect`、`labtree_retain`、`labtree_belief_upsert`、`labtree_branch_*`、`labtree_session_*`、`labtree_pull` 等 16 个原生工具。

---

## 安全红线（绝不可违背）

1. **远端 100% 只读**：任何针对远端 SSH 机器的探测与刷新只能读取状态文件、摘要 JSON 与 `/proc/<pid>`，严禁写入远端文件、修改配置、发送信号或终止任何实验进程。
2. **仅本机回环**：看板服务严格绑定 `127.0.0.1` / `localhost`，绝不暴露 `0.0.0.0`。
3. **不虚构数字**：所有写入 `state.json` 的指标必须来自实测文件或可追溯报告；尚未运行的分支或节点必须如实标为 `planned` / `queued` 并留空指标。
4. **离线分享**：需要外发周报或跨机查看时，运行 `labtree export --dir <repo> --out <path.html>` 导出单文件只读交互快照。
