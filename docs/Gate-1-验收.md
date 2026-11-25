# Gate 1 验收（2026-11-18）

- Leaflet 1.9.4，默认 https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png，VITE_TILE_URL 可覆盖；页面实际显示 OpenStreetMap attribution，无 API key 前置。
- 适配层在 web/src/lib/map/，组件只接 props。没有引入 Google Maps。
- Chrome：150 个停点 marker、6 条 polyline；marker/route 首次装载日志 14.7ms（不包含网络瓦片下载）。
- 地图实际圈选 9 点，Shift 再圈同一 9 点仍为 9（集合并集），Esc 清空；空选显示“先圈选停点”。
- 网络记录：单次 PATCH /solutions/29/steps，moves 恰好 9 条、position 均 null；项目方案 version_no 从 7 到 8。实际方案 ID 为 34；原始读回证据保存在 data/acceptance/gate1-before.json、gate1-after.json。
- 分隔比例拖至 65.000002179827%，刷新重开仍保持相同值；20%–80% 限幅、双击回 50%、窄屏固定 50% 已实现。
- 圈选耗时：Chrome 150 点样本 0.1ms；Vitest 218 点、200 顶点样本 2.6174ms，均低于 50ms。
- 门禁：pytest 90 passed；Vitest 10 passed；TypeScript/Vite 构建通过。原有 88 项后端断言未改。
- 删除停点使用归档身份保留历史外键；新版本移除该停点，历史含已删除停点的恢复被 E_INPUT_CHANGED 阻止，避免“不可撤销”删除被 Undo 复活。首个 solved 实体仍保留。
- 只读禁用分支已实现，实际派单只读状态随 Gate 3 Dispatch 接口补验。
- 用户补充参考图后：增加点击工具→逐点放置顶点→点击起点或双击闭合；保留按住拖画。Chrome 实测点击四个顶点再点起点选中 9 点。该修正后完整门禁仍为后端 90、前端 10、构建通过。
