import {useEffect, useRef, useState} from 'react';
import {MapAdapter} from '../lib/map';
import {inside, type GeoPoint} from '../lib/map/geometry';
import './planning.css';
import type {PlanningHandoff} from './QuickPlanning';

type Region = {id: number; plate: string; driver: string; departure: string; stops: string; load: string; points: GeoPoint[]};
type LibraryDriver = {name: string; plate: string};
type Preview = {
  stops: (GeoPoint & {id: number; name: string; load: number | null})[];
  missing_coordinates: number;
  missing_load: number;
};
const DRIVER_LIBRARY_KEY = 'chrisdispatch.planning.drivers';

function readDriverLibrary(): LibraryDriver[] {
  try {
    const value = JSON.parse(localStorage.getItem(DRIVER_LIBRARY_KEY) ?? '[]');
    return Array.isArray(value)
      ? value.filter(row => typeof row?.name === 'string' && typeof row.plate === 'string')
      : [];
  } catch {
    return [];
  }
}

function valid(region: Region) {
  const {points, driver, stops, load} = region;
  return points.length >= 3 && driver.trim() && stops !== '' && load !== ''
    && Number.isSafeInteger(Number(stops)) && Number(stops) >= 0
    && Number.isFinite(Number(load)) && Number(load) >= 0;
}

export default function Planning({onDirty,handoff}: {handoff?: PlanningHandoff; onDirty: (dirty: boolean) => void}) {
  const canvas = useRef<HTMLDivElement>(null);
  const map = useRef<MapAdapter>();
  const active = useRef<number>();
  const nextRegionId = useRef(Math.max(0, ...(handoff?.regions ?? []).map(region => region.id)) + 1);
  const [regions, setRegions] = useState<Region[]>(() => (handoff?.regions ?? []).map(r => ({...r,driver:'',plate:'',departure:'',load:'',stops:''})));
  const [editing, setEditing] = useState<number>();
  const [formRegion, setFormRegion] = useState<number>();
  const [drawingTool, setDrawingTool] = useState<'polygon' | 'rectangle' | 'ellipse'>('polygon');
  const [date, setDate] = useState(handoff?.date ?? '');
  const [trip, setTrip] = useState(handoff?.trip ?? '');
  const [documentName, setDocumentName] = useState('未命名规划');
  const [dirty, setDirty] = useState(Boolean(handoff));
  const [attempted, setAttempted] = useState(false);
  const [preview, setPreview] = useState<Preview | undefined>(handoff?.preview);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState('');
  const [drivers, setDrivers] = useState(readDriverLibrary);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [driverImporting, setDriverImporting] = useState(false);
  const [libraryError, setLibraryError] = useState('');
  const request = useRef<AbortController>();
  const driverRequest = useRef<AbortController>();

  useEffect(() => () => {
    request.current?.abort();
    driverRequest.current?.abort();
  }, []);

  function saveLibrary(next: LibraryDriver[]) {
    localStorage.setItem(DRIVER_LIBRARY_KEY, JSON.stringify(next));
    setDrivers(next);
    setLibraryError('');
  }

  async function importDrivers(file: File) {
    const controller = new AbortController();
    driverRequest.current = controller;
    setLibraryError('');
    setDriverImporting(true);
    try {
      const body = new FormData();
      body.append('file', file);
      const response = await fetch('/api/lab/planning/preview-drivers', {method: 'POST', body, signal: controller.signal});
      const result = await response.json();
      if (!response.ok) throw new Error(result.message || '无法导入司机库');
      if (controller.signal.aborted) return;
      const merged = new Map<string, LibraryDriver>();
      for (const row of [...drivers, ...result.drivers as LibraryDriver[]]) {
        merged.set(JSON.stringify([row.name.toLowerCase(), row.plate.toLowerCase()]), row);
      }
      saveLibrary([...merged.values()]);
    } catch (error) {
      if (!controller.signal.aborted) setLibraryError(error instanceof Error ? error.message : '无法导入司机库');
    } finally {
      if (!controller.signal.aborted) setDriverImporting(false);
    }
  }

  useEffect(() => {
    const stops = preview?.stops ?? [];
    map.current?.setStops(stops.map(stop => ({
      ...stop, label: '·', color: '#607d8b',
      name: `${stop.name || `第 ${stop.id} 行`} · 货量 ${stop.load ?? '未知'}`,
    })), () => { if (stops.length) map.current?.fitPoints(stops); });
  }, [preview]);

  async function importStops(file: File) {
    const controller = new AbortController();
    request.current = controller;
    setImportError('');
    setImporting(true);
    try {
      const body = new FormData();
      body.append('file', file);
      const response = await fetch('/api/lab/planning/preview-stops', {method: 'POST', body, signal: controller.signal});
      const result = await response.json();
      if (!response.ok) throw new Error(result.message || '无法预览停点');
      if (!controller.signal.aborted) setPreview(result);
    } catch (error) {
      if (!controller.signal.aborted) setImportError(error instanceof Error ? error.message : '无法预览停点');
    } finally {
      if (!controller.signal.aborted) setImporting(false);
    }
  }

  useEffect(() => {
    const adapter = new MapAdapter(() => {}, {}, undefined, {
      onDrawingEnd: () => select(),
      onPolygon: points => {
        const id = active.current;
        if (id === undefined) {
          const newId = nextRegionId.current++;
          active.current = newId;
          setRegions(current => [...current, {id: newId, plate: '', driver: '', departure: '', stops: '', load: '', points: [...points]}]);
          setFormRegion(newId);
          setEditing(newId);
        } else {
          setRegions(current => current.map(region => region.id === id ? {...region, points: [...points]} : region));
        }
        setDirty(true);
      },
    });
    map.current = adapter;
    adapter.mount(canvas.current!, {lat: 45.5019, lng: -73.5674}, 11);
    adapter.setDrawing(true);
    return () => { adapter.destroy(); };
  }, []);

  useEffect(() => { map.current?.setDrawingTool(drawingTool); }, [drawingTool]);

  useEffect(() => {
    map.current?.showRegions(regions.map(region => ({
      points: region.points, editing: region.id === editing,
      number: region.id, label: region.driver.trim() || region.plate.trim() || '待填司机',
    })), number => {
      const region = regions.find(item => item.id === number);
      if (region) select(region);
    });
  }, [regions, editing]);

  useEffect(() => {
    onDirty(dirty);
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {event.preventDefault(); event.returnValue = true;};
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, onDirty]);

  function select(region?: Region) {
    active.current = region?.id;
    setEditing(region?.id);
    if (region) { setFormRegion(region.id); map.current?.editPolygon(region.points); }
    else {
      setFormRegion(undefined);
      map.current?.clearShape();
      map.current?.setDrawing(true);
    }
  }

  function update(id: number, field: 'plate' | 'driver' | 'departure' | 'stops' | 'load', value: string) {
    setRegions(current => current.map(region => region.id === id ? {...region, [field]: value} : region));
    setDirty(true);
  }

  const estimates = new Map<number, {stops: number; load: number}>();
  let overlap = 0;
  for (const stop of preview?.stops ?? []) {
    const matching = regions.filter(region => region.points.length >= 3 && inside(stop, region.points));
    if (matching.length > 1) overlap++;
    for (const region of matching) {
      const estimate = estimates.get(region.id) ?? {stops: 0, load: 0};
      estimates.set(region.id, {stops: estimate.stops + 1, load: estimate.load + (stop.load ?? 0)});
    }
  }
  const totalLoad = regions.reduce((sum, region) => {
    const load = Number(region.load);
    return sum + (region.driver.trim() && region.load !== '' && Number.isFinite(load) && load >= 0 ? load : 0);
  }, 0);

  function download() {
    setAttempted(true);
    if (!regions.length || !regions.every(valid)) return;
    const payload = {
      schema_version: 1,
      status: 'draft',
      name: documentName.trim() || '未命名规划',
      ...(date && {date}),
      ...(trip.trim() && {trip: trip.trim()}),
      regions: regions.map(({id, plate, driver, departure, stops, load, points}) => ({
        id, plate: plate.trim(), driver_name: driver.trim(),
        ...(departure && {estimated_departure_time: departure}),
        estimated_stop_count: Number(stops), estimated_load: Number(load),
        geometry: {type: 'Polygon', coordinates: [[...points, points[0]].map(({lng, lat}) => [lng, lat])]},
      })),
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = date ? `dispatch-planning-${date}.json` : 'dispatch-planning.json';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    setDirty(false);
  }

  return <section className="lab-planning">
    <div className="lab-planning-toolbar">
      <h1>区域规划</h1>
      <button className="primary" disabled={!regions.length} onClick={download}>导出规划文档</button>
      <button aria-expanded={libraryOpen} onClick={() => setLibraryOpen(open => !open)}>司机库（{drivers.length}）</button>
    </div>
    <div className="lab-document-bar">
      <label>规划名称 <input value={documentName} onChange={event => {setDocumentName(event.target.value); setDirty(true);}}/></label>
      <label>日期 <input type="date" value={date} onChange={event => {setDate(event.target.value); setDirty(true);}}/></label>
      <label>车次 <input value={trip} onChange={event => {setTrip(event.target.value); setDirty(true);}}/></label>
      <label>预导入停点 <input type="file" accept=".xlsx,.csv" disabled={importing} onChange={event => {
        const file = event.target.files?.[0];
        if (file) void importStops(file);
        event.target.value = '';
      }}/></label>
    </div>
    {dirty && <p role="status">规划尚未导出</p>}
    {libraryOpen && <section className="lab-driver-library">
      <label>导入司机表 <input type="file" accept=".xlsx,.csv" disabled={driverImporting} onChange={event => {
        const file = event.target.files?.[0];
        if (file) void importDrivers(file);
        event.target.value = '';
      }}/></label>
      <p>表头使用「司机名」和「车牌号」。导入会合并到本浏览器的司机库。</p>
      {driverImporting && <p role="status">正在导入司机…</p>}
      {libraryError && <p role="alert">{libraryError}</p>}
      {drivers.length > 0 && <table>
        <thead><tr><th>司机名</th><th>车牌号</th><th>操作</th></tr></thead>
        <tbody>{drivers.map((driver, index) => <tr key={JSON.stringify([driver.name, driver.plate])}>
          <td>{driver.name}</td><td>{driver.plate || '—'}</td>
          <td><button disabled={driverImporting} onClick={() => {
            try { saveLibrary(drivers.filter((_, i) => i !== index)); }
            catch { setLibraryError('无法更新本地司机库'); }
          }}>移除</button></td>
        </tr>)}</tbody>
      </table>}
    </section>}
    {importing && <p role="status">正在解析停点表…</p>}
    {importError && <p role="alert">{importError}</p>}
    {preview && <p role="status">
      地图预览 {preview.stops.length} 站 · 无有效坐标 {preview.missing_coordinates} 站 · 地图上货量未知 {preview.missing_load} 站
      {overlap > 0 && ` · 重叠区 ${overlap} 站，分别计入各区测算`}
      {' '}<button disabled={importing} onClick={() => setPreview(undefined)}>清空预览</button>
    </p>}
    <div className="lab-planning-workspace">
      <div className="lab-planning-map-column">
        <div className="lab-map-wrapper">
          <div className="lab-planning-map" ref={canvas} aria-label="区域规划地图"/>
          <div className="lab-drawing-tools" role="group" aria-label="画区域工具">
            {([['polygon', '多边形'], ['ellipse', '圆形'], ['rectangle', '方框']] as const).map(([tool, label]) =>
              <button key={tool} aria-pressed={drawingTool === tool} onClick={() => {
                setDrawingTool(tool);
                if (editing !== undefined) map.current?.setDrawing(true);
              }}>{label}</button>
            )}
            <button onClick={() => {
              map.current?.clearShape();
              setRegions(current => current.map(region => region.id === editing ? {...region, points: []} : region));
              setDirty(true);
            }}>清除当前绘制</button>
          </div>
          {formRegion !== undefined && <aside className="lab-planning-editor" aria-label="区域信息">
        {regions.filter(region => region.id === formRegion).map(region => <fieldset key={region.id}>
          <legend>区域 {region.id}</legend>
          {drivers.length > 0 && <label>从库选择 <select
            value={drivers.findIndex(driver => driver.name === region.driver && driver.plate === region.plate)}
            onChange={event => {
              const choice = drivers[Number(event.target.value)];
              if (!choice) return;
              setRegions(current => current.map(item => item.id === region.id
                ? {...item, driver: choice.name, plate: choice.plate} : item));
              setDirty(true);
            }}>
            <option value={-1} disabled>选择司机及车牌</option>
            {drivers.map((driver, index) => <option key={index} value={index}>{driver.name}{driver.plate && ` · ${driver.plate}`}</option>)}
          </select></label>}
          {preview && region.points.length >= 3 && <p>预览命中 {estimates.get(region.id)?.stops ?? 0} 站 · 已知货量 {estimates.get(region.id)?.load ?? 0}</p>}
          <label>司机名 <input value={region.driver} onChange={event => update(region.id, 'driver', event.target.value)}/></label>
          <label>车牌号 <input value={region.plate} onChange={event => update(region.id, 'plate', event.target.value)}/></label>
          <label>预计出发 <input type="time" value={region.departure} onChange={event => update(region.id, 'departure', event.target.value)}/></label>
          <label>预计停点数 <input type="number" min="0" step="1" value={region.stops} onChange={event => update(region.id, 'stops', event.target.value)}/></label>
          <label>预计货量 <input type="number" min="0" step="any" value={region.load} onChange={event => update(region.id, 'load', event.target.value)}/></label>
          <div className="actions">
            <button className="primary" onClick={() => select()}>完成</button>
            <button onClick={() => {
              if (formRegion === region.id) select();
              const remaining = regions.filter(item => item.id !== region.id)
                .map((item, index) => ({...item, id: index + 1}));
              setRegions(remaining);
              nextRegionId.current = remaining.length + 1;
              setDirty(true);
            }}>删除区域</button>
          </div>
          {attempted && !valid(region) && <p role="alert">请闭合区域，填写司机名、非负整数停点数和非负货量。</p>}
        </fieldset>)}
      </aside>}
        </div>
        {regions.length > 0 && <section className="lab-region-summary" aria-labelledby="region-summary-heading">
          <div className="lab-region-summary-header">
            <h2 id="region-summary-heading">区域分配汇总 <small>{[date, trip.trim()].filter(Boolean).join(' · ')}</small></h2>
            <strong>参考总货量 {totalLoad.toLocaleString('zh-CN', {maximumFractionDigits: 12})}</strong>
          </div>
          <table>
            <thead><tr><th>区域</th><th>预计出发</th><th>司机</th><th>车牌号</th><th>预计停点</th><th>参考货量</th>
              {preview && <><th>命中停点</th><th>命中已知货量</th><th>与参考货量差额</th></>}</tr></thead>
            <tbody>{regions.map(region => <tr key={region.id}>
              <th scope="row"><button type="button" onClick={()=>{select(region);map.current?.fitPoints(region.points);}}>{region.id}</button></th><td>{region.departure || '—'}</td>
              <td>{region.driver.trim() || '—'}</td><td>{region.plate.trim() || '—'}</td>
              <td>{region.stops || '—'}</td><td>{region.load || '—'}</td>
              {preview && <>
                <td>{region.points.length >= 3 ? estimates.get(region.id)?.stops ?? 0 : '—'}</td>
                <td>{region.points.length >= 3 ? estimates.get(region.id)?.load ?? 0 : '—'}</td><td>{region.load && region.points.length >= 3 ? (estimates.get(region.id)?.load ?? 0) - Number(region.load) : '—'}</td>
              </>}
            </tr>)}</tbody>
          </table>
        </section>}
      </div>
    </div>
  </section>;
}
