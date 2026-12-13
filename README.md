<div align="center">

# 🌳 LabTree

**面向 Agentic Research / 多会话 Harness 的零依赖科研记忆（Research Memory）与可视化实验分支树作战台**

*MLflow 与 W&B 只画指标曲线 —— LabTree 既是一棵让你一眼看懂**发散假设、变轨因果、活态队列与作废墓地**的可视化分支树，也是一套专为科研场景打造的**零依赖 Research Memory**（记录现象、结果、操作行为与随新证据演化的信念，自带 CLI、原生 stdio MCP 与 Codex 写路径 Hook）。*

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![零外部依赖](https://img.shields.io/badge/%E5%A4%96%E9%83%A8%E4%BE%9D%E8%B5%96-0-10b981?style=flat-square)](#为什么需要-labtree)
[![Stdio MCP 内置](https://img.shields.io/badge/MCP-stdio%20%E9%9B%B6%E4%BE%9D%E8%B5%96-6366f1?style=flat-square)](#原生-stdio-mcp-服务器与-codex-写路径-hook)
[![MIT License](https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square)](LICENSE)
[![SSH 100% 只读](https://img.shields.io/badge/%E8%BF%9C%E7%AB%AF%20SSH-100%25%20%E5%8F%AA%E8%AF%BB-f59e0b?style=flat-square)](#安全与并发保障)

**简体中文** | [English](README_EN.md)

<br />

<img src="docs/assets/demo-dark-tree.png" alt="LabTree 深色模式 — 发散式实验分支树" width="100%" />

</div>

---

## 为什么需要 LabTree？

在真实的大模型评测、RL 训练或 Agentic Research 中——尤其是当你同时开着**多个 Codex / Antigravity / Claude Code 会话**、跑着**多条远端 GPU 队列**时——实验从来不是一条整齐的直线，而是剧烈发散的树状图：

- **P0 主线对照矩阵**正在集群上实时推进；
- **支线烟测**中途暂停让路给主线；
- **构想中的新分支**还在等上游判定门槛，尚未启动；
- **被证伪放弃的死胡同**记录着宝贵的踩坑结论；
- **已作废的旧口径数字**（如联网泄露、坏容器、双轮拼凑）如果不显式隔离，很快就会误导新会话做出错误对比。

现有工具在这块几乎是空白：

| 维度 | MLflow / W&B / TensorBoard | 手写 Markdown 记录 | **🌳 LabTree** |
| :--- | :--- | :--- | :--- |
| **发散假设与变轨因果** | 扁平 Run 列表 + Loss 曲线 | 线性大段文字，迅速过时失真 | **横向发散实验分支树**（依据 / 改动 / 关键发现 / 判定门槛） |
| **暂停与未开始的构想** | 只能记录已跑过的 Run | 散落在聊天记录和临时 TODO 里 | **一等公民状态**（`running` / `planned` / `paused` / `abandoned`）+ 页面直接增删改 |
| **旧口径陷阱隔离** | 混在排行榜里，容易误比 | 沉在旧 Commit 里反复踩坑 | **专属作废墓地解惑卡**（「旧假象 vs 核查真相」一键隔离与恢复） |
| **多 Agent 科研记忆** | 重 SDK，无会话交接协议 | 疯狂往仓库新增 `.md` 污染代码库 | **`retain / recall / reflect` + 演化信念 + 原生 `labtree mcp` + Codex Hook** |
| **安装与运行成本** | 数据库、服务端、账号、前端构建 | 无 | **零外部依赖**（纯 Python 标准库 + 原生 SPA，1 秒启动） |
| **远端集群安全** | 需侵入训练代码 | 手动 SSH 翻日志 | **100% 只读 SSH 探针**（AST 静态审计，零写入/零发信号） |

---

## ⚡ 30 秒极速上手

### 1. 安装（零第三方依赖）

```bash
git clone https://github.com/Fly-Pluche/LabTree.git
cd LabTree
pip install -e .
```

### 2. 一键体验内置交互 Demo

无需配置任何集群或数据，直接启动带有模拟实时进度、未纳管实验发现、帕累托散点图、墓地解惑卡和深浅双主题的完整交互演示：

```bash
labtree demo
```

### 3. 接入你自己的实验仓库

```bash
cd /path/to/your-research-repo
labtree init --project MyResearch --adapter local_json
labtree open
```

> **零 `.md` 污染承诺**：`labtree init` 只会生成 `.experiments/project.json` 与 `.experiments/state.json`，绝不向你的业务仓库写入任何 Markdown 文档。

---

## ✨ 界面一览

### 深色研究看板 / 浅色论文双主题

按 **`t`** 键（或点击右上角 `☀️ / 🌙`）无缝切换深浅主题，刷新自动记忆：

<img src="docs/assets/demo-light-tree.png" alt="LabTree 浅色论文主题 — 实验分支树" width="100%" />

### 帕累托权衡散点 & 视觉记分卡

把所有实验节点放到统一坐标系下对比主指标与次级指标（如通过率 vs 云费 / GPU 小时 / 耗时），自带基线竖尺、帕累托前沿连线、小样本/烟测标识与墓地叠层开关：

<img src="docs/assets/demo-compare.png" alt="LabTree 帕累托散点与视觉记分卡" width="100%" />

### 远端活态队列、未纳管实验发现、作废墓地 & 外部账本线索

一屏掌握队列 PID/端口/进度，一键将旁路会话新跑出来的实验纳管到指定分支，集中展示「旧假象 vs 真相」防误比卡片，并只读聚合 `.experiment-ledger/events.jsonl` 历史线索：

<img src="docs/assets/demo-ops-graveyard.png" alt="LabTree 活态队列、墓地与外部账本线索" width="100%" />

---

## 🏗️ 系统架构

<img src="docs/architecture.svg" alt="LabTree 架构图" width="100%" />

- **零依赖核心引擎 (`labtree/`)**：纯 Python 3.10+ 标准库实现（`http.server` / `fcntl` / `json` / `subprocess` / `pathlib`）。
- **内嵌原生 SPA (`labtree/web/`)**：零 Node、零构建步骤、零外部 CDN；若单个项目需要定制 UI，可在 `.experiments/static/` 下覆写同名文件。
- **并发原子持久化 (`CockpitStore`)**：所有写入受跨进程 `flock`（`.state.lock`）+ 乐观锁 CAS `expected_rev` 保护，通过 `mkstemp → fsync → os.replace` 原子落盘，并自动追加事件审计到 `session_events.jsonl`。
- **单文件离线导出**：运行 `labtree export --out report.html`（或点击页面右上角「导出」），即可生成自包含的离线交互 HTML，发给同事或贴进周报双击即可交互查看。

---

## 🧠 Research Memory（v0.2）：不只是看板，更是科研向长期记忆

相比只存聊天片段的通用 Agent Memory，LabTree v0.2 在**保持零外部依赖、零数据库、零后台 LLM 成本**的前提下，补齐了完整的科研四层记忆与 `Retain / Recall / Reflect` 闭环：

1. **带证据谱系的演化信念（Research Beliefs）**：把易过时的纯文本发现升级为结构化信念（`hypothesis` → `supported` → `weakened` → `refuted` / `superseded`），自动追踪 `proof_count`、支持/反驳节点列表与证据日志，并在分支详情抽屉中直观展示。
2. **多信号定向召回（`labtree recall`）**：零依赖融合 **中英文 BM25（CJK bigram）+ 实验分支树祖先/后代图谱扩展 + 优先级/时效加权 + 强制 Graveyard 避坑警告**，在严格 token 预算内把最关键的历史因果递给 Agent，确保永不误比已作废旧数。
3. **零 LLM 结构化反思包（`labtree reflect`）**：无需任何模型 API Key，自动筛查**引用了已作废墓地节点的污染信念**、**证据动摇/矛盾的信念**、**小样本/口径告警**、**孤立因果节点**、**待审批的就绪分支**与**未纳管实验**，直接交给当前 Codex / Antigravity 会话复盘决策。
4. **写入防线（Memory Defense）**：所有 `state.json`、`session_events.jsonl`、离线导出 HTML 与 Codex Hook 写入前自动通过纯正则脱敏器，拦截 `sk-`、`ghp_`、`AIzaSy`、`hf_`、`AKIA`、`Bearer`、私钥块与数据库 URL 凭据，`labtree doctor` 同时提供密钥卫生巡检。

---

## 🤖 多 Agent 会话协同 CLI

多个 Codex / Antigravity / Claude Code / Cursor 会话并行推进研究时，用同一套 CLI 读写实验状态与科研记忆，彻底告别口头对齐与 `.md` 失真：

```bash
# 1. 会话开场：总览简报（<=500 token）或按主题/分支多信号召回
labtree brief
labtree recall "4K cap" --branch-id br_budget

# 2. 低摩擦记录科研行为、观察或变轨（自动脱敏）
labtree retain "暂停 guided_smoke 队列，为 P0 2x2 矩阵让出 4 张 GPU" \
  --kind action --branch-id br_guided --session-id "Codex:budget-runner"

# 3. 沉淀或演化带证据谱系的研究信念（自动维护 proof_count 与状态演化）
labtree belief upsert \
  --id bel_4k_cap_bottleneck \
  --claim "解除 4K 思维上限可显著拉升本地 27B 通过率" \
  --branch-id br_budget \
  --evidence-kind support --evidence-node B1_UNLIM_30M \
  --evidence-note "Unlimited·30m 已跑出 46.2% (12/26) vs 28% 基线"

# 4. 认领分支 / 生长发散分支 / 追加发现（支持 --expected-rev 防并发覆盖）
labtree session claim \
  --session-id "Codex:budget-runner" \
  --harness codex \
  --branch br_budget \
  --intent "运行 2x2 本地思考预算校准矩阵"

labtree branch create \
  --title "8K 中间档思考上限" \
  --parent-id br_budget \
  --status planned \
  --rationale "验证 8K 上限能否以一半耗时拿到无上限 90% 的收益"

labtree branch add-finding \
  --id br_budget \
  --finding "无上限 30m 已跑出 46.2% (12/26)，远高于 4K 基线 28%，且云费 $0"

# 5. 只读同步、零 LLM 反思复盘与结构化交接
labtree pull
labtree node adopt --id B1_8K_PILOT --branch-id br_budget
labtree reflect

labtree session handoff \
  --session-id "Codex:budget-runner" \
  --branch-id br_budget \
  --summary "已完成 26/50，正向信号显著 (+18pp)" \
  --next-step "等待 50/50 跑完后自动推进 B2/B3"

# 6. 诊断校验（DAG 无环、墓地信念污染、密钥脱敏卫生、零 .md 规范）与离线导出
labtree doctor
labtree export --out report.html
```

---

## 🔌 原生 stdio MCP 服务器与 Codex 写路径 Hook

### 1. 零依赖原生 MCP（`labtree mcp`）

LabTree 内置纯 Python 标准库实现的 JSON-RPC 2.0 stdio MCP 服务器，暴露 `labtree_recall`、`labtree_reflect`、`labtree_retain`、`labtree_belief_upsert`、`labtree_branch_*`、`labtree_node_adopt`、`labtree_session_*`、`labtree_pull`、`labtree_doctor` 等 **16 个原生工具** 与 `labtree://brief` / `labtree://reflect` / `labtree://state` 三个只读资源（每个工具都支持可选 `dir` 参数，一次全局挂载即可跨仓库使用）：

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

### 2. 官方配套 Agent Skill & Codex 自动写路径 Hook（`skills/labtree-cockpit/`）

仓库自带即装即用的 Agent Skill（[`skills/labtree-cockpit/`](skills/labtree-cockpit)）和零仓库污染的全局 **Codex 生命周期 Hook**（[`skills/labtree-cockpit/hooks/`](skills/labtree-cockpit/hooks)）：

```bash
# 安装 Agent Skill 到 Antigravity / Codex / Claude Code
cp -R skills/labtree-cockpit ~/.gemini/config/skills/
cp -R skills/labtree-cockpit ~/.codex/skills/

# 一键合并安装全局 Codex 写路径 Hook（安全保留原有 hooks.json，绝不污染业务仓库）
python3 skills/labtree-cockpit/hooks/install_codex_hook.py
# 安装后在交互式 Codex 中执行一次 `/hooks` 确认信任并启用
```

内置文件说明：
- [`SKILL.md`](skills/labtree-cockpit/SKILL.md)：混乱仓库 4 步一键盘点接入流程、Research Memory 多会话协同协议、远端 SSH 100% 只读红线，以及与 `experiment-ledger` 的清晰分工边界。
- [`hooks/labtree_writepath_hook.py`](skills/labtree-cockpit/hooks/labtree_writepath_hook.py)：纯标准库、`<30ms` 轻量 Hook——`SessionStart` 自动注入精炼简报与墓地警告、`PostToolUse` 静默追踪实质实验操作（自动识别 CLI 与 MCP 同步，并内置命令脱敏）、`Stop` 仅在漏同步时精确提醒一次（双重防死循环锁；非 LabTree 仓库零噪声静默退出）。
- [`hooks/install_codex_hook.py`](skills/labtree-cockpit/hooks/install_codex_hook.py)：幂等安全安装脚本（附 [`codex-hooks.example.json`](skills/labtree-cockpit/hooks/codex-hooks.example.json) 模板）。
- [`scripts/triage_scan.py`](skills/labtree-cockpit/scripts/triage_scan.py)：零依赖只读盘点脚本，自动识别本地结果 JSON、指标字段、训练/评测脚本与外部账本：
  ```bash
  python3 skills/labtree-cockpit/scripts/triage_scan.py --repo /path/to/your-repo
  ```
- [`references/adapter-and-sync-guide.md`](skills/labtree-cockpit/references/adapter-and-sync-guide.md)：`project.json` 声明式配置模板、自定义 Adapter 骨架与 Codex/AGY 条件同步规则片段。

---

## 🔌 插件化 Adapter 生态

在 `.experiments/project.json` 中通过 `"adapter"` 一行切换数据源：

| Adapter | 配置值 | 说明 |
| :--- | :--- | :--- |
| **`local_json`** | `"local_json"` | 扫描本地 `runs/*/summary.json`，更新已知节点、发现未纳管实验，并只读读取 `.experiment-ledger/events.jsonl`。 |
| **`ssh_readonly`** | `"ssh_readonly"` | 通过 SSH（`BatchMode=yes`）执行经过 AST 安全审计的纯只读探针，只读 `summary.json`、`queue-status.json` 与 `/proc/<pid>`。 |
| **`demo`** | `"demo"` | 零配置内置交互演示，每次点击同步都会推进模拟进度。 |
| **`generic`** | `"generic"` | 纯本地/CLI 分支树模式，不触发任何外部探测。 |
| **自定义 Adapter** | `"my_adapter:MyAdapter"` | 约 40 行代码继承 `labtree.ProjectAdapter`，即可对接 Slurm、K8s 或自定义评测框架。 |

### 内置可运行示例

- [`examples/local_benchmark`](examples/local_benchmark)：本地 JSON 同步示例（内置 1 个待采纳的 `LR_WARMUP_PILOT` 实验）：
  ```bash
  labtree open --dir examples/local_benchmark
  ```
- [`examples/ssh_cluster_template`](examples/ssh_cluster_template)：开箱即用的只读 SSH GPU 集群配置模板。

---

## ⌨️ 常用快捷键

| 按键 | 功能 |
| :--- | :--- |
| `/` | 聚焦实时搜索（分支标题 / 依据 / 节点） |
| `1` `2` `3` | 切换主视图（实验分支树 / 指标对比 / 远端队列 & 墓地） |
| `n` | 新建实验分支 |
| `r` | 触发只读实测刷新 |
| `t` | 切换深色 / 浅色主题 |
| `l` | 切换英文 / 中文界面语言 |
| `c` | 复制 ≤500-token 研究简报到剪贴板 |
| `-` `+` `0` | 画布缩放 / 重置 100%（支持 `⌘/Ctrl + 滚轮` 与拖拽空白平移） |
| `Esc` | 关闭抽屉 / 弹窗或清空搜索 |
| `?` | 打开快捷键面板 |

---

## 🛡️ 安全与并发保障

1. **严格本机回环**：`labtree open` 拒绝绑定 `0.0.0.0` 或外部地址；所有 `POST` 写接口严格校验本机 `Origin`（跨站请求返回 `403`）。
2. **100% 远端只读红线**：`SshReadOnlyAdapter` 绝不使用 `shell=True`，严格正则校验 `ssh_host`，且 `READONLY_SSH_PROBE` 受 `tests/test_adapters.py` 的 AST 静态测试约束——仅允许导入 `{json, sys, time, pathlib}`，禁止一切文件写入、删除、发信号或子进程调用。
3. **跨进程并发零丢更新**：跨进程 `flock` + 乐观锁 `expected_rev`（冲突返回 HTTP `409` / CLI 退出码 `2`），多人与多 Agent 同时写状态绝不静默覆盖。
4. **严格防环保护**：挂载分支时自动检测并阻断环路（不允许挂到自身或后代下）。
5. **写入脱敏防线（Memory Defense）**：写入 `state.json`、`session_events.jsonl`、离线导出 HTML 与 Codex Hook 前自动脱敏 API Key、GitHub/HF Token、Bearer 凭据、私钥块与数据库 URL 密码，`labtree doctor` 内置密钥巡检。

---

## 🧪 运行测试

```bash
# 运行全部单元测试、跨进程并发测试、AST 只读安全审计、CLI/API 与真实浏览器 E2E 测试
python3 -m unittest discover -s tests -p "test_*.py" -v

# 校验前端 JS 语法
node --check labtree/web/app.js
```

---

## 🤝 参与贡献与开源协议

欢迎提交 Issue 与 Pull Request！贡献前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

本项目基于 [MIT License](LICENSE) 开源。
