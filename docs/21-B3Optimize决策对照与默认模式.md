# 21 · B3 Optimize 决策对照与默认模式

任务书 B3 交付记录。范围：先固定站序对比几何/路网测量差异，再允许优化站序比较决策差异；
两套算法站序放到同一路网、司机速度、时间窗复算；五个强制场景（无法避免迟到、更短 vs 更少迟到权衡、
跨桥实例、单车/挂单号/锁定车、Agent 调用）；并给出默认模式裁决。
裁决见 ADR-024（目标优先级跨模式不变 + 默认模式建议）、ADR-025（road_factor 降级离线 fallback）。
B2 见 docs/20；B1 见 docs/19；基线审计见 docs/18。

**B3 是验证/裁决里程碑：仅新增 tests 与 docs，不改产品行为。** 路网能力已由 B2 提供；
默认模式仍 `geometric`（不切全局默认），按项目启用 road 通过 B2 的项目设置即可，无需代码开关。

## 1. 语义裁决（承接 ADR-024 / ADR-025）

| 项 | 裁决 | 证据 |
| --- | --- | --- |
| 目标优先级跨模式不变 | `unserved=1000,late=50,overtime=50,vehicles=10,distance=1,time=0.5` 两模式逐字相同；`matrix_mode` 不进 SolveWeights | analysis.json `weights.identical=true`、`late_per_min_in_km=50` |
| 换矩阵≠换策略 | 更短 vs 更少迟到权衡选 min_objective（宁可 +0.425 km 也要 late 0） | analysis.json `tradeoff.chosen_is_min_objective / chosen_prefers_fewer_late` |
| 迟到=业务截止 | `late=max(0,start−tw_end)`；overtime 另计（沿用 B2） | analysis.json `unavoidable_late`；浏览器 OD-03 |
| km/h 不对称维持 | 几何 km/h 用 ×1.30 时间基（冻结）、路网 km/h 用路网公里；不统一 | ADR-024 §2；docs/20 §1 留 B3 项闭环 |
| 默认模式 | 不切全局默认；建议按项目启用 road（跨河/市区、OSRM 可用）；全局仍 geometric | ADR-024 §2/§3；本文 §6 |
| road_factor 定位 | 1.50 降级为 OSRM 不可用时的几何 fallback；±20% 容差不再对自家导出 | ADR-025；docs/15 §6 |

## 2. 改动清单

- tests/analysis_optimize_decision.py（新）：进程内确定性对照。六场景：weights / fixed_order / decision /
  unavoidable_late / tradeoff / cross_bridge；硬断言权重 identical、固定站序 same_order、road source=osrm、
  决策停点集合保留、路网 Optimize 不劣、迟到停点集合一致/无重复/无移出、tradeoff 存在且选 min_objective。
  真实蒙特利尔坐标（depot 45.40021,-73.51757；Downtown/Plateau/OldPort/Verdun/Brossard/Longueuil）。
- tests/seed_optimize_decision.py（新）：隔离库造**两版同站序** v1 几何 + v2 路网（OSRM）。
  四车：OD-1 target（跨河 + 迟到站 L-early tw_end=485）、OD-2 other、OD-挂单号1（ADR-021 普通车）、OD-Lock 锁定。
  初始站序 id1=[1,2,3,4,5]、id2=[6,7]、id3=[8,9,10]、id4=[11,12]（故意次优，留重排空间）。
  不做全局求解：路网基线保留种子分布，使 target 车保持跨河+迟到路线。
- tests/acceptance_optimize_decision.mjs（新）：浏览器/Agent 验收 OD-01..OD-09（见 §3.2）。
- docs/06：ADR-024、ADR-025。docs/21（本文）。
- app/config.py：仅 `DEFAULT_ROAD_FACTOR` 注释补 ADR-025 语义（离线 fallback），**无行为改动**。
- 其余产品代码零改动（几何表达式、SolveWeights、版本链、exporter 均未动）。

## 3. 验收

### 3.1 进程内决策对照（analysis.json）

| 场景 | 几何 | 路网（同口径复算） | 结论 |
| --- | --- | --- | --- |
| 固定站序 [1,2,3,4] | 74.2573 km / 139 min / obj 143.757 | 71.0085 km / 135 min / obj 138.508 | 站序相同；测量差 −3.2488 km / −4 min |
| 决策（6 停点） | Optimize 序 [2,6,3,4,1,5] → 路网 obj 134.802 | Optimize 序 [2,5,1,4,3,6] → 路网 obj 131.428 | 站序不同；路网决策更优；停点集合保留 |
| 无法避免迟到 | 前 [2,1,3] late 31 / obj 1643.043 | 后 [1,3,2] late 16 / obj 890.696 | 停点集合一致、无重复、无移出；回仓 572 |
| 更短 vs 更少迟到 | 最短 [2,3,1] 52.5587 km late 30 obj 1606.559 | 选 [1,3,2] 52.9835 km late 0 obj 107.483 | tradeoff 存在；选 min_objective（ fewer late ） |
| 跨桥 | 几何序 [2,5,3,1,4] → 路网 57.1422 km obj 125.642 | 路网序 [2,4,1,3,5] → 55.8309 km obj 122.331 | 省 1.3113 km；站序改变 |

硬断言全过：`weights.identical`、`fixed_order.same_order`、`road.source=osrm`、`decision.stop_set_preserved`、
`decision.road_optimize_not_worse_on_road`、`decision.road_order_beats_geometric_order_on_road`、
`unavoidable_late.stop_set_identical/no_duplicate/no_removal/late_count>=1`、
`tradeoff.tradeoff_exists/chosen_is_min_objective/chosen_prefers_fewer_late`。

### 3.2 浏览器 / Agent 验收（隔离库 + 真实自托管 OSRM:5000，OD-01..OD-09 全过 exit 0）

证据：`data/acceptance/optimize-decision/`（result.json、v2.json、v3.json、cross-river.json、agent-readback.json、
solve-time.json、01-road-baseline.png、02-cross-river-road.png、export-v2 / export-agent / export-agent-page CSV）。
种子输出 `{"project_id":1,"geo_solution_id":1,"road_solution_id":2,"target_driver":1,"other_driver":2,"pending_driver":3,"locked_driver":4,...}`，
对应脚本参数 `1 1 2 1 2 3 4`。

| 检查 | 结果 | 关键数值 |
| --- | --- | --- |
| OD-01 种子 v1 几何 | pass | 201.0118 km / 389 min / late 91 / 1 单 |
| OD-02 路网基线 source=osrm | pass | 192.489 km / 382 min / late 101 / 1 单；fallback 0、degraded null |
| OD-02 固定站序与几何一致 | pass | target[1,2,3,4,5] other[6,7] pending[8,9,10] locked[11,12] 两版相同 |
| OD-02 测量差异 | pass | 几何 201.01 km/late 91 vs 路网 192.49 km/late 101（几何低估跨河行驶时间→低估迟到） |
| OD-03 target 停点集合保留 | pass | [1,2,3,4,5]→[5,1,2,3,4]（迟到站 L-early 前移）；集合一致 |
| OD-03 无重复 | pass | [5,1,2,3,4] |
| OD-03 other/挂单号/锁定 逐站一致 | pass | 三车 STEP_FIELDS 业务字段逐站相等 |
| OD-03 迟到指标 | pass | 全局 late 101→16 min、late_count 1、target 回仓 605 |
| OD-04 刷新读回 provenance | pass | road/osrm；read-back drivers 与 v3 逐字相等 |
| OD-05 跨河路网地图 | pass | road_km 48.575；面板 48.58/48.61 km、72 min；截图见 02-cross-river-road.png |
| OD-06 一次 Undo 恢复 v2 | pass | undone.id=2 == road 基线 id |
| OD-07 挂单号按普通车 | pass | [8,9,10]→[9,10,8] 重排；集合保留、有停点；target 不变 |
| OD-08 Agent 导出逐字节一致 | pass | solution 1979 B、summary 152 B，agent==page |
| OD-08 Agent 读版本/来源/里程/迟到/回仓 | pass | version_no 3、road/osrm、里程/迟到/回仓均为数值 |
| OD-09 路网全量求解 ≤30 s | pass | 墙钟 1214 ms |

跨河截图（02-cross-river-road.png）：路线自南岸 depot 跨圣劳伦斯河至蒙特利尔岛停点；
道路面板「OD-1·道路路线 48.58 km / 48.61 km / 72 min，来源 OSRM 路网（仅展示）」；
右栏 L-early 为「OD-1·第 1 站」（Optimize 前移生效）；底栏「184.83 km · 路网OSRM · 369 分钟 · 迟到 1 单·16 分」。

### 3.3 计算时间

- 12 停点 / 4 车全量路网求解墙钟 **1214 ms**（OD-09，≤30 s）。
- 对照 B2：150 停点 / 6 车端到端 3872 / 4641 ms；矩阵冷 1341.3 ms / 热 0.287 ms（docs/20 §3.3）。
- 单车 Optimize 为确定性局部搜索（LocalRoutes.sort，无墙钟/随机），毫秒级。

### 3.4 失败与修复记录（run1–run4 → run5 全过）

- **harness 修复（非产品缺陷）**：① run1 API 触发求解不刷新页面 DOM → 增 `reloadPlan()` 冷链接重读；
  ② run2 每版本新铸 Step `id` → 逐站对比剥离 `id`；③ run3 仍差 `solution_id` → 改按 STEP_FIELDS 业务字段元组对比；
  ④ run4 provenance 字段误用 `.source`（实为 `distance_source`，见 solution_edits.matrix_provenance）→ 修正断言字段（保持 `==='osrm'` 严格判定）；
  ⑤ run5 前重构种子：原全局求解把迟到站/跨河站分到非 target 车（target 仅 2 站南岸），改为**固定站序双版**使 target 保留跨河+迟到路线，
  并把跨河地图检查移到 Undo 截断 v3 之前（append_version 的 truncate 会删前向版本）。
- 各失败轮现场归档：`data/acceptance/optimize-decision-run1-failed/`、`run2-failed/`、`run3-failed/`（result.json + failure.png）。
  run4 现场（.source 字段笔误）经 API 探针确诊后随 run5 重置清除，未单独归档；其修复已落 harness。
- 产品代码零修复：B3 未发现产品缺陷，全部失败均为 harness/种子设计问题。

### 3.5 回归（B3 代码下重跑，全部通过）

B3 产品改动仅 `app/config.py` 一行注释（`git diff -- app/` 证实），前端 bundle hash 与 B2 相同
（`index-DFRMW6L9.js`），故行为零漂移。回归分两层：

**确定性套件（仓库根目录）**

| 套件 | 命令 | 结果 |
| --- | --- | --- |
| 后端全量 | `.venv/Scripts/python.exe -m pytest -q` | **166 passed**（4 warnings，50.64 s；含 test_road_matrix 12、test_road_route 17、速度链等） |
| 前端类型 | `cd web && npx tsc --noEmit` | exit 0 |
| 前端单测 | `cd web && npx vitest run` | **49 passed（9 文件）** |
| 前端构建 | `cd web && npm run build` | 成功，`dist/assets/index-DFRMW6L9.js`（与 B2 同 hash） |

**浏览器集成（全新隔离库副本 + 全新端口，不触碰既有 18124–18130；共享 Chrome 9223 串行）**

| 回归 | 服务/库（全新） | 结果 | 关键数值 |
| --- | --- | --- | --- |
| B2 路网矩阵 | 18131 online / 18132 offline，road-matrix-b3reg | **44/44 全过**（exit 0） | perf 冷 1510.4 ms / 热 0.309 ms，157 点，road/osrm，fallback 0 |
| B1 司机速度倍率 | 18133，speed-factor-b3reg（fresh v1） | **22/22 全过**（exit 0） | 与 docs/20 §3.5 一致 |
| A 缺坐标 | 18134，road-missing-b3reg（pid1，2 车） | **passed**，stage=done | normal ok 1.9283 km/128 点 → missing_coords「第 2 站 E缺少坐标」→ 返回 ok；两 CSV 字节一致（solution 1201 B sha 0bbc69dd…、summary 119 B sha d07a92a1…） |

证据：`data/acceptance/road-matrix-b3reg/`、`speed-factor-b3reg/`、`road-missing-b3reg/`（result.json + 截图 + 导出，gitignore 本地留存）。

**未重跑项（如实说明）**：A 道路展示 online/offline（pid9 蒙特利尔）与日常分单 daily 依赖早期会话预建库，
`tests/` 无对应种子脚本可干净重置；鉴于 B3 产品 diff 仅 config 注释、前端 bundle 同 hash、且上述三套集成回归
（路网矩阵/速度/缺坐标）已覆盖 B3 裁决触及的路网测量、速度缩放、降级面，这两项维持 docs/20 §3.5 的 B2 验证基线，本轮未重跑。

## 4. 复现命令

```bash
# 进程内决策对照（需自托管 OSRM:5000；写 analysis.json）
PYTHONPATH=. CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe tests/analysis_optimize_decision.py data/acceptance/optimize-decision/analysis.json
# 种子（隔离库；造 v1 几何 + v2 路网同站序）
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/optimize-decision/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe tests/seed_optimize_decision.py
# 后端（隔离库）
CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/optimize-decision/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18130
# 浏览器/Agent 验收（先起 Chrome --remote-debugging-port=9223 与 OSRM:5000）
node tests/acceptance_optimize_decision.mjs http://127.0.0.1:18130 9223 data/acceptance/optimize-decision 1 1 2 1 2 3 4
```

重跑前如需干净状态：停 backend、删 `data/acceptance/optimize-decision/app.db*`、重新 seed、重启 backend。
OSRM  provisioning 见 scripts/osrm-setup.sh（Docker + Quebec extract，断点续传）。

回归复现（全新隔离库 + 全新端口；先起 Chrome 9223 与 OSRM:5000）：

```bash
# 确定性套件
.venv/Scripts/python.exe -m pytest -q
cd web && npx tsc --noEmit && npx vitest run && npm run build && cd ..
# 播种四个全新隔离库
mkdir -p data/acceptance/road-matrix-b3reg data/acceptance/road-matrix-offline-b3reg data/acceptance/speed-factor-b3reg data/acceptance/road-missing-b3reg
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix-b3reg/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe tests/seed_road_matrix.py
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix-offline-b3reg/app.db CHRISDISPATCH_OSRM_URL= .venv/Scripts/python.exe tests/seed_road_matrix.py
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/speed-factor-b3reg/app.db .venv/Scripts/python.exe tests/seed_speed_factor.py
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-missing-b3reg/app.db .venv/Scripts/python.exe tests/seed_road_missing.py
# 起四个回归后端（18131 online / 18132 offline 空 OSRM / 18133 speed / 18134 missing）
CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix-b3reg/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18131
CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix-offline-b3reg/app.db CHRISDISPATCH_OSRM_URL= .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18132
CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/speed-factor-b3reg/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18133
CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-missing-b3reg/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18134
# 路网矩阵进程内冷/热基线 + 三套浏览器验收（串行）
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix-b3reg/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe tests/perf_road_matrix.py data/acceptance/road-matrix-b3reg/perf-inprocess.json
node tests/acceptance_road_matrix.mjs http://127.0.0.1:18131 9223 data/acceptance/road-matrix-b3reg 1 1 1 http://127.0.0.1:18132 1 2
node tests/acceptance_speed_factor.mjs http://127.0.0.1:18133 9223 data/acceptance/speed-factor-b3reg 1 1 1
node tests/acceptance_road_missing.mjs http://127.0.0.1:18134 9223 data/acceptance/road-missing-b3reg 1
```

## 5. 剩余限制

- 默认模式仍 `geometric`；按项目启用 road 为建议（ADR-024），未做代码级全局切换。
- 几何/路网 km/h 时间基不对称冻结保留（ADR-024），不统一。
- route/table 独立 snapping 残差（B2 14.8 m；本批面板 48.58 vs 48.61 km 差约 30 m）属 OSRM 正常行为，双标签区分。
- 逐腿 ceil 分钟粒度：短腿相对误差大，累计不漂移。
- 路网依赖自托管 OSRM（公网被屏蔽）；不可达整矩阵降级几何 + 告警，不静默。
- 样本规模：进程内 3–6 停点决策对照 + 浏览器 12 停点 / 4 车；更大车队的决策收益需按项目试点补充。
- 版本链 prune 既有契约不改：从 v2 再 Optimize 会 truncate 前向 v3（故地图检查前置）。

## 6. 默认模式结论（任务书 §三）

**建议：继续试点 + 按项目启用 road，暂不切全局默认。**

- 支持样本：路网 Optimize 决策 obj 131.428 < 几何 Optimize 复算 134.802；跨桥省 1.3113 km / 4 min；
  固定站序揭示几何低估迟到（91 vs 101）；单车 Optimize 迟到 101→16 min；12 停点求解 1214 ms、150 停点 ≤4.7 s。
- 失败案例 / 不切默认的理由：离线降级（便携/无 Docker 只能几何）、snapping 残差、分钟粒度、公网 OSRM 被屏蔽须自托管。
- 切换路径：先在跨河/市区且 OSRM 可用的项目启用 road 试点，向调度员展示上述精度与时间收益；
  待自托管 OSRM 成为部署标配、离线降级路径充分演练后，再议全局默认（另立裁决）。