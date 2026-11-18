# ChrisDispatch

本地 Web 版配送分车与派单系统。用于承接旧版 Routific 退役后的现有分单流程，保留输入表、人工复核习惯与下游 CSV 契约。单机运行、无需账号。已实现阶段 1、阶段 2、M2.5 与阶段 3：项目导入与校验、OR-Tools 求解、持久化方案、甘特与派单矩阵双向拖拽、服务端版本与撤销/重做、幂等请求、可取消的持久化作业、CLI 和机器可读 Schema。

规格冲突以 [`docs/06-规格裁决记录.md`](docs/06-规格裁决记录.md) 为准。阶段 4 CSV 导出尚未实施；地图圈选等 M3.5 的 P0 交互见 [`docs/09`](docs/09-Routific功能全清单与对照.md) §4。

> 参考产品的业务流程作为行为基线；本系统为独立自研实现，不复用其代码与素材。

---

## 文档索引

| 文件 | 内容 | 主要读者 |
|---|---|---|
| [`docs/01-开发文档.md`](docs/01-开发文档.md) | 产品定义、架构、数据模型、CSV 契约、求解规格、页面规格、接口、里程碑、测试 | 全员，先读这个 |
| [`docs/02-视觉设计规范.md`](docs/02-视觉设计规范.md) | 版权边界、色板（含 13 组车辆色）、字体、组件形态、验收 | 前端 / 设计 |
| [`docs/03-Agent接入规范.md`](docs/03-Agent接入规范.md) | MCP 工具集、CLI、错误码、幂等、确定性、**租约与接管**、Agent 配方 | 后端 / 集成方 |
| [`docs/04-任务分解.md`](docs/04-任务分解.md) | 45 条可验收任务，按 M1–M5 排期 | 开发负责人 |
| [`docs/05-界面照抄清单.md`](docs/05-界面照抄清单.md) | **逐页对照表**：布局、控件、状态、文案、禁止原创项、验收勾选 | 前端 / 产品 / 验收 |
| [`docs/06-规格裁决记录.md`](docs/06-规格裁决记录.md) | **冲突时的最终口径**（ADR）：范围、行数公式、depot 取值 | 全员 |
| [`docs/09-Routific功能全清单与对照.md`](docs/09-Routific功能全清单与对照.md) | **参考产品 11 个功能域逐项对照**：已覆盖 / 部分 / 缺失 / 自创，含 400 条 i18n 证据 | 全员必读 |
| [`docs/10-需求方向纪要.md`](docs/10-需求方向纪要.md) | 用户口述的需求方向、优先级与未决问题（非接口规格），含前端结构偏移判断（§13） | 全员 |
| [`docs/12-Routific甘特视觉与告警拆解.md`](docs/12-Routific甘特视觉与告警拆解.md) | **甘特视觉唯一口径**：块宽/块高/迟到色/告警图标/行首/底部指标，含函数级出处 | 前端 / 验收 |
| [`docs/08-工作流对照与偏离评估.md`](docs/08-工作流对照与偏离评估.md) | 日常 9 步工作流与偏离判定 | 产品 / 验收 |
| [`docs/07-成长型Agent可行性评估.md`](docs/07-成长型Agent可行性评估.md) | 成长型 Agent 的可行性、数据体检、四层方案与推进顺序 | 你 / 负责人 |
| [`PROMPT-M3.6.md`](PROMPT-M3.6.md) | M3.6（分配与排序解耦：draft 方案 + 单车重排 + 停点侧栏）任务书 | 你 / 开发 |
| [`PROMPT-Gate4-返修.md`](PROMPT-Gate4-返修.md) | Gate 4 返修指令（占位车 + 距离标定 + 异常定位） | 你 / 开发 |
| [`PROMPT-全量收尾.md`](PROMPT-全量收尾.md) | 剩余 26 项（M3.5 + M4 + M5）一次性执行任务书，含 5 个 Gate | 你 / 开发 |
| [`PROMPT-M3.5.md`](PROMPT-M3.5.md) | M3.5（地图圈选 + 求解设置 + 路线锁定 + Dispatch 表）任务书 | 你 / 开发 |
| [`PROMPT-阶段3.md`](PROMPT-阶段3.md) | 阶段 3（拖拽 + 派单矩阵 + 撤销）任务书 | 你 / 开发 |
| [`PROMPT-M2.5.md`](PROMPT-M2.5.md) | M2.5 Agent 化任务书（幂等/作业落库/CLI/schema），插在阶段 3 前 | 你 / 开发 |
| [`PROMPT-阶段2.md`](PROMPT-阶段2.md) | 阶段 2（求解 + 甘特只读）任务书，可直接粘贴 | 你 / 开发 |
| [`PROMPT.md`](PROMPT.md) | **第一版开发任务书**：可直接粘贴给开发/编码 Agent，含范围、阶段、验收、纠偏话术 | 你 / 开发 |
| [`design/tokens.css`](design/tokens.css) | 设计令牌（唯一色值来源） | 前端 |
| [`design/tokens.json`](design/tokens.json) | 同上，供 JS/构建使用 | 前端 |

**建议阅读顺序**：01 §1（保真度边界）→ 05（照着做界面）→ 01 §7（CSV 契约）→ **06（有冲突先查这里）** → 02（视觉）→ 03（Agent）→ 04（排期）。
**开工**：把 `PROMPT.md` §0 整段粘给开发。

---

## 四条不可协商的约束

1. **CSV 只能从 `app/services/exporter.py` 产出**。其他地方拼 CSV，一律打回；阶段 1 不导出 CSV。
2. **Agent 与 UI 同权**。任何功能如果只有界面能触发，视为未完成。
3. **时间只由服务端计算**。接口不接受前端传来的到达/完成时间，避免两套算法分叉。
4. **导入/导出格式冻结**（`docs/01` §7.0）。列名列序、编码、行序、文件名、summary 公式一律不得改动；改了 CI 直接阻断合并。

---

## 技术栈

| 层 | 选型 |
|---|---|
| 前端 | React 18 + TypeScript + Vite；阶段 2 自绘甘特，阶段 3 加 dnd-kit |
| 后端 | FastAPI + SQLAlchemy + SQLite(WAL) |
| 求解 | 阶段 2：OR-Tools `RoutingModel`（VRPTW） |
| Agent | M2.5：HTTP CLI 与 Schema；不做 MCP |
| 运行 | 单端口 `8080`，`python -m app` 即用 |

---

## 快速开始（开发环境）

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location web
npm.cmd ci
npm.cmd run build
Set-Location ..
.\.venv\Scripts\python.exe -m app
```

打开 <http://127.0.0.1:8080>。使用虚拟环境激活后，也可直接 `python -m app`。
FastAPI 托管 `web/dist`，运行时只有 8080 一个端口。数据默认位于 `data/app.db`，启动时自动执行迁移并启用 WAL、外键。可通过 `CHRISDISPATCH_DATABASE_URL` 指定独立 SQLite 路径。

阶段 1 验证（项目根目录，第二个终端）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests/verify_stage1.py
```

阶段 1 原有 26 项测试保留，当前全套预期结果见 [M2.5 验收记录](docs/M2.5-验收记录.md)。包含订单 `999171907` 的 `notes2 == "Lime Griffintown"` 断言。真实 HTTP 验收脚本通过 REST 创建带唯一后缀的验收项目，导入两份本地样本并保留结果供浏览器查看，输出：

```text
HTTP 8080: OK
project_id=<本次项目ID>
150 visits / 6 drivers / 0 blockers
Pagination: 50 + 50 + 50; unique IDs: 150
```

界面流程：Projects → Create → 打开项目 → Upload → 选司机/停点类型并上传 → 同页调整列映射、校验 → 确认入库 → 列表。停点列表每页 50 行，支持名称/地址搜索；Edit 可修复坐标、时间窗、载量、服务时长。时间窗编辑值通过接口转换为分钟数，接口拒绝到达/开始/完成时间字段。

上传进度只表示浏览器实际已发送字节；后台解析/校验通过轮询显示已完成行数，未伪造百分比。预览保留一小时，重启后需重新上传；已确认导入的数据持久保存在 SQLite。预览不改项目版本；确认入库、PATCH、DELETE 需 `If-Match`，缺失 428、冲突 409。

ADR-006/007：每个 driver 是独立趟次；`MTL-A-2` 保存原名，归一 `person_key=MTL-A / trip_seq=2`，容量不合并，`Plate/车牌` 映射到 `plate`。导入时同人班次区间重叠只警告（包含跨零点班次，首尾相接不算重叠）；阶段 2 求解后以实际出发至返回的路线占用时间做最终校验。此阶段列表显示三字段，人分组折叠按 ADR 可后置。

Notes 2 自动映射顺序按配置：`Internal Notes → Notes2 Shop → Notes 2 → 内部备注`，每行取第一个非空值；用户手工选其他来源时按选择读取。配置顺序优先于输入表的物理列顺序。本修复影响重新导入的数据，不会直接改写已导入项目。

数据库迁移检查（仅在独立测试库上回滚）：

```powershell
$env:CHRISDISPATCH_DATABASE_URL = 'sqlite:///data/migration-check.db'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic downgrade base
.\.venv\Scripts\python.exe -m alembic upgrade head
Remove-Item Env:CHRISDISPATCH_DATABASE_URL
```

接口清单见 [`docs/stage1-接口与验证.md`](docs/stage1-接口与验证.md)。求解、甘特、派单、导出及产品 CLI 在后续阶段实现。
---

## 本目录现有内容

| 路径 | 说明 | 是否入代码库 |
|---|---|---|
| `docs/` `design/` | 本项目交付文档 | ✅ 入 |
| `停点/` | 停点表（含客户与门店信息） | ❌ 建议 `.gitignore`，仅作本地样本 |
| `司机Excel表/` | 司机表 | ❌ 同上 |
| `Routific导出结果/` | 历史导出基线（对账用） | ⚠️ 可脱敏后作为测试基线，否则不入 |
| `区域图/` | 服务区域素材（当前为空） | — |
| `订单分配工作.docx` | 业务说明材料 | ❌ 不入库 |

`.gitignore` 建议：

```gitignore
data/
out/
*.db
*.db-wal
*.db-shm
停点/
司机Excel表/
区域图/
订单分配工作.docx
!docs/**
!design/**
```

---

## 需要业务方确认的两件事

1. **界面基准**：以现有旧版控制台（甘特 + 派单矩阵）为准，还是以新版界面为准？新版需追加一轮界面梳理（约 3–5 人日）。
2. **配色**：`02` 里的车辆色板取自现有产品，可直接沿用；品牌主色 `#469CFC` 是否换成公司色？

---

## 当前状态

| 项 | 状态 |
|---|---|
| 开发规格 | ✅ 完成（4 份文档 + 设计令牌） |
| 代码 | 阶段 1、2、M2.5 已实现；阶段 3、4 尚未实施 |
| 基线数据 | ✅ 13 组历史 CSV + 26 份停点表可作为回归集 |


## M2.5 CLI（本地 HTTP 客户端）

先运行 `.venv/Scripts/python.exe -m app`。PowerShell 中使用 `./dispatch.cmd`，或
`.venv/Scripts/python.exe -m dispatch`；在任意目录可用 dispatch.py 的绝对路径。
`DISPATCH_BASE_URL` 默认 `http://127.0.0.1:8080`。

```powershell
./dispatch.cmd health --json
./dispatch.cmd project create --name test --date 2026-11-17 --json
./dispatch.cmd project list --limit 50 --offset 0 --json
./dispatch.cmd project get 1 --json
./dispatch.cmd import --project 1 --kind drivers --file ./drivers.xlsx --commit --json
./dispatch.cmd import --project 1 --kind visits --file ./visits.xlsx --commit --json
./dispatch.cmd solve --project 1 --time-limit 30 --wait --json
./dispatch.cmd solution list --project 1 --json
./dispatch.cmd solution get 1 --json
./dispatch.cmd solution activate 1 --json
```

不加 `--commit` 只预览校验。每个写请求自动带幂等键；网络重试仅对读取及已接入幂等保护的
solve/imports/commit 自动执行，防止未保护的创建请求重复写入。
`--json` 的 stdout 只有一行 JSON，日志走 stderr；退出码：0 成功、1 连接/服务错误、
2 参数/输入/版本冲突、3 求解作业失败或等待超时。


## M2.5 接口与验证

- `POST /api/projects/{id}/solve` 与 `POST /api/projects/{id}/imports/commit` 支持可选的
  `Idempotency-Key`。同项目同操作同键同请求重放首次响应及状态码，响应头
  `Idempotent-Replay: true`；不同请求返回 `409 E_IDEMPOTENCY_MISMATCH`。
  键有效期 24 小时，启动时清理。导入/作业创建与幂等响应在同一事务保存。
- `DELETE /api/jobs/{id}` 终止独立 worker 后才标记 cancelled；`cancelling` 仍占用项目求解槽。
  子进程不访问数据库。启动时未完成作业改为 failed / E_JOB_INTERRUPTED / stale=true。
- 所有列表统一 `{items,total,limit,offset}`，默认 limit=50，最大 500。
- `GET /api/schema` 返回版本、CLI 参数、HTTP 端点、OpenAPI 字段 schema 和错误码。
- 未分配原因按 ADR-011：capacity / shift / time_window / distance / no_route。
  distance 记录可行插入的额外成本，不代表存在距离上限。

```powershell
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe tests/e2e_cli.py
.venv/Scripts/python.exe tests/verify_stage2.py
```

`e2e_cli.py` 在空临时目录启动独立服务和数据库，使用 CLI 导入自建 150 点/6 司机数据，
求解、查看和激活方案；不依赖原有数据库，不删除现有项目。`verify_stage2.py` 使用真实本地样本，
同 seed 连跑两次并核对指纹、容量、班次和 150 个停点的去向。

验收证据与限制见 [M2.5 验收记录](docs/M2.5-验收记录.md)。当前仅本地提交，未推送远端。

## Windows 便携版

用便携 ZIP 时完整解压并双击 `启动.cmd`，不需要安装 Python 或 Node。操作说明、合成演示数据、快照恢复命令见 [快速上手](docs/快速上手.md)。

在开发机准备 [官方 Python 3.12.10 Windows x64 embeddable ZIP](https://www.python.org/downloads/release/python-31210/)，保存到下例路径。构建检查该 ZIP 的 SHA-256，预装 Windows x64 / CPython 3.12 wheels，并记录实际打包文件的哈希。

```powershell
npm run build --prefix web
.venv/Scripts/python.exe -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 -r scripts/portable-requirements.txt --dest out/gate5-cache/wheels
.venv/Scripts/python.exe -X utf8 scripts/build_portable.py --runtime out/gate5-cache/python-3.12.10-embed-amd64.zip --wheels out/gate5-cache/wheels --out out/release-win-x64
```

打包输出目录必须是新目录；启动后的 `data/` 不随包发送。离线时瓦片底图不可见，坐标、停点、甘特与导出仍可用。
