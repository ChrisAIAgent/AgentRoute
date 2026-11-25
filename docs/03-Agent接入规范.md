# Agent 接入规范（MCP · CLI · REST）

> 阅读提示：本文件包含后续接口设想。当前可调用能力以运行服务 /api/schema 和现有路由为准，文字与语音的实施顺序见 13-Agent-Native落地计划.md。

> 本项目的核心差异点：**系统必须能被 Agent 完整驱动**，UI 只是其中一个客户端。
> Agent 接管命令、标准分单流程和错误处理见 `skills/chrisdispatch-dispatch/SKILL.md`；运行时先执行 `dispatch schema --json` 获取当前操作清单。
> 配套 `01-开发文档.md`。阅读对象：后端开发、Agent 集成方。

---

## 1. 为什么这件事值得单独一章

参考产品这类 SaaS 调度工具，Agent 基本无法接手，原因是结构性的：

| 障碍 | 参考产品的形态 | 本系统的做法 |
|---|---|---|
| 入口 | 只有网页，操作依赖拖拽与弹窗 | API 全量覆盖，UI 与 Agent 同权 |
| 鉴权 | 账号 + 短信/验证码 + 会话 Cookie | 本地文件 token，无交互式登录 |
| 状态 | 方案在服务端，页面刷新即丢上下文 | 全部落本地 SQLite，可由 id 重建任意状态 |
| 输出 | 只能人工点"下载" | `export` 直接写文件并返回路径 |
| 可重复 | 同一操作两次结果不同且无法解释 | 固定 `seed`，同输入同输出，附指纹 |
| 报错 | 前端 toast，机器读不到 | 结构化错误码 + `hint` |
| 并发 | 无版本概念，覆盖即丢失 | 全局 `version` + `If-Match` |

**验收口径**：一个 Agent 在不打开浏览器的情况下，能从空目录完成"建项目 → 导入 → 分车 → 调整 → 导出"，并复现同一结果。

---

## 2. 三层接口，一个内核

```
          ┌──────────────────────────────┐
          │        service 层（唯一实现）  │
          │  importer / solver / exporter │
          └───────┬───────────┬──────────┘
                  │           │
        ┌─────────▼──┐   ┌────▼─────────┐   ┌──────────────┐
        │  REST API  │   │ CLI (argparse) │   │ MCP Server   │
        │  FastAPI   │   │  dispatch …  │   │ stdio / SSE  │
        └─────────┬──┘   └────┬─────────┘   └──────┬───────┘
                  │           │                    │
                  └───────────┴────────────────────┘
                          同一套请求/响应模型
```

**硬性约束**

1. MCP 工具与 CLI 子命令**只能是 service 层的薄封装**，禁止在其中写业务逻辑。
2. 三者共用同一份 Pydantic 模型；新增字段先改模型，再改三处暴露。
3. 任何一个功能，如果只有 UI 能触发，视为**未完成**（见 `01` §11 非功能要求）。

---

## 3. 输出契约

### 3.1 统一信封

成功：

```json
{ "ok": true,
  "data": { },
  "meta": { "version": 12, "trace_id": "01J...", "elapsed_ms": 8214 } }
```

失败：

```json
{ "ok": false,
  "error": { "code": "E_VERSION_CONFLICT",
             "message": "方案已被修改",
             "hint": "重新读取 solution 后再提交",
             "detail": { "expected": 11, "actual": 12 } } }
```

**CLI 约定**：`--json` 时 **stdout 只输出 JSON**，日志与进度全部走 stderr。禁止把"正在求解…"混进 stdout。

### 3.2 错误码表（机器必须能分支）

| code | HTTP | 含义 | Agent 应采取的动作 |
|---|---|---|---|
| `E_VALIDATION` | 422 | 输入非法（字段级 `detail.fields`） | 修正参数重试，不要盲目重试 |
| `E_NOT_FOUND` | 404 | 资源不存在 | 停止，刷新列表 |
| `E_VERSION_CONFLICT` | 409 | 乐观锁冲突 | 重新 GET 后用新 version 重试 |
| `E_INFEASIBLE` | 200/`ok:false` | 无可行解（约束冲突） | 放宽 `tw_mode`/`allow_unserved` 或减少约束后重试 |
| `E_GEOCODE_FAILED` | 200/`ok:false` | 地址无法解析（`detail.visit_ids`） | 手工给坐标或改地址 |
| `E_JOB_TIMEOUT` | 408 | 任务超时 | 增加 `time_limit_s` 或缩小规模 |
| `E_EXPORT_BLOCKED` | 409 | 导出前校验未通过（行数/列数不符） | 按 `detail.checks` 修复 |
| `E_PERMISSION` | 403 | 路径越界或危险操作未确认 | 加 `confirm: true` 或改路径 |
| `E_INTERNAL` | 500 | 未预期错误（含 `trace_id`） | 上报，不要重试超过 1 次 |

### 3.3 资源 ID

- 全部为整型自增，`project_id` / `solution_id` / `job_id` / `step_id` 在各自作用域内稳定。
- 停点与司机用数据库 id，**不用名称做键**（名称可重复、可改）。
- 每次变更 `project.version + 1`；`solution.version_no` 独立递增。

---

## 4. MCP 工具集

服务名：`dispatch`。传输：`stdio`（默认）/ `sse`（调试）。工具名采用 `动词_名词`。

### 4.1 项目

| 工具 | 入参 | 出参 |
|---|---|---|
| `project_list` | `limit?`, `cursor?` | `items[{id,name,plan_date,version,counts}]` |
| `project_create` | `name`, `plan_date`, `timezone?`, `distance_unit?` | `project` |
| `project_get` | `project_id` | `project`（含 counts 与 options） |
| `project_update` | `project_id`, `patch`, `expected_version` | `project` |
| `project_delete` | `project_id`, `confirm: true` | `{deleted:true}` |

### 4.2 导入与停点

| 工具 | 入参 | 出参 |
|---|---|---|
| `import_preview` | `project_id`, `kind: "drivers"\|"visits"`, `path` | `import{id, rows, detected_mapping, issues[]}` |
| `import_commit` | `project_id`, `import_id`, `mapping?`, `mode: "append"\|"replace"` | `{inserted, updated, skipped, issues[]}` |
| `visits_list` | `project_id`, `q?`, `driver_id?`, `unserved?`, `limit`, `cursor` | `items[]` + `page` |
| `visit_update` | `visit_id`, `patch`, `expected_version?` | `visit` |
| `drivers_list` | `project_id` | `items[]` |
| `driver_update` | `driver_id`, `patch` | `driver` |

> `import_preview` 必须返回**检测到的列映射**与**逐行问题**（行号 + 原因 + 建议），Agent 才能自动决定是否 `commit`。

### 4.3 地理编码

| 工具 | 入参 | 出参 |
|---|---|---|
| `geocode_run` | `project_id`, `visit_ids?`（缺省=全部 pending） | `job_id` |
| `geocode_result` | `job_id` | `{state, done, total, failed:[{visit_id, address, reason}]}` |

### 4.4 求解与方案

| 工具 | 入参 | 出参 |
|---|---|---|
| `solve_run` | `project_id`, `options?`, `expected_version` | `job_id` |
| `job_get` | `job_id` | `{state, progress, result?}` |
| `job_wait` | `job_id`, `timeout_s`（默认 120） | 同 `job_get`，阻塞至完成或超时 |
| `solution_get` | `solution_id`, `include: ["steps"]` | `solution{drivers[], unserved[], metrics}` |
| `solution_move` | `solution_id`, `moves[]`, `expected_version`, `dry_run?` | `{new_solution_id, version}`；`dry_run=true` 时返回预览指标且**不落库**（建议模式） |
| `solution_activate` | `solution_id` | `{active:true}` |
| `solution_list` | `project_id` | `items[{id,version_no,status,metrics}]` |

`solution_move` 的 `moves` 语义（**只传目标状态，不传时间**）：

```json
{ "moves": [
    { "visit_id": 4211, "driver_id": 3, "position": 5 },
    { "visit_id": 4218, "driver_id": null }
] }
```

`driver_id: null` 表示移出到未分配。服务端重排 `seq`、重算全部时间与段距离，生成新方案并返回新 id。

### 4.5 导出

| 工具 | 入参 | 出参 |
|---|---|---|
| `export_run` | `project_id`, `solution_id?`, `kinds:["solution","summary"]`, `out_dir?`<br>**不得接受列/分隔符/编码/排序等参数（格式已冻结）** | `files[{kind,path,bytes,sha256,rows,cols}]` |
| `columns_get` | `project_id` | `{base[],custom[]}` |
| `columns_set` | `project_id`, `columns`, `confirm: true` | `{ok:true}` |

`export_run` 返回 `sha256` 与行列数——Agent 可据此做幂等校验与回归比对，不需要再读文件。

### 4.6 自描述

| 工具 | 说明 |
|---|---|
| `schema_describe` | 返回全部工具名、入参 JSON Schema、错误码、版本号。Agent 启动时先调它，避免猜参数 |
| `health` | `{status:"ok", version, db_path, solver:"ortools"|"heuristic"}` |

### 4.7 接管与实时事件

| 工具 | 入参 | 出参 |
|---|---|---|
| `lease_acquire` | `project_id`, `owner: "agent"`, `scope`（`{project:true}` / `{drivers:[..]}` / `{visits:[..]}`）, `ttl_s` (默认 300) | `{lease_id, holder, scope, expires_at}` |
| `lease_renew` | `lease_id` | `{expires_at}` |
| `lease_release` | `lease_id` | `{released:true}` |
| `events_tail` | `project_id`, `since_revision?`, `limit` (默认 50) | `items[{revision,type,actor,payload,ts}]` |
| `solution_revert` | `solution_id`, `to_revision`, `confirmed: true` | `{new_solution_id}` |

**只有长任务才申请租约**（重解、批量调整 > 5 秒）。日常几次 move 直接写，靠 `revision` 冲突检测即可，不要无谓加锁。

**长任务的标准动作**

```
1. lease_acquire(project_id, scope={"drivers":[2,3]}, ttl_s=300)
   → 只锁 2、3 号车；用户仍可拖 1、4、5 号车，界面提示"2、3 号车调整中"
2. 执行批量调整（每次写都带 expected_version）
3. 每 60s lease_renew                        # 长任务必须续租
4. lease_release                             # 结束立即释放，别等 TTL
```

**只锁必要的范围**：`scope` 越窄，人能并行做的事越多。只有整项目重解才用 `{"project": true}`。
拿不准就按车锁 —— 415 错误（`423 LOCKED`）只在真正交集时出现，不会因为"锁得宽"而更容易成功。

**建议模式（不落库）**

不确定该不该改时，先 `solution_move(dry_run=true)` 拿预览：

```json
{ "preview": { "moves_applied": 12, "metrics": {
    "total_distance_km": 806.4, "total_time_min": 2341, "unserved": 47 },
    "delta": { "distance_km": -5.7, "unserved": -2 } } }
```

宿主可以把这份预览呈现给人，人确认后再用同一组 `moves` 正式提交。`dry_run` 不产生事件、不占租约。

**三条纪律**

1. **拿不到租约就不要硬写**：返回 `423 LOCKED` 时读取 `holder`，向用户报告"有人正在编辑"，不要轮询重试。
2. **释放要在 `finally` 里**：异常路径也必须释放，否则用户要等 TTL 到期才能操作。
3. **每次写操作都会产生事件**：Agent 不需要自己广播，但应把 `trace_id` 传下去，便于用户在界面上追溯"这批改动是哪个任务做的"。

**Agent 读推送的方式**

MCP 是请求-响应模型，不主动接收 SSE。两种做法：

- **轻量**：每次动作后调 `events_tail(since_revision)` 取增量，既拿状态也确认自己的写入已生效。
- **事件驱动**：由宿主应用（如桌面端）订阅 `/events`，把事件转成新的工具调用或提示注入。本系统只保证 SSE 可用，不规定宿主实现。

> `schema_describe` 是 Agent 友好的关键：模型不需要重读文档，就能拿到准确参数定义。

---

## 5. CLI 规格

```bash
dispatch --help
dispatch project create --name "11.17 远线" --date 2026-11-17 --json
dispatch import  --project 3 --kind visits --file ./停点.xlsx --json
dispatch import  --project 3 --import-id 7 --commit --mode replace
dispatch geocode --project 3 --wait
dispatch solve   --project 3 --time-limit 30 --seed 0 --wait --json
dispatch solution get 41 --with-steps --json
dispatch solution move 41 --moves '[{"visit_id":4211,"driver_id":3,"position":5}]' --json
dispatch export  --project 3 --solution 41 --out ./out --json
```

约定：

| 项 | 规定 |
|---|---|
| 退出码 | `0` 成功；`1` 业务失败（`error.code` 可读）；`2` 参数错误；`3` 内部错误 |
| `--json` | stdout 单行 JSON（不做美化，便于管道） |
| `--wait` | 阻塞直到 job 完成，打印最终结果 |
| `--follow` | 输出进度到 stderr，可组合 `--wait` |
| 路径 | 一律接受相对路径，内部转绝对路径；越出 `APP_DATA_DIR` 需 `--allow-outside` |
| 幂等 | 同一 `--idempotency-key` 重复调用返回首次结果，不重复求解 |

`/api/schema` 的每条命令包含 `description` 和 `arguments`；`arguments.location` 区分 `positional`（位置参数）与 `option`（选项），`type: array` 表示可重复参数，`content_schema` 指向 `schemas` 中的请求体 JSON Schema。内置 Agent 可直接据此生成工具定义，无需猜测命令行拼法。

---

## 6. REST 补充约定

| 头 | 用途 |
|---|---|
| `If-Match: <version>` | 所有写操作必带；缺失返回 `428`，不匹配 `409` |
| `Idempotency-Key: <uuid>` | 求解与导出支持，24 小时内去重 |
| `X-Trace-Id` | 响应回传，便于查日志 |

长任务：

```
POST /api/projects/{id}/solve        → 202 {job_id}
GET  /api/jobs/{job_id}              → 状态轮询
GET  /api/jobs/{job_id}/events       → SSE，事件：progress / done / error
```

作业状态机：`queued → running → succeeded | failed | cancelled`。**取消**必须真正停止求解线程（OR-Tools 用 `search_parameters` 的时间上限 + 中断标志），不能只是丢弃结果。

---

## 7. 确定性与可复现

| 项 | 要求 |
|---|---|
| 随机种子 | 默认 `seed=0`，写入 `solution.options`，可复现 |
| 时间上限 | 同一 `time_limit_s` 下允许结果略有差异；**回归测试固定 `time_limit_s=30` + `seed=0`** |
| 指纹 | `solution.fingerprint = sha256(规范化后的 steps)`，导出时一并返回 |
| 环境 | 求解器版本写入 `solution.metrics.solver_version`，版本变化需在回归中标注 |

> 若发现同参数两次结果不同，先查是否 `seed` 未固定或 `time_limit` 触发截断——不要用"算法随机"搪塞。

---

## 8. Agent 配方（可直接给模型当示例）

### 配方 A：每日分车，全程无 UI

```
1. dispatch health --json                       # 确认服务与求解器
2. dispatch project create --name "<线路>" --date <日期> --json
3. dispatch import --project <id> --kind drivers --file <司机表> --json
4. dispatch import --project <id> --kind visits  --file <停点表> --json
5. dispatch import --project <id> --import-id <iid> --commit --json
6. dispatch geocode --project <id> --wait --json
7. dispatch solve --project <id> --time-limit 30 --wait --json
8. dispatch solution get <sid> --with-steps --json
   → 若 unserved 过多（>15%），放宽 tw_mode 或增车后重跑
9. dispatch export --project <id> --solution <sid> --out ./out --json
10. 校验返回的 rows == 停点数 + 2×车数
```

### 配方 B：只调一辆车

```
1. solution get <sid> --json                      # 拿到 step 与 visit id
2. solution move <sid> --moves '[{"visit_id":X,"driver_id":<新车>,"position":3}]' --json
3. 比对返回 metrics 的 total_distance_km 变化，若变差 >5% 则回滚（activate 旧方案）
```

### 配方 C：临时补单

```
1. visit_update <vid> --patch '{"tw_end":1260}' --json
2. solve --project <id> --lock-existing true --wait --json   # 已锁定的车不动
3. 只有 1–2 个点变动时，优先 solution_move 而不是整体重解
```

### 配方 D：回归验收

```
1. 对 13 组基线逐一跑配方 A
2. 收集 export_run 返回的 sha256 / rows / cols
3. 字段级比对按 (Driver Name, Visit Name) join，不看行序
4. 汇总偏差表：停点数、总里程、总时长
```

---

## 9. 安全与边界

| 规则 | 说明 |
|---|---|
| 只写自己的工作目录 | 导出、上传、备份均在 `APP_DATA_DIR` 内；越界需显式 `--allow-outside` |
| 危险操作需确认 | 删除项目、替换导入、改列配置：`confirm: true`，CLI 需 `--yes` |
| 不自动联网 | 除已配置的地图/地理编码 provider，任何工具不得发起外部请求 |
| 不读凭证 | 工具不回传 API key；`health` 只报 provider 名称 |
| 不隐藏副作用 | 每个写工具返回 `changed` 字段，列出被修改的资源 id |
| 并发 | 单写者模型（SQLite WAL + 写锁），跨进程并发由乐观锁兜底 |
| 接管 | 写操作受租约保护；租约到期自动释放，不产生永久死锁 |
| 契约 | 导入/导出格式冻结，工具不得暴露格式参数（见 `01` §7.0） |
| **禁止直连数据库** | 不得用 sqlite3 / SQL 直接改 `app.db`。绕过 service 层会同时绕过事件日志与租约：界面不会刷新、锁也不会生效，且可能写坏 `revision` 序列 |

---

## 10. 验收

| 编号 | 项目 | 通过标准 |
|---|---|---|
| A1 | 纯 CLI 全流程 | 空目录 → 两份 CSV，无浏览器，≤ 3 分钟（含求解 30s） |
| A2 | MCP 全流程 | 用 MCP 客户端按 §8 配方 A 跑通，工具调用 ≤ 12 次 |
| A3 | 幂等 | 同 `Idempotency-Key` 调 `solve` 两次，返回同一 `solution_id` |
| A4 | 冲突 | 两进程同时 `move`，后者收到 `E_VERSION_CONFLICT` 并按 hint 重试成功 |
| A5 | 可复现 | 同输入同 seed 两次导出，`sha256` 相同 |
| A6 | 自描述 | 仅凭 `schema_describe` 的输出，能构造出正确调用（不看本文档） |
| A7 | 失败可读 | 故意造 3 类错误（缺列、坐标为空、时间窗倒置），`error.code` 与 `detail` 均能定位到行 |
| A8 | 实时跟随 | Agent 连续 10 次 `solution_move`，浏览器界面在 300ms 内逐次跟随，无整页闪烁、无丢步 |
| A9 | 接管不冲突 | Agent 持租约时用户拖拽被拒并提示"Agent 正在操作"；收回控制后 Agent 收到 423 并能重新申请 |
| A10 | 契约冻结 | `export_run` 传任何格式参数均返回 `E_VALIDATION`；网关层不接受未知字段 |
