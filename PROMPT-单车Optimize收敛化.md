# PROMPT-单车Optimize收敛化.md

> 目标：只改造单车 Optimize 的站序搜索质量，使其空间质量接近 Routific。不动全局求解器。
> 背景与证据：`docs/23`、`docs/24`；原型脚本 `data/acceptance/single-route-optimize-proto.py`（已验证可行）。

## 任务范围

只改 `F:\Project\ChrisDispatch\app\services\route_optimization.py` 的 `LocalRoutes.sort()` 及新增辅助函数。
调用链 `solution_edits.py` 的 `optimize_selection` / `move(optimize=True)` 保持入口不变。
**禁止**改动 `app/services/solver.py`、`app/schemas.py:SolveWeights`、`app/services/scheduler.py:lay_out_route`、任何全局 VRPTW 逻辑。

### 三个入口必须同时验证

`LocalRoutes.sort()` 被三条路径共用（详见 `docs/24` §1A），改完后三条都要实测：

| 入口 | 操作 | 后端路径 |
|---|---|---|
| A 拖入单车 | 把停点拖到司机行的「放入并优化该车」放手 | `PATCH /steps` optimize=true → `move(optimize=True)` |
| B 选择的单车优化 | 圈选某车若干停点，点 Optimize（选中车数=1） | `POST /optimize-routes` → `optimize_selection(visit_ids=None)` |
| C 画圈 Assign | 圈选停点 → 选司机 → 「分配并优化」 | `POST /assign-and-optimize` → `optimize_selection(visit_ids=...)` |

注意 A 路径只有「放入并优化该车」这个落点才重排；拖到「最佳插入」或普通行不重排，这是刻意设计（对应 Routific 三档），不要改成一律重排。

## 背景

单车 Optimize 是带时间窗的 TSP（TSPTW）。当前 `sort()` 有两个缺陷：
1. 只用单一 tw_end 种子（`priority`，:57-60），该种子空间质量最差，把站序锁死在截止时间顺序；
2. 2-opt 硬编码只跑 2 遍（:44），远未收敛，密集路线停在局部最优。

原型已证明：换成多起点 + 收敛 2-opt + Or-opt，24 条真实样本平均交叉从 1.33 降到 0.38（−71%）、里程从 91.9 降到 85.4 km（−7%），24 条无一里程增加。目标函数成本 16/24 改善、其余持平。

## 输入

- 现有 `LocalRoutes` 类（成本 `cost()`、插入 `insertion()`、评分 `score()` 保持不变）
- 成本口径：`distance×1 + 迟到×50 + 加班×50 + 总时长×0.5`
- 快照数据由 `optimize_selection` / `move` 传入，无需改数据契约

## 要做的改动

### 1. 种子多样化
新增 `seeds(did, order)`，产出三个候选起点：
- 最近邻：从 `departures[did]` 出发，每步选 `matrix['travel']` 最小的未访问点
- 时间窗优先：保留现有 `priority` 排序
- 最远点优先：起点选离 depot travel 最大者，其余按原序

`sort()` 对每个 seed 独立跑局部搜索，取 `min(cost)`。

### 2. 2-opt 收敛化
把 `for _ in range(2)` 改为 `while` 循环，迭代到 `candidate_cost >= best_cost - EPS` 停止；加上限 50 遍防病态抖动。保留现有 first-improvement 逻辑。

### 3. Or-opt 邻域
新增 `or_opt(did, order, latest)`：对长度 1/2/3 的连续段，尝试移到任意位置，接受成本下降者。接在 2-opt 之后，与 2-opt 交替到稳定（加总上限防死循环）。

### 4.（可选，放第二步做）交叉惩罚
在单车 `cost()` 里加路线内交叉惩罚 `CROSS_W * crossings(sequence)`，交叉计数用线段相交测试（见 `docs/23` §2.1 官方口径）。`CROSS_W` 用原型脚本扫参，从 1.0 起。注意只加在单车成本，不碰全局 arc cost。

## 约束

- 确定性：种子与遍历顺序固定，无随机数。同输入必须同 fingerprint（ADR-009）。
- 性能：单车 80 点的 Or-opt + 2-opt 交替须在 150ms 内（ADR-020 p95）。
- 成本权重、时间算法、版本链行为一律不变。
- 时间窗/休息/加班的计算口径完全沿用 `lay_out_route`，不要重写。

## 验证

1. 复跑 `python data/acceptance/single-route-optimize-proto.py`，确认原型基线（平均交叉 0.38 / 里程 85.4 km）。
2. 用同样 24 条样本，把改造后的 `LocalRoutes.sort()` 实际跑一遍，对比：平均交叉 ≤0.5、平均里程 ≤86 km、成本无一劣化。
3. 用户截图路线 MTL-Reda-2（19 点）：空间连续，交叉 ≤2。
4. **三个入口逐一验证**（见上表）：A 拖入「放入并优化该车」、B 单车 Optimize、C 画圈 Assign 后，对同一辆车得到一致的改善（交叉下降、里程不增）。三者结果允许有差异（bounds/C 场景不同），但都必须优于改造前。
5. 确认「最佳插入」和普通拖放仍然不重排（回归，别误伤）。
6. 同 seed 连续跑两次，fingerprint 一致。
7. 后端全量测试通过；`move` / `optimize_selection` 的版本链、undo/redo 回归无破坏。
8. 若做了第 4 项交叉惩罚：里程相对第 3 项增加 ≤2%。

## 输出

- 修改后的 `route_optimization.py`
- 一份对照结果（24 条样本的改造前/后成本、里程、交叉），写入 `data/acceptance/single-route-after.json`
- 简短的验收结论（哪些项过、哪些项未过，未过给原因）

## 明确不做

- 不改全局 Optimize / VRPTW / `solver.py`
- 不换求解引擎
- 不做跨车重分配、不做全局均衡
- 不改前端甘特/地图
