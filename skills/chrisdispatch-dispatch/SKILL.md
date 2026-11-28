---
name: chrisdispatch-dispatch
description: 使用 ChrisDispatch CLI 完成规划确认、数据导入、逐车分单、单车优化、回读和导出。适用于 Agent 无人值守接管调度项目。
---

# ChrisDispatch Agent 接管

所有业务写入必须经 REST 服务层。CLI 只是薄封装，不直接读写数据库。

## 启动检查

```bash
dispatch health --json
dispatch schema --json
```

`dispatch schema` 返回当前 CLI 命令、REST 端点、Pydantic 模型和错误码。每条命令的 `arguments` 标明位置参数/选项、可重复数组和 `content_schema` 请求体结构；内置 Agent 可直接转成工具定义。先读它，不猜参数。

线上实例使用环境变量：

```bash
export DISPATCH_BASE_URL="https://your-instance.example"
export DISPATCH_AUTH_USER="dispatch"
export DISPATCH_AUTH_PASS="your-password"
```

Git Bash 调用以 `/` 开头的 REST 路径时，先设置 `MSYS_NO_PATHCONV=1`，避免路径被改写。

## 标准分单流程

1. 确认项目与当前版本：

```bash
dispatch project list --json
dispatch project get 4 --json
```

2. 读取规划文档。区域是软参考，不锁定订单；调度员确认前不得开始分单：

```bash
dispatch planning list --json
dispatch planning get 3 --json
```

3. 导入司机和停点。先预览，核对无阻断项后提交；提交使用刚读取的项目版本：

```bash
dispatch import --project 4 --kind drivers --file drivers.xlsx --json
dispatch import --project 4 --kind visits --file visits.xlsx --json
dispatch import --project 4 --kind visits --file visits.xlsx --commit --if-match 3 --json
```

4. 建立业务编号到服务端 ID 的映射：

```bash
dispatch driver list --project 4 --limit 500 --json
dispatch visit list --project 4 --limit 500 --json
```

5. 上报进度并逐车写入。`moves.json` 示例：

```json
[{"visit_id":4211,"driver_id":3,"position":1},{"visit_id":4218,"driver_id":null}]
```

```bash
dispatch agent-activity --project 4 --phase preparing --note "开始第一车分单" --json
dispatch solution move 224 --moves @moves.json --if-match 27 --json
dispatch agent-activity --project 4 --phase assigning --driver "MTL-Reda" --batch 1 --batches 14 --json
```

每次写入后从响应取得新的 `id` 和 `project_version`，下一步必须使用新值。`driver_id: null` 表示移回未分配。

6. 单车优化并回读：

```bash
dispatch solution optimize 225 --driver 32 --if-match 28 --json
dispatch solution get 226 --json
```

优化后复核同地址整组、时间窗、班次、跨区原因和城市硬规则。不得用全局求解替代逐车闭环。

7. 导出当前方案：

```bash
dispatch export --project 4 --kind solution --out ./out --json
dispatch export --project 4 --kind summary --out ./out --json
```

## 任意 REST 操作

```bash
dispatch api GET /projects/4 --json
dispatch api PATCH /solutions/224/steps --body @moves.json --if-match 27 --json
dispatch api GET /projects/4/export/solution --out ./solution.csv --json
```

`path` 不含 `/api` 前缀。需要文件上传时优先使用 `dispatch import`。

## 纪律

- `--json` 时 stdout 只输出单行 JSON，进度走 stderr。
- 所有写操作带 `If-Match`；409 时先回读，不盲目重试。
- 非幂等写操作不要自动重试；求解和导入提交使用相同 `Idempotency-Key`。
- 订单、司机、项目、方案使用服务端 ID，不用名称作为键。
- 先冻结 Agent 初稿，再读取人工 Solution；对比结果不能反向污染盲测。
- 规划文档删除使用 `dispatch planning delete <id> --if-match <version>`，删除前确认文档名称。
