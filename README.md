# ChrisDispatch

**ChrisDispatch 是面向食品批发、门店补货和本地配送车队的发车前调度工作台。** 适合从仓库发车、每天安排多名司机跑多站的企业。调度员导入当天的订单和司机班次，就能在地图上分车、在时间轴上核对送货顺序，并把确认后的路线和装车顺序交给司机与仓库。

## 帮企业解决什么问题

| 企业遇到的问题 | ChrisDispatch 怎样帮忙 |
| --- | --- |
| 订单表里看不出哪些地点能顺路送 | 把当天停点放到地图上按区域圈选，逐车分配，随时查看还有哪些订单没排上。 |
| 有的车装得太满，相邻的车还有余量 | 对照两车的货量、容量和站序，把边界附近的一组订单改派，再核对受影响的路线。 |
| 临时加单、门店改收货时间，原计划需要调整 | 找附近的车插入订单，或者只调整该车的站序，在时间轴上查看调整后的预计到达和迟到提示。 |
| 调度确认了路线，仓库和司机还要重新整理表格 | 从确认后的方案导出路线明细、司机汇总和装车顺序表，让三方按同一份计划交接。 |

![当前 Plan 界面，上方是蒙特利尔配送地图，下方是五位演示司机的时间轴](docs/quickstart-images/montreal-plan.png)

*当前 Plan 界面实拍。图中 5 位司机和 38 个停点均为演示数据。*

## 调度员的一天

1. **早上接到订单，先排第一车。** 导入当天的停点和司机表。比如市中心有十几站挨得近，就在地图上圈出这批订单，先分给跑这片的司机。第一车排好后，再看剩余订单安排下一车。
2. **第一车货量偏高，挪一组给相邻车辆。** 在地图上找两条路线交界处的停点，把同一地址的订单一起改派，再核对两车的货量和预计到达时间。
3. **临时补单，找一辆顺路的车。** 找到新停点附近的路线，看看哪位司机会经过、车上还有多少余量，再把它放进已有站序，检查后面的站会不会受到影响。
4. **客户改了收货时间，重排这辆车。** 比如门店下午两点才收货，可以先送附近已经开门的客户，把这站往后挪，再看时间轴上的预计到达和迟到提示。
5. **司机出发前，把最终方案交给司机和仓库。** 逐车确认首站、送货顺序和预计到达时间，导出司机路线和装车顺序表，方便仓库按车准备货物。

## 正在试验的调度助手

用历史班次做影子试验。助手先独立提出分车和站序，再与调度员当天的方案对照。比如同一条街有两辆车都能跑，就把反复出现的交界问题列出来，请调度员确认是平时的区域划分，还是当天临时调货。

## 使用入口

[快速上手](docs/快速上手.md) · [Agent 分单入口](AGENTS.md) · [开发文档](docs/01-开发文档.md)

<details>
<summary>开发、测试与部署参考</summary>

## 当前开发入口

- **已验收基线**：导入 → 地图圈选分配 → 单车调序 → 人工复核 → 导出两份 CSV。便携包与 300 点性能验收见 [Gate 5 验收](docs/Gate-5-验收.md)。
- **当前开发**：M6 第一批按固定视口、自适应时间轴、固定行高的顺序实施。范围与验收见 [分单页改造方案](docs/14-ChrisDispatch分单页改造方案.md)。
- **产品目标**：Agent 在 30 分钟内独立完成第一车或第二车初稿，调度员在同页复核、用一句话调整和导出。先打通文字，再接语音。已有能力与待开发项见 [Agent Native 落地计划（待评审）](docs/13-Agent-Native落地计划.md)。
- **规则优先级**：规格冲突查 [最新适用 ADR](docs/06-规格裁决记录.md)。根目录的 PROMPT 系列和各阶段验收记录用于追溯历史。日常操作见 [快速上手](docs/快速上手.md)。

> 本系统为独立自研实现，不复用任何第三方产品的代码与素材。

---

## 文档索引

| 文件 | 内容 | 主要读者 |
|---|---|---|
| [`docs/01-开发文档.md`](docs/01-开发文档.md) | 产品定义、架构、数据模型、CSV 契约、求解规格、页面规格、接口、里程碑、测试 | 开发 / 验收 |
| [`docs/02-视觉设计规范.md`](docs/02-视觉设计规范.md) | 版权边界、色板（含 13 组车辆色）、字体、组件形态、验收 | 前端 / 设计 |
| [`docs/03-Agent接入规范.md`](docs/03-Agent接入规范.md) | Agent 接口设计，含后续 MCP 与租约设想；已实现范围见上方落地计划 | 后端 / 集成方 |
| [`docs/04-任务分解.md`](docs/04-任务分解.md) | 45 条可验收任务，按 M1–M5 排期 | 开发负责人 |
| [`docs/05-界面规格与验收清单.md`](docs/05-界面规格与验收清单.md) | **逐页对照表**：布局、控件、状态、文案、禁止原创项、验收勾选 | 前端 / 产品 / 验收 |
| [`docs/06-规格裁决记录.md`](docs/06-规格裁决记录.md) | **冲突时的最终口径**（ADR）：范围、行数公式、depot 取值 | 全员 |
| [`docs/10-需求方向纪要.md`](docs/10-需求方向纪要.md) | 用户口述的需求方向、优先级与未决问题（非接口规格），含前端结构偏移判断（§13） | 全员 |
| [`docs/08-工作流对照与偏离评估.md`](docs/08-工作流对照与偏离评估.md) | 日常 9 步工作流与偏离判定 | 产品 / 验收 |
| [`docs/07-成长型Agent可行性评估.md`](docs/07-成长型Agent可行性评估.md) | 成长型 Agent 的可行性、数据体检、四层方案与推进顺序 | 你 / 负责人 |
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

本机一键启动使用 `start-server.bat`，固定地址为 <http://127.0.0.1:18000>；服务已运行时会直接复用，不会自动切换端口。普通双击保留复用行为；`start-server.bat --restart` 只重启本应用的 18000 进程，`start-server.bat --rebuild` 会强制重建前端并重启，`--no-browser` 可禁止自动打开浏览器。启动器会显示当前 Git 提交号。也可用 `python -m app` 或 `python -m app.launcher --no-browser`，默认端口同为 18000。数据默认位于 `data/app.db`，启动时自动执行迁移并启用 WAL、外键。可通过 `CHRISDISPATCH_DATABASE_URL` 指定独立 SQLite 路径。

本地多人协作可在 `deploy/local-auth.json` 写入账号到密码的 JSON 映射，例如 `{"dispatch-01":"replace-me","dispatch-02":"replace-me"}`。该文件位于 Git 忽略目录，不要提交；启动器会通过 `CHRISDISPATCH_AUTH_ACCOUNTS` 注入，并在日志中只显示账号名。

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
| `历史导出基线/` | 历史导出基线（对账用） | ⚠️ 可脱敏后作为测试基线，否则不入 |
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

## Plan 多人协作

在本地服务环境中用 `CHRISDISPATCH_AUTH_ACCOUNTS` 配置账号到密码的 JSON 映射。配置至少两个独立账号后，同一 Plan 会显示在线人员和车辆占用。使用独立的浏览器会话分别登录。圈选先保留在各自页面。拖动时占用来源车辆和停点，放下时同时占用目标车辆。占用随拖动完成、退出页面或心跳超时释放。Undo 和 Redo 操作当前账号此前保存的路线编辑，相关路线被他人改动后会提示复核。

当前协作实例使用单应用进程，账号操作记录保存在该实例的 SQLite 中，在线状态和临时占用随进程重启重新建立。

## Docker 部署路网

各城市共用应用镜像和引擎。将预处理好的 OSRM MLD 文件放进独立数据目录，再参考 `deploy/.env.example` 设置 `CHRISDISPATCH_OSRM_DATA_DIR`、`CHRISDISPATCH_OSRM_DATASET`、`CHRISDISPATCH_OSRM_DATA_VERSION` 和 `CHRISDISPATCH_OSRM_PROBE`。现有蒙特利尔部署沿用示例里的 `quebec.osrm` 和已准备好的文件。

直接运行 Compose 时传入 `--env-file deploy/.env`。`deploy/push.sh` 和 `deploy/bootstrap.sh` 会自行读取它。探测点填服务区内两个可双向通行的 `经度,纬度` 点，用分号分隔。普通 `/api/health` 检查应用启动，登录后可通过 `/api/health/road` 查看配置的路网版本与覆盖探测结果。

更新路网时，将新文件放在新的版本目录，切换目录和路网版本后重建该实例的应用与 OSRM 容器。预处理工具 `scripts/osrm-setup.sh` 可通过 `CHRISDISPATCH_OSRM_PBF_URL` 获取与数据集同名的 `.osm.pbf` 文件。本地开发默认使用现有蒙特利尔路网。

## Windows 便携版

用便携 ZIP 时完整解压并双击 `启动.cmd`，不需要安装 Python 或 Node。操作说明、合成演示数据、快照恢复命令见 [快速上手](docs/快速上手.md)。

在开发机准备 [官方 Python 3.12.10 Windows x64 embeddable ZIP](https://www.python.org/downloads/release/python-31210/)，保存到下例路径。构建检查该 ZIP 的 SHA-256，预装 Windows x64 / CPython 3.12 wheels，并记录实际打包文件的哈希。

```powershell
npm run build --prefix web
.venv/Scripts/python.exe -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 -r scripts/portable-requirements.txt --dest out/gate5-cache/wheels
.venv/Scripts/python.exe -X utf8 scripts/build_portable.py --runtime out/gate5-cache/python-3.12.10-embed-amd64.zip --wheels out/gate5-cache/wheels --out out/release-win-x64
```

打包输出目录必须是新目录；启动后的 `data/` 不随包发送。离线时瓦片底图不可见，坐标、停点、甘特与导出仍可用。

</details>
