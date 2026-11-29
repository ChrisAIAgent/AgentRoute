import {forwardRef,memo,useCallback,useImperativeHandle,useMemo,useState,useEffect,useLayoutEffect,useRef,type MouseEvent} from 'react';
import {createPortal} from 'react-dom';
import {CarFront,Flag,AlertTriangle,Clock,Eye,EyeOff,Lock,Unlock,MoreHorizontal} from 'lucide-react';
import type {Solution,Step,PlannedDriver} from '../types';
import {hhmm} from '../lib/time';
import {displayDistance} from '../lib/units';
import {cssPx} from '../lib/tokens';
import {driverColorClass} from '../lib/driverColors';
import {placeLabels,type Leg} from '../lib/labels';
import {isEmptyDriver,visibleDriverRows} from '../lib/visibility';
import type {Landing} from '../lib/drag';
import {readScene,saveScene} from '../lib/scene';
import {useHorizontalViewport} from '../hooks/useHorizontalViewport';
import {DragVisit,DropZone} from './DragParts';

const DRIVER_COL=cssPx('--w-driver-col',220), MIN_WIDTH=cssPx('--w-block-min',5), BLOCK_TOP=cssPx('--gantt-block-top',9);
const HEADER_H=cssPx('--h-gantt-header',28), ROW_H=cssPx('--h-gantt-row',45);


export interface GanttHandle {
  setHover(id: number | null): void;
  scrollToVisit: (visitId:number)=>void;
  scrollToDriver: (driverId:number)=>void;
}

type ClusterState={x:number;y:number;items:Step[];driverId:number;driverName:string;colorClass:string};

/** Every stop in an overlap cluster keeps an independent select / details / drag path,
 *  even when later blocks fully occlude earlier ones (hover z-index alone is not enough).
 *  Overlapping blocks are only a few pixels wide, so the popover also names the edge explicitly. */
function ClusterPopover({state,busy,onSelect,onClose}:{state:ClusterState;busy:boolean;onSelect:(id:number,shift?:boolean,toggle?:boolean)=>void;onClose:()=>void}){
  const ref=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    // Pressing a drag source must not dismiss the popover: it is the drop target for that drag.
    const down=(e:globalThis.MouseEvent)=>{const el=e.target as Element;
      if(el.closest?.('[data-visit-id]'))return;
      if(ref.current&&!ref.current.contains(el))onClose();};
    const key=(e:KeyboardEvent)=>{if(e.key==='Escape'){e.stopPropagation();onClose();}};
    document.addEventListener('mousedown',down);
    document.addEventListener('keydown',key,true);
    return()=>{document.removeEventListener('mousedown',down);document.removeEventListener('keydown',key,true);};
  },[onClose]);
  const width=272, height=Math.min(264,state.items.length*38+34);
  const left=Math.max(8,Math.min(state.x,window.innerWidth-width-8));
  const top=Math.max(8,Math.min(state.y,window.innerHeight-height-8));
  return createPortal(<div ref={ref} className={`cluster-popover ${state.colorClass}`} style={{left,top}} role="dialog" aria-label={`${state.driverName} 重叠停点`}>
    <header><span>{state.driverName} · {state.items.length} 个重叠停点</span><button onClick={onClose} aria-label="关闭">×</button></header>
    {state.items.map(s=><div key={s.visit_id} className="cluster-row">
      <DragVisit id={`cluster-${s.visit_id}`} visitId={s.visit_id!} target={{kind:'block',driverId:state.driverId,visitId:s.visit_id!,axis:'y',float:true}} className="cluster-item" disabled={busy} onSelect={(id,shift,toggle)=>{onSelect(id,shift,toggle);if(!toggle)onClose();}} attributes={{'data-visit-id':s.visit_id}} title={`${s.visit?.name??s.visit_id} · ${hhmm(s.start_min)}–${hhmm(s.finish_min)} · 货量 ${s.load}`}>
        <span className="seq">{s.stop_number}</span>
        <span className="meta"><strong>{s.visit?.name??s.visit_id}</strong><small>{hhmm(s.start_min)}–{hhmm(s.finish_min)} · {s.load}</small></span>
      </DragVisit>
      <div className="cluster-edges">
        <DropZone id={`cluster-before-${s.visit_id}`} target={{kind:'block',driverId:state.driverId,visitId:s.visit_id!,after:false,float:true}} className="cluster-edge">前</DropZone>
        <DropZone id={`cluster-after-${s.visit_id}`} target={{kind:'block',driverId:state.driverId,visitId:s.visit_id!,after:true,float:true}} className="cluster-edge">后</DropZone>
      </div>
    </div>)}
  </div>,document.body);
}

export type RouteAction='swap'|'reverse'|'optimize'|'road';
type MenuState={x:number;y:number;driverId:number;driverName:string;stops:number};

/** Row actions float above the scroll container, which clips anything taller than a 45px row. */
function RouteMenu({state,busy,onAction,onClose}:{state:MenuState;busy:boolean;onAction:(driverId:number,action:RouteAction)=>void;onClose:()=>void}){
  const ref=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    const down=(e:globalThis.MouseEvent)=>{const el=e.target as Element;
      if(el.closest?.('.driver-menu'))return;
      if(ref.current&&!ref.current.contains(el))onClose();};
    const key=(e:KeyboardEvent)=>{if(e.key==='Escape'){e.stopPropagation();onClose();}};
    document.addEventListener('mousedown',down);
    document.addEventListener('keydown',key,true);
    return()=>{document.removeEventListener('mousedown',down);document.removeEventListener('keydown',key,true);};
  },[onClose]);
  const width=184, height=140;
  const left=Math.max(8,Math.min(state.x,window.innerWidth-width-8));
  const top=Math.max(8,Math.min(state.y,window.innerHeight-height-8));
  const run=(action:RouteAction)=>{onAction(state.driverId,action);onClose();};
  return createPortal(<div ref={ref} className="route-menu" style={{left,top}} role="menu" aria-label={`${state.driverName} 路线操作`}>
    <button role="menuitem" onClick={()=>run('road')}>查看道路路线</button>
    <button role="menuitem" disabled={busy} onClick={()=>run('swap')}>交换整线…</button>
    <button role="menuitem" disabled={busy||state.stops<2} title={state.stops<2?'空车与单站路线不能反序':undefined} onClick={()=>run('reverse')}>反序（保留首末仓）</button>
    <button role="menuitem" disabled={busy||state.stops===0} title={state.stops===0?'空车没有可优化的停点':undefined} onClick={()=>run('optimize')}>单车优化</button>
  </div>,document.body);
}

interface Props {
  onHover:(id:number|null)=>void;
  projectId:number;solution:Solution;expanded:boolean;selected:Set<number>;onSelect:(id:number,shift?:boolean,toggle?:boolean)=>void;busy:boolean;distanceUnit?:string;
  occupiedDrivers?:Map<number,string>;
  locks:Map<number,boolean>;onToggleLock:(id:number)=>void;savingLock:boolean;
  showDistance?:boolean;hideEmpty?:boolean;hiddenDrivers?:Set<number>;onToggleDriver?:(id:number)=>void;suspended?:boolean;
  onToggleAllDrivers:()=>void;
  insertion?:Landing|null;group?:number[];onRouteAction?:(driverId:number,action:RouteAction)=>void;
}

export default memo(forwardRef<GanttHandle,Props>(function Gantt({projectId,solution,expanded,selected,onSelect,busy,distanceUnit='km',showDistance=false,hideEmpty=false,hiddenDrivers,onToggleDriver,onToggleAllDrivers,occupiedDrivers,locks,onToggleLock,savingLock,suspended=false,insertion=null,group=[],onRouteAction,onHover}:Props,ref) {
  const [zoom,setZoom]=useState(1);
  const [fullShift,setFullShift]=useState(false);
  const [focusedVisit,setFocusedVisit]=useState<number|null>(null);
  const allDriversHidden=solution.drivers.every(d=>hiddenDrivers?.has(d.id));
  const bounds=useMemo(()=>{
    const times=solution.drivers.filter(d=>d.steps.some(s=>s.visit_id!=null)).flatMap(d=>[d.steps[0].arrival_min,d.steps[d.steps.length-1].arrival_min]);
    if(fullShift||!times.length)return solution.timeline;
    const start_min=Math.floor((Math.min(...times)-5)/30)*30;
    const end_min=Math.ceil((Math.max(...times)+5)/30)*30;
    return {start_min,end_min,ticks:Array.from({length:(end_min-start_min)/30+1},(_,i)=>start_min+i*30)};
  },[solution,fullShift]);
  const {start_min,end_min,ticks}=bounds;
  const span=Math.max(1,end_min-start_min);
  const viewport=useHorizontalViewport();
  // M6-02: one runtime scale shared by ticks, blocks, time windows and (via track rect) drag landing.
  const available=Math.max(1,viewport.width-DRIVER_COL-2);
  const scale=available*zoom/span;
  const width=span*scale;
  // M6-02: keep HH:MM labels legible at narrow widths by thinning label density, not the shared scale.
  const labelStep=[30,60,120,180,240,360].find(s=>s*scale>=38)??360;
  const lower=Math.max(0,viewport.left-viewport.width*1.2),upper=viewport.left+viewport.width*2.2;
  const [cluster,setCluster]=useState<ClusterState|null>(null);
  const [menu,setMenu]=useState<MenuState|null>(null);
  useEffect(()=>{setCluster(null);setMenu(null);},[solution,suspended]);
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
    // Color stays bound to the driver's position in the plan, so hiding rows never recolors routes.
    return {d,blocks,clusters,z,colorClass:driverColorClass(i)};
  }),[solution,start_min,scale]);
  const rows=useMemo(()=>{
    const visible=visibleDriverRows(solution.drivers,hideEmpty);
    const keep=new Set(visible.map(d=>d.id));
    return layouts.filter(layout=>keep.has(layout.d.id));
  },[layouts,solution.drivers,hideEmpty]);
  const warningsByVisit=useMemo(()=>{
    const map=new Map<number,typeof solution.warnings>();
    for(const w of solution.warnings){if(w.visit_id==null)continue;const list=map.get(w.visit_id);if(list)list.push(w);else map.set(w.visit_id,[w]);}
    return map;
  },[solution.warnings]);
  const visible=(left:number,length=1)=>left+length>=lower&&left<=upper;
  const groupSet=useMemo(()=>new Set(group),[group]);
  // The line sits in the gap the moves will use, so what the dispatcher sees is what the server gets.
  const insertX=(d:PlannedDriver,landing:Landing)=>{
    const step=(id:number)=>d.steps.find(s=>s.visit_id===id);
    const before=landing.gap>0?step(landing.base[landing.gap-1]):undefined;
    const after=landing.gap<landing.base.length?step(landing.base[landing.gap]):undefined;
    const x=(minute:number)=>(minute-start_min)*scale;
    const place=before&&after?(x(before.finish_min??before.arrival_min)+x(after.start_min??after.arrival_min))/2
      :after?x(after.start_min??after.arrival_min)-5
      :before?x(before.finish_min??before.arrival_min)+5
      :x(d.steps[0]?.arrival_min??start_min)+8;
    return Math.max(0,Math.min(width,place));
  };
  const openCluster=(e:MouseEvent<HTMLButtonElement>,items:Step[],d:PlannedDriver,colorClass:string)=>{
    e.stopPropagation();
    const r=e.currentTarget.getBoundingClientRect();
    setCluster({x:r.left,y:r.bottom+2,items,driverId:d.id,driverName:d.name,colorClass});
  };
  const host=useRef<HTMLDivElement|null>(null);
  const attach=useCallback((node:HTMLDivElement|null)=>{host.current=node;(viewport.ref as {current:HTMLDivElement|null}).current=node;},[viewport.ref]);
  // The scene owns the scroll position: a plain return from a management view must not reframe the gantt.
  useLayoutEffect(()=>{
    const el=host.current;if(!el)return;
    const saved=readScene(projectId).gantt;
    el.scrollTop=saved.top;el.scrollLeft=saved.left;
  },[projectId]);
  useEffect(()=>{
    const el=host.current;if(!el)return;
    let timer:ReturnType<typeof setTimeout>|undefined;
    let last={top:el.scrollTop,left:el.scrollLeft};
    const record=()=>{last={top:el.scrollTop,left:el.scrollLeft};clearTimeout(timer);timer=setTimeout(()=>saveScene(projectId,{gantt:last}),150);};
    el.addEventListener('scroll',record,{passive:true});
    // Unmounting (export / settings) must not drop the last scroll frame still waiting on the debounce.
    return()=>{clearTimeout(timer);el.removeEventListener('scroll',record);saveScene(projectId,{gantt:last});};
  },[projectId]);
  const rowIndex=useCallback((driverId:number)=>rows.findIndex(r=>r.d.id===driverId),[rows]);
  const hoverId = useRef<number | null>(null);
  const highlighted = useRef<HTMLElement | null>(null);
  const setHover = useCallback((id: number | null) => {
    hoverId.current = id;
    highlighted.current?.removeAttribute('data-hovered');
    highlighted.current = id == null ? null : host.current?.querySelector<HTMLElement>(`.gantt-block[data-visit-id="${id}"]`) ?? null;
    highlighted.current?.setAttribute('data-hovered', '');
  }, []);
  useLayoutEffect(() => { setHover(hoverId.current); }, [rows, lower, upper, setHover]);
  useImperativeHandle(ref,()=>({
    setHover,
    scrollToVisit(visitId){
      const el=host.current;if(!el?.clientHeight||suspended)return;
      const layout=rows.find(r=>r.d.steps.some(s=>s.visit_id===visitId));
      if(!layout)return;
      const step=layout.d.steps.find(s=>s.visit_id===visitId)!;
      const left=((step.start_min??step.arrival_min)-start_min)*scale;
      setFocusedVisit(visitId);
      el.scrollLeft=Math.max(0,left-(el.clientWidth-DRIVER_COL)/2);
      el.scrollTop=Math.max(0,rowIndex(layout.d.id)*ROW_H-(el.clientHeight-HEADER_H-ROW_H)/2);
    },
    scrollToDriver(driverId){
      const el=host.current,index=rowIndex(driverId);if(!el||index<0)return;
      el.scrollTop=Math.max(0,HEADER_H+index*ROW_H-(el.clientHeight-ROW_H)/2);
    },
  }),[rows,rowIndex,scale,start_min,suspended]);
  return <div ref={attach} className={`gantt-scroll ${expanded?'expanded':''}`} onMouseOver={event=>{
    const block = (event.target as Element).closest<HTMLElement>('.gantt-block[data-visit-id]');
    if (block && !group.length) onHover(Number(block.dataset.visitId));
  }} onMouseOut={event=>{
    const block = (event.target as Element).closest<HTMLElement>('.gantt-block[data-visit-id]');
    if (block && !block.contains(event.relatedTarget as Node | null)) onHover(null);
  }}><div className="gantt" style={{width:DRIVER_COL+width}}>
    <div className="gantt-axis"><div className="driver-heading">
      Driver · Load · Time
      <button title="切换路线时段与完整班次" aria-pressed={fullShift} onClick={()=>setFullShift(!fullShift)}>↔</button>
      <button title="切换全览与两倍缩放" aria-pressed={zoom>1} onClick={()=>setZoom(zoom===1?2:1)}>{zoom===1?"＋":"全览"}</button>
      <button type="button" className="driver-visibility-toggle" disabled={!solution.drivers.length}
        title={allDriversHidden?'在地图显示全部司机停点和路线':'在地图隐藏全部司机停点和路线'}
        onClick={onToggleAllDrivers}>{allDriversHidden?'全显示':'全隐藏'}</button>
    </div><div className="time-heading" style={{width}}>{ticks.filter(t=>t%labelStep===0&&visible((t-start_min)*scale)).map(t=><span key={t} className={t%60===0?'hour':''} style={{left:(t-start_min)*scale}}>{hhmm(t)}</span>)}</div></div>
    {rows.map(({d,blocks,clusters,z,colorClass})=>{
      const over=solution.warnings.some(w=>w.code==='OVER_CAPACITY'&&w.driver_id===d.id);
      const overtime=solution.warnings.some(w=>w.code==='OVERTIME'&&w.driver_id===d.id);
      const empty=isEmptyDriver(d);
      const stopCount=d.steps.filter(s=>s.visit_id!=null).length;
      const hidden=hiddenDrivers?.has(d.id)??false;
      const loadPercent=d.capacity?d.total_load/d.capacity*100:0;
      const end=d.shift_end+(d.shift_end<d.shift_start?1440:0);
      const timePercent=d.steps.length?(d.steps.at(-1)!.arrival_min-d.steps[0].arrival_min)/Math.max(1,end-d.shift_start)*100:0;
      const capacityTitle=`已分配货量 ${d.total_load} · 容量 ${d.capacity || '不限'}${d.capacity ? `（${loadPercent.toFixed(1)}%）` : ''}${over?' · OVER_CAPACITY':''}`;
      const timeTitle=`班次占用 ${timePercent.toFixed(1)}% · ${hhmm(d.shift_start)}–${hhmm(d.shift_end)}${overtime?' · OVERTIME':''}`;
      const landing=insertion?.driverId===d.id?insertion:null;
      const occupant=occupiedDrivers?.get(d.id)??occupiedDrivers?.get(-1);
      const edgeBefore=landing&&landing.gap>0?landing.base[landing.gap-1]:undefined;
      const edgeAfter=landing&&landing.gap<landing.base.length?landing.base[landing.gap]:undefined;
      return <div key={d.id} className={`gantt-row ${colorClass}${hidden?' row-hidden':''}`} data-driver-id={d.id} data-occupied-by={occupant} data-empty={empty?'1':'0'}>
        <div className={`gantt-driver ${over?'over-capacity':''}${landing?' drop-target':''}`} title={`${d.name} · ${d.number_of_stops} 停 · ${capacityTitle} · ${timeTitle}`}>
          <span className="driver-dot" aria-hidden="true"/>
          {group.length && !locks.get(d.id) && !occupant ? <div className="driver-drop-actions">
            <DropZone id={`best-${d.id}`} target={{kind:'best',driverId:d.id}}>{d.name} · 最佳插入</DropZone>
            <DropZone id={`optimize-${d.id}`} target={{kind:'optimize',driverId:d.id}}>放入并优化该车</DropZone>
          </div> : <strong className="driver-name">{d.name}</strong>}
          {occupant&&<span className="plan-driver-occupied" title={occupant+' 正在操作'}><Lock size={11}/>{occupant}</span>}
          <button className="driver-eye route-lock" disabled={busy||!!occupant||savingLock||!locks.has(d.id)} aria-pressed={locks.get(d.id)??false} aria-label={`${locks.get(d.id)?'解锁':'锁定'} ${d.name}`} title={locks.get(d.id)?'解锁路线':'锁定路线'} onClick={()=>onToggleLock(d.id)}>{locks.get(d.id)?<Lock size={13}/>:<Unlock size={13}/>}</button>
          <button className="driver-eye" aria-pressed={hidden} aria-label={hidden?`显示 ${d.name} 路线`:`隐藏 ${d.name} 路线`} title={hidden?'显示路线（圈选重新命中）':'隐藏路线（圈选不再命中）'} onClick={()=>onToggleDriver?.(d.id)}>{hidden?<EyeOff size={12}/>:<Eye size={12}/>}</button>
          {onRouteAction&&!d.is_placeholder&&!occupant&&<button className="driver-menu" aria-label={`${d.name} 路线操作`} aria-haspopup="menu" aria-expanded={menu?.driverId===d.id} onClick={event=>{const r=event.currentTarget.getBoundingClientRect();setMenu(previous=>previous?.driverId===d.id?null:{x:r.right-184,y:r.bottom+4,driverId:d.id,driverName:d.name,stops:stopCount});}}><MoreHorizontal size={10}/></button>}
          <span className={`pill pill-capacity${over?' pill-danger':''}${empty?' pill-empty':''}`} title={capacityTitle}>{over&&<AlertTriangle size={9} aria-hidden="true"/>}{d.total_load}</span>
          <span className={`pill pill-time${overtime?' pill-danger':''}`} title={timeTitle}>{overtime&&<AlertTriangle size={9} aria-hidden="true"/>}{`${timePercent.toFixed(0)}%`}</span>
        </div>
        <DropZone id={`row-${d.id}`} target={{kind:'row',driverId:d.id,startMin:start_min,endMin:end_min}} className="gantt-track" style={{width}}>
          {ticks.filter(t=>visible((t-start_min)*scale)).map(t=><div className="tick-line" key={t} style={{left:(t-start_min)*scale}}/>)}
          <div className="time-window-layer" aria-hidden="true">{blocks.map(({s})=>s.visit?.tw_start!=null&&s.visit.tw_end!=null&&visible((s.visit.tw_start-start_min)*scale,(s.visit.tw_end-s.visit.tw_start)*scale)&&<div key={s.id} className="time-window" style={{left:(s.visit.tw_start-start_min)*scale,width:(s.visit.tw_end-s.visit.tw_start)*scale}}/>)}</div>
          {showDistance&&<div className="distance-layer" aria-hidden="true">{(()=>{
            const legs:Leg[]=[];
            d.steps.forEach((s,index)=>{
              const previous=d.steps[index-1];
              if(!previous||s.distance_m==null||s.distance_m<=0)return;
              const from=previous.finish_min??previous.arrival_min;
              const left=(from-start_min)*scale,length=Math.max(1,(s.arrival_min-from)*scale);
              if(!visible(left,length))return;
              legs.push({id:s.id,left,length,text:displayDistance(s.distance_km??0,distanceUnit)});
            });
            const labels=placeLabels(legs,width);
            return legs.map(leg=><div key={leg.id} className="drive-segment" style={{left:leg.left,width:leg.length}}>{labels.has(leg.id)&&<small style={{left:labels.get(leg.id)!-leg.left}}>{leg.text}</small>}</div>);
          })()}</div>}
          {d.steps.length>0&&(()=>{
            const first=d.steps[0],last=d.steps[d.steps.length-1];
            const departure=(first.arrival_min-start_min)*scale,arrival=(last.arrival_min-start_min)*scale;
            return <>
              <span className="route-ribbon" aria-hidden="true" style={{left:departure,width:Math.max(0,arrival-departure)}}/>
              {d.steps.filter(s=>s.start_min!=null&&s.start_min>s.arrival_min).map(s=>{
                const minutes=s.start_min!-s.arrival_min;
                return <span key={s.id} className="route-ribbon route-wait" style={{left:(s.arrival_min-start_min)*scale,width:minutes*scale}} title={`预计抵达 ${hhmm(s.arrival_min)} · 开始服务 ${hhmm(s.start_min!)} · 等待 ${minutes} 分钟`}/>;
              })}
              <span className={`route-terminal departure${arrival===departure?" coincident":""}`} style={{left:`clamp(14px,${departure}px,calc(100% - 14px))`}} title={`出发时间 · ${hhmm(first.arrival_min)}`}><CarFront size={17}/></span>
              <span className={`route-terminal arrival${arrival===departure?" coincident":""}`} style={{left:`clamp(14px,${arrival}px,calc(100% - 14px))`}} title={`回仓时间 · ${hhmm(last.arrival_min)}`}><Flag size={16} fill="currentColor"/></span>
            </>;
          })()}
          {blocks.filter(b=>visible(b.left,b.blockWidth)).map(({s,left,blockWidth,compact})=>{
            const digits=String(s.stop_number).length;
            const showNumber=blockWidth>=digits*7;
            const visitWarnings=warningsByVisit.get(s.visit_id!)??[];
            const late=visitWarnings.some(w=>w.code==='LATE');
            const warning=visitWarnings.length>1?'multi':late?'late':visitWarnings.length?'other':null;
            const showWarning=warning!=null&&blockWidth>=24;
            const focused = !group.length && ((s.visit_id===focusedVisit && selected.has(s.visit_id!)));
            return <DragVisit key={s.id} id={`gantt-${s.visit_id}`} visitId={s.visit_id!} target={{kind:'block',driverId:d.id,visitId:s.visit_id!}} className={`gantt-block${compact?' compact':''}${late?' late':''}${showWarning?' has-warning':''}${s.visit_id===edgeBefore?' edge-before':''}${s.visit_id===edgeAfter?' edge-after':''}`} selected={selected.has(s.visit_id!)} inGroup={groupSet.has(s.visit_id!)} disabled={busy||!!occupant} onSelect={onSelect} attributes={{'data-step-id':s.id,'data-visit-id':s.visit_id,'data-arrival-min':s.arrival_min,'data-start-min':s.start_min,'data-finish-min':s.finish_min,'data-warning':warning??''}} style={{left,width:blockWidth,top:BLOCK_TOP,zIndex:focused?z.size+6:z.get(s.id)}} title={`${s.visit?.name} · 到达 ${hhmm(s.arrival_min)} · ${hhmm(s.start_min)}–${hhmm(s.finish_min)} · 时间窗 ${s.visit?.tw_start==null?'不限':hhmm(s.visit.tw_start)}–${s.visit?.tw_end==null?'不限':hhmm(s.visit.tw_end)} · 货量 ${s.load} · 里程 ${displayDistance(s.distance_km??0,distanceUnit)}`}>
              {showNumber&&<strong>{s.stop_number}</strong>}
              {showWarning&&(warning==='late'?<Clock size={9} className="block-warning" aria-label="迟到"/>:<AlertTriangle size={9} className="block-warning" aria-label="告警"/>)}
            </DragVisit>;
          })}
          {clusters.filter(c=>c.items.length>1&&visible(c.left,c.end-c.left)).map(c=><button key={`badge-${c.items[0].s.id}`} className="cluster-badge" style={{left:c.left}} title={`${c.items.length} 个停点在此重叠，点击查看全部`} onClick={e=>openCluster(e,c.items.map(b=>b.s),d,colorClass)}>{c.items.length}</button>)}
          {group.length>0&&empty&&<span className="row-drop-hint">整行落点 · 放到此车</span>}
          {landing&&<div className="insert-line" style={{left:insertX(d,landing)}} data-gap={landing.gap} data-count={landing.group.length} aria-hidden="true">{landing.group.length>1&&<span>{landing.group.length}</span>}</div>}
        </DropZone>
      </div>;
    })}
  </div>
  {cluster&&<ClusterPopover state={cluster} busy={busy||!!occupiedDrivers?.get(cluster.driverId)||!!occupiedDrivers?.get(-1)} onSelect={onSelect} onClose={()=>setCluster(null)}/>}
  {menu&&onRouteAction&&<RouteMenu state={menu} busy={busy||!!occupiedDrivers?.get(menu.driverId)||!!occupiedDrivers?.get(-1)} onAction={onRouteAction} onClose={()=>setMenu(null)}/>}
  </div>;
}));
