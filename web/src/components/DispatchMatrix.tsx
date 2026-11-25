import {memo,useMemo,useState} from 'react';
import type {Solution,Visit} from '../types';
import {hhmm} from '../lib/time';
import {visibleRange} from '../lib/drag';
import {driverColorClass} from '../lib/driverColors';
import {useHorizontalViewport} from '../hooks/useHorizontalViewport';
import {DragVisit,DropZone} from './DragParts';

export default memo(function DispatchMatrix({solution,selected,onSelect,busy}:{solution:Solution;selected:Set<number>;onSelect:(id:number)=>void;busy:boolean}){
  const [search,setSearch]=useState(''),[onlyUnassigned,setOnlyUnassigned]=useState(false),[sort,setSort]=useState('name');
  const viewport=useHorizontalViewport();
  const unassigned=useMemo(()=>new Set(solution.unserved.map(u=>u.visit_id)),[solution]);
  const visits=useMemo(()=>{
    const all=new Map<number,Visit>();
    solution.drivers.forEach(d=>d.steps.forEach(s=>{if(s.visit)all.set(s.visit.id,s.visit);}));
    solution.unserved.forEach(u=>{if(u.visit)all.set(u.visit.id,u.visit);});
    const q=search.toLowerCase();
    return [...all.values()].filter(v=>(!onlyUnassigned||unassigned.has(v.id))&&(!q||`${v.name} ${v.address??''}`.toLowerCase().includes(q)))
      .sort((a,b)=>sort==='window'?(a.tw_start??Infinity)-(b.tw_start??Infinity)||a.name.localeCompare(b.name)||a.id-b.id:a.name.localeCompare(b.name)||a.id-b.id);
  },[solution,search,onlyUnassigned,sort,unassigned]);
  const [start,end]=visibleRange(viewport.left,Math.max(32,viewport.width-220),32,visits.length);
  const columns=visits.slice(start,end);
  return <section className="dispatch-matrix" aria-label="派单矩阵"><div className="matrix-controls"><strong>派单矩阵</strong><label>搜索 <input aria-label="矩阵搜索" value={search} onChange={e=>setSearch(e.target.value)}/></label><label><input type="checkbox" checked={onlyUnassigned} onChange={e=>setOnlyUnassigned(e.target.checked)}/>只看未分配</label><select aria-label="矩阵列排序" value={sort} onChange={e=>setSort(e.target.value)}><option value="name">按名称</option><option value="window">按时间窗开始</option></select><span>{visits.length} 停点</span></div>
    <div ref={viewport.ref} className="matrix-scroll"><div style={{width:220+visits.length*32,minWidth:'100%'}}>
      <div className="matrix-head"><div className="matrix-driver">Driver</div><div className="matrix-track" style={{width:visits.length*32}}>{columns.map((v,i)=><div className="matrix-column" key={v.id} style={{left:(start+i)*32}} title={`${v.name} · ${v.address??''} · ${hhmm(v.tw_start)}–${hhmm(v.tw_end)}`}>{v.name.slice(0,6)}</div>)}</div></div>
      {solution.drivers.map((d,i)=>{const assignments=new Map(d.steps.filter(s=>s.visit_id!=null).map(s=>[s.visit_id!,s.stop_number]));const over=solution.warnings.some(w=>w.code==='OVER_CAPACITY'&&w.driver_id===d.id);
        return <div key={d.id} className={`matrix-row ${driverColorClass(i)}`} data-matrix-driver={d.id}><div className={`matrix-driver ${over?'over-capacity':''}`}><strong>{d.name}</strong></div><div className="matrix-track" style={{width:visits.length*32}}>{columns.map((v,j)=>{
          const position=assignments.get(v.id),late=position&&solution.warnings.some(w=>w.code==='LATE'&&w.visit_id===v.id);
          const className=`matrix-cell ${position?'assigned':''} ${late?'late':''} ${selected.has(v.id)?'visit-selected':''}`;
          return position?<DragVisit key={v.id} id={`matrix-${d.id}-${v.id}`} visitId={v.id} target={{kind:'cell',driverId:d.id,visitId:v.id}} className={className} style={{left:(start+j)*32}} title={`${v.name} · ${d.name} · 第 ${position} 站`} onSelect={onSelect} disabled={busy}>{position}</DragVisit>:
            <DropZone key={v.id} id={`matrix-${d.id}-${v.id}`} target={{kind:'cell',driverId:d.id,visitId:v.id}} className={className} style={{left:(start+j)*32}}><span title={`${v.name} → ${d.name}`} onClick={()=>onSelect(v.id)}>&nbsp;</span></DropZone>;
        })}</div></div>;
      })}
    </div></div>
  </section>;
});
