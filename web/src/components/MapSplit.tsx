import {type ReactNode, useEffect, useRef, useState} from 'react';

// docs/14 §7: at 1033x648 the gantt must show >=6 rows, which leaves the map ~30% of the split.
const DEFAULT_RATIO = 30;

export default function MapSplit({map, children, lasso=false, expanded=false}: {map: ReactNode; children: ReactNode; lasso?: boolean; expanded?: boolean}) {
  const host = useRef<HTMLDivElement>(null);
  const initial = Number(localStorage.getItem('chrisdispatch.split') ?? DEFAULT_RATIO);
  const [ratio, setRatio] = useState(Math.min(80, Math.max(20, Number.isFinite(initial) ? initial : DEFAULT_RATIO)));
  const current = useRef(ratio);
  const dragging = useRef(false);
  const frame = useRef(0);
  useEffect(() => () => cancelAnimationFrame(frame.current), []);
  return <div ref={host} className={`map-split${lasso?' lasso-mode':''}${expanded?' expanded-mode':''}`} style={{'--map-ratio': `${ratio}%`} as React.CSSProperties}>
    <div className="map-half">{map}</div>
    <div className="map-divider" role="separator" aria-orientation="horizontal" aria-valuenow={ratio} tabIndex={0}
      onDoubleClick={() => {setRatio(DEFAULT_RATIO); current.current = DEFAULT_RATIO; localStorage.setItem('chrisdispatch.split', String(DEFAULT_RATIO));}}
      onKeyDown={e => {
        if (!['ArrowUp', 'ArrowDown'].includes(e.key)) return;
        const next = Math.min(80, Math.max(20, ratio + (e.key === 'ArrowDown' ? 5 : -5)));
        setRatio(next);
        localStorage.setItem('chrisdispatch.split', String(next));
      }}
      onPointerDown={e => {dragging.current = true; e.currentTarget.setPointerCapture(e.pointerId);}}
      onPointerMove={e => {
        if (!dragging.current || frame.current) return;
        const r = host.current!.getBoundingClientRect();
        current.current = Math.min(80, Math.max(20, (e.clientY - r.top) / r.height * 100));
        frame.current = requestAnimationFrame(() => {setRatio(current.current); frame.current = 0;});
      }}
      onPointerUp={() => {dragging.current = false; localStorage.setItem('chrisdispatch.split', String(current.current)); window.dispatchEvent(new Event('resize'));}}/>
    <div className="timeline-half">{children}</div>
  </div>;
}
