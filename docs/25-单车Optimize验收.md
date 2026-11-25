# 单车 Optimize 验收

## 搜索与约束

单车重排比较原站序、时间窗插入种子、最近邻和最远点起步的最近邻种子。旧版两轮 2-opt 的结果作为候选下限。每个起点交替尝试区间反转和 1–3 站整段搬移，只接受成本严格下降。额外搜索最多遍历 4,400 个候选（30 站以内）或 5,000 个候选（较长路线），各起点均分预算。候选使用生产排程评分，沿用司机的速度、出发时间、休息段、首末仓和调用方传入的返回上界。评分只计算汇总，保存时生成完整停点明细。

## 质量

基线为 `352d683`。24 条 12–25 站样本按导出文件及司机名称排序后冻结。站序、坐标、货量及时间窗来自 CSV，司机班次、速度与休息段来自对应司机表。新旧版共用同一份矩阵，逐路线记录成本、里程、迟到、加班、回仓时间、站序、fingerprint 和矩阵来源。

| 生产几何矩阵回放 | 旧版 | 新版 |
|---|---:|---:|
| 24 条平均交叉 | 1.25 | 0.50 |
| 24 条平均里程 | 87.67 km | 84.51 km |
| Reda 19 站交叉 | 4 | 0 |

24 条中 16 条成本下降，其余持平。Reda 使用 11.19「全部蒙特利尔线」导出站序回放，本地方案库中未找到对应的 19 站保存版本。路网回放中 Reda 成本 217.231 → 215.843，跨桥测试成本 130.455 → 130.455。两条均返回 `osrm`，补算格数 0。交叉按非相邻停点连线的严格相交计数。两版搜索都属于启发式。

## 耗时

本机合成用例，排序每个规模运行 15 次，接口在另开的临时数据库运行 7 次。排序使用已构建的矩阵，接口含事务、重算、保存及序列化。矩阵一栏为纯几何模式首次构建时间。

| 站数 | 首次矩阵 | 旧排序 p95 | 新排序 p95 | 首次接口 | 后续接口 p95 |
|---|---:|---:|---:|---:|---:|
| 19 | 1.4 ms | 8.7 ms | 72.1 ms | 134.6 ms | 167.5 ms |
| 30 | 2.9 ms | 49.1 ms | 133.0 ms | 224.0 ms | 250.8 ms |
| 40 | 5.3 ms | 99.5 ms | 234.1 ms | 322.4 ms | 355.7 ms |
| 80 | 18.0 ms | 1,232.2 ms | 1,322.1 ms | 1,103.8 ms | 1,152.3 ms |

## 复验

在仓库根目录运行。浏览器命令使用独立数据库的本地服务及独立 Chrome 调试端口，端口可按实际环境替换。

```powershell
New-Item -ItemType Directory -Force data/acceptance/single-route-v1
$env:PYTHONPATH = '.'
$env:CHRISDISPATCH_OSRM_URL = 'http://127.0.0.1:5000'
.venv/Scripts/python.exe -B tests/analysis_single_route.py data/acceptance/single-route-v1/verified.json
.venv/Scripts/python.exe -m pytest -q
node tests/acceptance_insert.mjs http://127.0.0.1:18175 19370 data/acceptance/gate5-daily/load data/acceptance/single-route-v1/insert-signed
node tests/acceptance_daily.mjs http://127.0.0.1:18175 19370 data/acceptance/gate5-daily/load data/acceptance/single-route-v1/daily
```

浏览器覆盖拖入并优化、司机菜单优化、底栏单车优化、圈选 Assign、含待分配点的分配并优化、精确落点和最佳插入，核对刷新、撤销、79 站分配完整性及两份导出。
