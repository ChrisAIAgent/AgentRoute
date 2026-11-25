import {useCallback, useEffect, useRef, useState} from 'react';
import {api} from '../api';
import {MapAdapter} from '../lib/map';
import {inside, type GeoPoint} from '../lib/map/geometry';
import './planning.css';
import type {PlanningHandoff} from './QuickPlanning';
import PlanningIntake from '../components/PlanningIntake';

type Region = {id: number; plate: string; driver: string; departure: string; stops: string; load: string; points: GeoPoint[]};
type LibraryDriver = {name: string; plate: string};
type PlanningDocumentSummary = {
  id: number; name: string; plan_date: string | null; trip: string; version: number;
  status: 'draft' | 'confirmed'; updated_by: string; updated_at: string;
};
type PlanningDocument = PlanningDocumentSummary & {
  project_id: number | null; created_by: string; created_at: string;
  regions: {
    route_no: number; driver_name: string; plate: string; departure: string;
    estimated_stop_count: number; estimated_load: number;
    geometry: {type: 'Polygon'; coordinates: [number, number][][]};
  }[];
};
type Preview = {
  stops: (GeoPoint & {id: number; name: string; load: number | null})[];
  missing_coordinates: number;
  missing_load: number;
};
type QuickComparisonRegion = {id: number; points: GeoPoint[]};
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

function centroidDistanceKm(a: GeoPoint[], b: GeoPoint[]) {
  if (!a.length || !b.length) return 0;
  const center = (points: GeoPoint[]) => ({
    lat: points.reduce((sum, point) => sum + point.lat, 0) / points.length,
    lng: points.reduce((sum, point) => sum + point.lng, 0) / points.length,
  });
  const first = center(a), second = center(b);
  const lat = (first.lat + second.lat) / 2 * Math.PI / 180;
  return Math.hypot((first.lng - second.lng) * 111.32 * Math.cos(lat), (first.lat - second.lat) * 111.32);
}

function valid(region: Region) {
  const {points, driver, stops, load} = region;
  return points.length >= 3 && driver.trim() && stops !== '' && load !== ''
    && Number.isSafeInteger(Number(stops)) && Number(stops) >= 0
    && Number.isFinite(Number(load)) && Number(load) >= 0;
}

function toApiRegions(regions: Region[]) {
  return regions.map(region => ({
    route_no: region.id,
    driver_name: region.driver.trim(),
    plate: region.plate.trim(),
    departure: region.departure,
    estimated_stop_count: Number(region.stops),
    estimated_load: Number(region.load),
    geometry: {
      type: 'Polygon' as const,
      coordinates: [[...region.points, region.points[0]].map(point => [point.lng, point.lat])],
    },
  }));
}

export default function Planning({onDirty,handoff}: {handoff?: PlanningHandoff; onDirty: (dirty: boolean) => void}) {
  const canvas = useRef<HTMLDivElement>(null);
  const map = useRef<MapAdapter>();
  const active = useRef<number>();
  const [regions, setRegions] = useState<Region[]>(() => (handoff?.regions ?? []).map(r => ({...r,driver:'',plate:'',departure:'',load:'',stops:''})));
  const [editing, setEditing] = useState<number>();
  const [drawingTool, setDrawingTool] = useState<'polygon' | 'rectangle' | 'ellipse'>('polygon');
  const [date, setDate] = useState(handoff?.date ?? '');
  const [trip, setTrip] = useState(handoff?.trip ?? '');
  const [documentName, setDocumentName] = useState('未命名规划');
  const [documents, setDocuments] = useState<PlanningDocumentSummary[]>([]);
  const [documentId, setDocumentId] = useState<number>();
  const [documentVersion, setDocumentVersion] = useState(0);
  const [documentStatus, setDocumentStatus] = useState<'draft' | 'confirmed'>('draft');
  const [updatedBy, setUpdatedBy] = useState('human');
  const [updatedAt, setUpdatedAt] = useState('');
  const [remoteVersion, setRemoteVersion] = useState<number>();
  const documentIdRef = useRef<number>();
  const [dirty, setDirty] = useState(Boolean(handoff));
  const dirtyRef = useRef(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [attempted, setAttempted] = useState(false);
  const [preview, setPreview] = useState<Preview | undefined>(handoff?.preview);
  const [comparison, setComparison] = useState<QuickComparisonRegion[]>(handoff?.regions ?? []);
  const [comparisonError, setComparisonError] = useState('');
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

  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);

  useEffect(() => {
    documentIdRef.current = documentId;
  }, [documentId]);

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

  async function importComparison(file: File) {
    setComparisonError('');
    try {
      const result = JSON.parse(await file.text());
      if (result.schema_version !== 1 || result.source !== 'quick_planning' || !Array.isArray(result.regions)) {
        throw new Error('请选择快速规划导出的 JSON 文件');
      }
      const next = result.regions.map((region: {id: number; geometry: {coordinates: [number, number][][]}}) => ({
        id: Number(region.id),
        points: region.geometry.coordinates[0].slice(0, -1).map(([lng, lat]) => ({lng, lat})),
      })).filter((region: QuickComparisonRegion) => Number.isSafeInteger(region.id) && region.points.length >= 3);
      if (!next.length) throw new Error('快速草稿没有可用区域');
      setComparison(next);
    } catch (error) {
      setComparisonError(error instanceof Error ? error.message : '无法读取快速草稿');
    }
  }

  useEffect(() => {
    const adapter = new MapAdapter(() => {}, {}, undefined, {
      onDrawingEnd: () => select(),
      onPolygon: points => {
        setRegions(current => current.map(region => region.id === active.current ? {...region, points: [...points]} : region));
        setDirty(true);
      },
    });
    map.current = adapter;
    adapter.mount(canvas.current!, {lat: 45.5019, lng: -73.5674}, 11);
    return () => { adapter.destroy(); };
  }, []);

  useEffect(() => { map.current?.setDrawingTool(drawingTool); }, [drawingTool]);

  useEffect(() => {
    map.current?.showRegions(regions.map(region => ({
      points: region.points, editing: region.id === editing,
      number: region.id, label: region.driver.trim() || region.plate.trim() || '待填司机',
    })));
  }, [regions, editing]);

  useEffect(() => {
    map.current?.showComparisonRegions(comparison.map(region => ({number: region.id, points: region.points})));
  }, [comparison]);

  useEffect(() => {
    onDirty(dirty);
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {event.preventDefault(); event.returnValue = true;};
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, onDirty]);

  const applyDocument = useCallback((document: PlanningDocument) => {
    setDocumentId(document.id);
    setDocumentVersion(document.version);
    setDocumentStatus(document.status);
    setDocumentName(document.name);
    setDate(document.plan_date ?? '');
    setTrip(document.trip);
    setUpdatedBy(document.updated_by);
    setUpdatedAt(document.updated_at);
    setRegions(document.regions.map((region, index) => ({
      id: region.route_no || index + 1,
      plate: region.plate,
      driver: region.driver_name,
      departure: region.departure,
      stops: String(region.estimated_stop_count),
      load: String(region.estimated_load),
      points: region.geometry.coordinates[0].slice(0, -1).map(([lng, lat]) => ({lng, lat})),
    })));
    setDirty(false);
    setRemoteVersion(undefined);
    setSaveError('');
  }, []);

  const refreshDocuments = useCallback(async () => {
    const result = await api<{items: PlanningDocumentSummary[]}>('/planning/documents');
    setDocuments(result.items);
    return result;
  }, []);

  const openDocument = useCallback(async (id: number) => {
    const document = await api<PlanningDocument>(`/planning/documents/${id}`);
    applyDocument(document);
  }, [applyDocument]);

  useEffect(() => {
    void refreshDocuments().then(result => {
      if (!handoff && result.items.length) void openDocument(result.items[0].id);
    });
  }, [refreshDocuments, openDocument]);

  useEffect(() => {
    const source = new EventSource('/api/planning/events');
    source.onmessage = () => {
      void refreshDocuments().then(result => {
        if (!handoff && !dirtyRef.current && documentIdRef.current === undefined && result.items.length) {
          void openDocument(result.items[0].id);
        } else if (documentIdRef.current !== undefined && !result.items.some(item => item.id === documentIdRef.current)) {
          setDocumentId(undefined);
          setRegions([]);
          setDirty(false);
        }
      });
    };
    return () => source.close();
  }, [refreshDocuments, openDocument]);

  useEffect(() => {
    if (documentId === undefined) return;
    const source = new EventSource(`/api/planning/documents/${documentId}/events`);
    source.onmessage = event => {
      try {
        const payload = JSON.parse(event.data) as {version: number};
        if (payload.version === 0) {
          if (documentIdRef.current === documentId) {
            setDocumentId(undefined);
            setRegions([]);
            setDirty(false);
          }
          return;
        }
        if (payload.version === documentVersion) return;
        if (dirtyRef.current) {
          setRemoteVersion(payload.version);
        } else {
          void openDocument(documentId);
        }
      } catch {
        setRemoteVersion(undefined);
      }
    };
    return () => source.close();
  }, [documentId, documentVersion, openDocument]);

  function select(region?: Region) {
    active.current = region?.id;
    setEditing(region?.id);
    if (region) map.current?.editPolygon(region.points);
    else {
      map.current?.setDrawing(false);
      map.current?.clearShape();
    }
  }

  function addRegion() {
    const id = Math.max(0, ...regions.map(region => region.id)) + 1;
    const region = {id, plate: '', driver: '', departure: '', stops: '', load: '', points: []};
    setRegions(current => [...current, region]);
    setDirty(true);
    select(region);
  }

  function update(id: number, field: 'plate' | 'driver' | 'departure' | 'stops' | 'load', value: string) {
    setRegions(current => current.map(region => region.id === id ? {...region, [field]: value} : region));
    setDirty(true);
  }

  async function createDocument() {
    setSaving(true);
    setSaveError('');
    try {
      const document = await api<PlanningDocument>('/planning/documents', 'POST', {
        name: documentName.trim() || '未命名规划',
        plan_date: date || null,
        trip,
        regions: toApiRegions(regions),
      });
      applyDocument(document);
      await refreshDocuments();
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : '无法新建规划');
    } finally {
      setSaving(false);
    }
  }

  async function saveDocument() {
    if (documentId === undefined) {
      await createDocument();
      return;
    }
    setSaving(true);
    setSaveError('');
    try {
      const document = await api<PlanningDocument>(`/planning/documents/${documentId}`, 'PATCH', {
        name: documentName.trim() || '未命名规划',
        plan_date: date || null,
        trip,
        regions: toApiRegions(regions),
        actor: 'human',
      }, documentVersion);
      applyDocument(document);
      await refreshDocuments();
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : '无法保存规划');
    } finally {
      setSaving(false);
    }
  }

  async function confirmDocument() {
    if (documentId === undefined) return;
    setSaving(true);
    setSaveError('');
    try {
      const document = await api<PlanningDocument>(`/planning/documents/${documentId}/confirm`, 'POST', undefined, documentVersion);
      applyDocument(document);
      await refreshDocuments();
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : '无法确认规划');
    } finally {
      setSaving(false);
    }
  }

  async function deleteDocument() {
    if (documentId === undefined) return;
    const name = documentName.trim() || `文档 ${documentId}`;
    if (!window.confirm(`删除规划文档“${name}”？此操作不可撤销。`)) return;
    setSaving(true);
    setSaveError('');
    try {
      await api(`/planning/documents/${documentId}`, 'DELETE', undefined, documentVersion);
      const result = await refreshDocuments();
      if (result.items.length) {
        await openDocument(result.items[0].id);
      } else {
        setDocumentId(undefined);
        setDocumentVersion(0);
        setDocumentStatus('draft');
        setDocumentName('未命名规划');
        setDate('');
        setTrip('');
        setUpdatedBy('human');
        setUpdatedAt('');
        setRegions([]);
        setDirty(false);
        setRemoteVersion(undefined);
        map.current?.setDrawing(false);
        map.current?.clearShape();
      }
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : '无法删除规划');
    } finally {
      setSaving(false);
    }
  }

  const totals = new Map<string, {stops: number; load: number}>();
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
  for (const region of regions) {
    const driver = region.driver.trim();
    const stops = Number(region.stops);
    const load = Number(region.load);
    const hasStops = region.stops !== '' && Number.isSafeInteger(stops) && stops >= 0;
    const hasLoad = region.load !== '' && Number.isFinite(load) && load >= 0;
    if (!driver || (!hasStops && !hasLoad)) continue;
    const total = totals.get(driver) ?? {stops: 0, load: 0};
    totals.set(driver, {stops: total.stops + (hasStops ? stops : 0), load: total.load + (hasLoad ? load : 0)});
  }
  const totalLoad = [...totals.values()].reduce((sum, driver) => sum + driver.load, 0);
  const mismatchedRegions = comparison.filter(quick => {
    const fine = regions.find(region => region.id === quick.id);
    return fine && centroidDistanceKm(fine.points, quick.points) > 2;
  }).map(quick => quick.id);
  const regionActions = <div className="actions">
    <button onClick={addRegion}>画新区域</button>
    {editing !== undefined && <button onClick={() => select()}>结束编辑</button>}
  </div>;

  function download() {
    setAttempted(true);
    if (!regions.length || !regions.every(valid)) return;
    const payload = {
      schema_version: 1,
      status: dirty ? 'draft' : documentStatus,
      ...(!dirty && documentId !== undefined && {document_id: documentId, document_version: documentVersion}),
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
      <h1>区域规划 <small>Agent 协同</small></h1>
      <button className="primary" disabled={saving || !regions.every(valid)} onClick={saveDocument}>
        {saving ? '保存中…' : documentId === undefined ? '新建并保存' : '保存'}
      </button>
      <button disabled={documentId === undefined || saving || dirty || documentStatus === 'confirmed'} onClick={confirmDocument}>
        确认分区
      </button>
      <button className="primary" disabled={!regions.length} onClick={download}>导出给 Agent</button>
      <button aria-expanded={libraryOpen} onClick={() => setLibraryOpen(open => !open)}>司机库（{drivers.length}）</button>
      <label className="lab-comparison-upload">快速草稿对照 <input type="file" accept=".json" onChange={event => {
        const file = event.target.files?.[0];
        if (file) void importComparison(file);
        event.target.value = '';
      }}/></label>
      {comparison.length > 0 && <button onClick={() => setComparison([])}>清除对照</button>}
    </div>
    <PlanningIntake rough={comparison} stops={preview?.stops} onDraft={draft => {
      if (dirty && !handoff && !window.confirm("用新草案替换当前未保存的修改？")) return false;
      select(); setDocumentId(undefined); setDocumentVersion(0); setDocumentStatus('draft');
      setDocumentName('分区审核草案'); map.current?.fitPoints(draft.flatMap(r=>r.points)); setRegions(draft); setDirty(true); setSaveError('');
    }}/>
    <div className="lab-document-bar">
      <label>规划文档
        <select value={documentId ?? ''} onChange={event => {
          const id = Number(event.target.value);
          if (id) void openDocument(id);
        }}>
          <option value="">选择规划文档</option>
          {documents.map(document => <option key={document.id} value={document.id}>
            {document.name}{document.plan_date ? ` · ${document.plan_date}` : ''}
          </option>)}
        </select>
      </label>
      <button onClick={createDocument} disabled={saving}>新建规划</button>
      <button className="danger" disabled={documentId === undefined || saving} onClick={() => void deleteDocument()}>删除文档</button>
      <label>规划名称 <input value={documentName} onChange={event => {setDocumentName(event.target.value); setDirty(true);}}/></label>
      <label>日期 <input type="date" value={date} onChange={event => {setDate(event.target.value); setDirty(true);}}/></label>
      <label>车次 <input value={trip} onChange={event => {setTrip(event.target.value); setDirty(true);}}/></label>
      <label>预导入停点 <input type="file" accept=".xlsx,.csv" disabled={importing} onChange={event => {
        const file = event.target.files?.[0];
        if (file) void importStops(file);
        event.target.value = '';
      }}/></label>
    </div>
    <div className="lab-agent-status">
      <strong>Agent 协同接口</strong>
      <span>文档 ID：{documentId ?? '尚未保存'}</span>
      <span>版本：{documentVersion}</span>
      <span>状态：{dirty ? '有未保存修改' : documentStatus === 'confirmed' ? '已确认' : '草稿'}</span>
      <span>最后修改：{updatedBy} {updatedAt}</span>
      {documentId !== undefined && <code>GET /api/planning/documents/{documentId}</code>}
    </div>
    {comparisonError && <div className="lab-save-error" role="alert">{comparisonError}</div>}
    {comparison.length > 0 && <div className="lab-comparison-status" role="status">
      <strong>快速草稿对照</strong>
      <span>红色虚线为快速草稿，蓝色填充为当前精细规划区。</span>
      {mismatchedRegions.length > 0 && <span>位置差异区域：{mismatchedRegions.join('、')}；已保留精细区。</span>}
    </div>}
    {remoteVersion !== undefined && <div className="lab-save-error" role="alert">
      规划文档已在其他窗口更新到版本 {remoteVersion}。
      <button onClick={() => documentId !== undefined && void openDocument(documentId)}>加载最新版本</button>
    </div>}
    {saveError && <div className="lab-save-error" role="alert">{saveError}</div>}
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
            <button disabled={editing === undefined} onClick={() => {
              map.current?.clearShape();
              setRegions(current => current.map(region => region.id === editing ? {...region, points: []} : region));
              setDirty(true);
            }}>Clear</button>
          </div>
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
      <aside className="lab-planning-sidebar">
        {regionActions}
        {editing !== undefined && <p>单击添加顶点，回到起点闭合。闭合后可拖动顶点或整个区域。</p>}
        {regions.map(region => <fieldset key={region.id}>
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
            <button disabled={editing === region.id} onClick={() => select(region)}>编辑区域</button>
            <button onClick={() => {
              if (editing === region.id) select();
              setRegions(current => current.filter(item => item.id !== region.id));
              setDirty(true);
            }}>删除区域</button>
          </div>
          {attempted && !valid(region) && <p role="alert">请闭合区域，填写司机名、非负整数停点数和非负货量。</p>}
        </fieldset>)}
        {regions.length > 0 && regionActions}
        {totals.size > 0 && <section>
          <h2>司机汇总 <small>手填预估</small></h2>
          <table><thead><tr><th>司机</th><th>停点数</th><th>货量</th></tr></thead>
            <tbody>{[...totals].map(([driver, total]) => <tr key={driver}>
              <td>{driver}</td><td>{total.stops}</td><td>{total.load.toLocaleString('zh-CN', {maximumFractionDigits: 12})}</td>
            </tr>)}</tbody>
          </table>
        </section>}
      </aside>
    </div>
  </section>;
}
