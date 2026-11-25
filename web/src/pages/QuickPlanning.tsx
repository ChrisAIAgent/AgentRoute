import {FormEvent, useEffect, useRef, useState} from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import type {GeoPoint} from '../lib/map/geometry';
import './quick-planning.css';

export type QuickRegion = {id: number; points: GeoPoint[]};
type PreviewStop = GeoPoint & {id: number; name: string; load: number | null};
type Preview = {stops: PreviewStop[]; missing_coordinates: number; missing_load: number};

function nextRegionNumber(regions: QuickRegion[]) {
  let value = 1;
  while (regions.some(region => region.id === value)) value++;
  return value;
}

function closedRing(points: GeoPoint[]): [number, number][] {
  const open = [...points];
  while (open.length > 1 && open[0].lat === open[open.length - 1].lat && open[0].lng === open[open.length - 1].lng) open.pop();
  return [...open, open[0]].map(point => [point.lng, point.lat]);
}

export type PlanningHandoff = {regions: QuickRegion[]; date: string; trip: string; preview?: Preview};
export default function QuickPlanning({onDirty, onOpenPlanning}: {onDirty: (dirty: boolean) => void; onOpenPlanning: (draft?: PlanningHandoff) => void}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map>();
  const regionLayer = useRef<L.LayerGroup>();
  const stopLayer = useRef<L.LayerGroup>();
  const sketchLayer = useRef<L.LayerGroup>();
  const sketchLine = useRef<L.Polyline>();
  const regionsRef = useRef<QuickRegion[]>([]);
  const pendingRef = useRef(false);
  const [regions, setRegions] = useState<QuickRegion[]>([]);
  const [pending, setPending] = useState<GeoPoint[]>();
  const [number, setNumber] = useState('1');
  const [date, setDate] = useState(() => new Date().toLocaleDateString('en-CA'));
  const [trip, setTrip] = useState('');
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState<Preview>();
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState('');

  useEffect(() => {regionsRef.current = regions;}, [regions]);
  useEffect(() => {pendingRef.current = pending !== undefined;}, [pending]);
  useEffect(() => {onDirty(dirty);}, [dirty, onDirty]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {event.preventDefault(); event.returnValue = true;};
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  useEffect(() => {
    const el = container.current!;
    const leaflet = L.map(el, {zoomControl: true, wheelPxPerZoomLevel: 160, wheelDebounceTime: 100})
      .setView([45.5019, -73.5674], 11);
    map.current = leaflet;
    const env = (import.meta as ImportMeta & {env: Record<string, string>}).env;
    L.tileLayer(env.VITE_TILE_URL || 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: env.VITE_TILE_ATTRIBUTION || '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(leaflet);
    const stopPane = leaflet.createPane('quickStops');
    stopPane.style.zIndex = '450';
    stopPane.style.pointerEvents = 'none';
    regionLayer.current = L.layerGroup().addTo(leaflet);
    stopLayer.current = L.layerGroup().addTo(leaflet);
    sketchLayer.current = L.layerGroup().addTo(leaflet);

    let drawing = false;
    let panning = false;
    let panLast: {x: number; y: number} | null = null;
    let pointerId: number | null = null;
    let points: GeoPoint[] = [];
    let frame = 0;
    const geoAt = (event: PointerEvent) => {
      const rect = el.getBoundingClientRect();
      const value = leaflet.containerPointToLatLng([event.clientX - rect.left, event.clientY - rect.top]);
      return {lat: value.lat, lng: value.lng};
    };
    const screenPoint = (event: PointerEvent) => {
      const rect = el.getBoundingClientRect();
      return {x: event.clientX - rect.left, y: event.clientY - rect.top};
    };
    const paint = () => {
      frame = 0;
      sketchLine.current?.remove();
      if (points.length < 2) return;
      sketchLine.current = L.polyline(points.map(point => [point.lat, point.lng]), {
        color: '#236788', weight: 3, opacity: .9, interactive: false,
      }).addTo(sketchLayer.current!);
    };
    const clearSketch = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      sketchLine.current?.remove();
      sketchLine.current = undefined;
      sketchLayer.current?.clearLayers();
      points = [];
    };
    const release = () => {
      drawing = false;
      panning = false;
      leaflet.dragging.enable();
      el.classList.remove('is-drawing', 'is-panning');
      if (pointerId !== null && el.hasPointerCapture(pointerId)) el.releasePointerCapture(pointerId);
      pointerId = null;
    };
    const down = (event: PointerEvent) => {
      if (drawing || panning || (event.target as Element).closest('.leaflet-control')) return;
      if (event.button === 2) {
        event.preventDefault();
        panning = true;
        panLast = screenPoint(event);
        pointerId = event.pointerId;
        leaflet.dragging.disable();
        el.setPointerCapture(event.pointerId);
        el.classList.add('is-panning');
        return;
      }
      if (pendingRef.current || event.button !== 0) return;
      drawing = true;
      pointerId = event.pointerId;
      points = [geoAt(event)];
      leaflet.dragging.disable();
      el.setPointerCapture(event.pointerId);
      el.classList.add('is-drawing');
      paint();
    };
    const move = (event: PointerEvent) => {
      if (panning) {
        const current = screenPoint(event);
        if (panLast) leaflet.panBy([panLast.x - current.x, panLast.y - current.y], {animate: false});
        panLast = current;
        return;
      }
      if (!drawing) return;
      const previous = points[points.length - 1];
      const current = screenPoint(event);
      const last = leaflet.latLngToContainerPoint([previous.lat, previous.lng]);
      if (Math.hypot(current.x - last.x, current.y - last.y) < 3 || points.length >= 400) return;
      points.push(geoAt(event));
      if (!frame) frame = requestAnimationFrame(paint);
    };
    const finish = (event: PointerEvent) => {
      if (panning) {
        event.preventDefault();
        release();
        panLast = null;
        return;
      }
      if (!drawing) return;
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      release();
      const first = points[0];
      const last = points[points.length - 1];
      if (points.length > 3 && first && last && first.lat === last.lat && first.lng === last.lng) points.pop();
      sketchLine.current?.remove();
      sketchLine.current = undefined;
      if (points.length < 3) {
        clearSketch();
        return;
      }
      setPending([...points]);
      setNumber(String(nextRegionNumber(regionsRef.current)));
      setError('');
      points = [];
    };
    const cancel = () => {
      if (panning) {
        release();
        panLast = null;
        return;
      }
      if (!drawing) return;
      release();
      clearSketch();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      if (drawing || panning) cancel();
      else if (pendingRef.current) setPending(undefined);
    };
    const contextMenu = (event: MouseEvent) => event.preventDefault();
    el.addEventListener('pointerdown', down);
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', finish);
    el.addEventListener('pointercancel', cancel);
    el.addEventListener('contextmenu', contextMenu);
    window.addEventListener('keydown', escape);
    const resize = new ResizeObserver(() => leaflet.invalidateSize({pan: true}));
    resize.observe(el);
    return () => {
      resize.disconnect();
      window.removeEventListener('keydown', escape);
      el.removeEventListener('pointerdown', down);
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', finish);
      el.removeEventListener('pointercancel', cancel);
      el.removeEventListener('contextmenu', contextMenu);
      leaflet.remove();
    };
  }, []);

  useEffect(() => {
    const layer = regionLayer.current;
    if (!layer) return;
    layer.clearLayers();
    for (const region of regions) {
      L.polygon(region.points.map(point => [point.lat, point.lng]), {
        color: '#236788', weight: 2, fillColor: '#469CFC', fillOpacity: .12, interactive: false,
      }).bindTooltip(String(region.id), {permanent: true, direction: 'center', className: 'quick-region-tooltip'}).addTo(layer);
    }
  }, [regions]);

  useEffect(() => {
    const layer = stopLayer.current;
    if (!layer) return;
    layer.clearLayers();
    const stops = preview?.stops ?? [];
    for (const stop of stops) {
      L.circleMarker([stop.lat, stop.lng], {
        pane: 'quickStops', radius: 4, color: '#245966', weight: 1,
        fillColor: '#ffffff', fillOpacity: 1, interactive: false,
      }).addTo(layer);
    }
    if (stops.length) map.current?.fitBounds(L.latLngBounds(stops.map(stop => [stop.lat, stop.lng])), {padding: [24, 24], maxZoom: 15});
  }, [preview]);

  useEffect(() => {
    const layer = sketchLayer.current;
    if (!layer) return;
    layer.clearLayers();
    if (!pending) return;
    L.polygon(pending.map(point => [point.lat, point.lng]), {
      color: '#E8B600', weight: 3, fillColor: '#FFCA08', fillOpacity: .16, interactive: false,
    }).addTo(layer);
  }, [pending]);

  async function importStops(file: File) {
    setImportError('');
    setImporting(true);
    try {
      const body = new FormData();
      body.append('file', file);
      const response = await fetch('/api/lab/planning/preview-stops', {method: 'POST', body});
      const result = await response.json();
      if (!response.ok) throw new Error(result.message || '无法导入停点');
      setPreview(result);
    } catch (reason) {
      setImportError(reason instanceof Error ? reason.message : '无法导入停点');
    } finally {
      setImporting(false);
    }
  }

  function confirmPending(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pending) return;
    const id = Number(number);
    if (!Number.isSafeInteger(id) || id < 0) {
      setError('请输入非负整数编号。');
      return;
    }
    if (regions.some(region => region.id === id)) {
      setError(`编号 ${id} 已存在，请换一个。`);
      return;
    }
    const next = [...regions, {id, points: pending}];
    setRegions(next);
    setPending(undefined);
    setNumber(String(nextRegionNumber(next)));
    setError('');
    setDirty(true);
  }

  function removeRegion(id: number) {
    setRegions(current => current.filter(region => region.id !== id));
    setDirty(true);
  }

  function focusRegion(region: QuickRegion) {
    map.current?.fitBounds(L.latLngBounds(region.points.map(point => [point.lat, point.lng])), {padding: [24, 24], maxZoom: 15});
  }

  function download() {
    if (!regions.length) return;
    const payload = {
      schema_version: 1,
      source: 'quick_planning',
      ...(date && {date}),
      ...(trip.trim() && {trip: trip.trim()}),
      regions: regions.map(region => ({id: region.id, geometry: {type: 'Polygon', coordinates: [closedRing(region.points)]}})),
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = `quick-planning-${date || new Date().toLocaleDateString('en-CA')}.json`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <section className="quick-planning">
    <div className="quick-planning-toolbar">
      <div className="quick-planning-title">
        <h1>快速规划</h1>
        <p>只画大概形状和区域编号，精细对比规划交给 Agent。</p>
      </div>
      <label>日期 <input type="date" value={date} onChange={event => {setDate(event.target.value); setDirty(true);}}/></label>
      <label>车次 <input value={trip} placeholder="可选" onChange={event => {setTrip(event.target.value); setDirty(true);}}/></label>
      <label>停点展示 <input type="file" accept=".xlsx,.csv" disabled={importing} onChange={event => {
        const file = event.target.files?.[0];
        if (file) void importStops(file);
        event.target.value = '';
      }}/></label>
      <button onClick={() => onOpenPlanning({regions, date, trip, preview})}>交给精细规划</button>
      <button className="primary" disabled={!regions.length} onClick={download}>下载给 Agent</button>
    </div>
    {(importing || importError || preview) && <div className="quick-stop-status" role={importError ? 'alert' : 'status'}>
      {importing ? '正在解析停点…' : importError ? importError : `地图已显示 ${preview?.stops.length ?? 0} 站 · 无坐标 ${preview?.missing_coordinates ?? 0} 站 · 货量未知 ${preview?.missing_load ?? 0} 站`}
      {preview && !importing && <button onClick={() => setPreview(undefined)}>清空停点</button>}
    </div>}
    <div className="quick-planning-workspace">
      <div className="quick-map-wrapper">
        <div className="quick-planning-map" ref={container} aria-label="快速规划地图"/>
        {!pending && <div className="quick-map-hint">左键粗画，右键拖动地图；松开闭合后输入区域编号。</div>}
        {pending && <form className="quick-number-popover" onSubmit={confirmPending}>
          <label>区域编号 <input autoFocus type="number" min="0" step="1" value={number} onChange={event => {setNumber(event.target.value); setError('');}}/></label>
          <div className="actions">
            <button className="primary" type="submit">确认并继续</button>
            <button type="button" onClick={() => {setPending(undefined); setError('');}}>取消</button>
          </div>
          {error && <p role="alert">{error}</p>}
        </form>}
      </div>
      <aside className="quick-region-panel">
        <div className="quick-region-heading">
          <h2>已画区域</h2>
          <strong>{regions.length}</strong>
        </div>
        <p>编号只用于 Agent 识别区域，不锁定司机或订单。</p>
        <div className="actions">
          <button disabled={!regions.length} onClick={() => {setRegions(current => current.slice(0, -1)); setDirty(true);}}>撤销上一个</button>
          <button disabled={!regions.length} onClick={() => {
            if (!window.confirm('清空全部快速规划区域？')) return;
            setRegions([]);
            setNumber('1');
            setDirty(true);
          }}>清空</button>
        </div>
        {regions.length === 0 ? <div className="quick-empty">还没有区域。在地图上按住鼠标开始画第一个。</div> : <ul>
          {regions.map(region => <li key={region.id}>
            <button className="quick-region-link" onClick={() => focusRegion(region)}>区域 {region.id}</button>
            <span>{region.points.length} 点</span>
            <button onClick={() => removeRegion(region.id)}>删除</button>
          </li>)}
        </ul>}
      </aside>
    </div>
  </section>;
}
