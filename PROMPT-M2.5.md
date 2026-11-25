# M2.5 任务书：Agent 化（可直接粘贴）

> 插在阶段 2 收尾之后、阶段 3 之前，5 天。
> 目标：让每个操作**可脚本化、可重试、可观测**。不改求解逻辑，不改 CSV 契约，不改数据模型主结构。

---

## 0. 粘贴区

```
M2.5：Agent 化改造（5 天）。工作目录 F:\Project\ChrisDispatch。
先读 docs/06 ADR-010。这是横切能力改造，不是新功能：不要动 solver / scheduler / exporter，
不要改 CSV 契约，不要引入鉴权，不要拆表。

D1 幂等键
  · 表 idempotency_key(key PK, scope, request_hash, status_code, response_json, created_at, expires_at)
  · 请求头 Idempotency-Key，先覆盖 POST /solve 与 POST /imports/commit
  · 同 key 同 payload → 原样返回首次响应（带响应头 Idempotent-Replay: true）
  · 同 key 不同 payload → 409 E_IDEMPOTENCY_MISMATCH
  · TTL 24h，启动时清理过期

D2 作业落库 + 取消（独立求解进程，见 ADR-011）
  · 表 job(id, project_id ON DELETE CASCADE, kind, state, phase, done, total,
        input_version, result_solution_id ON DELETE SET NULL, error_json,
        cancel_requested, created_at, updated_at)
  · state CHECK IN ('queued','running','cancelling','cancelled','succeeded','failed')
  · 部分唯一索引 UNIQUE(project_id) WHERE state IN ('running','cancelling')
  · 新增 app/solver_worker.py：父进程 Popen 子进程，stdin 传请求，
    stdout 输出 {"phase":"..."} 进度行，最后一行 {"result":{...}}；子进程不碰数据库
  · 取消：DELETE /api/jobs/{id} → cancel_requested=1 → proc.kill() → wait(2s) → cancelled
    验收：DELETE 返回到进程退出 ≤3 秒，且不产生新方案
  · 启动时把所有 running/cancelling 标记为 failed(stale=true, code=E_JOB_INTERRUPTED)
  · GET /api/jobs/{id} 读库，保留最近 100 条或 7 天

  同批完成：未分配原因扩为 5 类（ADR-011 §2）
    capacity / shift / time_window / distance / no_route，按此顺序判定
    distance 的 detail 写 extra_km、extra_cost、best_driver_id
    禁止写"超过距离上限"——没有这个约束

D3 响应形状统一
  · 所有列表端点返回 {items, total, limit, offset}
  · 错误体保持 {code, message, detail} 不变
  · 同步改 web/src/api.ts 与受影响页面，不许出现两套形状

D4 CLI（stdio 优先，不引入重量级依赖，argparse 即可）
  · dispatch health
  · dispatch project list|create|get
  · dispatch import --project --kind --file [--commit]
  · dispatch solve --project [--time-limit 30] --wait
  · dispatch solution list|get|activate
  · --json：stdout 只输出单行 JSON；日志走 stderr；退出码 0/1/2/3
  · 环境变量 DISPATCH_BASE_URL，默认 http://127.0.0.1:8080
  · 每个写命令自动生成 Idempotency-Key

D5 schema_describe + 端到端
  · GET /api/schema：返回命令/端点、参数 schema、错误码、版本号（可由 OpenAPI 派生）
  · tests/e2e_cli.py：空目录 → 建项目 → 导入 → 求解 → 取方案，全程 CLI
  · 验收：≤3 分钟，退出码 0；同 key 重放返回同一 solution_id

硬约束：
  · 不改 solver.py / scheduler.py / 现有 CSV 相关代码
  · 不新增鉴权、不引入 Redis/Celery/消息队列
  · 单进程单库；作业并发上限保持 2
  · 每个 D 结束提交一次，commit message 写清做了什么

先回复：5 天的文件清单 + 表结构确认。确认后开工。
```

---

## 1. 为什么这五天值得插在阶段 3 前面

| 风险 | 如果先做阶段 3 | 现在做 |
|---|---|---|
| `solution_move` 重试产生重复方案 | 接口契约已固化，补幂等要改三处 | D1 已覆盖，move 直接复用 |
| 服务重启丢作业 | 前端/CLI 都要处理“作业消失” | D2 已持久化 |
| 响应形状不一致 | 每加一个客户端改一次 | 只有一个客户端时改完 |

---

## 2. 关键实现细节（避免返工）

### 2.1 幂等键的边界

- **key 的作用域**是“项目 + 操作”，不是全局。同一个 key 用在 `solve` 和 `commit` 上应视为不同请求。
- `request_hash` 用规范化后的请求体（JSON 排序键）+ 关键路径参数，**不要**把时间戳或随机数算进去。
- 只对 **写操作** 生效；`GET` 不参与。
- 重放返回**首次的状态码**（可能是 202），不要重新算成 200。

### 2.2 取消的正确姿势

OR-Tools 的 `Solve()` 是阻塞的，没有回调。两种可行做法：

1. **阶段边界取消**（推荐）：在 `reading_inputs → matrix_ready → first_solution → search_finished` 之间检查 `cancel_requested`，命中就抛 `E_JOB_CANCELLED`。
2. **时间片求解**：设较小的 `max_time_in_seconds` 分多次调用，每次之间检查。粒度更细，但会破坏 `seed=0` 的确定性。

**选 1**。取消是用户主动行为，牺牲一点响应速度换可复现，值得。

### 2.3 作业持久化后，内存态要退干净

现在 `JobStore.jobs` 是 dict，`active` 也是 dict。落库后：

- `jobs` 删除，全部读库。
- `active` 可以保留为“数据库唯一索引 + 进程内锁”的组合：`UNIQUE(project_id) WHERE state='running'`（SQLite 用部分索引）。
- 不要保留两份状态，否则重启后会出现“库里有、内存没有”。

### 2.4 CLI 的输出纪律

```bash
dispatch solve --project 6 --wait --json
# stdout: {"ok":true,"data":{"solution_id":6,"metrics":{...}}}
# stderr: [solve] reading_inputs ... 12s
```

- 不许把进度混进 stdout，否则 `| jq` 立刻失败。
- 失败时 stdout 仍输出结构化错误，退出码非 0，便于 Agent 分支。

---

## 3. 验收脚本（我会照跑）

```bash
# 1) 幂等
K=$(uuidgen)
dispatch solve --project 6 --wait --json --idempotency-key $K
dispatch solve --project 6 --wait --json --idempotency-key $K   # 应返回同一 solution_id

# 2) 取消（必须验证进程真的退出）
dispatch solve --project 6 --json > /tmp/job.json &
sleep 2 && time dispatch job cancel $(jq -r .data.job_id /tmp/job.json)
# 期望 ≤3s 返回；state=cancelled；ps/tasklist 里 worker 进程已消失；方案数不变

# 3) 重启
# 求解中 kill 服务 → 重启 → GET /api/jobs/{id} 应返回 failed + stale=true
# 注意：kill 父进程时子进程要一起退（Windows: taskkill /T），否则残留 worker

# 4) 端到端
python tests/e2e_cli.py     # 空目录 → 方案，≤3 分钟，退出码 0

# 5) 形状
curl -s localhost:8080/api/projects | jq 'keys'   # ["items","limit","offset","total"]
```

---

## 4. 完成后的状态

| 能力 | 之前 | 之后 |
|---|---|---|
| 脚本化 | 只能手拼 HTTP | `dispatch` 一条命令 |
| 重试 | 会重复求解 | 幂等键保护 |
| 可观测 | 作业在内存，重启即丢 | 作业落库，可查可取消 |
| 自描述 | 只有 OpenAPI | `GET /api/schema` + CLI `--help` |
| 契约一致 | 列表形状不统一 | 统一 `{items,total}` |

做完 M2.5，阶段 3 的 `solution_move` 就可以直接挂同一套幂等中间件，不需要返工。
