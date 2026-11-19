# 20 · B2 路网矩阵与统一 ETA

任务书 B2 交付记录。范围：可选路网模式（OSRM `/table` 有向矩阵）、统一到达/开始服务/完成 ETA、
路网秒上的速度缩放、分块/超时/不可达/上限状态、降级与逐格回退、模式与来源记录、界面/CSV 一致性、性能。
B1 见 docs/19；A 阶段道路展示见提交 8d6f4ed / 71c6a84。Optimize 决策对照与默认模式裁决在 B3。

## 1. 语义裁决

| 项 | 裁决 | 理由 |
| --- | --- | --- |
| 模式开关 | 项目设置 `matrix_mode ∈ {geometric, road}`，默认 `geometric`；设置页「距离与ETA」组切换，保存后需重新优化生效 | 任务书「可选路网模式」；默认值留 B3 裁决 |
| 路网基准 | OSRM `/table/v1/driving?annotations=distance,duration` → 有向公尺 `metres` + 基准秒 `base_seconds`；行驶分钟 `ceil(s/60)` | 任务书「有向基准时长+距离」；矩阵不对称（单行/绕行） |
| 分钟取整 | 逐腿 `ceil` 到整分钟，scheduler 以整分钟累加到达/开始/完成；服务时长不缩放 | 任务书「分钟取整防累计误差」；浮点秒只存在于矩阵内部 |
| 倍率缩放 | 仅 factor：路网 `ceil(base_s/factor/60)`，几何保持 B1 公式；km/h≠40：路网 `ceil(road_m/1000/kmh*60)` | 任务书「行驶秒=基准秒÷speed_factor」；km/h 优先保留现状（docs/19） |
| 几何模式时间基 | 几何模式 km/h 分支仍用 Haversine×1.30 时间基（冻结），路网模式 km/h 用路网公里 | 几何表达式逐字保留防漂移；两模式 km/h 语义差异记录在案，B3 统一裁决 |
| 迟到 | `max(0, start_min − tw_end)`，对应**业务截止**（停点时间窗末端）；加班 `max(0, 回仓 − shift_end)` 另计 | 任务书「迟到对应业务截止写 ADR」；late_count/late_minutes 与 overtime_minutes 分离 |
| 提前到站 | `start = max(arrival, tw_start)`，`idle = tw_start − arrival`；提速 → 等待增加、服务开始不变、回仓提前 | 统一 ETA 推算；验收含 tw_start=900 等待例 |
| 整矩阵降级 | `OSRM_URL` 未配置/不可达/超时/响应无效 → `source=geometric` + `degraded` 原因 + `MATRIX_DEGRADED` 告警；**降级结果不入缓存**，下次求解自动恢复 | 任务书「降级可见」；防一次故障粘住后续求解 |
| 逐格回退 | null 对/缺坐标格 → 该格几何回退，`fallback_cells` 计数 + `MATRIX_FALLBACK_CELLS` 告警；其余格保持路网 | 任务书「不可达状态」；单点故障不拖垮整矩阵 |
| 版本读法 | 全量 Optimize 读实时设置；手动编辑/单车 Optimize 读保存快照（含 `matrix_mode`）；全保留复算 → `matrix_mode=retained`；已保存版本指标与 CSV 字节冻结 | 沿用 B1/版本链契约 |
| 来源记录 | 每版本 `metrics.{matrix_mode,distance_source,fallback_cells,degraded}` + `options._matrix` → `read_solution.matrix_provenance`（Agent 可见） | 任务书「各操作明确读哪个版本+模式」 |
| 界面/CSV 一致 | exporter 零改动，读 `steps.distance_m` → 底栏里程、面板「当前方案里程」、CSV 同源同值；面板「路网预计里程」是 A 阶段 `/route` 展示层，独立标注 | 任务书「防界面路网公里 CSV 几何公里」 |
| 展示与矩阵同口径 | `/route` 显式 `continue_straight=false`（本 OSRM 版本省略时默认 true，via 点强制绕行 +6%）；route/table 独立 snapping 残差实测 14.8m（≤50m 验收带） | 展示折线不得系统性偏离求解里程；snapping 残差是 OSRM 正常行为，面板双里程标签保留 |
| 分块与上限 | `OSRM_TABLE_CHUNK=100`（server max-table-size），`ceil(N/100)²` 块；`OSRM_MAX_CONCURRENCY=4`；`OSRM_TIMEOUT_S=8`；路网矩阵缓存 8、矩阵缓存 32，key 含 `(mode, OSRM_URL)` | 任务书「分块/超时/上限状态」；150 点+仓+司机起点=157 点 → 4 块 |
| 版本链 prune | 既有契约不改：solved 仅留首/末，edited 留最近 20；两次全量求解后中间 solved 被删、Undo 跨号禁用、`can_revert` 指向首 solved | 验收按此契约设计（手动编辑造 edited 版本恢复连续 Undo 链） |

## 2. 改动清单

- app/config.py：`OSRM_TABLE_CHUNK`（env `CHRISDISPATCH_OSRM_TABLE_CHUNK`，默认 100）。
- app/services/road_matrix.py（新）：`chunk_ranges` 纯函数、`_table_url`（sources/destinations 分块）、`table_matrix`（有向装配、null 保留）、`RoadMatrixUnavailable`（不可达/无效/错误码分类原因）；成功才缓存（MAX_CACHE=8），信号量限流。
- app/services/matrix.py：`matrix_mode` 分支；路网覆盖 `metres/travel/speed_metres/base_seconds`；逐格回退计数；`vehicle_travel` 路网秒÷factor 与路网 km/h 分支；降级不入缓存；结果四字段；缓存 key + `(mode, OSRM_URL if road else '')`。几何表达式逐字未动。
- app/services/scheduler.py：`MATRIX_DEGRADED`/`MATRIX_FALLBACK_CELLS` 告警；metrics 四字段。
- app/services/manual_plan.py：recompute metrics 四字段（全保留 → `retained`）；建矩阵时同类告警。
- app/schemas.py：`ProjectSettings.matrix_mode: Literal['geometric','road'] = 'geometric'`。
- app/services/solution_edits.py：`matrix_provenance()`；persist 与 hydrate 写 `options._matrix`。
- app/services/solutions.py：`read_solution` 返回 `matrix_provenance`。
- app/services/road_route.py：`continue_straight=false` 显式钉死（防 OSRM 默认 true 绕行）；docstring 更新（展示层不喂求解，底栏/CSV 随矩阵模式）。
- web/src/types.ts：`Solution.metrics` 四字段、`PlanWarning.reason/count/mode`。
- web/src/pages/Settings.tsx：「距离与ETA」组 + `matrix_mode` 下拉 + 降级/重新优化提示。
- web/src/components/PlanFooter.tsx：`mode-chip`（几何估算 / 路网OSRM / 路网OSRM·N格回退 / 路网降级·几何 / 保留快照）+ title 原因。
- web/src/pages/Timeline.tsx：两类矩阵告警中文文案。
- web/src/styles.css：`.mode-chip` 胶囊样式。
- 测试：tests/test_road_matrix.py（12 例，含子进程 E2E 真实本地 HTTP fake OSRM）、tests/test_road_route.py（+1 URL 钉死例）、tests/seed_road_matrix.py、tests/perf_road_matrix.py、tests/acceptance_road_matrix.mjs。

## 3. 验收

### 3.1 自动化测试与构建

- 后端 `pytest -q`：**166 passed**（含 tests/test_road_matrix.py 12 例、tests/test_road_route.py 17 例〈+1 `continue_straight=false` URL 钉死例〉）。
- 前端 `npx tsc --noEmit` 干净；`npx vitest run`：**49 passed（9 文件）**；`npm run build` 成功（dist/assets/index-DFRMW6L9.js）。

### 3.2 B2 浏览器验收（隔离库 + 真实自托管 OSRM:5000）

`tests/acceptance_road_matrix.mjs` 第 11 轮 **44/44 全过**（exit 0）。证据：`data/acceptance/road-matrix/`
（result.json、perf.json、perf-inprocess.json、0*.png 截图、export-v1/v1-refrozen/v2/v3/v4-reversed/v5/offline-v1/offline-v2 CSV）。
样本：司机 RM-1（capacity 0、shift 480–1200、depot 45.40021,-73.51757），6 停点 RM-01..06，第 3 站 tw_start=900。

| 阶段 | 模式/来源 | 总里程 km | 总时长 min | 关键断言 |
| --- | --- | --- | --- | --- |
| RM-01 基线 v1 | geometric/geometric | 56.973354458452796 | 534 | 底栏 `56.97 km` == summary CSV；导出冻结 |
| RM-03 路网 v2 | road/osrm | 59.435 | 473 | chip `路网OSRM`；metrics 四字段 + provenance osrm；fallback 0、degraded null |
| RM-05 锁定+130% v3 | road/osrm | 59.435（不变） | 469 | 站序保持 [5,6,4,3,2,1]；服务时长不变；speed_sources effective=factor |
| RM-07 离线降级 v2 | road/geometric | 56.97340404501508 | 448 | chip `路网降级·几何`；degraded=`OSRM_URL 未配置`；MATRIX_DEGRADED 告警可见；底栏==CSV |
| RM-08 切回几何 v5 | geometric/geometric | 56.973363943299546 | 522 | chip `几何估算`；solution CSV 31 列；v1 重激活导出字节冻结 |

**两层速度验收（路网秒上的精确缩放）**：OSRM `/table` 逐腿基准秒
`[1221.3, 1284.6, 1156.3, 447.9, 425.4, 261.3, 248.4]`。
- 100%（v2）行驶分钟 == `ceil(s/60)` == `[21,22,20,8,8,5,5]`（逐腿精确相等）。
- 130%（v3）行驶分钟 == `ceil(s/1.3/60)` == `[16,17,15,6,6,4,4]`（逐腿精确相等）。
- 提前到站等待例（tw_start=900 站）：100% start=900/idle=304 → 130% start=900/idle=321（服务开始不变、等待增加）；回仓 953→949、总时长 473→469。

**界面/CSV 同源**：RM-04 底栏 `59.44 km` == 方案里程 59.435 == summary CSV 59.435；面板「路网预计里程」59.42 km（A 阶段 `/route` 展示层）与「当前方案里程」59.435 双标签区分，route/table 独立 snapping 残差 14.8 m（≤50 m 验收带）。

**版本链 prune 契约（RM-06，既有行为不改）**：两次全量求解后中间 solved v2 被删（`GET /solutions/2` → 404），v3 `can_undo=false`、`can_revert=true`；手动「反序」造 edited v4（保留路网 provenance）恢复连续链，Undo→v3 的 solution/summary CSV 与首次导出**字节一致**，Redo→v4 chip 仍 `路网OSRM`。RM-09 刷新保持 v5，Undo→v4 读其自身路网 provenance。

### 3.3 性能（150 停点 / 6 车，路网模式）

- **端到端求解墙钟**（solve API，生产每 job 新 spawn 子进程）：第 1 次 **3872 ms**、第 2 次 **4641 ms**，均 ≤30 s；OR-Tools 搜索 `solve_ms=2768`；150 停点全分配、0 挂单、用车 2（≤6）；distance_source=osrm、fallback 0。
- **矩阵冷/热拆分**（进程内 `tests/perf_road_matrix.py`，157 点 = 150 停点 + 1 仓 + 6 司机起点）：冷 **1341.3 ms**、热 **0.287 ms**（缓存命中 `hot is cold`），4 个分块请求（`ceil(157/100)²=4`），0 回退。
- 说明：生产求解子进程每 job 独立，矩阵缓存进程内不跨 job；故端到端两次均为冷墙钟，缓存空/命中拆分由进程内脚本测得（perf-inprocess.json）。

### 3.4 失败与修复记录（run1–run10 → run11 全过）

- **产品修复（1 项）**：`/route` 省略 `continue_straight` 时本 OSRM 版本默认 **true**，via 点强制绕行（实测 omitted/true=62.9968 km vs false=59.4202 km，+6%），与 `/table` 矩阵口径系统性偏离。修复：`road_route._route_url` 显式 `continue_straight=false`，并加 `test_route_url_pins_continue_straight_false` 钉死回归。
- **harness 修复（非产品缺陷）**：① DOM 同步竞态（改 `syncDom` 按新方案 step-id 成员判定）；② prune 契约误判 Undo（按冻结契约重设计 RM-06，手动编辑造 edited 恢复连续链）；③ 降级全量求解会重排站序（几何口径带比较，非字节等于 seed）；④ 轮询 `currentSolution` 撞 prune 删除窗 404（改容错重试）；⑤ RM-08 误用项目级导出（导出读**激活**方案）比 v1（改先 `activate(v1)` 导出再复位 v5）；⑥ `export-v1-refrozen` 目录未预建（补 mkdir）；⑦ solve 端点契约 **202**（误断言 200）；⑧ `solveTimed` assert 消息模板急切 `await r.text()` 消费 body 致后续 `.json()` 失败（改先读一次 text）。
- 各失败轮现场归档：`data/acceptance/road-matrix-run1-failed/` … `run10-failed/`（result.json + failure.png + 截图）。

### 3.5 回归（B2 代码重启各隔离服后，全部通过）

| 回归 | 服务/库 | 结果 | 证据 |
| --- | --- | --- | --- |
| B1 司机速度倍率 | 18127 / speed-factor（重播种 fresh v1） | **22/22 全过** | data/acceptance/speed-factor/result.json |
| 日常分单（11 司机含挂单号、79 停点） | 18127 / gate5-daily/load | passed=true、defects=[]、stage=done（3 批圈选 + 跨车 + 持久化 + 导出） | data/acceptance/speed-factor-daily/result.json |
| A 道路展示 online | 18125 / road（pid 9 蒙特利尔） | passed=true（跨河/换车/拖拽/离线降级） | data/acceptance/road/result.json |
| A 道路展示 offline | 18124 / road-offline（pid 9） | passed=true、stage=done | data/acceptance/road-offline/result.json |
| A 缺坐标（专用 harness） | 18126 / road-missing（pid 1，2 车） | passed=true：normal ok 1.9283 km → missing_coords「第 2 站 E缺少坐标」→ 返回 ok；两 CSV 字节一致 | data/acceptance/road-missing/result.json |

**回归命令更正**：docs/19 §4 把 A 缺坐标回归误写为通用 `acceptance_road_route.mjs … road-missing online 1`。
该通用 harness 的 switch-cars 阶段需「除跨河车外另有两辆 ≥3 停点的未锁定车」（共 ≥3 车），而缺坐标种子
（seed_road_missing.py）只有 normal+missing 两车，故必然在 switch-cars 断言失败——**非 B2 回退**，是文档命令错误。
正确回归为专用 `acceptance_road_missing.mjs BASE DEBUG_PORT OUT PID`（normal→missing→normal，验缺坐标显式不可用状态、
几何方案里程仍标注、版本/站序/两 CSV 不变）。本批 §4 已更正；docs/19 为 B1 已提交记录，不在本批改动范围，仅此注明。

## 4. 复现命令

```bash
# 后端（仓库根目录）
.venv/Scripts/python.exe -m pytest tests/test_road_matrix.py -q
.venv/Scripts/python.exe -m pytest tests/test_road_route.py -q
.venv/Scripts/python.exe -m pytest -q
# 前端
cd web && npx tsc --noEmit && npx vitest run && npm run build && cd ..
# B2 浏览器验收（隔离库；先起 Chrome --remote-debugging-port=9223 与自托管 OSRM:5000）
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix/app.db .venv/Scripts/python.exe tests/seed_road_matrix.py
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix-offline/app.db .venv/Scripts/python.exe tests/seed_road_matrix.py
CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18128
CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix-offline/app.db CHRISDISPATCH_OSRM_URL= .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18129
node tests/acceptance_road_matrix.mjs http://127.0.0.1:18128 9223 data/acceptance/road-matrix 1 1 1 http://127.0.0.1:18129 1 2
# 进程内矩阵冷/热耗时（157 点；写入 perf-inprocess.json 供浏览器 harness RM-10 读取）
PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix/app.db CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe tests/perf_road_matrix.py data/acceptance/road-matrix/perf-inprocess.json
# 回归（各自隔离库服务，B2 代码重启后）
node tests/acceptance_speed_factor.mjs http://127.0.0.1:18127 9223 data/acceptance/speed-factor 1 1 1
node tests/acceptance_daily.mjs http://127.0.0.1:18127 9223 data/acceptance/gate5-daily/load data/acceptance/speed-factor-daily
node tests/acceptance_road_route.mjs http://127.0.0.1:18125 9223 data/acceptance/road online 9
node tests/acceptance_road_route.mjs http://127.0.0.1:18124 9223 data/acceptance/road-offline offline 9
# 缺坐标项目用专用 harness（2 车种子：normal+missing）；通用 road_route harness 的 switch-cars 需 ≥3 车，不适用
node tests/acceptance_road_missing.mjs http://127.0.0.1:18126 9223 data/acceptance/road-missing 1
```

seed 输出 `{"project_id":1,"solution_id":1,"driver_id":1,"visits":[1..6],"perf_project_id":2}`，
对应验收脚本参数 `1 1 1 … 1 2`。B1 回归前 speed-factor 库需重新 seed（原始证据归档于
data/acceptance/speed-factor-b1-original/、speed-factor-daily-b1-original/）。

## 5. 剩余限制

- 默认模式仍 `geometric`；是否默认路网留 B3 业务裁决（任务书 B3「默认模式裁决」）。
- 几何模式 km/h 时间基（×1.30）与路网模式 km/h（路网公里）语义不对称，冻结保留，B3 统一裁决。
- `/route` 与 `/table` 独立 snapping 残差（本样例 14.8m，验收带 ≤50m）：面板「路网预计里程」与「当前方案里程」可能差数十米，属 OSRM 正常行为，双标签已区分。
- 逐腿 `ceil` 分钟粒度：短腿相对取整误差大（分钟粒度固有），累计不漂移。
- 路网模式依赖自托管 OSRM（公网 OSRM 被 DNS/TLS 屏蔽）；不可达时整矩阵降级几何并告警，不静默。
- `speed_model` legacy/current 设置未引入（docs/19 §5）。
- 版本链 prune 既有契约：中间 solved 版本不保留，Undo 跨号禁用（本批未改）。