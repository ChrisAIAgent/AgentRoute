import {type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {clampRatio, readScene, saveScene} from '../lib/scene';
import {cssPx} from '../lib/tokens';

// docs/14 §7: the gantt must show >=6 rows at 1033x648. Size the default gantt to six
// rows so the same row count holds at any viewport / browser zoom; the map takes the
// remaining height. A saved per-project ratio still overrides this.
const DEFAULT_ROWS = 6;
const DIVIDER_H = 8;
const FALLBACK_RATIO = 30;

// The gantt sits below a horizontal unserved rail in the narrow (column) layout, and
// inside a 1px border; both eat into the six-row budget, so measure them rather than guess.
function sixRowRatio(el: HTMLElement | null): number {
  const hostHeight = el?.getBoundingClientRect().height ?? 0;
  if (!(hostHeight > 0)) return FALLBACK_RATIO;
  const half = el?.querySelector('.timeline-half');
  const rail = el?.querySelector('.unserved-rail');
  const railH = half && rail && getComputedStyle(half).flexDirection === 'column' ? rail.getBoundingClientRect().height : 0;
  const ganttH = cssPx('--h-gantt-header', 28) + DEFAULT_ROWS * cssPx('--h-gantt-row', 45) + railH + 2;
  const historyH = el?.querySelector('.plan-history')?.getBoundingClientRect().height ?? 0;
  return clampRatio((hostHeight - ganttH - DIVIDER_H - historyH) / hostHeight * 100);
}

export default function MapSplit({projectId, map, details, history, children, lasso=false, expanded=false}: {projectId:number; map: ReactNode; details?: ReactNode; history?: ReactNode; children: ReactNode; lasso?: boolean; expanded?: boolean}) {
  const host = useRef<HTMLDivElement>(null);
  const saved = useMemo(() => readScene(projectId).ratio, [projectId]);
  const [ratio, setRatio] = useState(() => clampRatio(saved ?? FALLBACK_RATIO));
  const current = useRef(ratio);
  const dragging = useRef(false);
  const frame = useRef(0);
  useEffect(() => () => cancelAnimationFrame(frame.current), []);
  useLayoutEffect(() => {
    const next = saved != null ? clampRatio(saved) : sixRowRatio(host.current);
    setRatio(next);
    current.current = next;
  }, [projectId, saved]);
  const commit = (value: number) => {
    current.current = value;
    saveScene(projectId, {ratio: value});
  };
  const reset = () => {
    const next = sixRowRatio(host.current);
    setRatio(next);
    current.current = next;
    saveScene(projectId, {ratio: null});
  };
  return <div ref={host} className={`map-split${lasso?' lasso-mode':''}${expanded?' expanded-mode':''}${details?' has-details':''}`} style={{'--map-ratio': `${ratio}%`} as React.CSSProperties}>
    <div className="map-half">{map}</div>
    <div className="map-divider" role="separator" aria-orientation="horizontal" aria-valuenow={ratio} tabIndex={0}
      onDoubleClick={reset}
      onKeyDown={e => {
        if (!['ArrowUp', 'ArrowDown'].includes(e.key)) return;
        const next = clampRatio(ratio + (e.key === 'ArrowDown' ? 5 : -5));
        setRatio(next);
        commit(next);
      }}
      onPointerDown={e => {dragging.current = true; e.currentTarget.setPointerCapture(e.pointerId);}}
      onPointerMove={e => {
        if (!dragging.current || frame.current) return;
        const r = host.current!.getBoundingClientRect();
        current.current = clampRatio((e.clientY - r.top) / r.height * 100);
        frame.current = requestAnimationFrame(() => {setRatio(current.current); frame.current = 0;});
      }}
      onPointerUp={() => {dragging.current = false; commit(current.current); window.dispatchEvent(new Event('resize'));}}/>
    {history}
    <div className="timeline-half">{children}</div>
    {details}
  </div>;
}
