import {memo,useMemo,useState,useEffect,useRef,type MouseEvent} from 'react';
import {createPortal} from 'react-dom';
import type {Solution,Step,PlannedDriver} from '../types';
import {hhmm} from '../lib/time';
import {displayDistance} from '../lib/units';
import {useHorizontalViewport} from '../hooks/useHorizontalViewport';
import {DragVisit,DropZone} from './DragParts';

const DRIVER_COL=220, MIN_WIDTH=5, BLOCK_TOP=9, MIN_SCALE=0.8, MAX_SCALE=4;

type ClusterState={x:number;y:number;items:Step[];driverId:number;driverName:string;colorClass:string};

/** Every stop in an overlap cluster keeps an independent select / details / drag path,
 *  even when later blocks fully occlude earlier ones (hover z-index alone is not enough). */
function ClusterPopover({state,busy,onSelect,onClose}:{state:ClusterState;busy:boolean;onSelect:(id:number)=>void;onClose:()=>void}){
  const ref=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    const down=(e:globalThis.MouseEvent)=>{if(ref.current&&!ref.current.contains(e.target as Node))onClose();};
    const key=(e:KeyboardEvent)=>{if(e.key==='Escape'){e.stopPropagation();onClose();}};
    document.addEventListener('mousedown',down);
    document.addEventListener('keydown',key,true);
    return()=>{document.removeEventListener('mousedown',down);document.removeEventListener('keydown',key,true);};
  },[onClose]);
  const width=236, height=Math.min(264,state.items.length*34+34);
  const left=Math.max(8,Math.min(state.x,window.innerWidth-width-8));
  const top=Math.max(8,Math.min(state.y,window.innerHeight-height-8));
  return createPortal(<div ref={ref} className={`cluster-popover ${state.colorClass}`} style={{left,top}} role="dialog" aria-label={`${state.driverName} 重叠停点`}>
    <header><span>{state.driverName} · {state.items.length} 个重叠停点</span><button onClick={onClose} aria-label="关闭">×</button></header>
    {state.items.map(s=><DragVisit key={s.visit_id} id={`cluster-${s.visit_id}`} visitId={s.visit_id!} target={{kind:'block',driverId:state.driverId,visitId:s.visit_id!}} className="cluster-item" disabled={busy} onSelect={id=>{onSelect(id);onClose();}} attributes={{'data-visit-id':s.visit_id}} title={`${s.visit?.name??s.visit_id} · ${hhmm(s.start_min)}–${hhmm(s.finish_min)} · 货量 ${s.load}`}>
      <span className="seq">{s.stop_number}</span>
      <span className="meta"><strong>{s.visit?.name??s.visit_id}</strong><small>{hhmm(s.start_min)}–{hhmm(s.finish_min)} · {s.load}</small></span>
    </DragVisit>)}
  </div>,document.body);
}

export default memo(function Gantt({solution,expanded,selected,onSelect,busy,distanceUnit='km'}:{solution:Solution;expanded:boolean;selected:Set<number>;onSelect:(id:number)=>void;busy:boolean;distanceUnit?:string}) {
  const {start_min,end_min,ticks}=solution.timeline;
  const span=Math.max(1,end_min-start_min);
  const viewport=useHorizontalViewport();
  // M6-02: one runtime scale shared by ticks, blocks, time windows and (via track rect) drag landing.
  const available=Math.max(240,viewport.width-DRIVER_COL);
  const scale=Math.min(MAX_SCALE,Math.max(MIN_SCALE,available/span));
  const width=span*scale;
  // M6-02: keep HH:MM labels legible at narrow widths by thinning label density, not the shared scale.
  const labelStep=[30,60,120,180,240,360].find(s=>s*scale>=38)??360;
  const lower=Math.max(0,viewport.left-viewport.width*1.2),upper=viewport.left+viewport.width*2.2;
  const [cluster,setCluster]=useState<ClusterState|null>(null);
  useEffect(()=>{setCluster(null);},[solution]);
  const layouts=useMemo(()=>solution.drivers.map((d,i)=>{
    const blocks=d.steps.filter(s=>s.visit_id!=null).map(s=>{
      const left=((s.start_min??s.arrival_min)-start_min)*scale;
      const naturalWidth=s.duration_min*scale,blockWidth=Math.max(MIN_WIDTH,naturalWidth);
      return {s,left,blockWidth,compact:naturalWidth<58};
    });
    // M6-03: no lanes. Group horizontally overlapping blocks into clusters; stack with a z-index ladder.
    const order=[...blocks].sort((a,b)=>a.left-b.left||a.s.stop_number-b.s.stop_number);
    const clusters:{left:number;end:number;items:typeof blocks}[]=[];
    for(const b of order){
      const last=clusters[clusters.length-1];
      if(last&&b.left<last.end-0.5){last.items.push(b);last.end=Math.max(last.end,b.left+b.blockWidth);}
      else clusters.push({left:b.left,end:b.left+b.blockWidth,items:[b]});
    }
    const z=new Map<number,number>();
    clusters.forEach(c=>c.items.forEach((b,idx)=>z.set(b.s.id,2+idx)));
    return {d,blocks,clusters,z,colorClass:`driver-${i%12+1}`};
  }),[solution,start_min,scale]);
  const visible=(left:number,length=1)=>left+length>=lower&&left<=upper;
  const openCluster=(e:MouseEvent<HTMLButtonElement>,items:Step[],d:PlannedDriver,colorClass:string)=>{
    e.stopPropagation();
    const r=e.currentTarget.getBoundingClientRect();
    setCluster({x:r.left,y:r.bottom+2,items,driverId:d.id,driverName:d.name,colorClass});
  };
  return <div ref={viewport.ref} className={`gantt-scroll ${expanded?'expanded':''}`}><div className="gantt" style={{width:DRIVER_COL+width}}>
    <div className="gantt-axis"><div className="driver-heading">Driver · Capacity</div><div className="time-heading" style={{width}}>{ticks.filter(t=>t%labelStep===0&&visible((t-start_min)*scale)).map(t=><span key={t} className={t%60===0?'hour':''} style={{left:(t-start_min)*scale}}>{hhmm(t)}</span>)}</div></div>
    {layouts.map(({d,blocks,clusters,z,colorClass})=>{
      const over=solution.warnings.some(w=>w.code==='OVER_CAPACITY'&&w.driver_id===d.id);
      const overtime=solution.warnings.some(w=>w.code==='OVERTIME'&&w.driver_id===d.id);
      const loadPercent=d.capacity?d.total_load/d.capacity*100:0;
      const end=d.shift_end+(d.shift_end<d.shift_start?1440:0);
      const timePercent=d.steps.length?(d.steps.at(-1)!.arrival_min-d.steps[0].arrival_min)/Math.max(1,end-d.shift_start)*100:0;
      return <div key={d.id} className={`gantt-row ${colorClass}`} data-driver-id={d.id}>
        <div className={`gantt-driver ${over?'over-capacity':''}`} title={`${d.name} · ${d.number_of_stops} 停 · 货量 ${d.total_load}/${d.capacity||'不限'}（${loadPercent.toFixed(1)}%）· 班次占用 ${timePercent.toFixed(1)}%${overtime?' · OVERTIME':''}`}>
          <strong>{d.name}</strong>
          <small>{d.number_of_stops} 停 · {d.total_load}/{d.capacity||'∞'} · <span className={loadPercent>100?'danger':''}>{loadPercent.toFixed(0)}%</span>{overtime&&<span className="danger"> · 超时</span>}</small>
          <div className="capacity-bar"><span style={{width:`${Math.min(100,loadPercent)}%`}}/></div>
        </div>
        <DropZone id={`row-${d.id}`} target={{kind:'row',driverId:d.id}} className="gantt-track" style={{width}}>
          {ticks.filter(t=>visible((t-start_min)*scale)).map(t=><div className="tick-line" key={t} style={{left:(t-start_min)*scale}}/>)}
          <div className="time-window-layer" aria-hidden="true">{blocks.map(({s})=>s.visit?.tw_start!=null&&s.visit.tw_end!=null&&visible((s.visit.tw_start-start_min)*scale,(s.visit.tw_end-s.visit.tw_start)*scale)&&<div key={s.id} className="time-window" style={{left:(s.visit.tw_start-start_min)*scale,width:(s.visit.tw_end-s.visit.tw_start)*scale}}/>)}</div>
          <div className="distance-layer" aria-hidden="true">{d.steps.map((s,index)=>{
            const previous=d.steps[index-1];
            if(!previous||s.distance_m==null||s.distance_m<=0)return null;
            const from=previous.finish_min??previous.arrival_min;
            const left=(from-start_min)*scale,length=Math.max(0,(s.arrival_min-from)*scale);
            if(!visible(left,length))return null;
            return <div key={s.id} className="drive-segment" style={{left,width:length}}><small style={{left:length/2}}>{displayDistance(s.distance_km??0,distanceUnit)}</small></div>;
          })}</div>
          {d.steps.filter(s=>s.visit_id==null&&visible(((s.start_min??s.arrival_min)-start_min)*scale)).map(s=><span key={s.id} className="depot" style={{left:((s.start_min??s.arrival_min)-start_min)*scale}} title={`${s.stop_number}: ${hhmm(s.arrival_min)}`}>{s.stop_number}</span>)}
          {blocks.filter(b=>visible(b.left,b.blockWidth)).map(({s,left,blockWidth,compact})=>{
            const digits=String(s.stop_number).length;
            const showNumber=blockWidth>=digits*7;
            const showName=!compact&&blockWidth>=64;
            const late=solution.warnings.some(w=>w.code==='LATE'&&w.visit_id===s.visit_id);
            return <DragVisit key={s.id} id={`gantt-${s.visit_id}`} visitId={s.visit_id!} target={{kind:'block',driverId:d.id,visitId:s.visit_id!}} className={`gantt-block${compact?' compact':''} ${late?'late':''}`} selected={selected.has(s.visit_id!)} disabled={busy} onSelect={onSelect} attributes={{'data-step-id':s.id,'data-visit-id':s.visit_id,'data-arrival-min':s.arrival_min,'data-start-min':s.start_min,'data-finish-min':s.finish_min}} style={{left,width:blockWidth,top:BLOCK_TOP,zIndex:z.get(s.id)}} title={`${s.visit?.name} · 到达 ${hhmm(s.arrival_min)} · ${hhmm(s.start_min)}–${hhmm(s.finish_min)} · 时间窗 ${s.visit?.tw_start==null?'不限':hhmm(s.visit.tw_start)}–${s.visit?.tw_end==null?'不限':hhmm(s.visit.tw_end)} · 货量 ${s.load}`}>
              {showNumber&&<strong>{s.stop_number}{showName?` ${s.visit?.name}`:''}</strong>}
              {showName&&<small>{hhmm(s.finish_min)} · {s.load}</small>}
            </DragVisit>;
          })}
          {clusters.filter(c=>c.items.length>1&&visible(c.left,c.end-c.left)).map(c=><button key={`badge-${c.items[0].s.id}`} className="cluster-badge" style={{left:c.left}} title={`${c.items.length} 个停点在此重叠，点击查看全部`} onClick={e=>openCluster(e,c.items.map(b=>b.s),d,colorClass)}>{c.items.length}</button>)}
        </DropZone>
      </div>;
    })}
  </div>
  {cluster&&<ClusterPopover state={cluster} busy={busy} onSelect={onSelect} onClose={()=>setCluster(null)}/>}
  </div>;
});