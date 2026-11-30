import {useEffect, useRef, useState, type PointerEvent} from 'react';
import {brushHits, type BrushMapPreview, type BrushPoint, type BrushStop} from '../lib/routeBrush';
import type {GeoPoint} from '../lib/map/geometry';

export interface BrushPlan extends BrushMapPreview {
  recipient: string;
  anchor: number;
  totalLoad: number;
  transferredCount: number;
  transferredLoad: number;
  removedLoad: number;
  rows: (BrushMapPreview['rows'][number] & {name: string; from: string})[];
  removed: {id: number; name: string}[];
  blocked?: string;
  apply: () => Promise<boolean>;
}

interface Props {
  markers: () => HTMLElement[];
  zoom: (event: WheelEvent) => void;
  zoomLevel: () => number | undefined;
  pan: (dx: number, dy: number) => void;
  locate: (event: MouseEvent) => GeoPoint | undefined;
  showTrace: (lines: GeoPoint[][]) => void;
  showPreview: (preview: BrushMapPreview | null) => void;
  plan: (ids: number[]) => BrushPlan | null;
  close: () => void;
}

export default function RouteBrush({markers, zoom, zoomLevel, pan, locate, showTrace, showPreview, plan, close}: Props) {
  const stroke = useRef<{pointer: number; last?: BrushPoint; stops?: BrushStop[]; hits: Set<number>; level?: number}>();
  const trace = useRef<GeoPoint[][]>([]);
  const panOrigin = useRef<BrushPoint>();
  const surface = useRef<SVGSVGElement>(null);
  const [hits, setHits] = useState<number[]>();
  const [excluded, setExcluded] = useState<Set<number>>(new Set());
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const all = hits ? plan(hits) : null;
  const included = hits?.filter(id => !excluded.has(id)) ?? [];
  const preview = plan(included);

  useEffect(() => {
    const node = surface.current;
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      if (!event.deltaY) return;
      zoom(event);
    };
    node?.addEventListener('wheel', wheel, {passive: false});
    return () => node?.removeEventListener('wheel', wheel);
  }, [zoom]);

  useEffect(() => () => showTrace([]), [showTrace]);
  useEffect(() => showPreview(preview), [preview, showPreview]);
  useEffect(() => () => showPreview(null), [showPreview]);

  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if (!saving) close();
    };
    window.addEventListener('keydown', escape, true);
    return () => window.removeEventListener('keydown', escape, true);
  }, [close, saving]);

  function breakTrace() {
    const current = stroke.current;
    if (!current) return;
    if (current.last) trace.current.push([]);
    current.last = undefined;
    current.stops = undefined;
  }

  function readMarkers(bounds: DOMRect) {
    return markers().flatMap(marker => {
      const id = Number(marker.dataset.visitId);
      if (!Number.isSafeInteger(id) || id <= 0) return [];
      const box = marker.getBoundingClientRect();
      const x = box.left + box.width / 2 - bounds.left;
      const y = box.top + box.height / 2 - bounds.top;
      if (!box.width || !box.height || x < 0 || y < 0 || x > bounds.width || y > bounds.height) return [];
      return [{id, x, y, radius: Math.max(box.width, box.height) / 2 + 12}];
    });
  }

  function begin(event: PointerEvent<SVGSVGElement>) {
    if (!event.isPrimary || (event.button !== 0 && event.button !== 2)) return;
    if (event.button === 0 && (hits || stroke.current)) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    if (event.button === 2) return;
    trace.current = [[]];
    stroke.current = {pointer: event.pointerId, hits: new Set()};
    extend(event);
  }

  function extend(event: PointerEvent<SVGSVGElement>) {
    if (event.buttons & 2) {
      const last = panOrigin.current;
      panOrigin.current = {x:event.clientX, y:event.clientY};
      if (last) {
        breakTrace();
        pan(event.clientX - last.x, event.clientY - last.y);
      }
      return;
    }
    const current = stroke.current;
    if (!current || current.pointer !== event.pointerId) return;
    const level = zoomLevel();
    if (level === undefined || current.level !== level) breakTrace();
    current.level = level;
    if (level === undefined) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const point = {x: event.clientX - bounds.left, y: event.clientY - bounds.top};
    const last = current.last;
    if (last && Math.hypot(point.x - last.x, point.y - last.y) < 2) return;
    current.stops ??= readMarkers(bounds);
    if (last) for (const id of brushHits([last, point], current.stops)) current.hits.add(id);
    let snap: BrushStop | undefined;
    let nearest = Infinity;
    for (const stop of current.stops) {
      if (!current.hits.has(stop.id)) continue;
      const distance = Math.hypot(point.x - stop.x, point.y - stop.y);
      if (distance <= Math.min(16, stop.radius) && distance < nearest) {
        snap = stop;
        nearest = distance;
      }
    }
    const geo = locate(snap ? new MouseEvent('mousemove', {
      clientX: bounds.left + snap.x,
      clientY: bounds.top + snap.y,
    }) : event.nativeEvent);
    if (!geo) return;
    current.last = point;
    const segment = trace.current[trace.current.length - 1];
    const previous = segment[segment.length - 1];
    if (previous?.lat === geo.lat && previous.lng === geo.lng) return;
    segment.push(geo);
    showTrace(trace.current);
  }

  function end(event: PointerEvent<SVGSVGElement>) {
    const current = stroke.current;
    if (!current || current.pointer !== event.pointerId || event.button !== 0) return;
    extend(event);
    stroke.current = undefined;
    setHits([...current.hits]);
  }

  function redraw() {
    stroke.current = undefined;
    panOrigin.current = undefined;
    trace.current = [];
    showTrace([]);
    setHits(undefined);
    setExcluded(new Set());
    setMessage('');
  }

  return <>
    <svg ref={surface} className="route-brush-overlay" aria-label="在地图上画线"
      onContextMenu={event => event.preventDefault()}
      onMouseDown={event => {
        if (event.button !== 2) return;
        event.preventDefault();
        panOrigin.current = {x:event.clientX, y:event.clientY};
      }}
      onMouseUp={event => {
        if (event.button === 2) panOrigin.current = undefined;
        if (event.button === 0 && stroke.current) {
          setHits([...stroke.current.hits]);
          stroke.current = undefined;
        }
      }}
      onPointerDown={begin} onPointerMove={extend} onPointerUp={end}
      onPointerCancel={redraw} onLostPointerCapture={() => {panOrigin.current = undefined; if (stroke.current) redraw();}}/>
    <section className="route-brush-preview" aria-label="画笔顺线路预览">
      <header className="route-brush-heading">
        <div>
          <strong>{preview ? `接收司机 · ${preview.recipient}` : '画笔顺线路（Beta）'}</strong>
          {preview && <p aria-live="polite">预计分配 {preview.rows.length} 站 · 总货量 {preview.totalLoad.toLocaleString('zh-CN')}</p>}
        </div>
        {preview && (preview.removed.length > 0 || preview.transferredCount > 0) &&
          <div className="route-brush-warning" role="status">
            <span aria-hidden="true">⚠</span>
            <div>
              {preview.removed.length > 0 && <div>移出 {preview.removed.length} 站 · 货量 {preview.removedLoad.toLocaleString('zh-CN')}</div>}
              {preview.transferredCount > 0 && <div>跨车移入 {preview.transferredCount} 站 · 货量 {preview.transferredLoad.toLocaleString('zh-CN')}</div>}
            </div>
          </div>}
      </header>
      <p>{!hits ? '左键画线，滚轮缩放，右键拖动地图。从接收司机的停点起笔，按第 1 站开始画。'
        : !hits.length ? '笔迹没有靠近停点标记。请沿停点圆标重画。'
        : preview ? (preview.blocked ?? '以下顺序将成为接收司机的完整站序。')
        : '请保留至少一个已分配停点来确定接收司机。'}</p>
      {preview && <p>地图圆标为原站号，「新」标签为预览站序。</p>}
      {preview && (preview.removed.length > 0 || preview.transferredCount > 0) && <p className="route-brush-legend">
        {preview.removed.length > 0 && <span><span className="route-brush-legend-removed" aria-hidden="true"/>灰色停点 · 移到未分配</span>}
        {preview.transferredCount > 0 && <span><span className="route-brush-transfer-symbol" aria-hidden="true">+</span>跨车移入</span>}
      </p>}
      {!!all?.rows.length && <ol>{all.rows.map(row => {
        const next = preview?.rows.find(item => item.id === row.id);
        return <li key={row.id}><label>
          <input type="checkbox" checked={!excluded.has(row.id)} disabled={saving || all.anchor === row.id} onChange={event => {
            const checked = event.target.checked;
            setExcluded(previous => {
              const updated = new Set(previous);
              if (checked) updated.delete(row.id);
              else updated.add(row.id);
              return updated;
            });
          }}/>
          {next ? `第 ${next.position} 站 · ` : ''}{row.name} · {row.from}{preview?.anchor === row.id ? '（定车）' : ''}
        </label></li>;
      })}</ol>}
      {!!preview?.removed.length && <details open>
        <summary>移到未分配 · {preview.removed.length} 单</summary>
        <ul>{preview.removed.map(row => <li key={row.id}>{row.name}</li>)}</ul>
      </details>}
      {message && <p role="alert">{message}</p>}
      <div className="actions">
        <button type="button" className="primary" disabled={!preview || Boolean(preview.blocked) || saving} onClick={async () => {
          if (!preview || saving) return;
          setSaving(true);
          try {
            if (await preview.apply()) close();
            else setMessage('未能应用，请检查方案状态后重试。');
          } finally {setSaving(false);}
        }}>{preview?.removed.length ? `应用并移出 ${preview.removed.length} 单` : '应用站序'}</button>
        {hits && <button type="button" disabled={saving} onClick={redraw}>重画</button>}
        <button type="button" disabled={saving} onClick={close}>取消</button>
      </div>
    </section>
  </>;
}
