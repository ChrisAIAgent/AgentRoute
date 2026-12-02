import {useCallback,useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import {DndContext,DragOverlay,PointerSensor,KeyboardSensor,useSensor,useSensors,rectIntersection,MeasuringStrategy} from '@dnd-kit/core';
import type {CollisionDetection,DragEndEvent,DragMoveEvent} from '@dnd-kit/core';
import {api,ApiError,listAll} from '../api';
import type {Job,Project,Solution,PlanWarning,RoadRoute,RoadRoutes} from '../types';
import Gantt from '../components/Gantt';
import type {RouteAction} from '../components/Gantt';
import {reverseMoves} from '../lib/routeOps';
import TimelineToolbar, {PlanHistory} from '../components/TimelineToolbar';
import DispatchMatrix from '../components/DispatchMatrix';
import {hhmm,duration} from '../lib/time';
import {dragGroup,resolveLanding,landingLabel,shiftRange,sourceDriver,routeIds} from '../lib/drag';
import type {Landing,DropTarget} from '../lib/drag';
import {useSolution} from '../hooks/useSolution';
import {usePlanCollaboration} from '../hooks/usePlanCollaboration';
import MapPanel from '../components/MapPanel';
import type {MapHandle} from '../components/MapPanel';
import type {GanttHandle} from '../components/Gantt';
import MapSplit from '../components/MapSplit';
import PlanFooter from '../components/PlanFooter';
import {UnservedRail,UnservedDrawer,type UnservedHandle} from '../components/Unserved';
import {mergeSelection} from '../lib/map/geometry';
import {pruneSelection,visibleVisitIds,type Hidden} from '../lib/visibility';
import {readScene,saveScene} from '../lib/scene';
import OptimizeDialog from '../components/OptimizeDialog';
import DispatchTable from '../components/DispatchTable';
import StopDetails from '../components/StopDetails';
import StopEditDialog from '../components/StopEditDialog';
import ViewState from '../components/ViewState';

const phases:Record<string,string>={starting:'启动求解进程',reading_inputs:'读取输入',matrix_ready:'距离矩阵完成',first_solution:'首解已找到',search_finished:'路线搜索完成',saved:'已保存'};
const priority:Record<string,number>={unassigned:0,block:1,cell:1,row:2};
const measuring={droppable:{strategy:MeasuringStrategy.Always,measure:(element:HTMLElement)=>{
  const r=element.getBoundingClientRect();
  return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height};
}}};
const collision:CollisionDetection=args=>{
  const pointer=args.pointerCoordinates;
  const hit=pointer?document.elementFromPoint(pointer.x,pointer.y):null;
  const hits=pointer
    ?args.droppableContainers.filter(c=>hit&&c.node.current?.contains(hit)).map(c=>({id:c.id}))
    :rectIntersection(args);
  // The overlap popover floats above the row: a 5px block underneath must not steal its drop.
  const rank=(id:unknown)=>{const data=args.droppableContainers.find(c=>c.id===id)?.data.current as DropTarget|undefined;
    return data?.float?-1:(priority[String(data?.kind)]??9);};
  return hits.sort((a,b)=>rank(a.id)-rank(b.id));
};

function reasonDetail(detail:string|Record<string,unknown>,solution:Solution):string {
  if(typeof detail==='string')return detail;
  if('drivers' in detail&&'load' in detail)return `货量 ${detail.load}，所选司机余量不足`;
  if('from_driver_id' in detail)return `手动移出：${solution.drivers.find(d=>d.id===detail.from_driver_id)?.name??detail.from_driver_id}，原第 ${detail.previous_position} 站`;
  if(typeof detail.extra_km==='number'&&typeof detail.extra_cost==='number'){
    const driver=solution.drivers.find(d=>d.id===detail.best_driver_id);
    return `最合适司机：${driver?.name??detail.best_driver_id}；新增 ${detail.extra_km.toFixed(1)} km，目标成本增加 ${detail.extra_cost.toFixed(1)}`;
  }
  if('max_free_capacity' in detail)return `货量 ${detail.load}，最大剩余容量 ${detail.max_free_capacity}`;
  if('required_minutes' in detail)return `至少需要 ${duration(Number(detail.required_minutes))}，最大剩余班次 ${duration(Number(detail.max_free_minutes))}`;
  if('earliest_arrival' in detail)return `最早到达 ${hhmm(Number(detail.earliest_arrival))}，窗口截止 ${hhmm(Number(detail.tw_end))}；${detail.message??''}`;
  return String(detail.message??'尚未分配，等待调度');
}


function warningText(w:PlanWarning):string{
  if(w.code==='OVER_CAPACITY')return `OVER_CAPACITY · 司机 ${w.driver_id} · ${w.load} / ${w.capacity}`;
  if(w.code==='LATE')return `LATE · 停点 ${w.visit_id} · 迟到 ${duration(w.late_min??0)}`;
  if(w.code==='OVERTIME')return `OVERTIME · 司机 ${w.driver_id} · 超班次 ${duration(w.overtime_min??0)}`;
  if(w.code==='MATRIX_DEGRADED')return `MATRIX_DEGRADED · 路网模式降级为几何估算：${w.reason??''}`;
  if(w.code==='MATRIX_FALLBACK_CELLS')return `MATRIX_FALLBACK_CELLS · ${w.count??0} 个矩阵格 OSRM 不可达，按几何估算回退`;
  return `${w.code} · ${w.detail??''}`;
}

export default function Timeline({project,changed,inputKey,onError,onExport,manage,manageTitle='',onBack,manageBackLabel='返回分单',onProjectGone}:{project:Project;changed:()=>Promise<void>;inputKey:number;onError:(e:unknown)=>void;onExport:()=>void;manage?:ReactNode;manageTitle?:string;onBack?:()=>void;manageBackLabel?:string;onProjectGone?:()=>void}){
  const settings=JSON.parse(project.settings||'{}');
  const scene=useMemo(()=>readScene(project.id),[project.id]);
  const mapRef=useRef<MapHandle>(null),ganttRef=useRef<GanttHandle>(null);
  const railRef=useRef<UnservedHandle>(null),drawerRef=useRef<UnservedHandle>(null);
  const [jobId,setJobId]=useState<string|null>(()=>localStorage.getItem(`solve-${project.id}`)),[job,setJob]=useState<Job|null>(null);
  const [renderingSolutionId, setRenderingSolutionId] = useState<number | null>(null);
  const [starting,setStarting]=useState(false),[expanded,setExpanded]=useState(false),[error,setError]=useState('');
  const [localNotice,setLocalNotice]=useState<{title:string;solutionId:number}|null>(null);
  const [optimizeOpen,setOptimizeOpen]=useState(false);
  const [view,setView]=useState('timeline'),[drawerOpen,setDrawerOpen]=useState(false);
  const [drawing,setDrawing]=useState(false),[showDistance,setShowDistance]=useState(false);
  const [brushOpen,setBrushOpen]=useState(false);
  const [hideEmpty,setHideEmpty]=useState(()=>localStorage.getItem('chrisdispatch.hideEmpty')==='1');
  const [hiddenDrivers,setHiddenDrivers]=useState<Set<number>>(new Set()),[hiddenStops,setHiddenStops]=useState<Set<number>>(new Set());
  const hidden=useMemo<Hidden>(()=>({drivers:hiddenDrivers,stops:hiddenStops}),[hiddenDrivers,hiddenStops]);
  const [activeId,setActiveId]=useState<number|null>(null),[landing,setLanding]=useState<Landing|null>(null),[selected,setSelected]=useState<Set<number>>(()=>new Set(scene.selected));
  const [group,setGroup]=useState<number[]>([]);
  const anchor=useRef<number|null>(null);
  const pointer=useRef<{x:number;y:number}|null>(null);
  useEffect(()=>{
    const track=(e:PointerEvent)=>{if(e.isPrimary)pointer.current={x:e.clientX,y:e.clientY};};
    window.addEventListener('pointermove',track,true);
    window.addEventListener('pointerup',track,true);
    return ()=>{
      window.removeEventListener('pointermove',track,true);
      window.removeEventListener('pointerup',track,true);
    };
  },[]);
  const [detailId,setDetailId]=useState<number|null>(()=>scene.detailId),[editing,setEditing]=useState(false);
  const hoverStop = useCallback((id: number | null) => {
    const next = activeId == null && !drawing ? id : null;
    mapRef.current?.setHover(next);
    ganttRef.current?.setHover(next);
  }, [activeId, drawing]);
  useEffect(() => { hoverStop(null); }, [hoverStop, project.id, manage]);
  const plan=useSolution(project,onError,activeId!=null||editing||drawing||starting||!!jobId);
  const {solution}=plan;
  const collaboration=usePlanCollaboration(project.id);
  useEffect(()=>{if(collaboration.gone)onProjectGone?.();},[collaboration.gone,onProjectGone]);
  const dragLease=useRef<Promise<boolean>>(Promise.resolve(true));
  useEffect(()=>{void collaboration.refresh().catch(()=>{});},[solution?.id,collaboration.refresh]);
  const [localTargets,setLocalTargets]=useState<Set<number>|null>(null);
  const [roadDriver,setRoadDriver]=useState<number|null>(null),[roadData,setRoadData]=useState<RoadRoute|null>(null);
  const [roadLoading,setRoadLoading]=useState(false),[roadError,setRoadError]=useState('');
  const [roadOverlay,setRoadOverlay]=useState<RoadRoute[]|null>(null);
  const [showRoads,setShowRoads]=useState(true);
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
  const onErrorRef=useRef(onError);onErrorRef.current=onError;
  useEffect(()=>{
    if(solution && solution.project_version>project.version){
      void changedRef.current().catch(onErrorRef.current);
    }
  },[solution?.project_version,project.version]);
  const select=useCallback((id:number)=>{anchor.current=id;setSelected(new Set([id]));clearTimeout(highlightTimer.current);highlightTimer.current=setTimeout(()=>setSelected(new Set()),2000);},[]);
  useEffect(()=>()=>clearTimeout(highlightTimer.current),[]);
  const [locks,setLocks]=useState<Map<number,boolean>>(new Map());
  const [savingLock,setSavingLock]=useState(false);
  useEffect(()=>{
    let active=true;
    listAll<{id:number;locked:number}>(`/projects/${project.id}/drivers`).then(rows=>{
      if(active)setLocks(new Map(rows.map(d=>[d.id,Boolean(d.locked)])));
    }).catch(error=>{if(active)onError(error);});
    return ()=>{active=false;};
  },[project.id,project.version]);
  async function toggleLock(id:number){
    if(!locks.has(id)||savingLock)return;
    setSavingLock(true);
    try{
      const result=await api<{items:{id:number;locked:number}[]}>(`/projects/${project.id}/drivers/lock`,'POST',{driver_ids:[id],locked:!locks.get(id)},solution?.project_version??project.version);
      setLocks(new Map(result.items.map(d=>[d.id,Boolean(d.locked)])));
      await changed();await plan.reload();
    }catch(error){onError(error);}finally{setSavingLock(false);}
  }
  const busy=plan.busy||starting||!!jobId||renderingSolutionId!=null||!!project.read_only;
  const rendered = useCallback((id: number) => {
    setRenderingSolutionId(pending => pending === id ? null : pending);
  }, []);
  useEffect(() => {
    if (view === 'timeline' || renderingSolutionId == null || solution?.id !== renderingSolutionId) return;
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => rendered(renderingSolutionId));
    });
    return () => cancelAnimationFrame(frame);
  }, [view, renderingSolutionId, solution?.id, rendered]);
  const mapSelect=useCallback((ids:number[],mode:'replace'|'union'|'subtract')=>{clearTimeout(highlightTimer.current);if(mode==='replace')anchor.current=ids.length===1?ids[0]:null;setSelected(previous=>mergeSelection(previous,ids,mode));},[]);
  // Plain click anchors; Shift closes the interval in the complete route, so hidden members join the group too.
  const openStop=useCallback((id:number,shift=false,toggle=false)=>{
    if(toggle){
      clearTimeout(highlightTimer.current);
      setSelected(previous=>{const next=new Set(previous);if(next.has(id))next.delete(id);else next.add(id);return next;});
      anchor.current=id;
      return;
    }
    const range=shift&&anchor.current!=null&&solution?shiftRange(solution,anchor.current,id):null;
    if(range){clearTimeout(highlightTimer.current);setSelected(new Set(range));}
    else{mapSelect([id],'replace');anchor.current=id;}
    setDetailId(id);
  },[mapSelect,solution]);
  const closeStop=()=>setDetailId(null);
  const toggleDriver=useCallback((id:number)=>setHiddenDrivers(previous=>{const next=new Set(previous);if(next.has(id))next.delete(id);else next.add(id);return next;}),[]);
  const toggleAllDrivers=useCallback(()=>{
    if(!solution?.drivers.length)return;
    const ids=solution.drivers.map(d=>d.id);
    setHiddenDrivers(previous=>ids.every(id=>previous.has(id))?new Set():new Set(ids));
  },[solution]);
  const toggleStop=useCallback((id:number)=>setHiddenStops(previous=>{const next=new Set(previous);if(next.has(id))next.delete(id);else next.add(id);return next;}),[]);
  const changeHideEmpty=useCallback((value:boolean)=>{setHideEmpty(value);localStorage.setItem('chrisdispatch.hideEmpty',value?'1':'0');},[]);
  // ADR-023: hiding a route or a stop drops it from the selection right away; the plan itself is untouched.
  // A stop deleted on the server also loses its open details, so a restored scene never points at a ghost.
  useEffect(()=>{
    if(!solution)return;
    const visible=visibleVisitIds(solution,hidden);
    setSelected(previous=>pruneSelection(previous,visible));
    const alive=new Set([...solution.drivers.flatMap(d=>d.steps.flatMap(s=>s.visit_id!=null?[s.visit_id]:[])),...solution.unserved.map(u=>u.visit_id)]);
    setDetailId(previous=>previous!=null&&!alive.has(previous)?null:previous);
  },[solution,hidden]);
  useEffect(()=>{saveScene(project.id,{selected:[...selected],detailId});},[project.id,selected,detailId]);
  useEffect(()=>{if(solution)saveScene(project.id,{solutionId:solution.id});},[project.id,solution]);
  const handledInput=useRef(inputKey);
  useEffect(()=>{
    if(handledInput.current===inputKey)return;
    handledInput.current=inputKey;
    void plan.reload().catch(onError);
  },[inputKey,plan.reload,onError]);
  const locateStop=useCallback((id:number)=>{mapRef.current?.locateStop(id);ganttRef.current?.scrollToVisit(id);},[]);
  // 未分配停点不在甘特行内：定位到未分配栏条目（抽屉展开时同步定位），已分配的仍滚到甘特块。
  const openMapStop=useCallback((id:number)=>{
    openStop(id);
    if(solution?.unserved.some(u=>u.visit_id===id)){
      railRef.current?.locate(id);
      if(drawerOpen)drawerRef.current?.locate(id);
    }else ganttRef.current?.scrollToVisit(id);
  },[openStop,solution,drawerOpen]);
  const locateRoute=useCallback((driverId:number)=>{mapRef.current?.locateRoute(driverId);ganttRef.current?.scrollToDriver(driverId);},[]);
  const [swapFor,setSwapFor]=useState<number|null>(null);
  const swapRoutes=useCallback(async(a:number,b:number)=>{
    if(!solution)return;
    try{const result=await api<Solution>(`/solutions/${solution.id}/swap-route`,'POST',{driver_a:a,driver_b:b},solution.project_version);plan.accept(result);await changed();}
    catch(e){onError(e);await plan.reload();}
  },[solution,plan.accept,plan.reload,changed,onError]);
  // One row action = one versioned edit, so the toolbar Undo reverses exactly that route.
  const routeAction=useCallback((driverId:number,action:RouteAction)=>{
    if(action==='road'){setRoadDriver(previous=>previous===driverId?null:driverId);return;}
    if(action==='swap'){setSwapFor(driverId);return;}
    if(!solution)return;
    if(action==='reverse'){const moves=reverseMoves(solution,driverId);if(moves)void plan.write('steps',moves);return;}
    void plan.write('optimize-routes',{driver_ids:[driverId]});
  },[solution,plan.write]);
  // Road geometry is display-only: fetch the saved order of the chosen driver for the current version.
  // A drag keeps the straight preview (road hidden while activeId!=null); the new version re-fetches on save.
  useEffect(()=>{
    if(roadDriver==null||!solution){setRoadData(null);setRoadLoading(false);setRoadError('');return;}
    if(!solution.drivers.some(d=>d.id===roadDriver)){setRoadDriver(null);return;}
    let active=true;setRoadLoading(true);setRoadError('');
    api<RoadRoute>(`/solutions/${solution.id}/drivers/${roadDriver}/road-route`)
      .then(data=>{if(active){setRoadData(data);setRoadLoading(false);}})
      .catch(e=>{if(active){setRoadData(null);setRoadLoading(false);setRoadError(e instanceof Error?e.message:String(e));}});
    return ()=>{active=false;};
  },[solution?.id,roadDriver]);
  // Default map overlay: every driver's road geometry for the current version, fetched once and
  // cached in state so toggling the overlay or isolating a driver never re-requests OSRM.
  useEffect(()=>{
    if(!solution){setRoadOverlay(null);return;}
    let active=true;
    api<RoadRoutes>(`/solutions/${solution.id}/road-routes`)
      .then(data=>{if(active)setRoadOverlay(data.drivers);})
      .catch(()=>{if(active)setRoadOverlay(null);});
    return ()=>{active=false;};
  },[solution?.id]);
  // The lasso needs the whole map: a stop card covering its right third would swallow vertices.
  const changeDrawing=useCallback((value:boolean)=>{if(value){setDetailId(null);setDrawerOpen(false);}setDrawing(value);},[]);
  const changeBrush=useCallback((value:boolean)=>{
    setBrushOpen(value);
    if(value){setDetailId(null);setDrawerOpen(false);}
  },[]);
  const owners=new Map(solution?.drivers.flatMap(d=>d.steps.flatMap(s=>s.visit?[[s.visit.id,{driver:d,step:s}] as const]:[])));
  const detailOwner=detailId==null?undefined:owners.get(detailId);
  const detailVisit=detailOwner?.step.visit??solution?.unserved.find(u=>u.visit_id===detailId)?.visit;
  const drivers=solution?.drivers.filter(d=>!d.is_placeholder)??[];
  const swapSource=swapFor==null?undefined:solution?.drivers.find(d=>d.id===swapFor);
  const stopCount=(d:{steps:{visit_id:number|null}[]})=>d.steps.filter(s=>s.visit_id!=null).length;
  const selectedIds=[...selected].filter(id=>owners.has(id)||solution?.unserved.some(u=>u.visit_id===id));
  const selectedDrivers=[...new Set(selectedIds.flatMap(id=>owners.has(id)?[owners.get(id)!.driver.id]:[]))].sort((a,b)=>a-b);
  const requiredDrivers=new Set(selectedDrivers);
  const mixed=selectedIds.some(id=>!owners.has(id));
  const includesPlaceholder=selectedDrivers.some(id=>!drivers.some(d=>d.id===id));
  const optimizeDisabled=busy||!selectedIds.length||includesPlaceholder||(mixed&&!drivers.length);
  const optimizeHint=!selectedIds.length?'先圈选停点':includesPlaceholder?'请先将挂单车停点移出或改派':undefined;
  const optimizeLabel=!mixed&&selectedDrivers.length?`Optimize ${selectedDrivers.length} ${selectedDrivers.length===1?'driver':'drivers'}`:'Optimize';
  useEffect(()=>{const clear=(event:KeyboardEvent)=>{
    if(event.key!=='Escape')return;
    if(editing){setEditing(false);return;}
    if(localTargets){setLocalTargets(null);return;}
    if(swapFor!=null){setSwapFor(null);return;}
    if(drawerOpen){setDrawerOpen(false);return;}
    if(detailId!=null){setDetailId(null);return;}
    mapSelect([],'replace');
  };window.addEventListener('keydown',clear);return()=>window.removeEventListener('keydown',clear);},[mapSelect,detailId,editing,localTargets,drawerOpen,swapFor]);
  async function deleteSelected(ids:number[]){
    if(!ids.length)return;
    try{
      const {result,next}=await plan.runExclusive(async()=>{
        const result=await api<{deleted:number;solution_id:number|null;version:number}>(`/projects/${project.id}/visits/bulk-delete`,'POST',{visit_ids:ids},solution?.project_version??project.version);
        const next=await plan.reload();
        if(next)plan.acceptLocal(next);
        return {result,next};
      });
      mapSelect([],'replace');
      setLocalNotice(next?{title:`已删除 ${result.deleted} 个停点`,solutionId:next.id}:null);
      await changedRef.current().catch(onError);
    }catch(error){
      if(error instanceof ApiError&&error.status===409){
        setError('方案已被其他窗口修改');await plan.reload().catch(onError);
      }else setError(error instanceof Error?error.message:String(error));
      onError(error);
    }
  }
  const sensors=useSensors(useSensor(PointerSensor,{activationConstraint:{distance:5}}),useSensor(KeyboardSensor));
  const key=`solve-${project.id}`;
  useEffect(() => {
    if (!jobId) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    localStorage.setItem(key, jobId);

    function clearJob() {
      localStorage.removeItem(key);
      setJobId(null);
    }

    async function poll() {
      try {
        const value = await api<Job>(`/jobs/${jobId}`);
        if (!active) return;
        if (value.state === 'succeeded' && value.result) {
          const result = await api<Solution>(`/solutions/${value.result.solution_id}`);
          if (!active) return;
          setRenderingSolutionId(result.id);
          // Let the browser paint the status before committing the incoming plan.
          await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
          if (!active) return;
          plan.acceptLocal(result);
          clearJob();
          await changedRef.current();
        } else if (value.state === 'failed' || value.state === 'cancelled') {
          if (value.state === 'failed') setError('求解失败，请检查约束后重试');
          clearJob();
        } else {
          setJob(value);
          timer = setTimeout(poll, 300);
        }
      } catch (error) {
        if (active) {
          setRenderingSolutionId(null);
          setError(error instanceof Error ? error.message : String(error));
          clearJob();
        }
      }
    }

    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [jobId, key, plan.accept]);
  const visibleStops = '.gantt-block[data-visit-id],.rail-chip[data-visit-id]';
  function captureStopPositions() {
    return new Map(Array.from(document.querySelectorAll<HTMLElement>(visibleStops), el => [
      el.dataset.visitId,
      {rect: el.getBoundingClientRect(), label: el.textContent, onRail: el.classList.contains('rail-chip')},
    ] as const));
  }
  function animateStopMovement(before: ReturnType<typeof captureStopPositions>, dragged?: number[]) {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    for (const el of document.querySelectorAll<HTMLElement>(visibleStops)) {
      const previous = before.get(el.dataset.visitId);
      const next = el.getBoundingClientRect();
      const dx = previous ? previous.rect.left - next.left : 0;
      const dy = previous ? previous.rect.top - next.top : 0;
      const switchedRail = previous && previous.onRail !== el.classList.contains('rail-chip');
      const moved = Math.abs(dx) + Math.abs(dy) > 1;
      if (moved && !switchedRail) {
        el.animate([{translate: `${dx}px ${dy}px`}, {translate: '0 0'}], {duration: 440, easing: 'ease-out'});
      }
      const changed = !previous || switchedRail || moved || previous.label !== el.textContent
        || Math.abs(previous.rect.width - next.width) > 1;
      if (dragged ? dragged.includes(Number(el.dataset.visitId)) : changed) {
        el.animate([{outline:'3px solid #176ad8',outlineOffset:'1px'},{outline:'0px solid transparent',outlineOffset:'0px'}],{duration:650});
      }
    }
  }
  function navigateHistory(action: 'undo' | 'redo' | 'revert-to-solved') {
    if (action === 'revert-to-solved' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      void plan.write(action);
      return;
    }
    const before = captureStopPositions();
    void plan.write(action, undefined, false, () => requestAnimationFrame(() => animateStopMovement(before)));
  }
  useEffect(()=>{
    const keyboard=(e:KeyboardEvent)=>{if((e.target as HTMLElement).closest('input,textarea,select')||busy||activeId!=null||!solution)return;
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();const action=e.shiftKey?'redo':'undo';if(action==='undo'?solution.can_undo:solution.can_redo)navigateHistory(action);}
    };
    window.addEventListener('keydown',keyboard);return()=>window.removeEventListener('keydown',keyboard);
  },[solution,busy,activeId,plan.write]);
  async function start(options:Record<string,unknown>={}){setOptimizeOpen(false);setStarting(true);setError('');try{const result=await api<{job_id:string}>(`/projects/${project.id}/solve`,'POST',{options});setJobId(result.job_id);}catch(e){if(e instanceof ApiError&&e.code==='E_SOLVE_IN_PROGRESS'&&typeof e.detail.job_id==='string'){setJobId(e.detail.job_id);}else{setError(e instanceof Error?e.message:String(e));onError(e);}}finally{setStarting(false);}}
  const gapCache=useRef(new Map<string,Promise<{gap:number}>>());
  function bestGap(m:Landing){
    const key=JSON.stringify([solution!.id,solution!.project_version,m.driverId,m.group]);
    let pending=gapCache.current.get(key);
    if(!pending){
      pending=api<{gap:number}>(`/solutions/${solution!.id}/best-gap`,'POST',{driver_ids:[m.driverId],visit_ids:m.group},solution!.project_version);
      gapCache.current.set(key,pending);
    }
    return pending;
  }
  function atGap(m:Landing,gap:number){
    const target=m.base[gap];
    return resolveLanding(solution!,m.group,{kind:'cell',driverId:m.driverId!,visitId:target},false)!;
  }
  function mapDrop(source:number,target:number) {
    if (!solution || busy || drawing || !selected.has(source) || selected.has(target)) return null;
    const from = sourceDriver(solution,source);
    const to = sourceDriver(solution,target);
    if (from == null || to == null) return null;
    const selectedOrder = dragGroup(solution,selected,source);
    const sourceIds = new Set(selectedOrder.map(id=>owners.get(id)?.driver.id ?? null));
    if (sourceIds.has(null) || (sourceIds.size === 1 && sourceIds.has(to))) return null;
    const affected = [...new Set([to, ...[...sourceIds].filter(id=>id !== null)])];
    const moving = sourceIds.size === 1
      ? routeIds(solution.drivers.find(driver=>driver.id===from)).filter(id=>selected.has(id))
      : selectedOrder;
    const destination = solution.drivers.find(driver=>driver.id===to);
    const stop = destination?.steps.find(step=>step.visit_id===target);
    if (!destination || !stop || collaboration.foreign.drivers.has(-1) ||
        affected.some(id=>locks.get(id) || collaboration.foreign.drivers.has(id))) return null;
    if (moving.length !== selected.size || [target,...moving].some(id=>collaboration.foreign.visits.has(id))) return null;
    const landing = resolveLanding(solution,moving,{kind:'cell',driverId:to,visitId:target,after:true});
    if (!landing?.changed) return null;
    return {
      label: `${destination.name} · 插在第 ${stop.stop_number} 站后 · ${moving.length} 个停点`,
      commit: async () => {
        try {
          await collaboration.lease([...moving,target],affected);
          await plan.write('steps',landing.moves,false,undefined,solution);
        } catch (error) {
          setError(error instanceof Error ? error.message : String(error));
        } finally {
          void collaboration.release().catch(()=>{});
        }
      },
    };
  }
  function brushPlan(ids:number[]) {
    if (!solution || !ids.length) return null;
    const sources = new Map(ids.map(id => [id, owners.get(id)?.driver.id ?? null]));
    const anchor = ids.find(id => sources.get(id) != null);
    const driver = solution.drivers.find(item => item.id === sources.get(anchor ?? -1));
    if (!driver || anchor === undefined) return null;
    const kept = new Set(ids);
    const previous = routeIds(driver);
    const removed = previous.filter(id => !kept.has(id))
      .map(id => ({id, name: owners.get(id)?.step.visit?.name ?? String(id)}));
    const moves = [
      ...removed.map(({id}) => ({visit_id:id, driver_id:null})),
      ...ids.map((id,index) => ({visit_id:id, driver_id:driver.id, position:index + 1})),
    ];
    const changed = ids.length !== previous.length || ids.some((id,index) => id !== previous[index]);
    const affected = [...new Set([driver.id, ...[...sources.values()].filter(id => id !== null)])];
    const occupied = affected.some(id => locks.get(id) || collaboration.foreign.drivers.has(id)) ||
      collaboration.foreign.drivers.has(-1) || moves.some(move => collaboration.foreign.visits.has(move.visit_id));
    let totalLoad = 0;
    let transferredLoad = 0;
    const rows = ids.map((id, index) => {
      const from = solution.drivers.find(item => item.id === sources.get(id));
      const visit = from?.steps.find(step => step.visit_id === id)?.visit ?? solution.unserved.find(item => item.visit_id === id)?.visit;
      const transferred = from != null && from.id !== driver.id;
      totalLoad += visit?.load ?? 0;
      if (transferred) transferredLoad += visit?.load ?? 0;
      return {id, name: visit?.name ?? String(id), from: from?.name ?? '未分配', position: index + 1, transferred};
    });
    let blocked: string | undefined;
    if (busy || occupied) blocked = '方案正在处理，或涉及的车辆和停点已被锁定。';
    else if (driver.is_placeholder) blocked = '请选择实际司机的停点作为画线起点。';
    else if (!changed) blocked = '当前站序已符合笔迹顺序。';
    const transferredCount = rows.filter(row => row.transferred).length;
    const removedLoad = removed.reduce((sum, {id}) => sum + (owners.get(id)?.step.visit?.load ?? 0), 0);
    return {recipient: driver.name, anchor, rows, totalLoad, transferredCount, transferredLoad, removedLoad, removed, blocked, apply: async () => {
      if (blocked) return false;
      let saved = false;
      try {
        await collaboration.lease(moves.map(move => move.visit_id), affected);
        await plan.write('steps', moves, false, () => { saved = true; }, solution);
      } catch (error) {
        setError(error instanceof Error ? error.message : String(error));
      } finally {
        void collaboration.release().catch(()=>{});
      }
      return saved;
    }};
  }
  const previewKey=landing?.mode==='best' ? JSON.stringify([solution?.id,landing.driverId,landing.group]) : '';
  const [preview,setPreview]=useState<{key:string,label:string,location?:Landing}|null>(null);
  useEffect(()=>{
    if(!previewKey||!landing)return;
    let current=true;
    bestGap(landing).then(({gap})=>{
      if(current){
        const location=atGap(landing,gap);
        setPreview({key:previewKey,label:'最佳插入 · '+landingLabel(solution!,location),location});
      }
    }).catch(()=>{if(current)setPreview({key:previewKey,label:'无法计算最佳位置'});});
    return ()=>{current=false;};
  },[previewKey]);
  function candidate(e:DragMoveEvent|DragEndEvent):Landing|null{
    if(!solution||!e.over)return null;
    const vid=Number(e.active.data.current?.visitId),target=e.over.data.current as DropTarget;
    if(collaboration.foreign.drivers.has(-1)||
       ('driverId' in target&&target.driverId!=null&&collaboration.foreign.drivers.has(target.driverId)))return null;
    const origin=e.activatorEvent as PointerEvent;
    const point=typeof origin.clientX==='number'?pointer.current:null;
    const hit=point?document.elementFromPoint(point.x,point.y):null;
    const liveTarget=hit?.closest('[data-drop-id="'+CSS.escape(String(e.over.id))+'"]');
    // A pending scroll can leave dnd-kit's last collision one row behind the pointer.
    if(point&&!liveTarget)return null;
    const rect=liveTarget?.getBoundingClientRect()??e.over.rect;
    const x=point?.x??(e.active.rect.current.translated?.left??0)+(e.active.rect.current.translated?.width??0)/2;
    const y=point?.y??(e.active.rect.current.translated?.top??0)+(e.active.rect.current.translated?.height??0)/2;
    const span=Math.max(1,(target.endMin??solution.timeline.end_min)-(target.startMin??solution.timeline.start_min));
    const minute=(target.startMin??solution.timeline.start_min)+(x-rect.left)*span/Math.max(1,rect.width);
    // The pointer's half of the target picks the edge; an explicit popover edge overrides it inside resolveLanding.
    const after=target.axis==='y'?y>rect.top+rect.height/2:x>rect.left+rect.width/2;
    const result=resolveLanding(solution,dragGroup(solution,selected,vid),target,after,minute);
    if(result && (target.kind==='best'||target.kind==='optimize'))result.mode=target.kind;
    return result;
  }
  const clear=()=>{setActiveId(null);setLanding(null);setGroup([]);};
  const activeName=solution?.drivers.flatMap(d=>d.steps).find(s=>s.visit_id===activeId)?.visit?.name??solution?.unserved.find(u=>u.visit_id===activeId)?.visit?.name;
  const managePanel=manage&&<section className="manage-panel" role="region" aria-label={manageTitle}>
    <header><strong>{manageTitle}</strong><button className="manage-back" onClick={onBack}>{manageBackLabel}</button></header>
    <div className="manage-body">{manage}</div>
  </section>;
  // dnd-kit's default 20% band covers the last fully visible driver row, so resting on it scrolls
  // the row out from under the pointer and the drop lands on nothing.
  const update = plan.externalUpdate;
  const changedStops = useMemo(()=>{
    if(!update)return [];
    const previous = new Map(update.before?.drivers.flatMap(d=>d.steps.map(s=>[s.visit_id,`${d.id}:${s.stop_number}:${s.start_min}`] as const)));
    return update.after.drivers.flatMap(d=>d.steps.filter(s=>s.visit_id!=null &&
      previous.get(s.visit_id)!==`${d.id}:${s.stop_number}:${s.start_min}`).map(s=>s.visit_id!));
  },[update]);
  useEffect(()=>{
    if(!update || update.after.id!==solution?.id || !changedStops.length ||
       window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;
    const ids=new Set(changedStops.map(String));
    const seen=new WeakSet<HTMLElement>();
    const animations: Animation[]=[];
    const root=document.querySelector('.map-split');
    if(!root)return;
    const highlight=()=>{
      for(const el of root.querySelectorAll<HTMLElement>('.gantt-block[data-visit-id],.dispatch-marker[data-visit-id]')){
        if(!ids.has(el.dataset.visitId??'') || seen.has(el))continue;
        seen.add(el);
        const target=el.querySelector('.map-stop')??el;
        animations.push(target.animate([
          {outline:'3px solid #137cb4',outlineOffset:'3px',filter:'drop-shadow(0 0 5px #1388ef)'},
          {outline:'2px solid #137cb4',outlineOffset:'6px',offset:.65},
          {outline:'0px solid transparent',outlineOffset:'8px',filter:'none'},
        ],{duration:2400,easing:'ease-out'}));
      }
    };
    highlight();
    const observer=new MutationObserver(highlight);
    observer.observe(root,{childList:true,subtree:true});
    const timer=window.setTimeout(()=>observer.disconnect(),1400);
    return ()=>{window.clearTimeout(timer);observer.disconnect();animations.forEach(animation=>animation.cancel());};
  },[update,solution?.id,changedStops]);
  const agent = plan.agentActivity;
  const saved = solution?.drivers.reduce((n,d)=>n+d.steps.filter(s=>s.visit_id!=null).length,0) ?? 0;
  const total = saved + (solution?.unserved.length??0);
  const agentPhases = {preparing:'准备分单',assigning:'分配停点',optimizing:'调整单车路线',completed:'已完成，可接手',paused:'已暂停'};
  const running = agent && ['preparing','assigning','optimizing'].includes(agent.phase);
  const localTitle = localNotice && localNotice.solutionId===solution?.id ? localNotice.title : null;
  const activityTitle = localTitle || (agent
    ? [`Agent ${agentPhases[agent.phase]}`,agent.driver,agent.batches ? `第 ${agent.batch}/${agent.batches} 批` : ''].filter(Boolean).join(' · ')
    : '外部方案已同步');
  const activity = (agent || update || localTitle) && <div className={`agent-activity${running?' is-running':''}`} title={[activityTitle,agent?.note].filter(Boolean).join(' · ')} role="status" aria-live="polite">
    <div key={`${solution?.id}:${activityTitle}`} className="agent-activity-message">
      <span className="agent-activity-dot" aria-hidden="true"/>
      <span>{activityTitle}</span>
    </div>
    <small>{saved}/{total} 站 · v{solution?.version_no??'—'}{update?.after.id===solution?.id && changedStops.length>0 ? ` · 已更新 ${changedStops.length} 站` : ''}</small>
    <progress value={saved} max={Math.max(total,1)} aria-label="已分配停点"/>
  </div>;
  useEffect(()=>{
    if(localNotice && solution?.id!==localNotice.solutionId)setLocalNotice(null);
  },[localNotice,solution?.id]);
  const personal=collaboration.state.enabled;
  const history = <PlanHistory activity={activity} personal={personal}
    canUndo={personal?collaboration.state.can_undo:solution?.can_undo} canRedo={personal?collaboration.state.can_redo:solution?.can_redo}
    canRevert={solution?.can_revert} busy={busy} act={navigateHistory}/>;
  const driverLocationWarnings = solution?.warnings.filter(w => ['DRIVER_LOCATION_MISSING','DRIVER_LOCATION_STALE'].includes(w.code)) ?? [];
  return <DndContext sensors={sensors} collisionDetection={collision} measuring={measuring} autoScroll={{threshold:{x:0.05,y:0.06}}}
    onDragStart={e=>{
      gapCache.current.clear();startFrames();
      const id=Number(e.active.data.current?.visitId),ids=solution?dragGroup(solution,selected,id):[id];
      setActiveId(id);setGroup(ids);setLanding(null);setError('');
      dragLease.current=collaboration.lease(ids).then(()=>true,e=>{setError(e instanceof Error?e.message:String(e));return false;});
    }}
    onDragMove={e=>{const m=candidate(e);setLanding(old=>JSON.stringify(old)===JSON.stringify(m)?old:m);}}
    onDragOver={e=>{if(e.over){const m=candidate(e as DragMoveEvent);setLanding(m);}else setLanding(null);}}
    onDragCancel={()=>{stopFrames();clear();void collaboration.release().catch(()=>{});}} onDragEnd={async e=>{stopFrames();const released=performance.now();
      const before = captureStopPositions();
      let m=candidate(e);
      const optimize=m?.mode==='optimize';
      try {
        if(!await dragLease.current||!solution||!m||(!m.changed&&!optimize&&m.mode!=='best'))return;
        // Extend the lease to the destination before computing a preview or submitting.
        await collaboration.lease(m.group,m.driverId==null?[]:[m.driverId]);
        if(m.mode==='best')m=atGap(m,(await bestGap(m)).gap);
        const destination=m;
        if(destination.changed||optimize)await plan.write('steps',destination.moves,optimize,
          ()=>requestAnimationFrame(()=>animateStopMovement(before,destination.group)),solution);
      } catch(error) {
        setError(error instanceof Error?error.message:String(error));
      } finally {
        clear();
        void collaboration.release().catch(()=>{});
        requestAnimationFrame(()=>requestAnimationFrame(()=>console.debug('dispatch-drop',JSON.stringify({stable_ms:performance.now()-released}))));
      }
    }}>
    <TimelineToolbar tabs={<div className="plan-tabs" role="tablist">{[['timeline','TIMELINE'],['dispatch','DISPATCH'],['matrix','矩阵（增强）']].map(([key,label])=><button role="tab" aria-selected={view===key} key={key} onClick={()=>setView(key)}>{label}</button>)}</div>}
      onExport={onExport} expanded={expanded} setExpanded={setExpanded}
      showDistance={showDistance} onShowDistance={setShowDistance}
      online={personal?collaboration.state.accounts??[]:undefined}/>
    {(error||plan.error)&&<ViewState kind="error" hint="请检查当前方案，刷新后再试。">{plan.error||error}</ViewState>}
    {collaboration.gone&&<ViewState kind="error" hint="该项目已被删除。请从项目列表重新进入；此页面已停止刷新。">项目不存在或已被删除</ViewState>}
    {driverLocationWarnings.length > 0 && <ViewState kind="error" hint={driverLocationWarnings[0].detail}>
      {driverLocationWarnings.length} 条路线的起终点待核对
    </ViewState>}
    {plan.busy&&<p role="status">正在保存方案…</p>}
    {renderingSolutionId!=null?<p role="status">方案渲染中…</p>:jobId&&<p role="status">{job?phases[job.progress.phase]||job.progress.phase:'准备求解'}{job?` · ${job.progress.done}/${job.progress.total}`:''}</p>}
    {solution?<>
      {(view!=='timeline'||manage)&&history}
      {(view==='timeline'||manage)&&<MapSplit projectId={project.id} lasso={drawing||brushOpen} expanded={expanded} history={manage?undefined:history}
        details={!manage&&detailVisit&&<StopDetails key={detailVisit.id} visit={detailVisit} owner={detailOwner?.driver} sequence={detailOwner?.step.stop_number} drivers={drivers} busy={busy} onDelete={()=>{if(confirm('从项目删除停点 '+detailVisit.name+'？'))void deleteSelected([detailVisit.id]);}} onClose={closeStop} onEdit={()=>setEditing(true)} hidden={hiddenStops.has(detailVisit.id)} onToggleHidden={()=>toggleStop(detailVisit.id)} distanceKm={detailOwner?.step.distance_km} distanceUnit={settings.distance_unit} onLocate={()=>locateStop(detailVisit.id)} onLocateRoute={()=>detailOwner&&locateRoute(detailOwner.driver.id)} onAssign={driver_id=>void plan.write('steps',[{visit_id:detailVisit.id,driver_id}])}/>}
        map={<MapPanel onHover={hoverStop} ref={mapRef} project={project} solution={solution} selected={selected} onSelect={mapSelect} busy={busy} write={plan.write} onDelete={deleteSelected} onStopClick={openMapStop} mapDrop={mapDrop} brushPlan={brushPlan} onRendered={rendered} drawing={drawing} onDrawingChange={changeDrawing} onBrushOpenChange={changeBrush} hidden={hidden} onLocate={locateStop} onShowRoute={toggleDriver} road={activeId==null&&roadDriver!=null?{driverId:roadDriver,data:roadData&&roadData.solution_id===solution.id&&roadData.driver_id===roadDriver?roadData:null,loading:roadLoading,error:roadError}:null} onRoadClose={()=>setRoadDriver(null)} overlayDrivers={activeId==null&&showRoads?roadOverlay:null} showRoads={showRoads} onShowRoadsChange={setShowRoads} onTacApplied={()=>{void plan.reload().then(next=>{if(next)plan.acceptLocal(next);return changedRef.current();}).catch(onError);}}/>}>
        <UnservedRail ref={railRef} solution={solution} selected={selected} busy={busy} onSelect={openStop} onOpen={()=>setDrawerOpen(!drawerOpen)} drawerOpen={drawerOpen} group={group} occupiedVisits={collaboration.foreign.visits}/>
        <Gantt onHover={hoverStop} ref={ganttRef} projectId={project.id} distanceUnit={settings.distance_unit} solution={solution} expanded={expanded} selected={selected} onSelect={(id,shift,toggle)=>{openStop(id,shift,toggle);if(!shift&&!toggle)requestAnimationFrame(()=>mapRef.current?.locateStop(id));}} busy={busy} showDistance={showDistance} hideEmpty={hideEmpty} hiddenDrivers={hiddenDrivers} occupiedDrivers={collaboration.foreign.drivers} locks={locks} onToggleLock={toggleLock} savingLock={savingLock} onToggleDriver={toggleDriver} onToggleAllDrivers={toggleAllDrivers} suspended={!!manage} insertion={previewKey?(preview?.key===previewKey?preview.location:null):landing?.mode==='optimize'?null:landing} group={group} onRouteAction={routeAction}/>
        {drawerOpen&&<UnservedDrawer ref={drawerRef} solution={solution} selected={selected} busy={busy} detail={item=>reasonDetail(item.detail,solution)} onSelect={openStop} onClose={()=>setDrawerOpen(false)} onForceAll={()=>void plan.write('force-schedule-all')} group={group} occupiedVisits={collaboration.foreign.visits}/>}
        {managePanel}
      </MapSplit>}
      {view==='dispatch'&&!manage&&<DispatchTable project={project} solution={solution} changed={changed} onError={onError} onSwap={swapRoutes}/>}
      {view==='matrix'&&!manage&&<DispatchMatrix solution={solution} selected={selected} onSelect={select} busy={busy}/>}
      <PlanFooter solution={solution} distanceUnit={settings.distance_unit} timeUnit={settings.time_unit} warningText={warningText} hideEmpty={hideEmpty} onHideEmpty={changeHideEmpty}
        showOptimize={view==='timeline'} optimizeLabel={optimizeLabel} optimizeDisabled={optimizeDisabled} optimizeHint={optimizeHint}
        onOptimize={()=>{if(mixed)setLocalTargets(new Set(drivers.map(d=>d.id)));else void plan.write('optimize-routes',{driver_ids:selectedDrivers});}}
        busy={busy} onReoptimize={()=>setOptimizeOpen(true)} onDispatch={()=>setView('dispatch')} onWarningSelect={openStop}/>
    </>:plan.loading?<ViewState kind="loading">加载路线…</ViewState>:manage?<div className="manage-solo">{managePanel}</div>:<ViewState kind="empty" hint="导入停点与司机后，可圈选分配或者重新优化。">尚未生成路线</ViewState>}
    {localTargets&&<div className="modal-backdrop"><div className="modal local-optimize" role="dialog" aria-modal="true" aria-label="选择参与分配的司机">
      <h2>选择参与分配的司机</h2><p>{selectedIds.length} 个选中停点。已分配停点的原司机须保留，以便移动停点后重算该路线。</p>
      {drivers.map(d=><label key={d.id}><input type="checkbox" checked={localTargets.has(d.id)} disabled={requiredDrivers.has(d.id)} onChange={e=>{
        const checked=e.target.checked;setLocalTargets(previous=>{const next=new Set(previous);if(checked)next.add(d.id);else next.delete(d.id);return next;});
      }}/>{d.name}{requiredDrivers.has(d.id)?'（原司机）':''}</label>)}
      <div><button className="primary" disabled={!localTargets.size||busy} onClick={()=>{void plan.write('assign-and-optimize',{visit_ids:selectedIds,driver_ids:[...localTargets]});setLocalTargets(null);}}>分配并优化</button> <button onClick={()=>setLocalTargets(null)}>取消</button></div>
    </div></div>}
    {swapSource&&<div className="modal-backdrop"><div className="modal swap-route" role="dialog" aria-modal="true" aria-label="交换整条路线">
      <h2>交换整条路线</h2>
      <p>{swapSource.name}（{stopCount(swapSource)} 停）与所选司机整体互换停点，两车各自的站序保持不变。</p>
      <ul className="swap-options">{drivers.filter(d=>d.id!==swapSource.id).map(d=><li key={d.id}>
        <button disabled={busy||(stopCount(swapSource)===0&&stopCount(d)===0)} title={stopCount(swapSource)===0&&stopCount(d)===0?'两条路线均为空，无需交换':undefined}
          onClick={()=>{setSwapFor(null);void swapRoutes(swapSource.id,d.id);}}><strong>{d.name}</strong><small>{stopCount(d)} 停</small></button>
      </li>)}</ul>
      <div><button onClick={()=>setSwapFor(null)}>取消</button></div>
    </div></div>}
    {editing&&detailVisit&&solution&&<StopEditDialog key={detailVisit.id} visit={detailVisit} project={{...project,version:solution.project_version}} changed={async()=>{await changed();await plan.reload();}} onError={onError} onClose={()=>setEditing(false)} onOptimize={setJobId}/>}
    {optimizeOpen&&<OptimizeDialog projectId={project.id} onSubmit={options=>void start(options)} onClose={()=>setOptimizeOpen(false)} onError={onError}/>}
    <DragOverlay dropAnimation={null} style={{pointerEvents:'none'}}>{activeId!=null&&<div className="drag-overlay">{group.length>1?<strong>{group.length} 个停点成组</strong>:null}{activeName??activeId}{landing&&<small>{previewKey?(preview?.key===previewKey?preview.label:'正在计算最佳位置…'):landingLabel(solution!,landing)}</small>}</div>}</DragOverlay>
  </DndContext>;
}
