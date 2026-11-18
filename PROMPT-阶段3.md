# 阶段 3 任务书：甘特拖拽 + 派单矩阵 + 撤销（可直接粘贴）

> 阶段 2 与 M2.5 已验收（68 项测试、ADR-013 已修）。本阶段做"能改"的那一半：拖拽、矩阵、撤销。
> 读 `docs/06` ADR-014，提交契约与撤销语义都在那一份里，不要自己设计。

---

## 0. 粘贴区

```
阶段 3：甘特拖拽 + 派单矩阵 + 撤销/重做。工作目录 F://Project//ChrisDispatch。
先读 docs/06 ADR-014（提交契约/撤销语义）与 ADR-015（7 项必补），按它们实现。

【第 0 步：等价重构，必须先做】
把 scheduler.py 里 build_plan 的车内时间循环抽成纯函数 lay_out_route()，
只算时间与距离，不校验、不抛错：
  lay_out_route(driver, ordered_visit_ids, visits, indices, matrix, departure,
                start_overrides=None)
    start_overrides=None   → start = max(arrival, tw_start)   人工调整用
    start_overrides=[...]  → 使用给定 start                    求解用
build_plan 改为调用它 + 原样校验（输入输出、错误码、异常条件全不变）。
manual_plan 也调用它 + 生成 warnings。
判定标准：原有 68 项断言一条不改仍全绿。
⚠️ 不要复制一份时间循环到 manual_plan——两套算法会让"求解后"与"拖动后"的里程对不上。

【后端：四个接口】
1. PATCH /api/solutions/{sid}/steps
   入参：{moves:[{visit_id, driver_id|null, position}]}（position 1-based，越界追加末尾）
   行为：按目标状态重排 seq → 全量重算 → 生成新版本（version_no+1, status='edited'）
         → 截断其后版本 → 清理超 20 版的 edited → 激活
   返回：完整方案 {solution_id, version_no, version_total,
                   can_undo, can_redo, can_revert, metrics, warnings, drivers[], unserved[]}
   规则：body 出现 arrival_min/start_min/finish_min/arrival/start/finish 任一
         → 422 E_TIME_FIELD_NOT_ALLOWED（detail 列出非法字段名）
         一次请求内原子；失败整体回滚
2. POST /api/solutions/{sid}/undo     激活 version_no-1，无则 409 E_NO_UNDO
3. POST /api/solutions/{sid}/redo     激活 version_no+1，无则 409 E_NO_REDO
4. POST /api/solutions/{sid}/revert-to-solved  激活最近一个 solved 版本
   GET /api/solutions/{sid} 增加 can_undo / can_redo / can_revert

发车时间（ADR-015 §0）：保留各车当前方案 steps[0].arrival_min，向后重算，不重优化发车时刻。
  空车同上，缺失则回退 driver.shift_start。早到 = idle 等待，不告警；插到最前导致迟到 = LATE 告警。

超限不阻断（ADR-014 §4）：OVER_CAPACITY / LATE / OVERTIME 只标红 + warnings，不拒绝提交。

【前端】
· 甘特：同行改序、跨行换车、拖到未分配；拖动中只本地预览，松手一次提交
· 甘特虚拟化按【时间窗水平方向】，6 个司机行全渲染——不要按行虚拟化
· 派单矩阵：行=司机(6 行不虚拟) × 列=停点(150 列虚拟)，
  列顺序固定按停点名称排序（可选时间窗开始）——不要按车内顺序排，否则拖动后列位会跳
  列宽 32px，列头短名 + tooltip；单元格显示车内序号
· 撤销组按 can_* 启用；tooltip 写"回退到上一版方案"，不要写"解锁"
· 两视图联动只做高亮（描边 2s），不做滚动同步
· 筛选（搜索/只看未分配）只影响显示，落点计算必须基于完整车内顺序
· 收到 409：中止拖拽、重读项目与方案、提示"方案已被其他窗口修改"
· 前端测试加 vitest：npm test 覆盖同车前后移/跨车/空车/未分配落点

明确不做：地图、路线锁定、批量锁定、跨项目复制方案、租约、SSE 实时跟随。

硬约束：
· 前端不得计算时间；落库后以服务端返回为准
· 不得用"最后一次写入生效"掩盖冲突
· 不改 solver.py / exporter.py；scheduler.py 只做等价重构
· solution_edits.py 开事务，solutions.py 只读；edits 不得调 solutions 的写方法

验收（我会照跑）：
1. 跨车拖 1 个点：两车时间与里程更新，生成新版本，刷新后保持
2. Undo / Redo / Undo all 正确；CLI 调同样接口也能撤
3. 连续 3 次修改 version_no 递增，不分叉
4. 并发提交后到者 409，界面恢复并提示
5. 塞爆一辆车：提交成功但容量条红、warnings 有 OVER_CAPACITY
6. 150 点 PATCH < 150ms；拖动 60fps；松手到稳定 < 400ms
7. pytest 全绿，原有 68 项断言不改
8. scheduler 重构后 68 项断言仍全绿（证明是等价重构）
9. 筛选"只看未分配"后拖动，落点与不筛选时一致
10. PATCH 响应自带完整方案，Network 里只有一条 solutions 请求（无二次 GET）

先回复：lay_out_route 的签名与 build_plan 改造方案 + 拖拽命中与 position 计算 + 文件清单。
确认后再写代码。
```

---

## 1. 三个最容易做错的地方

### 1.1 position 用"插入到第几位"，不是"放到谁后面"

`position` 为 1-based 目标位置，服务端负责把所有 `seq` 重排为 `1..N`。

如果前端传"目标块的 id"，服务端还要处理"目标块已被移动"的歧义；传位置则没有这个问题。
跨车拖动时，先算目标车内的插入位置，再和 `visit_id` 一起提交。

### 1.2 拖动中不要提交，松手一次提交

常见错误：`onDragOver` 里防抖提交。后果是拖过 10 个格就产生 10 个版本，撤销栈直接爆掉。

正确做法：

```
pointerdown  → 记录起点、捕获指针
pointermove  → 只更新本地 ghost 位置与落点高亮（不请求）
pointerup    → 计算 {driver_id, position}，提交一次
```

### 1.3 版本必须线性

用户可能：拖 → 撤销 → 拖。这时第三个版本应该取代第二个，而不是从第一个分叉。

服务端在 PATCH 时执行：

```sql
-- 先删当前版本之后的所有版本（含其中的 solved——它们已被这次编辑取代）
DELETE FROM solution WHERE project_id = ? AND version_no > ?;
-- 再插入新版本，version_no = 当前 + 1
```

少了这一步，`undo/redo` 会出现"回到一个已经不存在的分支"。

`project.current_solution_id` 必须在删除前指向仍存在的版本，否则会悬空。

**`Undo all` 的目标固定为 version_no 最小的 solved（首个求解结果）**，
清理历史时必须保护它不被删——否则"全部撤销"没有落脚点。

---

## 2. 派单矩阵的最小实现

| 项 | 要求 |
|---|---|
| 行 | **司机（6 行，含空车），全部渲染，不做行虚拟化**；行头显示 停点数 / 载量 / 容量条 |
| 列 | **停点（150 列，按列虚拟化）**；列序固定按停点名称（可选按时间窗开始），**不按车内顺序** |
| 列宽 | 32px；列头只显示短名，完整名称进 tooltip；表头固定，不可拖拽 |
| 单元格 | 已分配显示车内序号；不在此车显示空；冲突（超容量/破窗）标红 |
| 拖放 | 格 → 另一行同列 = 改派并追加到目标车末尾；格 → 未分配区 = 移出 |
| 筛选 | 搜索 + 只看未分配；**只影响显示，落点基于完整车内顺序** |
| 批量 | 多选后"分配到某车"、"移出"（P1，可与拖拽同批） |
| 联动 | 点格 → 甘特对应块描边 2s；反向同理。**只高亮，不做滚动同步** |

矩阵不做时间轴，不要试图把甘特塞进矩阵。
6 行不需要虚拟化——真正的量在 150 列，虚拟化列即可。

---

## 3. 测试策略

| 层 | 用例 |
|---|---|
| 服务层 | move 后 `seq` 连续、时间重算、depot 首末不被动、段距离正确 |
| 版本 | 连续 3 次 move → version_no 1,2,3；undo 后 move → 截断为 2 |
| 冲突 | 旧 `If-Match` 提交 → 409，且不产生新版本 |
| 超限 | 塞爆容量 → 200 + warnings，方案仍生成 |
| 边界 | `position` 为 0、为 N+1、visit 已在目标车、visit 不存在 |
| 未分配 | 拖出 → reason=manual；拖回 → reason 清空 |

浏览器交互（拖拽命中、ghost 跟随）用 Chrome 手工验收，不做自动化——成本高于收益。

---

## 4. 完成后的状态

- 甘特可拖动、可撤销，刷新后保持
- 派单矩阵可拖放分配，与甘特联动
- 每次修改产生版本，CLI 与前端用同一套 undo/redo
- 阶段 4 只需实现导出，不再动交互
