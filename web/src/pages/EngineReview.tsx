import {useEffect, useRef, useState} from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import {api, ApiError} from '../api';
import {hhmm} from '../lib/time';
import './engine-review.css';

type Point = [number | null, number | null];
type Stop = {
  id: number; position: number; address: string; lat: number | null; lng: number | null;
  open: number | null; close: number | null; start: number | null; finish: number | null; wait: number;
};
type RouteView = {stops: Stop[]; start: Point; end: Point; departure: number; return_at: number};
type Route = {
  driver_id: number; driver: string; engine: {name: string; version: string} | null;
  engine_route: RouteView | null; exported: RouteView;
};
const labels = {exact: '原样可用', minor: '微调可用', rebuild: '需要重排'} as const;
type Entry = {driver_id: number; rating: keyof typeof labels | null; notes: string};
type Review = {
  project_name: string; plan_date: string; version_no: number; routes: Route[];
  submitted_at: string | null; submission: Entry[] | null;
};

function isPoint(point: Point): point is [number, number] {
  return point[0] != null && point[1] != null;
}

function RouteMap({route, roadUrl, focus}: {route: RouteView; roadUrl: string; focus?: {id: number}}) {
  const host = useRef<HTMLDivElement>(null);
  const mapView = useRef<{map: L.Map; markers: Map<number, L.Marker>; fit: () => void}>();
  const [onRoad, setOnRoad] = useState(false);
  useEffect(() => {
    if (!host.current) return;
    const map = L.map(host.current, {scrollWheelZoom: true});
    const markers = new Map<number, L.Marker>();
    setOnRoad(false);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).addTo(map);
    const points: Point[] = [route.start, ...route.stops.map(s => [s.lat, s.lng] as Point), route.end];
    const line = L.layerGroup().addTo(map);
    // Break the line at missing coordinates rather than drawing a fictitious connection.
    points.slice(1).forEach((point, index) => {
      const previous = points[index];
      if (isPoint(previous) && isPoint(point)) L.polyline([previous, point], {color: '#5840a0', dashArray: '5,6'}).addTo(line);
    });
    for (const stop of route.stops) {
      const point: Point = [stop.lat, stop.lng];
      if (!isPoint(point)) continue;
      const icon = L.divIcon({className: 'engine-review-pin', html: String(stop.position), iconSize: [23, 23]});
      const description = document.createElement('span');
      description.textContent = stop.address;
      const marker = L.marker(point, {icon, title: `停点 ${stop.position}`}).bindTooltip(description).addTo(map);
      markers.set(stop.id, marker);
    }
    const located = points.filter(isPoint);
    function fit() {
      if (located.length) map.fitBounds(L.latLngBounds(located), {padding: [20, 20], maxZoom: 15});
      else map.setView([45.5, -73.57], 11);
    }
    mapView.current = {map, markers, fit};
    fit();
    const observer = new ResizeObserver(() => map.invalidateSize());
    observer.observe(host.current);
    let active = true;
    api<{geometry: {coordinates: [number, number][]}|null}>(roadUrl).then(({geometry}) => {
      if (!active || !geometry) return;
      line.clearLayers();
      L.polyline(geometry.coordinates.map(([lng, lat]): [number, number] => [lat, lng]),
        {color: '#5840a0'}).addTo(line);
      setOnRoad(true);
    }).catch(() => {});
    return () => { active = false; mapView.current = undefined; observer.disconnect(); map.remove(); };
  }, [route, roadUrl]);
  useEffect(() => {
    if (!focus || !mapView.current) return;
    const {map, markers} = mapView.current;
    const marker = markers.get(focus.id);
    if (!marker) return;
    markers.forEach(item => { item.closeTooltip(); item.setZIndexOffset(0); });
    map.setView(marker.getLatLng(), Math.max(map.getZoom(), 16), {animate: false});
    marker.setZIndexOffset(1_000).openTooltip();
    return () => { marker.closeTooltip(); marker.setZIndexOffset(0); };
  }, [focus]);
  return <>
    <div className="engine-review-map" ref={host} aria-label="配送站序地图"/>
    <div className="engine-review-map-tools">
      <small>{onRoad ? 'OSRM 道路轨迹' : '虚线表示停点访问顺序。'}</small>
      <button type="button" onClick={() => mapView.current?.fit()}>查看全线</button>
    </div>
  </>;
}

const clock = (value: number | null) => value == null ? '—' : hhmm(value);
const slack = (close: number | null, actual: number | null) =>
  close == null || actual == null ? null : close - actual;

function RouteEvidence({route, roadUrl}: {route: RouteView; roadUrl: string}) {
  const [focus, setFocus] = useState<{id: number}>();
  const margins = route.stops.flatMap(stop => {
    const remaining = slack(stop.close, stop.start);
    return remaining == null ? [] : [remaining];
  });
  return <>
    <p className="engine-review-metrics">
      <span>工时 {route.return_at - route.departure} 分钟</span>
      <span>等待 {route.stops.reduce((sum, stop) => sum + stop.wait, 0)} 分钟</span>
      <span>最小关窗余量 {margins.length ? Math.min(...margins) + ' 分钟' : '—'}</span>
    </p>
    <div className="engine-review-evidence">
      <div><RouteMap route={route} roadUrl={roadUrl} focus={focus}/></div>
      <div className="engine-review-stops"><table><thead><tr>
        <th>站序和地址</th><th>时间窗</th><th>开始</th><th>关窗余量</th><th>等待</th>
      </tr></thead><tbody>{route.stops.map(stop => {
        const remaining = slack(stop.close, stop.start);
        const finish = slack(stop.close, stop.finish);
        return <tr key={stop.id}>
          <td><button type="button" className="engine-review-locate" aria-pressed={focus?.id === stop.id}
            disabled={!isPoint([stop.lat, stop.lng])}
            title={isPoint([stop.lat, stop.lng]) ? '在地图定位' : '停点缺少坐标'}
            onClick={() => setFocus({id: stop.id})}>{stop.position} · {stop.address || `停点 #${stop.id}`}</button></td>
          <td>{clock(stop.open)}–{clock(stop.close)}</td><td>{clock(stop.start)}</td>
          <td className={remaining != null && remaining < 15 ? 'engine-review-risk' : ''}>
            {remaining ?? '—'} / {finish ?? '—'}</td><td>{stop.wait}</td>
        </tr>;
      })}</tbody></table></div>
    </div>
    <small>关窗余量按开始服务 / 完成服务显示，单位为分钟。</small>
  </>;
}

export default function EngineReview({projectId, reviewId}: {projectId: number; reviewId: string}) {
  const url = `/projects/${projectId}/engine-reviews/${reviewId}`;
  const draftKey = 'dispatch.engine-review.' + reviewId;
  const [review, setReview] = useState<Review>();
  const [selected, setSelected] = useState<number>();
  const [view, setView] = useState<'exported' | 'engine'>('exported');
  const [draft, setDraft] = useState<Record<number, Entry>>(() => {
    try { return JSON.parse(sessionStorage.getItem(draftKey) || '{}'); }
    catch { return {}; }
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    function load(attempt: number) {
      api<Review>(url).then(data => {
        if (!active) return;
        setReview(data);
        const first = data.routes.find(item => item.engine_route) ?? data.routes[0];
        setSelected(first?.driver_id);
        setView(first?.engine_route ? 'engine' : 'exported');
      }).catch((failure: unknown) => {
        if (!active) return;
        if (attempt < 4 && failure instanceof ApiError && failure.status === 404) {
          timer = setTimeout(() => load(attempt + 1), 400);
        } else {
          setError(failure instanceof Error ? failure.message : '无法读取本次评审');
        }
      });
    }
    load(0);
    return () => { active = false; clearTimeout(timer); };
  }, [url]);
  const route = review?.routes.find(item => item.driver_id === selected);
  const savedEntries = review?.submission;
  const current = route && (savedEntries ? savedEntries.find(e => e.driver_id === route.driver_id)
    : draft[route.driver_id]);
  const entries = Object.values(draft).filter(entry => entry.rating || entry.notes.trim());

  function change(fields: Partial<Entry>) {
    if (!route || savedEntries || busy) return;
    const entry = {driver_id: route.driver_id, rating: current?.rating ?? null, notes: current?.notes ?? '', ...fields};
    const next = {...draft, [route.driver_id]: entry};
    setDraft(next);
    try { sessionStorage.setItem(draftKey, JSON.stringify(next)); } catch { /* The current tab still holds the draft. */ }
  }

  async function submit() {
    if (busy || savedEntries || !entries.length || !window.confirm(
      `提交 ${entries.length} 辆车的评审？这条链接只能提交一次，提交后不能修改。`
    )) return;
    setBusy(true);
    setError('');
    try {
      const result = await api<Review>(url, 'POST', {entries});
      setReview(result);
      try { sessionStorage.removeItem(draftKey); } catch { /* Submission is already saved on the server. */ }
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        const saved = await api<Review>(url).catch(() => undefined);
        if (saved) setReview(saved);
      }
      setError(failure instanceof Error ? failure.message : '提交失败，请重试');
    } finally {
      setBusy(false);
    }
  }

  if (!review) return <div className="engine-review" role="status">{error || '正在准备本次下载的评审…'}</div>;
  const evidence = route && (view === 'engine' ? route.engine_route : route.exported);
  return <div className="engine-review">
    <header className="engine-review-header">
      <div><h1>{review.project_name} · 引擎评审</h1>
        <p>{review.plan_date} · 导出方案第 {review.version_no} 版 · {review.routes.length} 车</p></div>
      {savedEntries ? <strong role="status">已提交 · {savedEntries.length} 车</strong>
        : <button className="primary" disabled={busy || !entries.length} onClick={() => void submit()}>
          {busy ? '提交中…' : `提交整份评审（${entries.length} 车）`}
        </button>}
    </header>
    {error && <p role="alert">{error}</p>}
    {!route && <p>本次导出没有已排停点。</p>}
    {route && <div className="engine-review-body">
      <aside aria-label="评审车次">{review.routes.map(item => {
        const entry = savedEntries ? savedEntries.find(e => e.driver_id === item.driver_id) : draft[item.driver_id];
        return <button key={item.driver_id} aria-pressed={item.driver_id === selected}
          onClick={() => {
            if (item.driver_id === selected) return;
            setSelected(item.driver_id);
            setView(item.engine_route ? 'engine' : 'exported');
          }}>
          {item.driver} {entry?.rating ? `· ${labels[entry.rating]}` : entry?.notes ? '· 有备注' : ''}
        </button>;
      })}</aside>
      <section className="engine-review-vehicle">
        <h2>{route.driver}</h2>
        <p>{route.engine ? `${route.engine.name} ${route.engine.version}`
          : '没有可核对的同条件引擎输出，仍可填写备注。'}</p>
        <div className="engine-review-actions">
          {route.engine_route && <button aria-pressed={view === 'engine'} onClick={() => setView('engine')}>引擎站序</button>}
          <button aria-pressed={view === 'exported'} onClick={() => setView('exported')}>下载站序{route.engine_route ? '（对照）' : ''}</button>
        </div>
        {evidence && <RouteEvidence key={`${route.driver_id}/${view}`} route={evidence}
          roadUrl={`${url}/road/${route.driver_id}/${view}`}/>}
        <fieldset disabled={busy || Boolean(savedEntries) || !route.engine}>
          <legend>引擎站序评价</legend>
          {route.engine && view === 'exported' && <small>当前展示下载站序。下方评分对应引擎站序。</small>}
          {!route.engine && <small>缺少同条件引擎站序，仅可在下方填写备注。</small>}
          <div className="engine-review-actions">{Object.entries(labels).map(([key, label]) =>
            <button key={key} type="button" aria-pressed={current?.rating === key}
              onClick={() => change({rating: current?.rating === key ? null : key as keyof typeof labels})}>{label}</button>
          )}</div>
        </fieldset>
        <label className="engine-review-notes">备注（选填）
          <textarea value={current?.notes ?? ''} disabled={busy || Boolean(savedEntries)} maxLength={1000} rows={3}
            placeholder="如引用站号，请注明下载站序或引擎站序"
            onChange={event => change({notes: event.target.value})}/>
        </label>
      </section>
    </div>}
  </div>;
}
