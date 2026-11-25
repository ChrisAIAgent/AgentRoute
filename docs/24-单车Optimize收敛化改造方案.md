# 24. 单车 Optimize 收敛化改造方案（只做单车，不动全局）

**日期**：2026-11-19
**范围**：仅 `LocalRoutes.sort()` 及其调用链；全局 `solver.py` VRPTW 不改
**触发**：用户明确「只要单车跑 Optimize 达到最优路线、尽可能接近参考产品，全局没那么重要」
**前置**：内部归档的空间质量基线 §3、改派三档研究

---

## 1. 结论

单车 Optimize 是带时间窗的 TSP（TSPTW），20–80 点规模可在毫秒到秒级逼近最优。**当前实现的问题不是引擎能力，而是搜索强度与种子策略**——原型验证表明，仅替换这两处即可把交叉降 71%、里程降 7%，空间质量达到甚至超过参考产品参照。

**这是一次约 60–100 行代码、单文件、可独立验收的工程改动，无需换引擎、无需动全局求解器。**

---

## 1A. 三个入口的覆盖核实（必读）

用户指出的三个入口，逐条查了 API 层、后端 service、前端调用点，结论如下。

### 覆盖矩阵

| # | 入口 | 前端调用 | API | 后端 | 是否走 `LocalRoutes.sort()` |
|---|---|---|---|---|---|
| A | **拖入单车（放入并优化该车）** | `Gantt.tsx:218` DropZone `optimize-${id}` → `Timeline.tsx:349,353` `optimize=true` → `plan.write('steps', moves, true)` | `PATCH /solutions/{sid}/steps` | `solution_edits.move(optimize=True)` → `:180-184` `engine.sort(did, orders[did])` | ✅ 是（**无 bounds**） |
| B | **选择的单车优化**（选中某车点 Optimize） | `Timeline.tsx:385` `plan.write('optimize-routes',{driver_ids:selectedDrivers})` | `POST /optimize-routes` | `optimize_selection(visit_ids=None)` → `:233-234` `engine.sort(did, orders[did], bounds.get(did))`，bounds={} | ✅ 是（**bounds 为空**） |
| C | **画圈 Assign 到司机** | `Timeline.tsx:393` `plan.write('assign-and-optimize',{visit_ids,driver_ids})` | `POST /assign-and-optimize` | `optimize_selection(visit_ids=...)` → `:232` `engine.assign()` 后 `:233-234` `engine.sort(..., bounds)` | ✅ 是（**有 bounds**） |

**三条路径最终都调用同一个 `LocalRoutes.sort()`**，是本方案唯一的改动点。改一处，三处同时受益。

### 三个必须知道的行为细节

1. **A 路径只在"放入并优化该车"落点触发重排**。`Gantt.tsx:217` 还有 `best-${id}`（最佳插入），走 `best_gap()` 只插最佳位置、**不重排**；拖到普通 `row-${id}` 只按落点时间插入、也不重排。这与参考产品的三档语义一致（`docs/18`），是刻意设计，不是遗漏。

2. **B 与 C 在前端有分流**：`Timeline.tsx:218,385` 的 `mixed` 判定——若圈选集合里含**未分配停点**（`!owners.has(id)`），点 Optimize 会弹出司机选择框，最终走 `assign-and-optimize`（即 C），而不是 `optimize-routes`。也就是说"选择单车优化"在纯已分配场景才是 B，混合场景自动并入 C。

3. **只有 C 带 bounds 硬约束**：`optimize_selection` 里 `assign()` 返回每个司机的班次返回上界，`sort(did, order, latest)` 对超出最新的候选直接判死。A 和 B 不传这个上界。

### bounds 是否削弱优化效果——实测结论

`data/acceptance/verify-single-route-paths.py`：16 条真实路线，同一算法分别带 / 不带 bounds 跑改进搜索。

```
bounds 无影响: 16/16
均值里程 no-bounds 82.8  with-bounds 82.8
```

**结论**：在班次宽松（本项目实际班次 12:30–23:59）时 bounds 不构成额外约束，三条路径优化质量一致。但班次紧张的项目里 bounds 可能剪掉更优解——这是一个独立的、优先级较低的改进项，不阻塞本次改造。

### 一个容易误认的入口

底部工具栏的 **`Reoptimize` 按钮不是单车优化**：`Timeline.tsx:386` `onReoptimize={()=>setOptimizeOpen(true)}` → `OptimizeDialog` → `POST /projects/{id}/solve` → **全局 `solver.py` VRPTW**。本次改造**不覆盖**它，也不应该覆盖（用户已明确全局优先级低）。

---

## 2. 原型验证结果（可复现）

脚本：`data/acceptance/single-route-optimize-proto.py`
数据：24 条真实参考产品单车路线（12–25 点，几何成本口径，与 ChrisDispatch geometric 模式一致）。

| 指标 | 当前 sort() | 改进算法 | 参考产品参照 | 结论 |
|---|---|---|---|---|
| 平均交叉数 | 1.33 | **0.38** | 2.04 | 降 71%，优于参照 |
| 平均里程 | 91.9 km | **85.4 km** | 89.0 km | 降 7%，且 24 条无一增加 |
| 目标函数成本 | 基线 | 16/24 改善，其余持平 | — | 无劣化 |

典型路线（用户截图同类「一团糟」场景）：

| 路线 | 当前 | 改进 | 收益 |
|---|---|---|---|
| MTL-Yue-2 (15 点) | 295.7 km / X6 | 198.3 km / X3 | 里程 −33%，交叉减半 |
| MTL-Achraf-2 (13 点) | 86.2 km / X5 | 70.9 km / X1 | 里程 −18%，交叉 −80% |
| MTL-Tao-2 (14 点) | 115.7 km / X2 | 98.7 km / X1 | 里程 −15% |
| MTL-Charan-2 (15 点) | 38.1 km / X7 | 36.6 km / X1 | 交叉 −86% |

> 口径说明：参考产品参照是把其站序在同一几何模型下重放的空间量，仅作方向性对照；成本因几何 ETA 与参考产品真实 ETA 不同，只在 current / improved 之间比较（同一目标函数）。改动落地后应以路网矩阵模式做最终验收。

### 改进算法三要素

1. **多起点种子**：最近邻 / 时间窗优先 / 最远点，三个起点各跑一遍取最优（当前只有 tw_end 一个种子，且它恰好是空间质量最差的种子）
2. **收敛式 2-opt**：迭代到无改进（当前硬编码只跑 2 遍）
3. **Or-opt**：移动 1–3 连续点到任意位置，跳出纯 2-opt 局部最优

---

## 3. 改造清单（工程师直接执行）

### M6A-01 种子多样化 — `route_optimization.py`

`sort()` 现按 `priority = (tw_end, -load, vid)` 构造单一 seed（`:40-42, :57-60`）。改为：

```python
def seeds(self, did, order):
    # 1) 最近邻：从 departure 出发贪心最近
    # 2) 时间窗优先（保留现有 priority）
    # 3) 最远点优先
    ...
    return [nn_seed, tw_seed, far_seed]
```

`sort()` 对每个 seed 独立跑局部搜索，取 `min(cost)`。现有 `min((cost(order), order), (cost(seed), seed))` 框架可直接扩展。

验收：MTL-Yue-2、MTL-Achraf-2 的 seed 不再被 tw_end 顺序锁死。

### M6A-02 2-opt 收敛化 — `route_optimization.py:44-54`

```python
# 现在
for _ in range(2):
    ...
    if candidate_cost >= best_cost: break
# 改为
while True:
    ...
    if candidate_cost >= best_cost - EPS: break
```

加最大迭代上限（如 50 遍）防病态抖动。保留 first-improvement 与现有成本口径不变。

验收：24 条样本的平均交叉 ≤0.5。

### M6A-03 Or-opt 邻域 — `route_optimization.py`

新增 `or_opt()`：对长度 1/2/3 的连续段，尝试移到任意位置，接受成本下降者。接在 2-opt 收敛之后，再跑一次 2-opt（交替到稳定）。

验收：成本相对 M6A-02 再降或持平，无一劣化。

### M6A-04 交叉惩罚（可选，第二阶段）

按内部归档研究 §2.1 的指标口径，在成本里加路线内交叉惩罚：

```python
cost = base_cost + CROSS_W * crossings(sequence)
```

注意：交叉是全局量，不能进 OR-Tools 的成对 arc cost；但单车的 `LocalRoutes.cost()` 是对整条序列求值，可以直接加。建议 `CROSS_W` 从 1.0 起调，用原型脚本扫参。

验收：交叉数相对 M6A-03 再降，里程增加 ≤2%。

### M6A-05 路网矩阵验收

在 `matrix_mode=road` 下重跑上述验收（B2 已支持，项目级开启即可）。几何模式作为离线降级仍保留。

---

## 4. 影响面与不变项

**只改**：`app/services/route_optimization.py` 的 `sort()` 及新增辅助函数。

**不改**：
- 全局求解器 `app/services/solver.py`（VRPTW、权重、搜索参数全部不动）
- 成本权重 `app/schemas.py:SolveWeights`（distance=1, time=0.5, late=50, overtime=50）
- 时间算法 `app/services/scheduler.py:lay_out_route`
- 调用链 `solution_edits.py` 的 `optimize_selection` / `move(optimize=True)`（入口不变，行为自动受益）

**确定性**：种子、搜索顺序均为固定遍历，无随机数 → 同输入同输出，满足 ADR-009 指纹可复现要求。

**性能**：单车 24 点原型在 Python 穷举下瞬时完成；最坏 80 点的 Or-opt + 2-opt 交替仍在百毫秒级，远低于交互预算（ADR-020）。

---

## 5. 验收口径

| 场景 | 标准 |
|---|---|
| 24 条样本回归 | 平均交叉 ≤0.5，平均里程 ≤86 km，成本无一劣化 |
| 用户截图路线 | MTL-Reda-2 (19 点) 空间连续，交叉从当前水平降到 ≤2 |
| 确定性 | 同 seed 跑两次 fingerprint 一致 |
| 性能 | 单车 Optimize p95 ≤150ms（ADR-020） |
| 回归 | 现有后端测试全绿；`move` / `optimize_selection` 的版本链行为不变 |

对照脚本：`data/acceptance/single-route-optimize-proto.py`（含 current / improved / 参考产品三方对比，可直接复跑）。

---

## 6. 为什么不做全局

- 用户明确全局优先级低；全局 VRPTW 涉及跨车分配与均衡，改动面大、验收复杂。
- 单车 Optimize 是主路径（圈选 → Assign → 单车重排 → 手动微调，见 ADR-019），收益最直接。
- 单车质量提升后，即使全局站序不完美，调度员可通过单车重排快速修正——这正是参考产品的工作方式。

全局优化的三个方向（交叉惩罚、路网矩阵、元启发式升级）记录在内部归档研究 §5，留待后续里程碑。
