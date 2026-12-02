import {createPortal} from 'react-dom';
import {forwardRef, memo, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, type PointerEvent} from 'react';
import {MapAdapter, type StopMarker, type RouteLine} from '../lib/map';
import {isStopVisible, type Hidden} from '../lib/visibility';
import {driverColor} from '../lib/driverColors';
import {roadOverlayLines} from '../lib/road';
import {api} from '../api';
import {readScene, saveScene} from '../lib/scene';
import type {BrushMapPreview} from '../lib/routeBrush';
import StopSearch from './StopSearch';
import AssignDriverPicker from './AssignDriverPicker';
import TacAssistant from './TacAssistant';
import RouteBrush, {type BrushPlan} from './RouteBrush';
import type {Project, Solution, RoadRoute, PlannedDriver} from '../types';
import type {Move} from '../lib/drag';

export interface MapHandle {
  setHover(id: number | null): void;
  locateStop: (visitId: number) => void;
  locateRoute: (driverId: number) => void;
}

export interface RoadView {driverId:number;data:RoadRoute|null;loading:boolean;error:string}

interface Props {
  onHover: (id: number | null) => void;
  project: Project;
  solution: Solution;
  selected: Set<number>;
  onSelect: (ids: number[], mode: 'replace' | 'union' | 'subtract') => void;
  busy: boolean;
  write: (action: 'steps', moves: Move[], optimize?:boolean, onSaved?:()=>void) => Promise<void>;
  onStopClick: (id:number)=>void;
  mapDrop: (source: number, target: number) => {label: string; commit: () => Promise<void>} | null;
  brushPlan: (ids: number[]) => BrushPlan | null;
  onRendered: (solutionId:number)=>void;
  onDelete: (ids: number[]) => Promise<void>;
  drawing: boolean;
  onDrawingChange: (value:boolean)=>void;
  onBrushOpenChange: (value:boolean)=>void;
  hidden: Hidden;
  onLocate: (visitId:number)=>void;
  onShowRoute: (driverId:number)=>void;
  road: RoadView|null;
  onRoadClose: ()=>void;
  overlayDrivers: RoadRoute[]|null;
  showRoads: boolean;
  onShowRoadsChange: (value:boolean)=>void;
  onTacApplied?: ()=>void;
}

function routeEndpoints(driver: PlannedDriver) {
  return (driver.route_location_stale ? [] : [driver.route_start, driver.route_end])
    .flatMap(point => point ? [{lat: point[0], lng: point[1]}] : []);
}

export default memo(forwardRef<MapHandle, Props>(function MapPanel({project, solution, selected, onSelect, busy, write, onDelete, onStopClick, mapDrop, brushPlan, onRendered, drawing, onDrawingChange, onBrushOpenChange, hidden, onLocate, onShowRoute, road, onRoadClose, overlayDrivers, showRoads, onShowRoadsChange, onHover, onTacApplied}: Props, ref) {
  const host = useRef<HTMLDivElement>(null);
  const [mapCorner, setMapCorner] = useState<HTMLElement | null>(null);
  const [basemap, setBasemap] = useState<'original' | 'bright' | 'positron' | 'mtl'>(()=>{
    const value = JSON.parse(project.settings || '{}').plan_basemap;
    return value === 'original' || value === 'bright' || value === 'positron' ? value : 'mtl';
  });
  const [mapError, setMapError] = useState(false);
  const adapter = useRef<MapAdapter>();
  const zoomBrushMap = useCallback((event: WheelEvent) => adapter.current?.zoomAtPointer(event), []);
  const shadowSelection = useRef<(polygon: {lat:number;lng:number}[], hits:number[], selected:number[])=>void>(()=>{});
  shadowSelection.current = (polygon, hits, selected) => {
    if (project.city_code !== 'montreal') return;
    const view = readScene(project.id).view;
    void api(`/projects/${project.id}/shadow-observations`, 'POST', {
      kind: polygon.length ? 'selection_preview' : 'selection_clear',
      polygon, hit_ids: hits, selected_ids: selected, solution_id: solution.id, version: solution.project_version,
      center: view ? {lat:view.lat,lng:view.lng} : undefined, zoom:view?.zoom, basemap,
    }).catch(error => console.warn('Shadow selection capture failed', error));
  };
  const lastPolygon = useRef(false);
  const brushZoomLevel = useCallback(() => adapter.current?.brushZoomLevel(), []);
  const panBrushMap = useCallback((dx: number, dy: number) => adapter.current?.panByPointer(dx, dy), []);
  const brushPoint = useCallback((event: MouseEvent) => adapter.current?.brushPoint(event), []);
  const showBrushTrace = useCallback((lines: {lat:number;lng:number}[][]) => adapter.current?.showBrushTrace(lines), []);
  const showBrushPreview = useCallback((preview: BrushMapPreview | null) => adapter.current?.showBrushPreview(preview), []);
  const hoverCallback = useRef(onHover);
  hoverCallback.current = onHover;
  const callback = useRef(onSelect);
  callback.current = onSelect;
  const markerCallback = useRef(onStopClick);
  markerCallback.current = onStopClick;
  const drawingCallback = useRef(onDrawingChange);
  drawingCallback.current = onDrawingChange;
  const solutionRef = useRef(solution);
  solutionRef.current = solution;
  const fitted = useRef(false);
  const routesRef = useRef<RouteLine[]>([]);
  const [shape, setShape] = useState(0);
  const [brushOpen, setBrushOpen] = useState(false);
  useEffect(() => {
    onBrushOpenChange(brushOpen);
    return () => { if (brushOpen) onBrushOpenChange(false); };
  }, [brushOpen, onBrushOpenChange]);
  const [driverId, setDriverId] = useState<number | null>(null);
  const [assignedTarget, setAssignedTarget] = useState<{driverId: number; sequence: number} | null>(null);
  const assignmentSequence = useRef(0);
  const [optimize, setOptimize] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const readOnly = Boolean(project.read_only);
  useEffect(() => setBrushOpen(false), [solution.id, solution.project_version, project.id]);
  const drag = useRef<{pointer: number; source: number; x: number; y: number; moved: boolean;
    solutionId: number; version: number; target?: HTMLElement; resume?: () => void}>();
  const suppressClick = useRef(false);
  const [dropHint, setDropHint] = useState('');

  function endMapDrag() {
    const gesture = drag.current;
    if (!gesture) return;
    drag.current = undefined;
    gesture.target?.classList.remove('map-drop-target');
    gesture.resume?.();
    if (host.current?.hasPointerCapture(gesture.pointer)) host.current.releasePointerCapture(gesture.pointer);
    setDropHint('');
  }

  useEffect(() => {
    const cancel = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || !drag.current) return;
      endMapDrag();
      event.preventDefault();
      event.stopImmediatePropagation();
    };
    const blur = () => endMapDrag();
    window.addEventListener('keydown', cancel, true);
    window.addEventListener('blur', blur);
    return () => {
      window.removeEventListener('keydown', cancel, true);
      window.removeEventListener('blur', blur);
      endMapDrag();
    };
  }, []);

  function startMapDrag(event: PointerEvent<HTMLDivElement>) {
    suppressClick.current = false;
    if (!event.ctrlKey || event.button !== 0 || !event.isPrimary || drawing || busy || readOnly) return;
    const marker = (event.target as Element).closest<HTMLElement>('.dispatch-marker[data-visit-id]');
    const source = Number(marker?.dataset.visitId);
    if (!selected.has(source)) return;
    drag.current = {pointer: event.pointerId, source, x: event.clientX, y: event.clientY, moved: false,
      solutionId: solution.id, version: solution.project_version, resume: adapter.current?.pausePanning()};
  }

  function mapDragTarget(event: PointerEvent<HTMLDivElement>) {
    const marker = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>('.dispatch-marker[data-visit-id]');
    return marker && host.current?.contains(marker) ? marker : undefined;
  }

  function moveMapDrag(event: PointerEvent<HTMLDivElement>) {
    const gesture = drag.current;
    if (!gesture || gesture.pointer !== event.pointerId) return;
    if (!gesture.moved) {
      if (Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) < 5) return;
      gesture.moved = true;
      suppressClick.current = true;
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    const marker = mapDragTarget(event);
    const landing = event.ctrlKey && marker ? mapDrop(gesture.source, Number(marker.dataset.visitId)) : null;
    const target = landing ? marker : undefined;
    if (target !== gesture.target) {
      gesture.target?.classList.remove('map-drop-target');
      target?.classList.add('map-drop-target');
      gesture.target = target;
    }
    setDropHint(landing?.label ?? '拖到另一辆车的停点，松手插在该站后');
  }

  function finishMapDrag(event: PointerEvent<HTMLDivElement>) {
    const gesture = drag.current;
    if (!gesture || gesture.pointer !== event.pointerId) return;
    const marker = mapDragTarget(event);
    const landing = gesture.moved && event.ctrlKey && marker && marker === gesture.target &&
      solution.id === gesture.solutionId && solution.project_version === gesture.version
      ? mapDrop(gesture.source, Number(marker.dataset.visitId)) : null;
    endMapDrag();
    if (landing) void landing.commit();
  }
  const reason = busy ? '求解进行中，暂不可改派' : readOnly ? '该项目已锁定' : !selected.size ? '先圈选停点' : '';
  const visits = useMemo(() => [...solution.drivers.flatMap(d => d.steps.flatMap(s => s.visit ? [s.visit] : [])), ...solution.unserved.flatMap(u => u.visit ? [u.visit] : [])], [solution]);
  const missing = useMemo(() => visits.filter(v => v.lat == null || v.lng == null), [visits]);
  const missingSelected = useMemo(() => missing.filter(v => selected.has(v.id)).length, [missing, selected]);
  const selectedLoad = useMemo(() => visits.reduce((sum, v) => sum + (selected.has(v.id) ? v.load : 0), 0), [visits, selected]);
  const driver = solution.drivers.find(d => d.id === driverId);

  useImperativeHandle(ref, () => ({
    setHover: id => adapter.current?.setHover(id),
    locateStop(visitId) {
      const visit = [...solutionRef.current.drivers.flatMap(d => d.steps.map(s => s.visit)), ...solutionRef.current.unserved.map(u => u.visit)].find(v => v?.id === visitId);
      if (visit?.lat != null && visit.lng != null) adapter.current?.panTo({lat: visit.lat, lng: visit.lng});
    },
    locateRoute(driverId) {
      const driver = solutionRef.current.drivers.find(d => d.id === driverId);
      if (!driver) return;
      const points = driver.steps.flatMap(s => s.visit?.lat != null && s.visit.lng != null ? [{lat: s.visit.lat, lng: s.visit.lng}] : []);
      adapter.current?.fitPoints([...routeEndpoints(driver), ...points]);
    },
  }), []);

  useEffect(() => {
    const settings = JSON.parse(project.settings || '{}');
    const map = new MapAdapter((ids, mode) => callback.current(ids, mode), {url:settings.map_provider === 'custom' ? settings.tile_url : undefined, attribution:settings.tile_attribution}, id=>markerCallback.current(id), {onStopHover:id=>hoverCallback.current(id), onDrawingEnd:()=>drawingCallback.current(false), onShape:vertices=>{
      setShape(vertices);
      if (!vertices && lastPolygon.current) {
        lastPolygon.current=false;
        shadowSelection.current([],[],[]);
      }
    }, onPolygonSettled:(points,hits,selected)=>{
      lastPolygon.current=true;
      shadowSelection.current(points,hits,selected);
    }, onView:view=>saveScene(project.id, {view:{lat:view.center.lat, lng:view.center.lng, zoom:view.zoom}})});
    const saved = readScene(project.id).view;
    fitted.current = saved != null;
    adapter.current = map;
    const firstStart = solutionRef.current.drivers.find(d => d.route_start && !d.route_location_stale)?.route_start;
    const initial = firstStart ? {lat: firstStart[0], lng: firstStart[1]}
      : project.depot_lat != null && project.depot_lng != null
        ? {lat: project.depot_lat, lng: project.depot_lng} : null;
    map.mount(host.current!, saved ? {lat: saved.lat, lng: saved.lng} : initial ?? {lat: 20, lng: 0},
      saved?.zoom ?? (initial ? 10 : 2));
    setMapCorner(host.current!.querySelector<HTMLElement>(".leaflet-bottom.leaflet-right"));
    if (saved) map.restoreView({center: {lat: saved.lat, lng: saved.lng}, zoom: saved.zoom});
    return () => map.destroy();
  }, [project.id, project.settings, project.depot_lat, project.depot_lng]);

  useEffect(() => {
    const began = performance.now();
    const stops: StopMarker[] = [];
    const routes: RouteLine[] = [];
    const depotKeys = new Set<string>();
    const styles = getComputedStyle(document.documentElement);
    solution.drivers.forEach((d, index) => {
      const color = driverColor(index, styles);
      const routeHidden = hidden.drivers.has(d.id);
      const points: {lat: number; lng: number}[] = [];
      for (const step of d.steps) {
        if (step.visit?.lat == null || step.visit.lng == null) continue;
        const v = step.visit;
        points.push({lat: v.lat!, lng: v.lng!});
        // ADR-023: hidden stops stay out of the marker layer, so the lasso cannot hit them.
        if (!isStopVisible(v.id, d.id, hidden)) continue;
        stops.push({id: v.id, lat: v.lat!, lng: v.lng!, label: String(step.stop_number), color, name: v.name, preview: v});
      }
      const [start, end] = routeEndpoints(d);
      if (!routeHidden && points.length && start && end) {
        routes.push({points: [start, ...points, end], color, driverId: d.id});
        [start, end].forEach((point, side) => {
          const key = `${point.lat},${point.lng}`;
          if (depotKeys.has(key)) return;
          depotKeys.add(key);
          stops.push({id: -2 * d.id - side, ...point, label: '', color: '#fff',
            name: `${d.name} · ${side === 0 ? '发车点' : '回仓点'}`, depot: true});
        });
      }
    });
    for (const u of solution.unserved) {
      if (u.visit?.lat != null && u.visit.lng != null && isStopVisible(u.visit.id, null, hidden)) stops.push({id: u.visit.id, lat: u.visit.lat, lng: u.visit.lng, label: '—', color: '#71858d', name: u.visit.name, preview: u.visit, unassigned: true});
    }
    routesRef.current = routes;
    adapter.current?.setStops(stops, () => {
      console.debug('dispatch-map-render', JSON.stringify({markers: stops.length - depotKeys.size, routes: routes.length, elapsed_ms: performance.now() - began}));
      onRendered(solution.id);
    });
    if (!fitted.current && stops.length) {adapter.current?.fit();fitted.current = true;}
  }, [solution.id, project.id, project.settings, project.depot_lat, project.depot_lng, onRendered, hidden.drivers, hidden.stops]);

  useEffect(() => adapter.current?.setCandidatePreview([]), [solution.id, solution.project_version, project.id]);

  useEffect(() => adapter.current?.setSelection([...selected]), [selected, solution.id, project.id, project.settings]);
  useEffect(() => {
    const data = road?.data;
    if (!data?.geometry || (road && hidden.drivers.has(road.driverId))) { adapter.current?.clearRoadRoute(); return; }
    const index = solution.drivers.findIndex(d => d.id === road!.driverId);
    if (index < 0) { adapter.current?.clearRoadRoute(); return; }
    const color = driverColor(index, getComputedStyle(document.documentElement));
    adapter.current?.setRoadRoute(data.geometry.coordinates.map(([lng, lat]) => ({lat, lng})), color);
  }, [road?.data, road?.driverId, solution.id, project.id, project.settings, hidden.drivers]);
  useEffect(() => {
    const tokens = getComputedStyle(document.documentElement);
    const colors = solution.drivers.map((_, index) => driverColor(index, tokens));
    adapter.current?.setRoadOverlay(roadOverlayLines(solution.drivers, overlayDrivers, hidden.drivers, colors, road?.driverId ?? null));
  }, [overlayDrivers, road?.driverId, solution.id, project.id, project.settings, hidden.drivers]);
  // 已有道路折线的车辆不再重复绘制直线连接段。
  // Isolate / drag / toggle-off / offline leave overlayDrivers empty or focused, so the schematic returns.
  useEffect(() => {
    const covered = new Set<number>();
    if (overlayDrivers && road?.driverId == null) {
      for (const d of solution.drivers) {
        const payload = overlayDrivers.find(p => p.driver_id === d.id);
        if (payload?.geometry && (payload.geometry.coordinates?.length ?? 0) >= 2 && !hidden.drivers.has(d.id)) covered.add(d.id);
      }
    }
    const kept = routesRef.current.filter(r => r.driverId == null || !covered.has(r.driverId));
    adapter.current?.setRoutes(kept);
    console.debug('dispatch-schematic', JSON.stringify({schematic: kept.length, covered: covered.size}));
  }, [overlayDrivers, road?.driverId, solution.id, project.id, project.settings, hidden.drivers, hidden.stops]);
  useEffect(() => {
    adapter.current?.setDrawing(drawing);
    if (!drawing && !brushOpen) return;
    // The lasso collapses the gantt, so the canvas grows after this commit; reframe once it has.
    const frame = requestAnimationFrame(() => adapter.current?.fitIfPristine());
    return () => cancelAnimationFrame(frame);
  }, [drawing, brushOpen, project.id, project.settings]);

  useEffect(() => {
    adapter.current?.showBasemap(basemap, () => {
      setMapError(true);
      setBasemap('original');
    });
  }, [basemap, project.id, project.settings]);

  return <div className="map-panel">
    <div ref={host} className="map-canvas" aria-label="配送地图"
      onPointerDownCapture={startMapDrag} onPointerMove={moveMapDrag} onPointerUp={finishMapDrag}
      onPointerLeave={() => { if (!drag.current?.moved) endMapDrag(); }}
      onPointerCancel={endMapDrag} onLostPointerCapture={endMapDrag}
      onClickCapture={event => {
        if (!suppressClick.current) return;
        suppressClick.current = false;
        event.stopPropagation();
        event.preventDefault();
      }}/>
    {dropHint && <div className="map-drop-hint" role="status">{dropHint}</div>}
    {brushOpen && <RouteBrush plan={brushPlan} zoom={zoomBrushMap} zoomLevel={brushZoomLevel} pan={panBrushMap} locate={brushPoint} showTrace={showBrushTrace}
      showPreview={showBrushPreview}
      markers={() => Array.from(host.current?.querySelectorAll<HTMLElement>('.dispatch-marker[data-visit-id]') ?? [])}
      close={() => setBrushOpen(false)}/>}
    {mapCorner && createPortal(
      <div className="basemap-toggle leaflet-control" onPointerDown={e => e.stopPropagation()}
        onMouseDown={e => e.stopPropagation()} onClick={e => e.stopPropagation()} onDoubleClick={e => e.stopPropagation()}>
        {mapError && <span role="status">底图加载失败，已恢复原图 </span>}
        <select aria-label="切换底图" value={basemap} onChange={e => {
          setMapError(false);
          setBasemap(e.target.value as typeof basemap);
        }}>
          <option value="mtl">MTL 圈选配色</option>
          <option value="original">原图</option>
          <option value="bright">Bright</option>
          <option value="positron">Positron</option>
        </select>
      </div>, mapCorner)}
    <div className="map-tools">
      <button aria-pressed={drawing} onClick={() => {setBrushOpen(false); onDrawingChange(!drawing);}}>{drawing ? '停止圈选' : '圈选'}</button>
      <button type="button" aria-pressed={brushOpen} disabled={busy || readOnly}
        onClick={() => {
          if (brushOpen) { setBrushOpen(false); return; }
          onDrawingChange(false);
          setBrushOpen(true);
        }}>画笔顺线路（Beta）</button>
      <button aria-pressed={showRoads} onClick={() => onShowRoadsChange(!showRoads)}>道路路径</button>
      {shape > 0 && <button onClick={() => {adapter.current?.clearShape();onSelect([],'replace');}} aria-label="清除已绘顶点">Clear</button>}
      {drawing && <small>单击落顶点，按住左键拖动平移；点回起点或双击闭合，Esc 退出圈选</small>}
      {!drawing && shape > 0 && <small>已保留 {shape} 个顶点，切回圈选可继续编辑</small>}
    </div>
    {showRoads && !road && overlayDrivers && overlayDrivers.length > 0 && overlayDrivers.every(p => p.status !== 'ok') &&
      <p className="road-offline">道路路径离线：显示站序示意线。{overlayDrivers.find(p => p.reason)?.reason}</p>}
    <StopSearch solution={solution} hidden={hidden} drawing={drawing} onOpen={onStopClick} onLocate={onLocate} onShowRoute={onShowRoute}/>
    {road && <div className="map-road-panel" role="region" aria-label="道路路线">
      <header>
        <strong>{solution.drivers.find(d => d.id === road.driverId)?.name ?? road.driverId} · 道路路线</strong>
        <button onClick={onRoadClose} aria-label="关闭道路路线">×</button>
      </header>
      {road.loading ? <p role="status">正在请求道路路线…</p>
        : road.error ? <p className="road-error">{road.error}</p>
        : road.data?.status === 'ok' ? <>
          <dl>
            <div><dt>路网预计里程</dt><dd>{road.data.road_km?.toFixed(2)} km</dd></div>
            <div><dt>当前方案里程</dt><dd>{road.data.plan_distance_km.toFixed(2)} km</dd></div>
            <div><dt>基准行驶</dt><dd>{Math.round(road.data.base_drive_min ?? 0)} min</dd></div>
          </dl>
          <small>来源：OSRM 路网（仅展示，不改求解/底栏/CSV）</small>
        </>
        : road.data?.status === 'missing_coords' ? <>
          <p className="road-error">{road.data.reason}</p>
          <ul className="road-missing">{(road.data.missing ?? []).map((m, i) => <li key={i}>{m.label} 缺少坐标</li>)}</ul>
          <dl><div><dt>当前方案里程</dt><dd>{road.data.plan_distance_km.toFixed(2)} km</dd></div></dl>
          <small>几何估算保留；缺坐标未请求 OSRM，不显示整车路网里程/行驶时间</small>
        </>
        : road.data?.status === 'offline' ? <p className="road-offline">离线：显示站序示意线。{road.data.reason}</p>
        : road.data?.status === 'unreachable' ? <p className="road-error">OSRM 无法连通{road.data.failed_leg ? `：第 ${road.data.failed_leg.from_index + 1}→${road.data.failed_leg.to_index + 1} 段` : ''}。{road.data.reason}</p>
        : <p className="road-error">{road.data?.reason ?? '道路路线不可用'}</p>}
    </div>}
    <TacAssistant project={{...project,version:solution.project_version}} solutionId={solution.id} drivers={solution.drivers.filter(item => !item.is_placeholder)} preferredDriverId={assignedTarget?.driverId ?? null} assignmentSequence={assignedTarget?.sequence ?? 0}
      onLocateStop={visitId => {
        const visit = [...solutionRef.current.drivers.flatMap(d => d.steps.map(s => s.visit)), ...solutionRef.current.unserved.map(u => u.visit)].find(v => v?.id === visitId);
        if (visit?.lat != null && visit.lng != null) adapter.current?.panTo({lat: visit.lat, lng: visit.lng});
      }}
      onLocateRoute={targetId => {
        const target = solutionRef.current.drivers.find(d => d.id === targetId);
        if (!target) return;
        const points = target.steps.flatMap(s => s.visit?.lat != null && s.visit?.lng != null ? [{lat: s.visit.lat, lng: s.visit.lng}] : []);
        adapter.current?.fitPoints([...routeEndpoints(target), ...points]);
      }}
      onClearPreview={() => adapter.current?.setCandidatePreview([])}
      onPreview={(driverId, order) => {
        const target = solution.drivers.find(item => item.id === driverId);
        if (!target) return;
        const [start, end] = routeEndpoints(target);
        const stops = new Map(target.steps.map(step => [step.visit_id, step.visit]));
        const points = order.flatMap(id => {
          const visit = stops.get(id);
          return visit?.lat != null && visit.lng != null ? [{lat: visit.lat, lng: visit.lng}] : [];
        });
        adapter.current?.setCandidatePreview(start && end && points.length === order.length ? [start, ...points, end] : []);
      }}
      onApplied={onTacApplied}/>
    <div className="map-selection-panel">
      <strong>已选 {selected.size} 个停点 · 总货量 {selectedLoad}</strong>
      <span>无坐标 {missing.length}</span>
      {missingSelected > 0 && <span>其中 {missingSelected} 个无坐标，不影响改派</span>}
      <AssignDriverPicker drivers={solution.drivers} value={driver?.id ?? null} onChange={setDriverId}/>
      <button disabled={Boolean(reason) || !driver} onClick={() => driver && void write(
        'steps', [...selected].map(visit_id => ({visit_id, driver_id: driver.id, position: null})), optimize,
        () => {
          adapter.current?.clearShape();
          onSelect([], 'replace');
          if (drawing) onDrawingChange(false);
          setAssignedTarget({driverId: driver.id, sequence: ++assignmentSequence.current});
        },
      )}>Assign</button>
      <label><input type="checkbox" checked={optimize} onChange={e=>setOptimize(e.target.checked)}/>分配后优化该车路线</label>
      <button disabled={Boolean(reason)} onClick={() => void write('steps', [...selected].map(visit_id => ({visit_id, driver_id: null})))}>移出全部</button>
      <button disabled={Boolean(reason)} onClick={() => setDeleting(true)}>删除全部</button>
      <button onClick={() => {adapter.current?.clearShape();onSelect([], 'replace');}}>清空选择</button>
      <small>{reason || (!driver ? '选择改派司机' : '')}</small>
    </div>
    {deleting && <div className="modal-backdrop"><div className="modal" role="dialog" aria-label="删除停点确认">
      <p>删除 {selected.size} 个停点，不可撤销。</p>
      <button onClick={() => {setDeleting(false); void onDelete([...selected]);}}>确认删除</button>
      <button onClick={() => setDeleting(false)}>取消</button>
    </div></div>}
  </div>;
}));
