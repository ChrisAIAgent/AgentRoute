# 18 · Optimize 基线冻结与速度链审计（任务书步骤 0）

> 日期：2026-11-19 · 受测提交：`be1e6ca`（parent `602ebdf`）· 求解器 OR-Tools 9.15.6755
> 交付：本页记录 + `data/acceptance/baseline/audit.py`（可重复运行）。完成后直接进入 A。

## 1. 冻结范围

- **工作区**：仅本批新增 `data/acceptance/baseline/*`（gitignored）。他人未提交改动原样保留：`PROMPT-*.md`、`README.md`、`docs/01–11`(M)、`docs/13–17`、`scripts/chrome-cdp.bat`(??)。不推送。
- **测试库**：`data/acceptance/baseline/app.db` = `data/app.db` 的字节副本，脚本内用 `app/db.py:migrate` 升到当前 schema（真实库 `driver.archived` 等列尚未迁移）。**真实 `data/app.db` 全程只读，mtime 保持 07:12。**
- **样本**（均在 `data/acceptance/baseline/`）：
  | 基线 | 文件 | 内容 |
  |---|---|---|
  | 报告 17 固定站序 | `solution/summary-speed100/130.csv` | 10 站同序，163→125 行驶 min、服务 130 min、117.6916 km |
  | 蒙特利尔真实输入 | `montreal-p9-input.json` / `-options.json` / `-solution.json` | p9：79 停点 / 11 车（MTL-*，全 `speed_kmh=40`），active sol54 |
  | 150 点 6 车性能 | `perf-150x6-input.json` / `-preference-compare.json` | p8：150 停点 / 6 车 |
- 蒙特利尔 sol54 现状：5 车有用、352.085 km、1663 min、迟到 46 min/2 站、超班 0、未分配 0。car1(id49,locked) 当前空车；car2(id50 Tao-2) 16 站 / 153 货量 / 41.184 km / 960 出发 1273 回仓。

## 2. 各入口走哪条矩阵 / 排程路径

| 入口 | 服务函数 | 矩阵 | 排程 |
|---|---|---|---|
| 全局求解 `POST /solve` | `api/solve.py:6`→`solver_worker`→`solver.solve:241` | `build_matrix`（`solver.py:97`） | 弧成本用基准 `travel`；Time 维度有 `vehicle_travel` 时按车（`solver.py:136-144`）；`build_plan`→`lay_out_route` |
| 扩展求解（锁定/占位/速度/终点/休息/设置） | `optimization.solve_extended:20` | 同上 | 末尾 `manual_plan.recompute:66` 统一重排 |
| 单车 Optimize / 圈选改派 | `solution_edits.optimize_selection:171`→`LocalRoutes` | `build_matrix`（`route_optimization.py:14`） | `LocalRoutes.score:17`→`lay_out_route`；`sort:35` 固定 2 轮 2-opt；`assign:62` 插入 |
| 手动拖拽 / 改派 / Reverse / Swap | `solution_edits.move:106`（swap:285→move） | `recompute`→`build_matrix`（`manual_plan.py:37`） | `lay_out_route`；`optimize=True` 时对收件车 `LocalRoutes.sort`；未触车 `retained` 原样保留 |
| 强制排程挂单 | `solution_edits.force_schedule:299` | `recompute` | 选 `total_distance_km` 最小插入 |
| 刷新 / 导入追加 | `solution_edits.refresh_import:207` | `recompute` | 全部现有车 `retained`，新停点入 pending |
| Undo/Redo/Revert/激活 | `solution_edits.navigate:252` / `activate:275` | **不重算** | 直接读已存 steps |
| 导出 CSV | `exporter.rows_for:59` | **不重算** | 读已存 `distance_m`（几何×1.50）；summary Time=回仓−出发 |

**关键**：导出与历史版本读的是**保存时**的几何里程与分钟，不随矩阵设置变化。`build_matrix` 缓存键含 `project.version + 坐标 hash + 起终仓 + road_factor + 各车 speed_kmh`（`matrix.py:37`）。

## 3. 目标函数：实际量 / 单位 / 权重，时间还是距离优先

- 默认权重（`schemas.py:59-65`）：`distance=1, time=0.5, late=50, overtime=50, vehicles=10, unserved=1000`。
- 偏好映射（`solutions.py:21-24`）：balanced={}、distance={distance:2,time:0}、time={distance:0,time:2}；late/overtime 取自设置（默认 50）。
- **全局弧成本**（`solver.py:129-131`，`COST_SCALE=1000`）：`round(metres×distance + travel×time×1000)`。
  - `metres = haversine×road_factor(1.50)`（`matrix.py:46`）；`travel = ceil(haversine×1.30/1000/40×60)` 整数分钟（`matrix.py:47-49`）。**距离用 1.50、时间用 1.30，两个系数独立**（ADR-008）。
  - 实测 Montreal 弧（geodesic 10.294 km）：metres=15441、travel=21 min → 距离项 15441 : 时间项 10500 = **1.471:1**。
  - 惩罚换算：1 迟到 min=50000=**50 km**；1 车固定=10000=**10 km**；1 未分配=1e6=**1000 km**。
- **单车 Optimize**（`route_optimization.py:21-24`）：`distance_km×1 + late×50 + overtime×50 + route_min×0.5`（无 COST_SCALE，无 vehicles 项）。相对比例与全局一致（2 min/km、50 km/迟到 min）。
- **结论**：弧成本里距离与时间都正比于几何距离，**默认略偏距离（1.47:1）**；真正改变决策的是 **未分配(1000km) ≫ 迟到/超班(50km/min) > 车辆(10km) > 弧距离/时间**。偏好只是弧成本内部的次要倾斜。
- **可复现样例**（150/6，audit 预算 8s，`perf-150x6-preference-compare.json`）：
  | 偏好 | 距离 km | 时间 min | 未分配 |
  |---|---:|---:|---:|
  | balanced | 672.628 | 3097 | 4 |
  | distance | 770.089 | 3248 | 3 |
  | time | 657.358 | 3078 | 5 |
  distance 偏好反而总里程更高——因为它多服务 1 站（未分配罚 1000km 压倒弧距离）。证明偏好不改变"尽量全服务"的主导策略。

## 4. 速度数据链审计（B1 靶点）

- `validator.py:79-83`：`speed_kmh` 与 `driving_speed_ratio` **写进同一 `row['speed_kmh']`**；ratio×40（130%→52、100%→40），绝对值原样；校验 `0<speed≤150`。
- `matrix.py:52-53`：仅当 `speed_kmh` 且 ≠40 才建 `vehicle_travel = ceil(geodesic×1.30/1000/speed_kmh×60)`；基准 `travel` 硬编码 40 km/h（`matrix.py:49`）。
- `optimization.py:16`：`needs_extended` 把任何真值 `speed_kmh`（含 40）视为扩展路径触发条件之一。
- **实测**（同弧）：40→21 min；52→16 min（ratio 0.7619≈1/1.3）；60→14 min。**130% 与绝对 52 km/h 都存成 52，行驶时间相同——算术上 ratio×40 恰好复现 1/1.3，但语义/来源丢失**。
- **未裁决语义（保留现状）**：不能仅凭 `speed_kmh=52` 认定曾设 130%；历史无来源记录保留原值旧算法。B1 须拆 `speed_factor`（0.1–1.9，100%=1.0）与绝对 `speed_kmh`，并保留可核验来源。

## 5. 迟到 / 超班 / 锁定 / 未分配口径

- 迟到 = `max(0, start_min − tw_end)`，`start=max(arrival, tw_start)`（`scheduler.py:43-49`）；超班 = `max(0, returned − shift_end)`（`scheduler.py:64`）。
- 锁定车：`solve_extended` 从求解剔除、保留旧站序（`optimization.py:26-32`）；占位车不参与（`eligible`）。
- 未分配：disjunction 罚 `unserved×1000`（`solver.py:191`）；`dropped_reason:35` 用目标单位解释最便宜可行插入。

## 6. 复现命令

```bash
cp data/app.db data/acceptance/baseline/app.db                 # 隔离副本（真实库只读）
PYTHONPATH=. .venv/Scripts/python.exe data/acceptance/baseline/audit.py --solve
# 输出：三类基线 JSON + 弧成本分解 + 速度链对照 + 150/6 三偏好指标
```

剩余限制：audit 用 8s 预算（非 30s 性能目标），指纹含搜索预算差异；p9 active 为 edited 版（car1 空），A/B 阶段按需重新求解取跨河路线。