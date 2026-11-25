# Gate 5：Windows 便携版验收

**结论：通过。** 按 ADR-020 在最终构建上连跑三次正式复验全部达标，第三车日常分单到导出验收通过，便携包离线端到端验收通过。Gate 5 已本地提交（未推送远端）。

本机端到端验收用包位于 `out/release-win-x64-final/ChrisDispatch-win-x64.zip`，75,521,722 字节（约 72.0 MiB），SHA-256 `4d18fbe64a264f0886a2e3cc6c69286928a7069a4ab82d888386f0edadfbbb96`。

## 归因定位与最小修复

按收尾指令「先定位，再改代码」，用同一构建、同一套 300 停点 / 10 辆车合成数据、同一操作序列做三向对照（`tests/gate5_diagnose.mjs`，隐藏界面仅用于诊断）：

| 对照 | 合成层数 | 首绘 | 交互 p95 / max | ≥200 ms | 判定 |
| --- | ---: | ---: | ---: | ---: | --- |
| 只采帧间隔（完整界面） | 335 | 1,711.9 ms | 283.3 / 333.4 ms | 26 | 超预算 |
| 隔离甘特区（仅地图） | 314 | 262 ms | 16.7 / 16.8 ms | 0 | 达标 |
| 隔离地图停点层（仅甘特） | 34 | 296 ms | 16.8 / 16.8 ms | 0 | 达标 |

地图单独、甘特单独都快，只有两者合并才卡顿；只采帧间隔（无 Performance 录制）仍然慢，排除录制开销。空闲注入计数证明无永续循环（idle 60 fps，ResizeObserver / getBoundingClientRect / MutationObserver 均为 0），卡顿由交互（平移、缩放、圈选）驱动。交互期 JS 极轻（平移仅 5 次 getBoundingClientRect、24 次 DOM 变更），排除 dnd-kit 测量与脚本主导。

CDP `LayerTree` 逐层 `compositingReasons` 显示：完整界面 335 层 = 301 个 squashed（独立 marker）+ 21 个「Overlaps other composited content」+ 加速滚动 / 滚动条 / trivial-3d / will-change 等。21 个重叠层主要是甘特 sticky 元素——`.gantt-driver`（sticky 左列）及其 `.capacity-bar` / `strong` 子节点、`.gantt-axis` / `.driver-heading`（sticky 表头）、`.gantt-scroll` 的 2604 × 1731 滚动内容层。最长三个主线程任务均由 `ScheduledActionSendBeginMainFrame` 触发，子任务 `Layerize` 占 ~300 ms，Scripting ≈ 0、Painting ≈ 2 ms。

机制：sticky 元素的 z-index 堆叠上下文与加速滚动容器交互，使 301 个 squashed marker 反复参与跨子树重叠 / 排序计算，`Layerize` 超线性。验证：移除 sticky 元素 z-index → 层数 335 → 61、交互 p95 16.7 ms、0 阻塞（但会破坏 sticky 覆盖视觉）；在滚动容器上加 `isolation:isolate` → 层数 335 → 58、p95 16.7 ms、0 阻塞，且 z-index 视觉顺序不变。

**最小修复**（`web/src/styles.css`，单属性）：

```css
.gantt-scroll { …; isolation:isolate; }
```

`isolation:isolate` 在滚动容器上建立堆叠上下文，把 sticky 子元素的 z-index 级联 contained 住，不再与文档合成树做重叠提升。保留独立 marker、原圈选语义（圈选仍 18 点）、甘特虚拟化；未使用 marker 聚类（ADR-020 §4）。此前试修（线路共用 Canvas、marker 每帧 ≤ 40 分批挂载、首绘前显示状态）保留，它们解决首绘分批与状态提示，但单独不能解释交互期卡顿；本次 isolation 修复补齐交互期归因。撤销了无效的 `L.Browser.any3d=false` 与 `contain:paint` 试探（层数与耗时无变化）。

## ADR-020 正式复验（连跑三次，完整界面）

同一台本机 Windows，隔离 Chrome 以 1400 × 980 视口、禁用 GPU 的 Headless 模式运行，阻止 HTTPS 瓦片请求。求解完成以服务端成功作业时间戳为准；首绘结束以 300 个已分配 marker 与甘特块入 DOM 后隔帧确认；首绘后实际平移、缩放并圈选到 18 个停点。交互期按 p95 ≤ 50 ms、最大帧间隔 ≤ 150 ms、≥ 200 ms 次数为零判定；首绘按单长任务 ≤ 800 ms 并检查实际显示「方案渲染中」。冷启动仅记录。

| 复验 | 求解 | 首绘耗时 / 首绘最长主线程任务 | 渲染状态 | 交互 p50 / p95 / max（ms） | >100 / >200 / >400 | ≥200 ms | 圈选 | 判定 |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | --- |
| 第 1 次 | 7.321 s | 313.3 / 46.3 ms | 有 | 16.7 / 16.8 / 33.4 | 0 / 0 / 0 | 0 | 18 | 达标 |
| 第 2 次 | 7.565 s | 322.1 / 47.2 ms | 有 | 16.7 / 16.8 / 33.4 | 0 / 0 / 0 | 0 | 18 | 达标 |
| 第 3 次 | 7.412 s | 318.0 / 44.9 ms | 有 | 16.7 / 16.7 / 33.4 | 0 / 0 / 0 | 0 | 18 | 达标 |

三次各阶段（求解、首绘、首绘后交互）>100 / >200 / >400 ms 帧数均为 0。修复前首绘 1,711–2,007 ms、交互 p95 283–316 ms、≥200 ms 26–27 次；修复后首绘 ~318 ms、交互 p95 ~16.8 ms、≥200 ms 0 次。

原始 trace、逐帧数据与摘要位于 `data/acceptance/gate5-budget/final-verify/`（`run-1/2/3.trace.json`、`run-1/2/3.frames.json`、`result.json`）。三向对照与逐层归因脚本位于 `tests/gate5_diagnose.mjs` 与 `data/acceptance/gate5-diag/`。

## 第三车日常分单到导出验收（不跑全局优化）

用第三车 79 停点、11 行司机样本，从新草稿直接走「圈选 → Assign → 单车重排 → 刷新 → 导出」，全程未点 Reoptimize、未调用 `/solve`。脚本 `tests/acceptance_daily.mjs`，证据 `data/acceptance/gate5-daily/run/`。

- 实际已分配 79 点，unserved = 0，分到 10 辆真实车。11 行司机中 `MTL-挂单号1` 命中占位模式「挂单号」→ 占位车不可分配，仍出 2 场站行。（**2026-11-19 注**：此为旧版本占位车排除口径的当时行为，已被 ADR-021 取代；修复后该车按普通空车参与日常分单并可被拖入停点，复验结果见本文末「ADR-021 修复后复验」节并注明受测提交。）
- 主 CSV 101 数据行（= 79 已分配 + 22 场站行 = 11 车 × 2）、31 列；summary 4 列、11 行；与 `/export/preview` total 一致。
- 单车重排前后其他路线不变：10 批改派每批断言停点全集不变、被选点归属目标车、其他司机 visit_id 序列及全部路线字段（arrival / stop_number / distance 等）完全不变；目标车内部顺序经 optimize 重排。勾选「分配后优化该车路线」已校验。
- 刷新持久化：reload 重进项目后 79 点仍分配、unserved = 0、solution id 稳定、所有路线不变。
- 停点地理高度重叠，固定分批 + 整数像素圈选边界会误选；脚本改为自适应圈选（按屏幕安全间隙分批、校验仅选中未分配点）后 10 批均一次成功。分布不均（10/13/37/4/3/3/3/2/2/2）属数据几何特性，非缺陷。

## 便携版离线端到端验收

```text
ChrisDispatch/
  启动.cmd  dispatch.cmd
  runtime/                  Python 3.12.10 x64 与预装依赖（OR-Tools 9.15.6755）
  app/  migrations/  web/dist/
  build-manifest.json
  demo/                     12 点 / 3 车的合成工作簿
  快速上手.md  quickstart-images/
```

`tests/acceptance_portable.py` 把 ZIP 完整解压到全新临时目录，清空 Python 搜索路径，应用进程只保留 Windows 系统 PATH，外部代理不可用，Chrome 禁止 HTTPS 瓦片请求——模拟非开发机离线双击。断言归档不含 `data/` 与 `Daily Data/`（无客户数据）、含 `quickstart-images/timeline.png`。

- **冷启动**：19.933 s（启动命令到健康检查成功，不含解压），按 ADR-020 仅记录。`solver_version` = 9.15.6755。
- **本机端到端**：合成 demo 走浏览器入库、全局求解、地图圈选改派并实际下载 solution / summary，CSV 分别 18 × 31 与 3 × 4（不含表头）；300 点 / 10 车压测达标（首绘 322.4 / 48.8 ms，交互 p95 16.8 / max 33.4 ms，0 阻塞，圈选 18）。
- **运维**：诊断包只含版本与最近 200 行日志；接受新求解作业前用 SQLite online backup 取一致快照，验收确认生成 2 份 `snapshot-*.db`。
- 证据：`data/acceptance/gate5-portable-final/`（`release.json`、`diagnostic.zip`、`chrome/`、`server.log`）。

## 自动验证与复现命令

后端 108 项通过、前端 10 项通过、前端构建通过。`tests/test_importer.py::test_real_samples` 的样本路径随 `Daily Data` 目录改名修正（`停点` → `停点Excel表`、`司机Excel表` → `司机上传Excel表`），150 点 / 6 车 / 0 blockers 及字段断言保持不变。`Daily Data/` 为真实运营数据，已加入 `.gitignore`，不入库。

```powershell
.venv/Scripts/python.exe -m pytest -q
npm test --prefix web
npm run build --prefix web
# 隔离数据库本地服务 + 已开调试端口的独立 Chrome：
node tests/acceptance_gate5.mjs http://127.0.0.1:18097 19296 data/acceptance/gate5/load data/acceptance/gate5/load data/acceptance/gate5-budget/final-verify --verify 3
node tests/acceptance_daily.mjs http://127.0.0.1:18098 19297 data/acceptance/gate5-daily/load data/acceptance/gate5-daily/run
.venv/Scripts/python.exe -X utf8 scripts/build_portable.py --runtime out/gate5-cache/python-3.12.10-embed-amd64.zip --wheels out/gate5-cache/wheels --out out/release-win-x64-final
.venv/Scripts/python.exe -X utf8 tests/acceptance_portable.py out/release-win-x64-final/ChrisDispatch-win-x64.zip data/acceptance/gate5-portable-final --port 18099 --chrome-port 19296
```

未执行真实非开发机物理双击、生产后台接收导出、跨真实午夜等待日志轮转；便携验收以隔离 PATH + 离线代理的嵌入式 runtime 模拟非开发机环境。

## ADR-021 修复后复验（受测提交 d97af2f，2026-11-19）

- 日常分单链路复跑通过（`tests/acceptance_daily.mjs`，证据 `data/acceptance/placeholder/daily3/`）：79 已分配、unserved 0；11 辆均为普通车（含 `MTL-挂单号1`，不再命中占位模式）；主 CSV 101×31、summary 11×4 与 preview 一致；单车重排其他车逐字段不变；刷新持久化。零站挂单号作普通空车用例见 `tests/acceptance_placeholder.mjs` PH-08（两行 depot、Arrive 有值、summary 0/0/0）。
- 性能口径沿用本文 Gate 5 原记录与 ADR-020；本次为功能口径复验，未重跑 300 点/10 车三连 trace（随第三批验收一并执行）。M6/第二批功能验收在干净 Chrome 复跑通过（`data/acceptance/placeholder/m6b/`、`m6b2b/`）；旧 Chrome 的 DPI 漂移曾使 1033×648 override 缩为 CSS 689×432 造成 layout 误报，已用新 Chrome 排除，非代码回归。
- 后端 118 通过、前端 Vitest 49/9、tsc 与生产构建通过；Gate 4 基线 7 对回放 PASS（普通车辆口径，受测提交 d97af2f）。