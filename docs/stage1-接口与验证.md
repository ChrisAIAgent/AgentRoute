# 阶段 1 接口与验证

实现口径：ADR-001～006。项目根目录运行，所有业务写入经 `app/services/`；不直接修改数据库文件。

| 方法 | 路径 | 请求/响应 |
|---|---|---|
| GET | `/api/health` | `{status:"ok",solver:"unavailable"}` |
| GET / POST | `/api/projects` | 列表；创建 `{name,plan_date,timezone?,distance_unit?}` |
| GET / PATCH / DELETE | `/api/projects/{id}` | 详情计数；修改；级联删除 |
| POST | `/api/projects/{id}/duplicate` | `{name}`；复制项目、司机、停点、列配置，不复制方案，version=0 |
| GET | `/api/projects/{id}/drivers` | 按原始 seq 排序，含原名、person_key、trip_seq、plate |
| GET | `/api/projects/{id}/visits?limit=50&offset=0&q=` | `{items,total}`；limit 1–500，搜索名称/地址 |
| PATCH | `/api/visits/{id}` | `lat/lng/tw_start/tw_end/load/duration_min`；返回 `{item,version}` |
| POST | `/api/projects/{id}/imports/preview` | multipart：kind=drivers/visits、file、可选 mapping JSON；202 `{import_id}` |
| GET | `/api/projects/{id}/imports/{import_id}` | `{state,done,total,columns,fields,mapping,issues,blockers,warnings}` |
| POST | `/api/projects/{id}/imports/commit` | `{import_id}`；返回 imported/blockers/warnings/version |

`If-Match` 只用于 commit、PATCH、DELETE，取项目 version；缺失返回 428，冲突返回 409。冲突不能覆盖原数据。错误体为 `{code,message,detail}`。

预览任务状态：parsing → validating → ready/failed；提交成功后 committed。`done` 是已处理非空数据行数，原始行号独立保留（表头行号 1）。解析行数的 total 在读完文件后才确定；不伪造百分比。客户端取消会终止上传或停止等待，未确认的数据不会入库。

列映射形式：`{"name":"Name","duration_min":"Duration","custom:赠品":"赠品"}`。改映射后用同一文件重新 preview，校验通过再 commit。只导入服务端已校验的行，commit 不接受客户端时间或行数据。别名配置位于 `app/config/column_aliases.json`。

司机时间和停点时间窗导入兼容 `datetime.time`、`datetime.datetime`、Excel 小数、HH:MM；API 中班次和时间窗使用分钟整数。到达和完成时间不是可写字段。CSV 输入支持 UTF-8、UTF-8 BOM、GBK。XLSX 数据行全空时跳过。坐标缺失但有地址可导入并警告，之后使用停点 Edit 修复；坐标和地址均缺失则阻断。

自定义字段五项写入 custom_notes；项目创建时保存固定 31 列默认配置。本阶段无 CSV 产出功能。

验证命令与样本入口见 README。自动化覆盖真实 150/6 样本、分页搜索、重启读回、迁移回滚、版本冲突、错误行号、编码、时间四形态、自定义字段、同人趟次警告和设计令牌逐字节一致性。CSV 契约测试按 ADR-005 留在阶段 4。
