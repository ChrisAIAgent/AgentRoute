# 剩余全量任务书：M3.5 + M4 + M5（一次性执行）

> 前置状态：阶段 3 已验收（`67f4dfa`，后端 88 项 / 前端 7 项全绿）。
> 本文件覆盖剩余 **26 个任务单元**，一次性执行到可打包状态，中途不再请求确认。
> 冲突时优先级：`docs/06` ADR > `docs/01` > `docs/09` > 本文件。

---

## 0. 执行纪律（先读，违反即视为未完成）

1. **不再分批等待确认。** `PROMPT-M3.5.md` §0 末尾“先回复……确认后再写代码”一条**作废**，直接实现。
2. **按 Gate 推进，每个 Gate 结束必须**：`pytest -q` 全绿 → `npm test` 全绿 → `npm run build` 通过 → 单独 commit。
3. **同一个 Gate 连续两次失败**：停止，输出失败点与已排除的假设，不许降低验收标准换取通过。
4. **不许改已通过的 88 项断言语义**。若确需改，先停下来在报告里单列，不得静默修改。
5. **不许伪造数据**：性能数字、字节比对结果、回归偏差必须来自实际运行；没跑的写“未执行”。
6. **不许新增需要 API key 或联网才能启动的运行前置。** 地图默认必须无 key 可用。
7. **CSV 契约只在 Gate 4 实现，且只从 `app/services/exporter.py` 产出。** 其他任何位置拼 CSV 一律回退重做。
8. 前端新增文件一行一句，不沿用 `Timeline.tsx` 的多语句单行风格；不改旧文件既有风格。

---

## 1. 总顺序（26 项 / 5 个 Gate）

| Gate | 任务 | 产出 | 出口判定 |
|---|---|---|---|
| **1** | M3.5-01 地图基座 · 02 套索 · 03 圈选面板 · 04 上下分栏 | 地图与甘特同屏，圈选批量改派 | 圈 9 点改派 = 1 请求 = 1 版本 |
| **2** | M3.5-10 求解子集 · 05 设置面板 · 11 司机扩展字段 · 06 路线锁定 | 参数与设置可存可生效 | 锁 2 车重解，两车顺序逐条不变 |
| **3** | M3.5-07 Dispatch 表 · 08 交换路线 · 09 保存并重优化 · 12 未分配置顶 | 派单管理闭环 | 交换后两车里程和不变 |
| **4** | M4-01～08 导出与契约冻结 | `exporter.py` + 导出页 + 门禁 | 全部配对基线回归通过，契约测试可阻断 |
| **5** | M5-01～06 打包与打磨 | 便携目录 + 诊断 + 手册 | 非开发机双击可起（真机验证由用户执行） |

---

## 2. Gate 1：地图 + 圈选（4 项）

严格按 `PROMPT-M3.5.md` §0 执行，以下 6 条为补充硬点：

1. **瓦片**：默认 Leaflet + `VITE_TILE_URL`（缺省 OSM 栅格），必须显示 attribution。不得引入 Google Maps。`MAPBOX_TOKEN` 只作可选覆盖。
2. **适配层**：`web/src/lib/map/` 只对外暴露 `MapAdapter`，组件不直接碰 Leaflet 实例；地图只接 props，不读全局 store。
3. **命中**：套索多边形存 `{lat,lng}`，射线法在经纬度平面判定；屏幕坐标只在采样时转换一次。218 点 < 50ms。
4. **批量改派**：一次 `PATCH /api/solutions/{sid}/steps`，`moves=[{visit_id, driver_id, position:null}]`；`position=null` = 追加末尾（阶段 3 已实现，不要改语义）。禁止循环单点提交。
5. **禁用原因必须可见**：空选 / 求解中 / 项目只读 / 含无坐标停点，四种文案分别给出，不许只置灰。
6. **分栏**：上地图下甘特，分隔条 20%–80%，比例存 `localStorage`，双击回 50%；拖动时 `requestAnimationFrame` 节流，松手后再让甘特重算可见区。

**Gate 1 验收**：150 点 / 6 车地图出全部带序号 marker 与 6 条路线；圈 9 点改派只产生 1 个版本；Shift 并集、Esc 清空；三种禁用文案；刷新后分栏比例保持；88 + 7 项测试与构建全绿。

---

## 3. Gate 2：参数、设置、司机字段、锁定（4 项）

### 3.1 M3.5-10 求解子集参数

`SolveOptions` 增三字段，缺省行为与现在完全一致：

```jsonc
{ "driver_ids": [3], "relax_shift": false, "ignore_capacity": false }
```

| 字段 | 语义 | 约束 |
|---|---|---|
| `driver_ids` | 参与求解的车辆子集 | 省略或空 = 全部；含不存在/不属于该项目的 id → `422 E_DRIVER_NOT_FOUND` |
| `relax_shift` | 不校验班次上限，`overtime_minutes` 照常统计 | 仅影响求解，不影响导出与人工调整 |
| `ignore_capacity` | 不校验容量 | 同上；`warnings` 追加 `CAPACITY_IGNORED` |

只选 1 车 + 上述两项 = 单虚拟车预优化，用于看地理聚类。求解结果照常落库，不特殊标记。

### 3.2 M3.5-05 求解设置面板

`project.settings` 以 JSON 落库（新增列 + 迁移），七组按 `docs/01` §9.7：

| 组 | 落地要求 |
|---|---|
| 优化偏好 | `optimization_preference` 三选一映射到 `weights` 预置；`auto_balance` 用「各车时长上界 = 均值 × 1.15，不可行时逐步放宽并告警」实现 |
| 时间 | `tw_mode` 已有；`fixed_departure` 固定首点发车不后移；`strict_start`；两项 lateness 映射到 `weights.late` / `overtime` |
| 默认值 | `default_duration_min` / `default_load`，只作用于导入缺省，不改历史数据 |
| 单位 | 仅显示层，不改存储与导出 |
| 地图 | provider + key + `road_factor`；`road_factor` 变更需提示重解 |
| 导出 | 文件名前缀（默认值与 §7.0 一致）、是否含自定义列 |
| 语言 | 仅中英切换，不做第三方语言 |

**两条必须如实标注、不许假装生效**：

- `avoid_tolls`、`use_traffic`：当前距离是 Haversine × `road_factor`，无路网拓扑与实时路况 → **照常落库与展示，标注“当前数据源不支持，暂不生效”，且不参与求解**。要支持需另接 OSRM/Valhalla，不在本次范围。
- 求解中或方案已派单：优化类设置置灰，提示 `SETTINGS_CANNOT_BE_CHANGED`；改完提示“需重新优化”。

### 3.3 M3.5-11 司机扩展字段

新增 `driver.breaks`（JSON）、`driver.speed_kmh`、`driver.end_address` + `end_lat/lng`。

- **午休**：用虚拟节点建模 —— 每车一个只允许该车访问的节点，时间窗 = 休息窗，服务时长 = 休息时长，强制访问（不可丢弃）。该节点**不得进 `step`、不得进导出、不得计入停点数**。
- **每车速度**：共享 150×150 矩阵会失效，改用带 `vehicle_id` 的 transit callback（距离矩阵保留，时间按车算）。若评估后成本不可接受，允许退让为项目级速度，但**必须在最终报告里单列这条退让**，不许静默忽略。
- **终点地址**：有值时最后一站后回该点并计入里程与时长；无值时回 depot。
- **导入映射直接以 `司机Excel表/三车sample-drivers.xlsx` 为验收样本**：该表已含 `End Address`、`Driving Speed`、`Break Start`、`Break End` 四列，全部有值或全空都要能正确处理；空值走默认（无终点回 depot、速度取项目默认、无午休）。
- **`Driving Speed` 当前全为 1，单位未确认。** 实现时先按“倍率 × 基准速度”处理（1 = 不缩放），把该假设写进报告；禁止直接当 1 km/h 落库。若用户后续确认为 km/h，只改换算系数，不改列名与存储语义。

### 3.4 M3.5-06 路线锁定

`driver.locked` 已存在。语义是**缩小求解范围**，不是钉死结果：

1. 取 `locked=1` 的车及其停点集合 L；
2. 用剩余车辆、剩余停点 `V\L` 求解；
3. 锁定车原顺序拼回；
4. **必须**用 `lay_out_route` 对全部车统一重算时间与里程；
5. 锁定车超容量/破窗只出 `warnings`，不阻断。

接口：`PATCH /api/drivers/{id} {locked}` + 批量 `POST /api/projects/{pid}/drivers/lock {locked, driver_ids[]}`。

**Gate 2 验收**：只选 1 车求解全部点排成一条线；`driver_ids` 含非法 id 返回 `E_DRIVER_NOT_FOUND`；七组设置刷新保持、求解中置灰；午休时段内确实不排单且导出无休息行；锁 2 车重解后这 2 车停点与顺序逐条不变。

---

## 4. Gate 3：派单管理闭环（4 项）

### 4.1 M3.5-07 Dispatch 管理表

5 列：`Driver` / `Stops` / `Dispatch status` / `Phone` / `Last updated`。
状态 `WAITING_FOR_DISPATCH` ↔ `DISPATCHED`，与甘特共用行序；`Last updated` 用服务端时间。
不做 Copy link / Resend link（P2，需短信与公网地址）。

### 4.2 M3.5-08 交换整条路线

`POST /api/solutions/{sid}/swap-route {driver_a, driver_b}`：
两车停点序列互换 → 全量重算 → 新版本并激活。
不变量：两车里程之和不变；容量、迟到、超班次按新载重重新判定并出 `warnings`。

### 4.3 M3.5-09 保存并重新优化

停点编辑面板加按钮，走现有 `POST /solve`（带当前 `project.settings`），成功后新版本并激活。
编辑未保存时按钮禁用并说明原因。

### 4.4 M3.5-12 未分配置顶 + Force Schedule All

未分配改为甘特最顶部独立橙色行（不再只放右侧列表），带 `See Unscheduled Reasons` 与 `Force Schedule All`。
强制排入后 `unserved=0`；仍排不进时逐条给出原因码（`capacity` / `shift` / `time_window` / `distance` / `no_route`），不许笼统提示失败。

**Gate 3 验收**：交换后里程和不均；重优化生成新版本且可撤销；强制排入后 unserved 归零或逐条给因；Dispatch 表状态切换刷新保持。

---

## 5. Gate 4：导出与契约冻结（8 项）

唯一出口 `app/services/exporter.py`；契约唯一来源 `docs/01` §7（列名/列序/空值/公式）、§13.2（三层断言）。

### 5.0 基线数据（已钉死，不要自行挑选）

| 角色 | 文件 | 关键数字 |
|---|---|---|
| 停点输入 | `停点/11.17蒙特全部停点.xlsx` | 79 个停点，26 列，表头在第 1 行 |
| 司机输入 | `司机Excel表/三车sample-drivers.xlsx` | 11 行 = 10 名司机 + `MTL-挂单号1` 占位；`Capacity` 全部 1000 |
| 期望 solution | `Routific导出结果/Routific solution - 11.17全部蒙特利尔线 - 2026-11-17.csv` | **101 行** = 79 停点 + 2×11 车 |
| 期望 summary | `Routific导出结果/Routific summary - 11.17全部蒙特利尔线 - 2026-11-17.csv` | 11 行：`MTL-挂单号1` 为 0/0/0，其余 10 车合计 79 停点 |

三条硬规则：

1. **11.17 的对照只能用 `三车sample-drivers.xlsx`。** 用 `二车sample-drivers.xlsx` 或更少的车会装不下，停点被挤到下一车，行数与每车分配都会变，比对结论无效。
2. `MTL-挂单号1` 是占位行（0 停点、Capacity 1000），**必须保留**；导出时它仍要出 2 行 depot（ADR-002 / ADR-003）。
3. 基线配对以 `Routific导出结果/` 下实际存在的 solution + summary 为准（当前 5 组），缺 summary 的组只做 solution 断言，缺 solution 的组不参与回归。

| ID | 要求 |
|---|---|
| M4-01 | solution 31 列 + summary 4 列，全部从 exporter 产出；接口 `GET /api/projects/{id}/export/{solution\|summary\|all}` |
| M4-02 | UTF-8 **无 BOM**、**CRLF**、引号规则、数值不取整；除算法列外与基线逐字节一致 |
| M4-03 | 文件名 `Routific solution - {项目名} - {YYYY-MM-DD}.csv`；项目名空时省略该段；`all.zip` 可选含 `unserved.csv` |
| M4-04 | 导出前校验：行数 == 已分配停点 + 2×车辆数；不符返回 `E_EXPORT_BLOCKED` 并列出差异明细 |
| M4-05 | 导出页：列配置预览、前 5 行预览、单位提示；预览必须与下载文件同源同值 |
| M4-06 | 回归脚本：`Routific导出结果/` 下全部基线 → 偏差表（停点/里程/时长），容差按 §8.6，输出 Markdown |
| M4-07 | 字段级比对：按 `(Driver Name, Visit Name)` join，业务列 100% 相等，差异输出明细 |
| M4-08 | `tests/test_contract_frozen.py`：列序/编码/行数/行序/文件名/公式六项；故意改一列名必须让 CI 失败 |

补充硬点：

- 导出行序 = 车内 `seq` 顺序，司机行按甘特行序；depot 行 `Idle="0"`、`Load=""`（ADR-003）。
- 午休虚拟节点、未分配停点不得出现在 solution.csv。
- summary 的 `Time(min)` / `Distance` / `Number of Stops` 按 §7.5 公式，不得自行改口径。

**Gate 4 验收**：`Routific导出结果/` 下全部配对基线跑完并出偏差表（11.17 全部蒙特利尔线为主基线）；契约门禁故意改列名后 fail；导出页预览与实际文件一致。

---

## 6. Gate 5：打包与打磨（6 项）

| ID | 要求 |
|---|---|
| M5-01 | 便携目录：内嵌 Python 3.12 embeddable + 预装 site-packages + `启动.cmd`；**首次运行不联网、不需装 Python**。PyInstaller 仅作备选，若采用需说明 ortools 打包方式 |
| M5-02 | 日志落 `data/logs/app.log`（滚动）+ 一键诊断包（版本、求解器版本、最近 200 行） |
| M5-03 | 每次求解前快照 `app.db`，保留 10 份，提供手动恢复入口 |
| M5-04 | 空态/错误态/加载态统一组件；无 `alert`；错误带下一步建议 |
| M5-05 | 300 点 / 10 车压测：求解 ≤ 90s，UI 不冻结；数据用脚本生成，记录真实数字 |
| M5-06 | 图文手册 + 3 分钟上手脚本（按“导入→求解→圈选调整→导出”四步） |

**Gate 5 验收**：在**本机另一个目录**解压后双击可起、能完成一次导入到导出；真机（非开发机）验证由用户执行，报告里标注“未执行”。

---

## 7. 最终报告格式（必须逐项回答）

1. 每个 Gate 的 commit hash 与测试数（后端/前端/构建）。
2. Gate 1 的地图方案（瓦片源、适配层文件）、圈选判定耗时实测。
3. Gate 2 的设置七组落库字段名；午休建模方式；**每车速度是否退让**及原因。
4. Gate 3 的交换不变量实测值（两车里程和，前后）。
5. Gate 4 的基线偏差表摘要（最大偏差项与数值）、契约门禁失败演示记录。
6. Gate 5 的便携目录结构、包体积、冷启动耗时。
7. **未验证项清单**：明确写“未执行”，不许留空。
8. **与文档的偏离清单**：每条给出原因与影响面。

---

## 8. 明确不做

- 客户主数据库、Live Track、司机端、短信/邮件通知、报表页、结束当天、Webhook、多语言、时区、账号与计费。
- MCP 服务端（CLI + REST 已够）；租约、SSE 实时跟随、并行拖动、建议模式（第二版）。
- `avoid_tolls` / `use_traffic` 的真实生效（需路网与路况源）。
