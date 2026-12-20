# 诊断站 · 正式运行库快照

本目录合并自原独立仓库 `siyue-diagnostics-runtime`（提交 `d42b487`，2026-12-20「同步个性化推题与主观题判分」）。
合并时间：2026-12-20。

## 为什么用子目录隔离

原 `siyue-diagnostics-runtime` 与本仓库是**同一套代码的两种摆放**，但不是新旧版本关系：

| | 本仓库根目录 | `web-runtime/` |
|---|---|---|
| 前端位置 | `v2/`、`assets/`、`diagnose/` | `web-runtime/v2/`、`web-runtime/assets/` |
| 服务端 | `deploy/production/` | `runtime-service/` |
| 定位 | 开发全量（含知识图谱、题库脚本、测试、文档） | 生产精简（线上实际运行的快照） |
| 行数（report-roles.js） | 1212 | 1165 |

逐文件比对结果：72 个文件中 35 个与本仓库完全相同（含全部推题核心
`practice.py` / `practice.js` / `practice.css` / `practice.html` / `app.py`），
0 个为本仓库所独有，18 个**双向各有独有内容**：

- 本仓库独有：分班建议、A / S / S+ 班分段、模块正确率统计、题目类型推断等逻辑（`report-roles.js` 多 132 行）
- runtime 独有：面向生产的另一套精简实现（多 85 行）

因为两边各有独有功能，直接覆盖会丢失本仓库的分班与统计逻辑，故**两份都完整保留**。

## 目录说明

| 目录 | 来源 | 内容 |
|---|---|---|
| `web-runtime/` | 原 runtime 的 `web/` | 线上前端快照（`v2/`、`assets/`、`diagnose/`、`explore/`、`wrongbook/`） |
| `runtime-service/` | 原 runtime 顶层 | 服务端：`app.py`、`practice.py`、`postgres.py`、`paper_model.py`、`marking_runner.py`、题库桥接等 |
| `runtime-tests/` | 原 runtime 的 `tests/` | 诊断回归测试（`test_paper.py`、`test_ui.py`、`test_wizard.cjs`） |

## 关键版本信息

- `runtime-service/app.py` 是**生产版**：使用 PostgreSQL、`paper_model` 主观题判分、`marking_runner` 共享模型；
  本仓库 `deploy/production/app.py` 是**本地开发版**：使用 SQLite。
- 推题相关文件两仓完全一致，合并不会影响推题功能。
- 原 runtime 仓库的 `BASELINE.json`、`THIRD_PARTY.md`、`LICENSE` 已保留在 `runtime-service/` 与仓库根目录。

## 维护约定

线上发布仍以原 runtime 的发布流程为准；本目录作为**生产快照参考**，用于对照线上实际运行的代码。
修改前端时需注意：根目录与 `web-runtime/` 是两份独立实现，改动不会自动同步。
