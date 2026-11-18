# 阶段 2 任务书（可直接粘贴）

> 阶段 1 已验收通过（含 `Notes 2` 修正）。本阶段只做「求解 + 甘特只读」，不做拖拽、不做导出。

---

## 0. 粘贴区

```
阶段 2：求解引擎 + 甘特只读展示。工作目录 F:\Project\ChrisDispatch。

先读 docs/06 ADR-008 与 ADR-009，按它们实现，不要自己定参数。
ADR-009 是 4 项必补（unserved 存 solution 级、甘特时间轴动态范围、并发求解拒绝、
输入变更则作业失败）+ 4 项口径（hard 无解 422、矩阵缓存失效、空车也要显示行、撤销组 disabled）。

本阶段只做：
  · 安装 ortools 9.15（Python 3.14 可用，已 dry-run 验证）
  · depot 坐标：项目级默认 45.40021/-73.51757，司机有值则覆盖（ADR-008 §1）
  · 距离矩阵：Haversine × 1.3，速度 40km/h
  · OR-Tools VRPTW：容量 + 软时间窗 + 班次 + 服务时长，允许 unserved
  · 方案落库：solution / step（含 arrival/start/finish/idle/distance_m）
  · 异步作业：solve 立即返回 job_id，前端轮询进度
  · 甘特只读：每车一行、时间轴、停点块、段距离、时间窗底纹、未分配计数

本阶段明确不做：
  · 拖拽改序/换车（阶段 3）
  · 导出 CSV（阶段 4）
  · 地图、地理编码
  · 事件推送、租约、MCP

硬约束：
  · 时间一律用「当日分钟数」，禁止 datetime 参与业务计算
  · 求解结果只写库，不生成任何 CSV
  · 前端不算时间，只渲染服务端返回的 step

验收（我会照跑）：
  1. 导入 11.17 停点(150) + 二车司机(6) 后点求解，30 秒内出结果
  2. 甘特每块时间与 GET /api/solutions/{id} 完全一致
  3. 容量/班次无违反；时间窗违反若存在，metrics.late_minutes 如实报告
  4. 同参数同 seed 连续跑两次，step 指纹一致
  5. 未分配列表带原因码（capacity/time_window/shift/no_route）
  6. pytest 全绿，新增求解器测试用 20 个点的小规模算例，不依赖 30 秒

先回复：你对 ADR-008 的理解 + 阶段 2 文件清单。确认后再写代码。
```

---

## 1. 阶段 2 的坑（提前说，省一轮返工）

| 坑 | 说明 |
|---|---|
| **时间单位混用** | OR-Tools 内部用整数。全部转成「分钟」或「秒」，选一个贯穿到底；不要一会儿分钟一会儿秒 |
| **距离单位** | 矩阵用**米**存储，展示/导出再转公里。`step.distance_m` 是米，别在库里存公里 |
| **弧成本不等于距离** | 弧成本应含行驶时间/时长权重，否则求解器只优化公里、不管时间 |
| **软时间窗的实现** | 用 `AddDimension` 的 slack + 二次惩罚（或对晚到加软下界），不要简单放宽下界——那样等于没有时间窗 |
| **容量为 0** | 表示不限，不能当成"容量 0 = 装不下" |
| **未分配建模** | 不要用"惩罚值很大的假节点"草率处理；要么允许节点被跳过并计数，要么用 disjunction penalty |
| **求解阻塞 event loop** | FastAPI 里必须放线程池/后台任务，禁止在 async 路由里直接跑 30 秒 |
| **甘特行高与块宽** | 块宽 = 服务时长（不含行驶），行驶用连线表示；不要把行驶塞进块宽，否则和导出对不上 |
| **depot 两行** | 甘特要不要显示 0/999 两个 depot 点？**显示为行首尾的小标记**，不占块宽 |

## 2. 建议的文件改动

```
app/services/solver.py          新增：矩阵 + OR-Tools 模型 + 指标
app/services/solutions.py       新增：落库、读取、激活
app/api/solve.py                新增：solve / jobs
app/api/solutions.py            新增：读取方案
app/schemas.py                  扩展：SolveOptions、SolutionOut、StepOut
app/models.py                   solution / step 补字段（若阶段 1 未建全）
migrations/versions/0002_*.py   depot 两列 + solution/step 索引
web/src/pages/Timeline.tsx      新增：甘特只读
web/src/components/Gantt.tsx    新增：行、块、时间轴、连线
tests/test_solver.py            新增：20 点小算例 + 约束校验
```

## 3. 验收细节（照抄给开发）

```bash
# 1) 求解耗时
time curl -s -X POST localhost:8080/api/projects/2/solve \
  -H 'Content-Type: application/json' -H 'If-Match: <ver>' -d '{}'
# 期望 202 + job_id，10ms 内返回

# 2) 轮询
curl -s localhost:8080/api/jobs/<job_id> | jq '.state, .progress'

# 3) 方案自洽
curl -s localhost:8080/api/solutions/<sid> | jq '
  [.drivers[].steps[] | select(.stop_number != 0 and .stop_number != 999)]
  | length'          # 应等于 已服务停点数

# 4) 容量校验
# 对每辆车：sum(load) <= capacity（capacity=0 跳过）
```

## 4. 阶段 2 完成后应该看到什么

- 点「重新优化」→ 顶栏进度 → 甘特出现 6 行、101 个块（11.17 远线）
- 左侧未分配面板显示 49（若容量/班次约束与历史一致）
- 里程/时长数字与 `metrics` 一致
- 刷新页面，方案还在（已落库）

> 如果未分配数量和 49 差很多，不要调参数去凑这个数——那是阶段 5 校准的事。阶段 2 只看"约束不违反 + 时间自洽"。
