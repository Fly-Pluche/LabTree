<div align="center">

# 🌳 LabTree

**面向 ML 研究与多会话 Agent 的零依赖科研记忆（Research Memory）与可视化实验分支树作战台**

*MLflow 与 W&B 只画指标曲线 —— LabTree 既是一棵让你一眼看懂**发散假设、变轨因果、多随机种子对照、活态队列与作废墓地**的可视化分支树，也是一套零外部依赖的**科研长期记忆系统**（Python SDK + CLI + 7 工具原生 stdio MCP + Codex/Claude Code Hook）。*

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Platform: macOS & Linux](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-64748b?style=flat-square)](#2-分钟极速上手)
[![零外部依赖](https://img.shields.io/badge/%E5%A4%96%E9%83%A8%E4%BE%9D%E8%B5%96-0-10b981?style=flat-square)](#为什么需要-labtree)
[![Stdio MCP 内置](https://img.shields.io/badge/MCP-7%20tools%20stdio-6366f1?style=flat-square)](#原生-stdio-mcp-与一键-hook-配置)
[![MIT License](https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square)](LICENSE)
[![SSH 100% 只读](https://img.shields.io/badge/%E8%BF%9C%E7%AB%AF%20SSH-100%25%20%E5%8F%AA%E8%AF%BB-f59e0b?style=flat-square)](#安全与并发保障)

**简体中文** | [English](README_EN.md) | [Changelog](CHANGELOG.md) | [Security](SECURITY.md)

<br />

<img src="docs/assets/demo-dark-tree.png" alt="LabTree 深色模式 — 发散式实验分支树" width="100%" />

</div>

---

## 为什么需要 LabTree？

无论是传统 PyTorch / ML 调参、大模型评测、RL 训练，还是同时开着多个 **Codex / Claude Code / Cursor / Antigravity** 会话并行跑实验——真实研究从来不是一条整齐的直线，而是发散的分支树：

- **P0 主线对照与多种子验证**正在集群上实时推进；
- **支线快筛**中途暂停让路给主线；
- **构想中的新分支**还在等上游判定门槛，尚未启动；
- **被证伪放弃的死胡同**记录着宝贵的踩坑结论；
- **已作废的旧口径数字**（数据泄露、坏容器、双轮拼凑）如果不显式隔离，很快就会误导新会话做出错误对比。

| 维度 | MLflow / W&B / TensorBoard | 手写 Markdown 记录 | **🌳 LabTree v0.4** |
| :--- | :--- | :--- | :--- |
| **发散假设与变轨因果** | 扁平 Run 列表 + 曲线 | 线性大段文字，迅速失真 | **横向发散分支树**（目的 / 改动 / 6 步推理链 / 判定门槛） |
| **暂停与未开始的构想** | 只能记已跑过的 Run | 散落在聊天记录与 TODO 里 | **一等公民状态**（`running` / `planned` / `paused` / `abandoned`） |
| **可比性护栏与多种子对比** | 重型后端 + 繁琐查询 | 手工抄表，混口径易误比 | **严格口径可比性审计、智能 Cohort 选择、2-Run 并排 Diff、多种子 `mean ± std`** |
| **旧口径陷阱隔离** | 混在排行榜里易误比 | 沉在旧 Commit 里反复踩坑 | **作废墓地解惑卡**（「旧假象 vs 真相」+ 自动扫描受影响信念） |
| **多项目与多 Agent 协作** | 无会话交接协议 | 疯狂新增 `.md` 污染仓库 | **单端口多项目 Hub + 沙箱报告预览 + SDK/CLI/7 工具 MCP + 防灌水 20 项 `doctor`** |
| **安装与运行成本** | 数据库、账号、前端构建 | 无 | **0 外部依赖**（Python 3.10+ 标准库 + 模块化原生 SPA，macOS / Linux 开箱即用） |

---

## ⚡ 2 分钟极速上手

> 支持 **macOS 与 Linux**（依赖 POSIX `fcntl` 跨进程锁，Python ≥ 3.10，零第三方包）。

### 1. 安装并体验零配置 Demo

```bash
git clone https://github.com/Fly-Pluche/LabTree.git
cd LabTree
pip install -e .

# 启动内置交互演示（无需任何配置）
labtree demo
```

### 2. 接入你的实验仓库（比率或标量指标均可）

```bash
# 先只读扫描已有仓库（识别 JSON / CSV / Hydra / 脚本，零写入）
labtree scan --repo /path/to/your-repo

# 方式 A：常规评测通过率项目
labtree init --dir /path/to/your-repo --project MyEval --adapter local_json

# 方式 B：PyTorch / ML 标量损失项目（越低越好）
labtree init --dir /path/to/your-repo --project ViT-Loss \
  --metric-kind scalar --metric-key val_loss --metric-label "Val Loss" --lower-is-better
```

> **零 `.md` 污染 & Git 友好**：`labtree init` 仅创建 `.experiments/{project.json,state.json}`；易变的活跃会话与忽略列表自动分流至 `.experiments/runtime.json`（自动加入 `.gitignore`），不制造多余 Git diff。

### 3. 三种零摩擦录入实验的方式

#### ① Python SDK（直接嵌入训练/评测脚本，零外部依赖）
```python
import labtree

# 一行记录
labtree.log_run(
    "cosine_lr1e4_s42",
    branch="br_lr_sweep",
    metrics={"val_loss": 0.346, "val_acc": 87.8},
    params={"lr": 1e-4, "schedule": "cosine"},
    seed=42,
    group="cosine_lr1e4",
)

# 或使用上下文管理器（自动捕获 git_commit / dirty / 启动命令 / 异常状态）
with labtree.run("cosine_lr1e4_s43", branch="br_lr_sweep", params={"lr": 1e-4}, seed=43, group="cosine_lr1e4") as r:
    r.log(val_loss=0.352, val_acc=87.4)
    r.note("Epoch 50 converged smoothly")
```

#### ② CLI 单条记录 & 批量导入（CSV / TSV / JSONL / `summary.json` / Hydra `multirun/`）
```bash
# 单条快速记录
labtree log lr_1e4_s42 -b br_lr_sweep -m val_loss=0.346 -m val_acc=87.8 -p lr=1e-4 --seed 42 --group cosine_lr1e4

# 一键批量导入已有 CSV / JSONL / Hydra multirun/
labtree import results.csv --branch br_lr_sweep
labtree import multirun/2026-12-14/ --branch br_lr_sweep --dry-run

# 将脏实验移入墓地并立即检查受影响的活跃信念
labtree node invalidate --id LEAKED_NORM --reason "归一化泄露了验证集统计" --myth "0.312" --truth "干净基线 0.442"

# 一键批量纳管所有未登记的本地/远端发现实验
labtree node adopt --all

# 原子更新顶层总览 / North-Star / 术语词典并挂载本地里程碑报告
labtree cockpit update --headline "M6 交付汇总" --report "完整评测报告=reports/m6/report.html"

# 20 项结构、防灌水、同口径与安全体检
labtree doctor

# 管理单端口多项目 Hub 注册表并启动统一看板（默认 127.0.0.1:8765）
labtree projects list
labtree open --watch
```

#### ③ 浏览器内多项目 Hub、接手审计与只读保护
- **单端口多项目 Hub**：默认在 `127.0.0.1:8765` 统一托管多个已注册实验仓库（`/p/<slug>/...` 隔离路由），顶部支持键盘快速切换项目，本地 HTML/PDF/MD 报告通过沙箱 HTTP 安全预览（`/p/<slug>/reports/<path>`）；
- **接手审计与严格可比性护栏**：总览页自动检测 Overview 与最新分支之间的**真值同步冲突**与「最新 vs 推荐」分歧，提供可执行的下一步交接动作与缺漏补录清单；对比页提供**严格口径可比性校验**、智能 Cohort 筛选、**2-Run 并排 Diff**、**多种子 `mean ± std (n=k)`** 与散点 Y 轴自适应切换；
- **默认只读看板（`read_only_ui: true`）**：默认隐藏手工增删改表单，保持 Agent 驱动看板整洁；需要临时手工编辑时，点击顶部 **🔒 Read-Only / ✏️ Edit** 或访问 `?edit=1` 即可解锁分支 `+ Log Run` 与节点 `🪦 移入墓地`；
- 按 **`m`** 随时打开全局 **记忆与体检抽屉**（Beliefs / Recall / Reflect）。

---

## ✨ 界面一览

### 深色研究看板 / 浅色论文双主题（按 `t` 切换，按 `l` 切换中英文）

<img src="docs/assets/demo-light-tree.png" alt="LabTree 浅色论文主题 — 实验分支树" width="100%" />

### 帕累托权衡散点、2-Run 并排 Diff 与多种子聚合记分卡

<img src="docs/assets/demo-compare.png" alt="LabTree 帕累托散点与视觉记分卡" width="100%" />

### 活态队列、一键全部纳管 & 作废墓地解惑卡

<img src="docs/assets/demo-ops-graveyard.png" alt="LabTree 活态队列与作废墓地" width="100%" />

---

## 🏗️ 系统架构

<img src="docs/architecture.svg" alt="LabTree 架构图" width="100%" />

- **零依赖模块化核心 (`labtree/`)**：纯 Python 3.10+ 标准库拆分实现（`storage.py` 原子持久化、`projector.py` 实时投影、`hub.py` / `registry.py` 多项目托管与报告沙箱、`handoff_audit.py` 接手与可比性审计、`doctor.py` 20 项防灌水体检、`ingest.py` 后台自动同步），支持 `adapters/*.py` 与 `project.json` 免重启热重载。
- **模块化原生 SPA (`labtree/web/`)**：拆分为 5 个 CSS 模块与 12 个原生 JS 模块（零构建工具），保留 `/static/{styles.css,app.js}` 虚拟打包兼容；`labtree export --out report.html` 一键内联导出自包含离线交互 HTML。
- **单一诊断真源 (`labtree/memory.py` & `memory_diagnostics.py`)**：覆盖维度、预检避坑、防灌水与同口径健康清理、Shell `$` 展开损坏扫描与零 LLM 反思包均由后端统一计算并通过 `/api/state`、`labtree reflect`、`labtree doctor` 与离线导出共享。
- **并发原子持久化 (`StateStorage` / `CockpitStore`)**：跨进程 `flock` + 乐观锁 CAS `expected_rev` + `mkstemp → fsync → os.replace` 原子写入；易变会话自动分流至 `.experiments/runtime.json`。

---

## 🔌 原生 stdio MCP 与一键 Hook 配置

### 1. 精简 7 工具原生 stdio MCP（`labtree mcp`）

为大幅节省 Agent 上下文窗口，v0.3 将 `tools/list` 收敛为 **7 个高内聚工具**（同时在 `tools/call` 中 **100% 静默向后兼容 v0.2 的全部 16 个旧工具名**）：

| MCP 工具 | 职责 |
| :--- | :--- |
| **`labtree_context`** | 统一读取研究上下文：`brief` / `recall`（BM25+DAG+墓地警告）/ `branches` / `beliefs` |
| **`labtree_branch`** | 实验分支树 CRUD：`list`（紧凑摘要）/ `get`（单分支详情）/ `create` / `update` / `add_finding` / `delete` |
| **`labtree_run`** | 精选运行节点生命周期（单分支 ≤12 活跃节点、同口径、可读短标题）：`log` / `update` / `invalidate`（含受影响信念检查）/ `adopt` / `adopt_all` |
| **`labtree_claim`** | 多会话防撞车协调：`claim` / `handoff` / `release` / `list` |
| **`labtree_event`** | 研究记忆、演化信念与顶层看板：`retain` / `belief_upsert` / `belief_delete` / `belief_list` / `update_cockpit`（自动脱敏） |
| **`labtree_reflect`** | 零 LLM 科研体检（墓地污染、信念冲突、P0 完备度、North-Star 漂移、Shell `$` 损坏、预检陷阱、覆盖维度） |
| **`labtree_sync`** | 只读拉取与健康检查：`pull` / `doctor` |

同时暴露 3 个只读资源：`labtree://brief`、`labtree://reflect`、`labtree://state`。

### 2. 一键配置 Codex / Claude Code Hook 与 MCP

```bash
# 安装全局 Codex 写路径 Hook（~/.codex/hooks.json，不污染业务仓库）
labtree setup --codex

# 安装全局 Claude Code 写路径 Hook（~/.claude/settings.json）
labtree setup --claude-code

# 打印可直接粘贴的 Codex TOML / Claude Code / Cursor / Antigravity MCP 配置
labtree setup --mcp
```

---

## 🔌 插件化 Adapter & 内置可运行示例

| 示例仓库 | 场景 | 启动命令 |
| :--- | :--- | :--- |
| **[`examples/pytorch_scalar_loss`](examples/pytorch_scalar_loss)** | **标量 `val_loss`（越低越好）+ 3 种子聚合 + Python SDK (`train_demo.py`) + CSV 导入 (`results.csv`)** | `labtree open --dir examples/pytorch_scalar_loss` |
| **[`examples/local_benchmark`](examples/local_benchmark)** | 本地 `runs/*/summary.json` 自动同步与未纳管运行发现 | `labtree open --dir examples/local_benchmark` |
| **[`examples/ssh_cluster_template`](examples/ssh_cluster_template)** | 100% 只读 SSH 远端 GPU 集群配置模板 | `labtree doctor --dir examples/ssh_cluster_template` |

---

## ⌨️ 常用快捷键

| 按键 | 功能 |
| :--- | :--- |
| `/` | 聚焦实时搜索（支持中文 IME 稳定输入） |
| `1` `2` `3` `4` | 切换主视图（分支树 / 指标对比 / 队列与墓地 / 接手总览） |
| `m` | 打开全局 **记忆与体检抽屉**（Beliefs / Recall / Reflect） |
| `d` | 展开 / 隐藏探索诊断面板 |
| `n` | 新建实验分支 |
| `c` | 预览并复制 ≤500-token 研究简报 |
| `h` / `g` | 打开重点收藏抽屉 / 项目术语词典 |
| `r` | 触发只读实测刷新 |
| `t` / `l` | 切换深浅主题 / 中英文界面 |
| `-` `+` `0` | 画布缩放 / 重置 100%（与视图切换键无冲突） |
| `Esc` / `?` | 关闭抽屉或清空搜索 / 打开快捷键说明 |

---

## 🛡️ 安全与并发保障

1. **严格本机回环与抗 DNS 重绑定**：`labtree open` 拒绝绑定 `0.0.0.0` 或外部地址；所有请求严格校验回环 `Host` 头，写接口校验本机 `Origin` 与 `/p/<slug>/` 作用域 `X-LabTree-Request` + `X-LabTree-Project-Uid`。
2. **本地报告沙箱隔离**：`/reports/<path>` 与 `/p/<slug>/reports/<path>` 使用 `O_NOFOLLOW` + `dir_fd` 逐段防穿越/防软链逃逸；HTML/SVG 强制 `Content-Security-Policy: sandbox`（禁用 `allow-same-origin`），并严格限制 `Origin: null` CORS 与 `Cross-Origin-Resource-Policy: same-origin`。
3. **100% 远端只读红线**：`SshReadOnlyAdapter` 禁用 `shell=True`，严格校验主机名（禁止 `-` 开头并传 `--` 分隔符），探针配置采用纯十六进制编码（彻底杜绝远端 Shell 拆分与注入），且 `READONLY_SSH_PROBE` 受 AST 安全测试严格审计。
4. **跨进程并发零丢更新**：跨进程 `flock` + 乐观锁 `expected_rev`（冲突返回 HTTP `409` / CLI 退出码 `2`）。
5. **写入脱敏防线（Memory Defense）**：所有持久化（`state.json`、`runtime.json`、`live_cache.json`、`session_events.jsonl`、`init`）、外部账本提示、离线导出与 Hook 均自动脱敏 API Key、Token、私钥与 URL 凭据。
6. **外部链接与报告路径校验**：`external_url` 仅允许 `http://` / `https://`，报告路径禁止目录穿越与非法方案。详见 [SECURITY.md](SECURITY.md)。

---

## 🧪 运行测试

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
for f in labtree/web/js/*.js labtree/web/js/views/*.js; do node --check "$f"; done
```

---

## 🧰 AI 编程提效工具矩阵（Fly-Pluche Agentic Coding Toolkit）

LabTree 是 **Fly-Pluche Agentic Coding Toolkit** 的一员——一套彼此独立、可组合、面向多 Agent 研发工作流的轻量开源工具矩阵：

| 工具 | 矩阵定位 | 核心价值 | 仓库 |
| :--- | :--- | :--- | :--- |
| **[TokXray](https://github.com/Fly-Pluche/TokXray)** | Token 与缓存诊断 | 透视 Token 浪费、缓存雪崩、闲置 MCP 税与子代理烧钱根因 | `Fly-Pluche/TokXray` |
| **[AgentInbox](https://github.com/Fly-Pluche/AgentInbox)** | 跨端会话收件箱 | 跨端会话收件箱，一眼看清哪个 Agent 正在等你拍板或报错 | `Fly-Pluche/AgentInbox` |
| **[LabTree](https://github.com/Fly-Pluche/LabTree)** | 科研记忆与实验分支树 | 零依赖科研记忆与可视化实验分支树作战台 | `Fly-Pluche/LabTree` |
| **[motivation-anchor](https://github.com/Fly-Pluche/motivation-anchor)** | 目标防漂移与压缩护栏 | 跨压缩防"削足适履"的三层初心锚点护栏 | `Fly-Pluche/motivation-anchor` |
| **[agent-bubbles](https://github.com/Fly-Pluche/agent-bubbles)** | 对话气泡皮肤与专注 HUD | 零依赖 AI 对话气泡换肤引擎与极简专注 HUD | `Fly-Pluche/agent-bubbles` |

---

## 🤝 参与贡献与开源协议

欢迎提交 Issue 与 Pull Request！贡献前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

本项目基于 [MIT License](LICENSE) 开源。
