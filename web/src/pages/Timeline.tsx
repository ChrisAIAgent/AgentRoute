import {useCallback,useEffect,useRef,useState} from 'react';
import {DndContext,DragOverlay,PointerSensor,KeyboardSensor,useSensor,useSensors,pointerWithin,rectIntersection,MeasuringStrategy} from '@dnd-kit/core';
import type {CollisionDetection,DragEndEvent,DragMoveEvent} from '@dnd-kit/core';
import {api,ApiError} from '../api';
import type {Job,Project,Solution,PlanWarning} from '../types';
import Gantt from '../components/Gantt';
import TimelineToolbar from '../components/TimelineToolbar';
import DispatchMatrix from '../components/DispatchMatrix';
import {DragVisit,DropZone} from '../components/DragParts';
import {hhmm,duration} from '../lib/time';
import {displayDistance,displayDuration} from '../lib/units';
import {resolveMove,changesOrder} from '../lib/drag';
import type {Move,DropTarget} from '../lib/drag';
import {useSolution} from '../hooks/useSolution';
import MapPanel from '../components/MapPanel';
import MapSplit from '../components/MapSplit';
import {mergeSelection} from '../lib/map/geometry';
import OptimizeDialog from '../components/OptimizeDialog';
import DispatchTable from '../components/DispatchTable';

const phases:Record<string,string>={starting:'启动求解进程',reading_inputs:'读取输入',matrix_ready:'距离矩阵完成',first_solution:'首解已找到',search_finished:'路线搜索完成',saved:'已保存'};
const priority:Record<string,number>={unassigned:0,block:1,cell:1,row:2};
const measuring={droppable:{strategy:MeasuringStrategy.Always,measure:(element:HTMLElement)=>{
  const r=element.getBoundingClientRect();
  return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height};
}}};
const collision:CollisionDetection=args=>{
  const hits=args.pointerCoordinates?pointerWithin(args):rectIntersection(args);
  return hits.sort((a,b)=>(priority[String(args.droppableContainers.find(c=>c.id===a.id)?.data.current?.kind)]??9)-(priority[String(args.droppableContainers.find(c=>c.id===b.id)?.data.current?.kind)]??9));
};

function reasonDetail(detail:string|Record<string,unknown>,solution:Solution):string {
  if(typeof detail==='string')return detail;
  if('from_driver_id' in detail)return `手动移出：${solution.drivers.find(d=>d.id===detail.from_driver_id)?.name??detail.from_driver_id}，原第 ${detail.previous_position} 站`;
  if(typeof detail.extra_km==='number'&&typeof detail.extra_cost==='number'){
    const driver=solution.drivers.find(d=>d.id===detail.best_driver_id);
    return `最合适司机：${driver?.name??detail.best_driver_id}；新增 ${detail.extra_km.toFixed(1)} km，目标成本增加 ${detail.extra_cost.toFixed(1)}`;
  }
  if('max_free_capacity' in detail)return `货量 ${detail.load}，最大剩余容量 ${detail.max_free_capacity}`;
  if('required_minutes' in detail)return `至少需要 ${duration(Number(detail.required_minutes))}，最大剩余班次 ${duration(Number(detail.max_free_minutes))}`;
  if('earliest_arrival' in detail)return `最早到达 ${hhmm(Number(detail.earliest_arrival))}，窗口截止 ${hhmm(Number(detail.tw_end))}；${detail.message??''}`;
  return String(detail.message??'坐标或数据异常，请核对停点');
}


function warningText(w:PlanWarning):string{
  if(w.code==='OVER_CAPACITY')return `OVER_CAPACITY · 司机 ${w.driver_id} · ${w.load} / ${w.capacity}`;
  if(w.code==='LATE')return `LATE · 停点 ${w.visit_id} · 迟到 ${duration(w.late_min??0)}`;
  if(w.code==='OVERTIME')return `OVERTIME · 司机 ${w.driver_id} · 超班次 ${duration(w.overtime_min??0)}`;
  return `${w.code} · ${w.detail??''}`;
}

export default function Timeline({project,changed,onError,onExport}:{project:Project;changed:()=>Promise<void>;onError:(e:unknown)=>void;onExport:()=>void}){
  const plan=useSolution(project,onError),{solution}=plan;
  const settings=JSON.parse(project.settings||'{}');
  const [jobId,setJobId]=useState<string|null>(()=>localStorage.getItem(`solve-${project.id}`)),[job,setJob]=useState<Job|null>(null);
  const [starting,setStarting]=useState(false),[expanded,setExpanded]=useState(false),[error,setError]=useState('');
  const [optimizeOpen,setOptimizeOpen]=useState(false);
  const [view,setView]=useState('timeline'),[reasonsOpen,setReasonsOpen]=useState(false);
  const [activeId,setActiveId]=useState<number|null>(null),[preview,setPreview]=useState<Move|null>(null),[selected,setSelected]=useState<Set<number>>(new Set());
  const highlightTimer=useRef<ReturnType<typeof setTimeout>>();
  const animation=useRef({frame:0,last:0,gaps:[] as number[]});
  useEffect(()=>()=>cancelAnimationFrame(animation.current.frame),[]);
  function startFrames(){
    animation.current={frame:0,last:0,gaps:[]};
    const frame=(time:number)=>{const a=animation.current;if(a.last)a.gaps.push(time-a.last);a.last=time;a.frame=requestAnimationFrame(frame);};
    animation.current.frame=requestAnimationFrame(frame);
  }
  function stopFrames(){
    const a=animation.current;cancelAnimationFrame(a.frame);
    if(a.gaps.length){const sorted=[...a.gaps].sort((x,y)=>x-y),mean=a.gaps.reduce((sum,gap)=>sum+gap,0)/a.gaps.length;console.debug('dispatch-drag',JSON.stringify({frames:a.gaps.length,mean_frame_ms:mean,mean_fps:1000/mean,median_frame_ms:sorted[Math.floor(sorted.length/2)],p95_frame_ms:sorted[Math.floor((sorted.length-1)*.95)],max_frame_ms:sorted.at(-1),over_budget_frames:a.gaps.filter(gap=>gap>1000/60).length}));}
  }
  const changedRef=useRef(changed);changedRef.current=changed;
  const select=useCallback((id:number)=>{setSelected(new Set([id]));clearTimeout(highlightTimer.current);highlightTimer.current=setTimeout(()=>setSelected(new Set()),2000);},[]);
  useEffect(()=>()=>clearTimeout(highlightTimer.current),[]);
  const busy=plan.busy||starting||!!jobId||!!project.read_only;
  const mapSelect=useCallback((ids:number[],mode:'replace'|'union'|'subtract')=>{clearTimeout(highlightTimer.current);setSelected(previous=>mergeSelection(previous,ids,mode));},[]);
  useEffect(()=>{const clear=(event:KeyboardEvent)=>{if(event.key==='Escape')mapSelect([],'replace');};window.addEventListener('keydown',clear);return()=>window.removeEventListener('keydown',clear);},[mapSelect]);
  async function deleteSelected(ids:number[]){
    try{
      let version=(await api<Project>(`/projects/${project.id}`)).version;
      for(const id of ids){const result=await api<{version:number}>(`/visits/${id}`,'DELETE',undefined,version);version=result.version;}
      mapSelect([],'replace');await changedRef.current();await plan.reload();
    }catch(error){onError(error);}
  }
  const sensors=useSensors(useSensor(PointerSensor,{activationConstraint:{distance:5}}),useSensor(KeyboardSensor));
  const key=`solve-${project.id}`;
  useEffect(()=>{if(!jobId)return;let active=true;let timer:ReturnType<typeof setTimeout>;localStorage.setItem(key,jobId);
    async function poll(){try{const value=await api<Job>(`/jobs/${jobId}`);if(!active)return;setJob(value);if(value.state==='succeeded'&&value.result){const result=await api<Solution>(`/solutions/${value.result.solution_id}`);if(!active)return;plan.accept(result);localStorage.removeItem(key);setJobId(null);await changedRef.current();}else if(value.state==='failed'){setError('求解失败，请检查约束后重试');localStorage.removeItem(key);setJobId(null);}else if(value.state==='cancelled'){localStorage.removeItem(key);setJobId(null);}else{timer=setTimeout(poll,300);}}
      catch(e){if(active){setError(e instanceof Error?e.message:String(e));localStorage.removeItem(key);setJobId(null);}}}
    void poll();return()=>{active=false;clearTimeout(timer);};
  },[jobId,key,plan.accept]);
  useEffect(()=>{
    const keyboard=(e:KeyboardEvent)=>{if((e.target as HTMLElement).closest('input,textarea,select')||busy||activeId!=null||!solution)return;
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();const action=e.shiftKey?'redo':'undo';if(action==='undo'?solution.can_undo:solution.can_redo)void plan.write(action);}
    };
    window.addEventListener('keydown',keyboard);return()=>window.removeEventListener('keydown',keyboard);
  },[solution,busy,activeId,plan.write]);
  async function start(options:Record<string,unknown>={}){setOptimizeOpen(false);setStarting(true);setError('');try{const result=await api<{job_id:string}>(`/projects/${project.id}/solve`,'POST',{options});setJobId(result.job_id);}catch(e){if(e instanceof ApiError&&e.code==='E_SOLVE_IN_PROGRESS'&&typeof e.detail.job_id==='string'){setJobId(e.detail.job_id);}else{setError(e instanceof Error?e.message:String(e));onError(e);}}finally{setStarting(false);}}
  function candidate(e:DragMoveEvent|DragEndEvent):Move|null{
    if(!solution||!e.over)return null;
    const vid=Number(e.active.data.current?.visitId),target=e.over.data.current as DropTarget;
    const origin=e.activatorEvent as PointerEvent;
    const x=typeof origin.clientX==='number'?origin.clientX+e.delta.x:(e.active.rect.current.translated?.left??0)+(e.active.rect.current.translated?.width??0)/2;
    const minute=solution.timeline.start_min+(x-e.over.rect.left)/3;
    return resolveMove(solution,vid,target,x>e.over.rect.left+e.over.rect.width/2,minute);
  }
  const clear=()=>{setActiveId(null);setPreview(null);};
  const activeName=solution?.drivers.flatMap(d=>d.steps).find(s=>s.visit_id===activeId)?.visit?.name??solution?.unserved.find(u=>u.visit_id===activeId)?.visit?.name;
  return <DndContext sensors={sensors} collisionDetection={collision} measuring={measuring}
    onDragStart={e=>{startFrames();setActiveId(Number(e.active.data.current?.visitId));setPreview(null);}}
    onDragMove={e=>{const m=candidate(e);setPreview(old=>JSON.stringify(old)===JSON.stringify(m)?old:m);}}
    onDragOver={e=>{if(e.over){const m=candidate(e as DragMoveEvent);setPreview(m);}else setPreview(null);}}
    onDragCancel={()=>{stopFrames();clear();}} onDragEnd={e=>{stopFrames();const released=performance.now();const m=candidate(e);console.debug('dispatch-target',JSON.stringify({over:e.over?.id??null,move:m}));clear();if(solution&&m&&changesOrder(solution,m))void plan.write('steps',[m]).then(()=>requestAnimationFrame(()=>requestAnimationFrame(()=>console.debug('dispatch-drop',JSON.stringify({stable_ms:performance.now()-released})))));}}>
    <div className="plan-tabs" role="tablist">{[['timeline','TIMELINE'],['dispatch','DISPATCH'],['matrix','矩阵（增强）']].map(([key,label])=><button role="tab" aria-selected={view===key} key={key} onClick={()=>setView(key)}>{label}</button>)}</div>
    <TimelineToolbar onExport={onExport} expanded={expanded} setExpanded={setExpanded} canUndo={solution?.can_undo} canRedo={solution?.can_redo} canRevert={solution?.can_revert} busy={busy} act={action=>void plan.write(action)}/>
    {(error||plan.error)&&<p role="alert" className="inline-error">{plan.error||error}</p>}
    {plan.busy&&<p role="status">正在保存方案…</p>}
    {jobId&&<p role="status">{job?phases[job.progress.phase]||job.progress.phase:'准备求解'}{job?` · ${job.progress.done}/${job.progress.total}`:''}</p>}
    {solution?<><div className="solution-metrics"><span>{solution.drivers.length} 辆车</span><span>{displayDistance(solution.metrics.total_distance_km,settings.distance_unit)}</span><span>{displayDuration(solution.metrics.total_time_min,settings.time_unit)}</span><span>迟到 {solution.metrics.late_count} 单 / {solution.metrics.late_minutes} 分钟</span><span>未分配 {solution.unserved.length}</span></div>
      {view==='timeline'&&<MapSplit map={<MapPanel project={project} solution={solution} selected={selected} onSelect={mapSelect} busy={busy} write={plan.write} onDelete={deleteSelected}/>}><><DropZone id="unassigned" target={{kind:'unassigned'}} className="unserved"><strong>未分配 ({solution.unserved.length})</strong><button onClick={()=>setReasonsOpen(!reasonsOpen)}>See Unscheduled Reasons</button><button disabled={busy||!solution.unserved.length} onClick={()=>void plan.write('force-schedule-all')}>Force Schedule All</button><div className="unassigned-chips">{solution.unserved.map(u=><DragVisit id={`unassigned-${u.visit_id}`} key={u.visit_id} visitId={u.visit_id} onSelect={select} disabled={busy} selected={selected.has(u.visit_id)} className="unassigned-chip" title={`${u.visit?.name??u.visit_id} · ${u.reason} · ${reasonDetail(u.detail,solution)}`}>{u.visit?.name??u.visit_id}</DragVisit>)}</div>{reasonsOpen&&solution.unserved.map(u=><div key={u.visit_id}>{u.visit?.name??u.visit_id} · {u.reason} · {reasonDetail(u.detail,solution)}</div>)}</DropZone><Gantt distanceUnit={settings.distance_unit} solution={solution} expanded={expanded} selected={selected} onSelect={select} busy={busy}/></></MapSplit>}
      {view==='dispatch'&&<DispatchTable project={project} solution={solution} changed={changed} onError={onError} onSwap={async(a,b)=>{try{const result=await api<Solution>(`/solutions/${solution.id}/swap-route`,'POST',{driver_a:a,driver_b:b},solution.project_version);plan.accept(result);await changed();}catch(e){onError(e);await plan.reload();}}}/>}
      {view==='matrix'&&<DispatchMatrix solution={solution} selected={selected} onSelect={select} busy={busy}/>}
      <div className="plan-warnings">{solution.warnings.map((w,i)=><p key={i} className="inline-error">{warningText(w)}</p>)}</div>
    </>:<p>尚未生成路线</p>}
    <div className="solve-actions"><button className="reoptimize" disabled={busy} onClick={()=>setOptimizeOpen(true)}>Reoptimize</button><button className="dispatch-action" onClick={()=>setView('dispatch')}>Dispatch to Drivers</button></div>
    {optimizeOpen&&<OptimizeDialog projectId={project.id} onSubmit={options=>void start(options)} onClose={()=>setOptimizeOpen(false)} onError={onError}/>}
    <DragOverlay dropAnimation={null}>{activeId!=null&&<div className="drag-overlay">{activeName??activeId}{preview&&<small>{preview.driver_id==null?'移到未分配':` → ${solution?.drivers.find(d=>d.id===preview.driver_id)?.name} · 第 ${preview.position} 位`}</small>}</div>}</DragOverlay>
  </DndContext>;
}
