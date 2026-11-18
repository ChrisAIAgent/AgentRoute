# Gate 2 验收

2026-11-18，本地服务、Chrome 和独立验收项目「11.17第三车-全量验收」（project 9）。

用户指定第三车为主要样本：79 停点、11 司机，首次独立求解 79 已排、0 未排。第一二车的正常余单不作为缺陷。Driving Speed=1 按倍率解释为 40 km/h，不能解释为 1 km/h。

锁定 driver 49、51 后重新求解，两车全部 visit_id 顺序逐条相同。求解期间 PATCH settings 返回 409 E_SETTINGS_CANNOT_BE_CHANGED。完整读回记录在本地忽略目录 data/acceptance/gate2-third-trip.json。Chrome 已打开七组设置，地图和路线数据均来自本地数据库。

新增六项后端测试覆盖：单车忽略容量和班次的预优化、非法司机、设置持久化及权重、实际每车速度及独立终点、午休、两条锁定路线。原 88 项业务断言未修改。

七组 settings JSON：

- 优化：optimization_preference、auto_balance、avoid_tolls、use_traffic。
- 时间：tw_mode、fixed_departure、strict_start、stop_lateness_penalty、driver_lateness_penalty。
- 默认值：default_duration_min、default_load，仅补新导入缺省。
- 单位：distance_unit、time_unit，仅显示转换。
- 地图：map_provider、map_key、tile_url、tile_attribution、road_factor。
- 导出：export_prefix、include_custom_columns。依更高优先级冻结契约，自定义列开关不可变，固定 31 列。
- 语言：language，中英设置和导航标签。

实现偏离：午休使用 OR-Tools 每车强制 IntervalVar 和 SetBreakIntervalsOfVehicle，没有创建带伪坐标的 RoutingModel 访问节点。这避免把休息误算为返回仓库的一段路；休息真实占用车辆时间，不产生 Step、不计客户数。测试断言服务区间不与 12:00–13:00 午休相交，导出排除在 Gate 4 验证。

每车速度没有退让，时间矩阵按车辆速度计算；独立终点计入真实回程。工时均衡采用软上界，在初解后以实际均值×1.15二次搜索，违反软上界如实告警。收费/交通设置存储但明确标注当前数据源不支持，不参与求解。语言切换涵盖设置、导航，历史业务校验消息仍为中文；并非完整国际化。
