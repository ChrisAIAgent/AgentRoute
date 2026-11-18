import {memo, useEffect, useRef, useState, type ReactNode} from 'react';
import {MapAdapter, type StopMarker, type RouteLine} from '../lib/map';
import type {Project, Solution} from '../types';
import type {Move} from '../lib/drag';

interface Props {
  project: Project;
  solution: Solution;
  selected: Set<number>;
  onSelect: (ids: number[], mode: 'replace' | 'union' | 'subtract') => void;
  busy: boolean;
  write: (action: 'steps', moves: Move[], optimize?:boolean) => Promise<void>;
  onStopClick: (id:number)=>void;
  onRendered: (solutionId:number)=>void;
  details?: ReactNode;
  onDelete: (ids: number[]) => Promise<void>;
}

export default memo(function MapPanel({project, solution, selected, onSelect, busy, write, onDelete, onStopClick, onRendered, details}: Props) {
  const host = useRef<HTMLDivElement>(null);
  const adapter = useRef<MapAdapter>();
  const callback = useRef(onSelect);
  callback.current = onSelect;
  const markerCallback = useRef(onStopClick);
  markerCallback.current = onStopClick;
  const fitted = useRef(false);
  const [drawing, setDrawing] = useState(false);
  const [driver, setDriver] = useState('');
  const [optimize, setOptimize] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const readOnly = Boolean(project.read_only);
  const reason = busy ? '求解进行中，暂不可改派' : readOnly ? '该项目已锁定' : !selected.size ? '先圈选停点' : '';
  const visits = [...solution.drivers.flatMap(d => d.steps.flatMap(s => s.visit ? [s.visit] : [])), ...solution.unserved.flatMap(u => u.visit ? [u.visit] : [])];
  const missing = visits.filter(v => v.lat == null || v.lng == null);
  const missingSelected = missing.filter(v => selected.has(v.id)).length;

  useEffect(() => {
    const settings = JSON.parse(project.settings || '{}');
    const map = new MapAdapter((ids, mode) => callback.current(ids, mode), {url:settings.map_provider === 'custom' ? settings.tile_url : undefined, attribution:settings.tile_attribution}, id=>markerCallback.current(id));
    fitted.current = false;
    adapter.current = map;
    map.mount(host.current!, {lat: project.depot_lat ?? 45.40021, lng: project.depot_lng ?? -73.51757}, 10);
    return () => map.destroy();
  }, [project.id, project.settings]);

  useEffect(() => {
    const began = performance.now();
    const stops: StopMarker[] = [];
    const routes: RouteLine[] = [];
    const styles = getComputedStyle(document.documentElement);
    solution.drivers.forEach((d, index) => {
      const probe = document.createElement('div');
      probe.className = `driver-${index % 12 + 1}`;
      document.body.append(probe);
      const color = getComputedStyle(probe).getPropertyValue('--driver').trim() || styles.getPropertyValue('--c-primary');
      probe.remove();
      const points = [{lat: d.start_lat ?? project.depot_lat ?? 45.40021, lng: d.start_lng ?? project.depot_lng ?? -73.51757}];
      for (const step of d.steps) {
        if (step.visit?.lat == null || step.visit.lng == null) continue;
        const v = step.visit;
        stops.push({id: v.id, lat: v.lat!, lng: v.lng!, label: String(step.stop_number), color, name: v.name});
        points.push({lat: v.lat!, lng: v.lng!});
      }
      points.push({lat:d.end_lat ?? points[0].lat,lng:d.end_lng ?? points[0].lng});
      routes.push({points, color});
    });
    for (const u of solution.unserved) {
      if (u.visit?.lat != null && u.visit.lng != null) stops.push({id: u.visit.id, lat: u.visit.lat, lng: u.visit.lng, label: '–', color: '#888', name: u.visit.name});
    }
    stops.push({id: -1, lat: project.depot_lat ?? 45.40021, lng: project.depot_lng ?? -73.51757, label: '', color: '#fff', name: 'Depot', depot: true});
    adapter.current?.setRoutes(routes);
    adapter.current?.setStops(stops, () => {
      console.debug('dispatch-map-render', JSON.stringify({markers: stops.length - 1, routes: routes.length, elapsed_ms: performance.now() - began}));
      onRendered(solution.id);
    });
    if (!fitted.current && stops.length > 1) {adapter.current?.fit();fitted.current = true;}
  }, [solution.id, project.id, project.settings, onRendered]);

  useEffect(() => adapter.current?.setSelection([...selected]), [selected, solution.id, project.id, project.settings]);
  useEffect(() => adapter.current?.setDrawing(drawing), [drawing, project.id, project.settings]);

  return <div className={`map-panel${details?' has-stop-details':''}`}>
    <div ref={host} className="map-canvas" aria-label="配送地图"/>
    <div className="map-tools"><button aria-pressed={drawing} onClick={() => setDrawing(!drawing)}>{drawing ? '停止圈选' : '圈选'}</button>{drawing && <small>逐点点击绘制，点击起点或双击闭合；Esc 取消</small>}</div>
    <div className="map-selection-panel">
      <strong>已选 {selected.size} 个停点</strong>
      <span>无坐标 {missing.length}</span>
      {missingSelected > 0 && <span>其中 {missingSelected} 个无坐标，不影响改派</span>}
      <select aria-label="改派司机" value={driver} onChange={e => setDriver(e.target.value)}>
        <option value="">选择司机</option>
        {solution.drivers.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
      </select>
      <button disabled={Boolean(reason) || !driver} onClick={() => void write('steps', [...selected].map(visit_id => ({visit_id, driver_id: Number(driver), position: null})), optimize)}>Assign</button>
      <label><input type="checkbox" checked={optimize} onChange={e=>setOptimize(e.target.checked)}/>分配后优化该车路线</label>
      <button disabled={Boolean(reason)} onClick={() => void write('steps', [...selected].map(visit_id => ({visit_id, driver_id: null})))}>移出全部</button>
      <button disabled={Boolean(reason)} onClick={() => setDeleting(true)}>删除全部</button>
      <button onClick={() => onSelect([], 'replace')}>清空选择</button>
      <small>{reason || (!driver ? '选择改派司机' : '')}</small>
    </div>
    {details}
    {deleting && <div className="modal-backdrop"><div className="modal" role="dialog" aria-label="删除停点确认">
      <p>删除 {selected.size} 个停点，不可撤销。</p>
      <button onClick={() => {setDeleting(false); void onDelete([...selected]);}}>确认删除</button>
      <button onClick={() => setDeleting(false)}>取消</button>
    </div></div>}
  </div>;
});
