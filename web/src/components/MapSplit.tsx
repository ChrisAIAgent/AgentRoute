import {type ReactNode, useEffect, useRef, useState} from 'react';
import {clampRatio, readScene, saveScene} from '../lib/scene';

// docs/14 §7: at 1033x648 the gantt must show >=6 rows, which leaves the map ~30% of the split.
const DEFAULT_RATIO = 30;

export default function MapSplit({projectId, map, details, children, lasso=false, expanded=false}: {projectId:number; map: ReactNode; details?: ReactNode; children: ReactNode; lasso?: boolean; expanded?: boolean}) {
  const host = useRef<HTMLDivElement>(null);
  const [ratio, setRatio] = useState(() => clampRatio(readScene(projectId).ratio ?? DEFAULT_RATIO));
  const current = useRef(ratio);
  const dragging = useRef(false);
  const frame = useRef(0);
  useEffect(() => () => cancelAnimationFrame(frame.current), []);
  const commit = (value: number) => {
    current.current = value;
    saveScene(projectId, {ratio: value});
  };
  return <div ref={host} className={`map-split${lasso?' lasso-mode':''}${expanded?' expanded-mode':''}${details?' has-details':''}`} style={{'--map-ratio': `${ratio}%`} as React.CSSProperties}>
    <div className="map-half">{map}</div>
    <div className="map-divider" role="separator" aria-orientation="horizontal" aria-valuenow={ratio} tabIndex={0}
      onDoubleClick={() => {setRatio(DEFAULT_RATIO); commit(DEFAULT_RATIO);}}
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
    <div className="timeline-half">{children}</div>
    {details}
  </div>;
}
