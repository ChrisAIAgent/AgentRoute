# 第一版开发任务书（可直接粘贴给开发 / 编码 Agent）

> 用法：把 §0 的代码块整段复制给开发（人或 Codex 类编码助手），其余章节留给他按需查阅。
> 任务书是自包含的：即使他只看这一段，也知道做什么、不做什么、怎么验收。

---

## 0. 粘贴区

```
你负责实现一个本地 Web 应用：配送分车与派单系统（内部代号 ChrisDispatch）。
工作目录：F:\Project\ChrisDispatch

先读这四份文件，按顺序，读完再动手：
1. docs/05-界面照抄清单.md      —— 界面做成什么样（逐页对照表，验收依据）
2. docs/01-开发文档.md §1 §5 §7 —— 范围边界、数据模型、CSV 契约
3. docs/04-任务分解.md M1–M4    —— 任务与依赖
4. README.md                    —— 四条不可协商的约束

第一版只做这条主链路，别的一律不做：
  建项目 → 导入司机表/停点表 → 校验 → 自动分车 → 甘特拖拽调整 → 派单表查看 → 导出两份 CSV

导入交互：单页上传（选类型→上传→列映射→校验→确认），不做分步向导。
第一版不做地图、不做地理编码（输入表已带坐标）。

明确不做（第一版出现即算返工）：
  · 地图以外的可视化、实时跟踪、短信、司机端、支付、账号体系
  · MCP Server、租约、建议模式、事件推送（这些是第二版，接口预留即可）
  · 任何参考产品没有的按钮、面板、引导层、AI 入口

技术栈锁定，不要换：
  后端 FastAPI + SQLAlchemy + SQLite(WAL)；求解 OR-Tools；前端 React18+TS+Vite；
  拖拽 dnd-kit；甘特自绘（div + absolute）；单端口 8080，由 FastAPI 托管前端构建产物。

四条硬约束（违反即打回）：
  1. CSV 只能由 app/services/exporter.py 产出，别处拼 CSV 一律不行。
  2. 导出格式冻结：UTF-8 无 BOM + CRLF + 31 列 + 行数 = 已分配停点数 + 2×车辆总数
     （未分配停点不导出；未使用的车也要占 2 行）。改任何一列都算破坏。
  3. 时间只由服务端算；接口不接受前端传来的到达/完成时间。
  4. 不许直接改 app.db，所有写入走 service 层。

工作方式（重要）：
  · 分 4 个阶段做，每个阶段开始前先给我「文件清单 + 接口清单」，我确认后再写代码。
  · 每阶段结束必须能跑起来，并给出可复现的验证命令与输出。
  · 遇到规格冲突或信息缺失，先停下来问我，不要自己发明规则。
  · 不要一次性提交上千行；一个阶段一次提交，提交信息写清做了什么。

阶段划分：
  阶段 1（3 天）骨架 + 数据层 + 项目 CRUD + 导入与校验
  阶段 2（4 天）求解引擎 + 甘特只读展示
  阶段 3（3 天）甘特拖拽 + 撤销/重做 + 派单表
  阶段 4（2 天）导出 CSV + 字节级校验 + 最小 CLI

验收（我会照着跑）：
  · python -m app 启动后浏览器打开 localhost:8080 可用
  · 导入「停点/11.17蒙特全部停点（23点）.xlsx」+「司机Excel表/二车sample-drivers.xlsx」成功，停点列表 150 行 / 6 车，校验 0 阻断
  · 点重新优化，30 秒内出结果，甘特每块时间与导出文件一致
  · 导出的两份 CSV 与「Routific导出结果/」下的基线逐字节一致（算法相关列除外）
  · 空车（无停点）也必须输出 2 行 depot + 1 行 summary（0/0/0）
  · pytest -q 全绿，其中契约测试不能被跳过

先回复我：你对范围的理解（200 字内）+ 阶段 1 的文件清单。不要先写代码。
```

---

## 1. 为什么这样写

| 提示词里的每一句 | 解决什么常见问题 |
|---|---|
| 先读 4 份文件再动手 | 编码 Agent 容易凭常识直接开工，做出与规格不符的东西 |
| 明确"第一版不做"清单 | 不做减法，它会把 MCP、地图、实时跟踪一起做了，主链路反而没通 |
| 技术栈锁定 | 换框架会让已有规格全部失效 |
| 四条硬约束 | CSV 契约是唯一不能"差不多"的部分 |
| 每阶段先给文件清单 | 一次性写完再返工，是最贵的失败方式 |
| 验收命令可复现 | 避免"我这边能跑"的扯皮 |

---

## 2. 阶段 1 的具体交付（示例，给开发对齐粒度）

**先给清单，再写代码。**清单应包含：

```
app/
  main.py                  FastAPI 入口 + 静态托管
  models/{project,driver,visit,column_config}.py
  schemas/{project,import_}.py
  api/{projects,imports}.py
  services/importer.py     解析 + 列映射 + 校验
  services/validate.py     阻断/警告分级
  db.py                    engine + session + WAL
web/
  src/pages/Projects.tsx
  src/pages/ImportWizard.tsx
  src/api/client.ts
tests/
  test_import_validate.py
```

接口清单（阶段 1 只暴露这些）：

```
GET    /api/health
GET    /api/projects
POST   /api/projects
GET    /api/projects/{id}
PATCH  /api/projects/{id}
DELETE /api/projects/{id}
POST   /api/projects/{id}/imports
POST   /api/projects/{id}/imports/commit
GET    /api/projects/{id}/visits
```

**阶段 1 验收脚本**

```bash
python -m app &
curl -s localhost:8080/api/health
# 期望 {"status":"ok","db":"...","solver":"ortools"}
```

界面上：新建项目 → 上传两个 xlsx → 看到校验报告（0 阻断）→ 停点列表 150 行。

---

## 3. 阶段 2–4 的验收要点

| 阶段 | 必须做到 | 明确不做 |
|---|---|---|
| 2 求解 + 甘特只读 | 30s 内出解；每车一行；块宽=服务时长；depot 0/999；未分配列表有计数 | 不做拖拽、不做动画 |
| 3 拖拽 + 派单表 | 同行改序、跨行换车、时间实时重算；Undo/Undo all/Redo；派单表六状态 | 不做锁车、不做筛选、不做批量 |
| 4 导出 + CLI | 两份 CSV 字节级对齐；CLI 五条命令可跑通 | 不做 MCP、不做异步作业队列 |

**导出对齐的判定方法**（写进测试，不靠肉眼）：

```bash
# 结构层
python - <<'PY'
import csv
rows=list(csv.reader(open('out/Routific solution - 11.17蒙特利尔远线 - 2026-11-17.csv',
                          encoding='utf-8', newline='')))
assert len(rows[0]) == 31
assert all(r[2] in ('0','999') or r[2].isdigit() for r in rows[1:])
print('rows', len(rows)-1)
PY
```

字段层按 `(Driver Name, Visit Name)` join，只比业务列（22–30）+ 坐标 + 时间窗 + Duration + Load。
`Arrive at` / `Distance` / `Time(min)` 允许不同（求解器不同），但要在报告里给出偏差百分比。

---

## 4. 开发过程中的提问模板

让开发用这个格式提问，避免来回猜：

```
【阻塞点】一句话说明卡在哪
【已确认】规格里怎么写的（引用文件:行号）
【冲突点】实际实现时发现哪里对不上
【建议】两个方案 + 各自代价
【需要你定】具体要我做哪个
```

---

## 5. 交付报告格式

每个阶段结束时，开发应给出：

```
阶段 N 完成
做了什么：3–5 条
怎么验证：命令 + 实际输出（贴关键行）
已知问题：x 条（含未做的取舍）
下一步：阶段 N+1 的第一件事
```

---

## 6. 常见跑偏与纠正话术

| 开发说 | 你回 |
|---|---|
| "我顺手把地图和实时跟踪也做了" | 撤掉。第一版不做，回到阶段 3 的清单 |
| "CSV 我加了一列备注，更清楚" | 删掉。格式冻结，加列等于破坏下游 |
| "时间我在前端算好了传过去" | 改成服务端算。前端只传目标状态 |
| "我用了 Prisma / MongoDB" | 换回 SQLAlchemy + SQLite，环境是本地单机 |
| "MCP 我也一起实现了" | 停。第二版再做，现在只留接口 |
| "这个拖拽库更好用，我换一下" | 先说明代价，我确认后再换 |
