# M3.6 任务书：分配与排序解耦（可直接粘贴）

> 背景：全局 Optimize 在 Routific 里是**前置强制**——不优化就没有 route 对象，圈选与改派无从谈起。
> 本项目把它降级为可选初稿，主路径改为「圈选 → Assign → 单车重排 → 人工/Agent 微调」。
> 依据：ADR-019。前置：Gate 4 返修已通过并提交。

---

## 0. 粘贴区

```
M3.6：分配与排序解耦。工作目录 F://Project//ChrisDispatch。
先读 docs/06 ADR-019。只做本文档四件事，不要顺手改求解器目标函数。

【1. 空白方案：没有全局解也能改派】
导入停点提交后，若该项目没有任何 solution，自动创建一版 draft：
· status='draft'，version_no=1，drivers 全部为空（steps 只有 depot 两行），
  全部停点进 unserved，reason='not_assigned'，metrics 全 0，warnings=[]。
· 若已有 solution：新增停点进当前方案的 unserved，其余分配原样保留，生成新版本。
· draft 与 solved/edited 同表同结构，可被 GET /solutions/{sid} 读到、可导出。
· revert-to-solved 语义不变（仍指最早 solved）；只有 draft 时 can_revert=false。
· 地图、甘特、矩阵在 draft 下必须正常渲染：79 个未分配点、11 行空车。

【2. Assign 时可选顺带重排】
PATCH /api/solutions/{sid}/steps 的 body 增加可选 optimize: boolean（默认 false）。
· optimize=true 时：先按 moves 落分配，再对**本次收到停点的车**重排顺序，
  其余车一个字节都不动；整个请求一个事务、一个版本。
· 重排只改车内顺序，不换车、不改停点集合、不改发车时刻
  （发车取当前 steps[0].arrival_min，空车回退 shift_start）。
· 时间窗按软窗处理：排不进原窗就出 LATE 告警，不拒绝请求。
· 容量不参与重排（集合已定），超容量照常出 OVER_CAPACITY。

【3. 重排与局部分配两个接口】
A) POST /api/solutions/{sid}/optimize-routes
  body: {driver_ids:[int]}      // 必填，非空；仅重排这些车
  行为：对每辆车做「停点集合固定、带时间窗的 TSP 重排」，逐车独立求解；
        其他车不变；全量重算后用 lay_out_route 落时间；新版本并激活。
  返回：完整方案（与 PATCH steps 同形状）。
  规则：
  · driver_ids 含不存在或不属于该方案的车 → 422 E_VALIDATION
  · 空车跳过，不算失败
  · 同一输入同一结果（固定 seed），便于撤销与对比
  · 单车 ≤ 30 点应在 200ms 内完成

B) POST /api/solutions/{sid}/assign-and-optimize
  body: {visit_ids:[int], driver_ids:[int]}   // 均必填、非空
  行为：把这些停点作为一组，在给定司机集合内做局部 VRPTW 分配 + 排车，
        已有其他车的停点一律不动；成功后新版本并激活。
  约束：visit_ids 可以包含已分配的停点（会被重新分配到 driver_ids 中），
        也可以包含未分配停点；driver_ids 之外的车不受影响。
  规则：
  · 出现不属于该方案的 visit_id / driver_id → 422 E_VALIDATION
  · driver_ids 为空 → 422，提示至少选一辆车
  · 时间窗软约束，排不进照常出 LATE，不拒绝

【4. 前端】
· 圈选面板：保留 改派 下拉 + [Assign] 按钮；Assign 旁加复选框
  「分配后优化该车路线」，默认勾选 → 走 PATCH steps 的 optimize=true。
· 工具栏新增 [Optimize]（与全局 Reoptimize 分开）：
  - 未圈选 → 置灰，tooltip「先圈选停点」
  - 选中全部已分配 → 直接调 optimize-routes（车主去重），文案「Optimize N drivers」
  - 选中含未分配停点 → 弹出小对话框：司机多选（默认全选）+「分配并优化」，
    调 assign-and-optimize；取消不产生请求
· 停点详情侧栏（宽 320px，浮在地图右侧，可关闭，Esc 关闭）：
  点 marker 或甘特块 → 选中并打开；显示 名称/地址/时间窗/载量/服务时长/备注/
  当前所属车与序号/是否未分配；底部三个动作：编辑、改派、移出。
  编辑复用现有停点编辑弹窗，不要在侧栏里另写一套表单。
· 侧栏打开时不得阻断继续圈选（pointer-events 只作用于面板本身）。

【硬约束】
· 前端不算时间、不算里程、不算顺序得分；一律以服务端返回为准。
· 重排不得调用全局 solve；不得复用 driver_ids 那套“重新分配”的路径。
· 不改 exporter 的列与公式；draft 导出必须与 solved 同结构。
· 保持 103 项后端断言不改；新增用例覆盖下列场景。

【验收（我会照跑）】
1. 新建项目 → 导入 79 停点 + 11 司机 → 不点任何优化，地图出 79 个未分配 marker，
   甘特 11 行空车，指标 0/0/0
2. 圈选 9 个点 → Assign 给 MTL-Tao-2（勾选“分配后优化”）→ 只产生 1 个版本，
   该车 9 个点顺序合理，其余 10 车无变化
3. 再圈选 5 个点 → 工具栏 Optimize 可点，文案显示「Optimize 1 driver」→ 只重排该车
4. 不圈选时 Optimize 置灰且 tooltip 为「先圈选停点」；
   选中含未分配点时弹出司机多选框，选全部司机执行「分配并优化」→ 等价于一次全局分配
5. 点 marker 打开右侧详情，字段与停点表一致；Esc 可关；关闭后仍能继续圈选
6. 全局 Reoptimize 仍可用，生成 solved 版本；draft 版本仍在历史里
7. draft 直接导出：31 列、行数 = 已分配 + 2×11，结构与 solved 一致
8. pytest / npm test / npm run build 全绿

先回复：draft 的创建时机与对现有版本链的影响、optimize-routes 的求解建模方式
（逐车 TSP 还是全局固定分配）、侧栏与选中态的接口，再写代码。
```

---

## 1. 为什么 draft 必须存在

现在的版本链是 `solved → edited → …`，`edited` 依赖已有 `steps` 才能改。没有全局解时，`PATCH /steps` 无处落脚，产品就被迫“先 Optimize”。

draft 把起点从“求解结果”换成“导入结果”，链条变成 `draft → edited → …`，全局解只是其中一种版本来源。

对现有语义的影响只有两处，其余不动：

| 项 | 处理 |
|---|---|
| `revert-to-solved` | 语义不变，仍回到最早 solved；只有 draft 时按钮禁用 |
| 版本保留 20 条 | draft 计入版本总数，且**不得被 prune 删除**（它是链条起点） |

## 2. 重排不是重新分配

必须把两件事在实现上彻底分开：

| | 输入 | 可变 | 不可变 |
|---|---|---|---|
| 全局 solve | 全部停点 + 全部车 | 归属、顺序 | 无 |
| optimize-routes | 指定车 + 其现有停点 | **仅顺序** | 归属、停点集合 |

如果重排走了全局 solve 的路径，就会出现“只想调顺序，结果 5 个点被换到别的车”——这正是要避免的。

逐车 TSP 的建模建议：每车一个独立子问题，节点数 = 该车停点数 + 2（depot 起终），
时间窗软约束，目标为距离 + 迟到惩罚；车与车之间无耦合，串行求解即可，天然确定性。

## 3. 按钮语义

三个入口各司其职，不许合并：

| 按钮 | 作用 | 前置 |
|---|---|---|
| `Reoptimize` | 全局重新求解，可改归属 | 无（但要确认覆盖当前方案） |
| `Optimize N drivers` | 只重排选中车 | 有圈选且全部已分配 |
| `Assign` | 把选中点给某车，可选顺带重排 | 有圈选 |

`Optimize` 在空选时置灰是刻意的：它必须有明确的作用对象，否则用户会以为它是第二个全局优化。
