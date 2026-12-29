# LabTree 项目协作与防返工规范

本仓库是零依赖实验分支树可视化与科研记忆系统（Python 后端 + 原生 JS 前端 + stdio MCP + Codex Hook）。以下规则由 2026-12 高频返工复盘沉淀（单会话 `app.js` 改 77 次仍因信息过载被判“不得劲不想看”），所有 AGY / Codex 会话必须遵守。

## 1. 核心产品初心：人类决策首屏优先（防工程堆料）

- 默认首页（Human Decision View）的首要任务，是让隔了三天回来的用户在 **3 秒内**看懂 3 个问题：
  1. **现在最好的是哪个方案？**（支持在页面一键切换看重的指标，如通过率 vs 费用）
  2. **比基线强多少？**
  3. **代价和限制是什么？**
- 完整分支树、消融矩阵、原始报告、术语表、Harness 诊断和底层执行日志属于**第二层下钻内容**，默认保持克制折叠，严禁为了“信息完整”把所有工程细节堆在首屏淹没结论。
- 涉及页面信息架构或大改版前，先用 2–3 个具体取舍问题对齐用户第一反应（参考 `01a2a6a0` 做法），对齐后再动代码。

## 2. 防前端碎片化返工与真实浏览器验收

- 历史教训：`labtree/web/` 曾出现单会话反复微调 70+ 次、宽窄屏遮挡/换行/滚动条未复位、快捷键弹窗与视图模式不同步等问题。
- 修改 `labtree/web/js/` 或 `labtree/web/css/` 前，先列明本次涉及的状态流转（显示/隐藏、指标切换、抽屉开关、窄屏断点），一次批量落地，禁止盲改一行测一行。
- **前端改动禁止仅凭后端单测宣告完成**：必须跑完后端 + 前端回归 + 真实浏览器 E2E，并检查控制台零报错与实际视口截图：
  ```sh
  python3 -m pytest tests/test_backend_regressions.py tests/test_frontend_regressions.py -q
  python3 -m pytest tests/test_e2e_browser.py -q
  ```
- 同一 JS/CSS 文件连续修改 ≥4 次仍未收敛时，立即停止局部打补丁，重审 DOM 结构与数据契约。

## 3. Schema 与跨端契约一致性

- 修改 `labtree/schema.py`、`labtree/store.py` 或 `labtree/projector.py` 时，必须同步检查：
  1. 旧版 `.experiments/state.json` 兼容加载（禁引入未兜底的 `KeyError`）；
  2. 前端视图字段与快捷键文案同步；
  3. MCP 工具定义与 Codex Hook 写路径回归（`tests/test_codex_hook.py`、`tests/test_hotreload_and_writepaths.py`）。
- 保持核心包零外部运行时依赖与远端 SSH 100% 只读原则。
