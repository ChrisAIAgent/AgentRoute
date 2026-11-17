# 阶段 2 实施清单（待确认，尚未编码）

目标：OR-Tools 自动分车并持久化，在本地 Plan 页面显示只读甘特，交给人工复核。按 ADR-001～007；不依赖旧版 Routific 的持续在线或其接口。

## 前置验收

阶段 1 修复后：26 项自动化测试通过；订单 999171907 的 notes2 为 Lime Griffintown；已执行 git init。

浏览器 5 条验收已执行至第 5 条，前四条通过，第五条未通过；不能用 HTTP 测试代替：

1. 点击 Create，创建指定日期项目并重新打开。
2. 单页上传真实司机与停点文件，确认映射和校验，提交后显示 6 趟次、150 停点、0 阻断。
3. 点击停点分页并搜索 999171907，确认 Notes 2 为 Lime Griffintown。
4. 在专用验收项目中 Edit 一个停点，保存坐标/时间窗/载量/时长，刷新并重新打开读回。
5. 点击 Duplicate，打开副本核对司机与停点计数；点击 Delete 查看二次确认后取消，验证副本保留。

重启后 Chrome 连接恢复，开启文件网址访问权限后完成真实上传。项目“11.17浏览器点击验收”保留 150 原始停点、6 趟次；两次上传均 0 阻断、0 警告。分页分别显示 1–50、51–100、101–150；搜索 999171907 显示 Notes 2 为 Lime Griffintown。编辑六字段后刷新、重新进入读回成功，随后已恢复样本原值。

第 5 条：Duplicate 点击产生原生 prompt；点击调用和确认调用发生 CDP 超时。读回未发现副本，故复制未通过，删除取消尚未执行。新 Chrome 标签可正常读取项目列表；Windows 原生窗口工具无法确认当前 URL 而停止，本轮不继续使用该工具。现场截图位于 `data/acceptance/stage1-browser-projects.png`。

## 文件清单

| 文件 | 职责 |
|---|---|
| `app/services/matrix.py` | Haversine 距离、road_factor、speed_kmh、矩阵缓存 |
| `app/services/solver.py`、`heuristic.py` | OR-Tools 容量、时间窗、班次、服务时长、unserved；按 §8.7 退化并如实标记 |
| `app/services/scheduler.py` | 唯一服务端时间计算，等待、到达、开始、完成、返回与指标 |
| `app/services/jobs.py` | 异步求解、真实进度、取消、项目快照版本 |
| `app/services/solutions.py` | 方案与步骤原子写入、当前方案读取、未分配原因、实际路线占用校验 |
| `app/api/solve.py`、`jobs.py`、`solutions.py` | 求解和方案读取接口 |
| `app/services/drivers.py`、`app/api/drivers.py` | 补齐 depot 坐标的 service 与 PATCH |
| `app/schemas.py`、`errors.py`、`main.py`、`requirements.txt` | 参数、E_ 错误码统一、路由、OR-Tools 依赖 |
| `app/services/projects.py`、`app/api/health.py` | 真实 current_solution/status 与求解器可用性 |
| `web/src/pages/Timeline.tsx` | Plan 只读甘特、未分配列表、求解进度 |
| `web/src/components/Gantt.tsx`、`TimelineToolbar.tsx` | 44px 行、220px 行头、30min 刻度、停点块、行驶段、时间窗、depot |
| `web/src/pages/Drivers.tsx` | Edit 补齐司机趟次起点坐标 |
| `web/src/api.ts`、`types.ts`、`App.tsx`、`styles.css` | 页面接入、作业轮询和设计令牌样式 |
| `tests/test_matrix.py`、`test_solver.py`、`test_schedule.py`、`test_jobs.py`、`test_solutions.py` | 150/6 求解 ≤30 秒、时序、空车、取消、版本冲突、持久化、同人占用警告 |
| `tests/test_drivers.py`、既有测试 | 起点坐标编辑及 E_ 错误码回归 |
| `README.md`、阶段 2 验收记录 | 可复现命令及实际输出 |

不提前实现拖拽、派单、导出 CSV、CLI、地图、地理编码、MCP、事件推送、租约。既有历史方案继续保留；若发现需新增数据库字段，先补充迁移文件清单再实施。

## 接口清单

- `POST /api/projects/{id}/solve`：`{options}` → `202 {job_id}`。求解读取输入快照，提交结果时检查原项目版本，不能覆盖期间的导入或修改。
- `GET /api/jobs/{job_id}`：真实阶段、进度、结果或错误。
- `POST /api/jobs/{job_id}/cancel`：取消求解。
- `GET /api/projects/{id}/solutions`：历史方案列表。
- `GET /api/solutions/{sid}`：趟次、步骤、服务端时间、距离、指标、unserved、同人路线占用警告。
- `PATCH /api/drivers/{id}`：补齐 start_lat/start_lng；需 If-Match，写入走 service。
- 现有项目详情和 health 接入真实方案状态；错误码按 ADR-007 统一 E_ 前缀并同步前端和测试。

## 已核对的输入补充

真实司机样本只有 Start Address，没有 start_lat/start_lng。已只读核对 `Routific导出结果/Routific solution - 11.17蒙特利尔远线 - 2026-11-17.csv` 的 Stop 0/999：六趟次的司机名与完整地址均精确匹配样本，12 条 depot 行坐标一致，纬度 45.40021、经度 -73.51757。

阶段 2 拟以这些已匹配的 depot 记录作为坐标来源，通过 service 补齐并记录来源。不能据街道文本推断未匹配地址，也不调用地理编码；当前尚未写入坐标。

用户已说明订单 999170372 取消，解释了原始样本 150 与 Routific 页面 149 的差异。保留原始导入 150 行的验收；本次待分车集合应排除该订单。取消状态的存储与入口需在阶段 2 清单确认时明确，尚未修改原始文件或项目停点。

同人班次区间只做导入警告；有路线后比较实际首站出发至末站返回的占用时间，阶段 2 仍报告警告，不擅自升级成求解硬约束。
