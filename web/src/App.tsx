import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import SessionGate from "./components/SessionGate";
import { api, ApiError } from './api';
import { Project } from './types';
import PageLayout from './components/PageLayout';
import type { EngineCatalog } from './branding';
import type {PlanningHandoff} from './pages/QuickPlanning';
import Projects from './pages/Projects';
import ViewState from './components/ViewState';
import { hrefFor, isManagement, parseHash, projectList, sameRoute, type ProjectView, type Route } from './lib/route';

const Planning = lazy(() => import('./pages/Planning'));
const QuickPlanning = lazy(() => import('./pages/QuickPlanning'));
const Timeline = lazy(() => import('./pages/Timeline'));
const Settings = lazy(() => import('./pages/Settings'));
const Export = lazy(() => import('./pages/Export'));
const EngineReview = lazy(() => import('./pages/EngineReview'));
const Upload = lazy(() => import('./pages/Upload'));
const Drivers = lazy(() => import('./pages/Drivers'));
const Stops = lazy(() => import('./pages/Stops'));

const MANAGE_TITLE: Record<string, string> = {drivers: '司机班次', stops: '停点清单', upload: '导入数据'};
const PAGE_ZOOM_KEY = 'chrisdispatch.pageZoom';

function readPageZoom() {
  const value = Number(localStorage.getItem(PAGE_ZOOM_KEY) ?? 80);
  return Number.isFinite(value) ? Math.max(60, Math.min(120, Math.round(value / 10) * 10)) : 80;
}

export default function App(){
  return <SessionGate><Workspace /></SessionGate>;
}

function Workspace(){
  const [route,setRoute]=useState<Route>(()=>parseHash(location.hash));
  const [pageZoom,setPageZoom]=useState(readPageZoom);
  const planningDirty=useRef(false);
  const [handoff,setHandoff] = useState<PlanningHandoff>();
  const quickPlanningDirty=useRef(false);
  const canLeavePlanning=()=>!planningDirty.current||window.confirm('离开后本次规划会清空。确定离开？');
  const canLeaveQuickPlanning=()=>!quickPlanningDirty.current||window.confirm('离开后快速规划会清空。确定离开？');
  const routeRef=useRef(route);routeRef.current=route;
  const [project,setProject]=useState<Project|null>(null),[error,setError]=useState(''),[refreshKey,setRefreshKey]=useState(0);
  const [loadedId,setLoadedId]=useState<number|null>(null);
  const [inputKey,setInputKey]=useState(0);
  const [engines,setEngines]=useState<EngineCatalog>();
  const [engineStatusUnavailable,setEngineStatusUnavailable]=useState(false);

  useEffect(()=>{
    let active=true;
    api<EngineCatalog>('/engines').then(value=>{if(active)setEngines(value);})
      .catch(()=>{if(active)setEngineStatusUnavailable(true);});
    return()=>{active=false;};
  },[]);

  useEffect(()=>{
    localStorage.setItem(PAGE_ZOOM_KEY, String(pageZoom));
    const frame=requestAnimationFrame(()=>window.dispatchEvent(new Event('resize')));
    return()=>cancelAnimationFrame(frame);
  },[pageZoom]);

  useEffect(()=>{
    const sync=()=>{
      const previous=routeRef.current, next=parseHash(location.hash);
      if(sameRoute(previous,next))return;
      if(previous.view==='planning'&&!canLeavePlanning()){history.pushState(null,'',hrefFor(previous));return;}
      if(previous.view==='quick-planning'&&!canLeaveQuickPlanning()){history.pushState(null,'',hrefFor(previous));return;}
      if(next.view!=='planning') setHandoff(undefined);
      planningDirty.current=false;quickPlanningDirty.current=false;setRoute(next);
    };
    window.addEventListener('popstate',sync);window.addEventListener('hashchange',sync);
    return()=>{window.removeEventListener('popstate',sync);window.removeEventListener('hashchange',sync);};
  },[]);

  const navigate=useCallback((view:ProjectView|'projects'|'planning'|'quick-planning',replace=false)=>{
    setError('');
    const previous=routeRef.current;
    if(previous.view==='planning'&&!canLeavePlanning())return;
    if(previous.view==='quick-planning'&&!canLeaveQuickPlanning())return;
    planningDirty.current=false;quickPlanningDirty.current=false;
    if(view!=='planning') setHandoff(undefined);
    let next: Route;
    if (view === 'projects' || view === 'planning' || view === 'quick-planning') {
      next = {project: null, view};
    } else if (view === 'upload' && (previous.view === 'stops' || previous.view === 'drivers')) {
      next = {project: previous.project, view, uploadKind: previous.view === 'stops' ? 'visits' : 'drivers'};
    } else {
      next = {project: previous.project!, view};
    }
    if(sameRoute(previous,next))return;
    history[replace?'replaceState':'pushState'](null,'',hrefFor(next));
    setRoute(next);
  },[]);

  useEffect(()=>{
    if(route.project==null){setProject(null);setLoadedId(null);return;}
    if(loadedId===route.project)return;
    let active=true;
    api<Project>(`/projects/${route.project}`).then(value=>{if(active){setProject(value);setLoadedId(value.id);}})
      .catch(e=>{if(!active)return;setError(e instanceof Error?e.message:String(e));setProject(null);setLoadedId(null);history.replaceState(null,'',hrefFor(projectList));setRoute(projectList);});
    return()=>{active=false;};
  },[route.project,loadedId]);

  const refresh=useCallback(async()=>{
    if(route.project==null)return;
    setProject(await api<Project>(`/projects/${route.project}`));
  },[route.project]);

  // The workbench stays mounted across management views, so an input edit has to push the plan
  // to re-read: its If-Match version would otherwise be stale on the next drag.
  const inputsChanged=useCallback(async()=>{await refresh();setInputKey(k=>k+1);},[refresh]);

  function onError(value:unknown){setError(value instanceof Error?value.message:String(value));if(value instanceof ApiError&&value.status===409&&['E_VERSION_CONFLICT','E_INPUT_CHANGED'].includes(value.code)){void refresh().catch(()=>{});setRefreshKey(k=>k+1);}}

  const open=(p:Project,upload?:boolean)=>{
    setProject(p);setLoadedId(p.id);setError('');
    const next:Route={project:p.id,view:upload?'upload':'plan'};
    history.pushState(null,'',hrefFor(next));setRoute(next);
  };

  const management=project&&isManagement(route.view as ProjectView)?route.view as ProjectView:null;
  const uploadKind = route.view === 'upload' ? route.uploadKind : undefined;
  const uploadSource = uploadKind === 'visits' ? 'stops' : uploadKind === 'drivers' ? 'drivers' : undefined;
  const manageTitle = uploadSource === 'stops' ? '导入停点' : uploadSource === 'drivers' ? '导入司机表' : MANAGE_TITLE[management ?? ''] ?? '';
  const manageNode=management==='drivers'?<Drivers project={project!} onError={onError} changed={inputsChanged}/>
    :management==='stops'?<Stops key={project!.id} project={project!} changed={inputsChanged} onError={onError} onOptimize={()=>navigate('plan')}/>
    :management==='upload'?<Upload key={`${project!.id}:${uploadKind ?? 'any'}`} project={project!} fixedKind={uploadKind} onError={onError} complete={async kind=>{await inputsChanged();navigate(kind==='visits'?'stops':'drivers');}}/>
    :null;

  return <PageLayout view={uploadSource ?? route.view} uploading={route.view==='upload'} project={project} navigate={navigate} zoom={pageZoom} onZoom={setPageZoom} engine={engines?.local}>
    <Suspense fallback={<ViewState kind="loading">正在加载页面…</ViewState>}>
    {error&&<ViewState kind="error" hint="请按提示检查数据或刷新后重试。若仍失败，可在设置下载诊断包。">{error}</ViewState>}
    {route.view==='projects'&&<Projects refreshKey={refreshKey} onError={onError} open={open} onPlanning={()=>navigate('planning')} onQuickPlanning={()=>navigate('quick-planning')}/>}
    {route.view==='planning'&&<Planning handoff={handoff} onDirty={dirty=>{planningDirty.current=dirty;}}/>}
    {route.view==='quick-planning'&&<QuickPlanning onDirty={dirty=>{quickPlanningDirty.current=dirty;}} onOpenPlanning={draft=>{quickPlanningDirty.current=false;setHandoff(draft);navigate('planning');}}/>}
    {project&&route.project!=null&&route.view!=='export'&&route.view!=='settings'&&
      <Timeline key={project.id} project={project} changed={refresh} inputKey={inputKey} onError={onError} onExport={()=>navigate('export')}
        manage={manageNode} manageTitle={manageTitle} onBack={()=>navigate(uploadSource ?? 'plan')}
        manageBackLabel={uploadSource === 'stops' ? '返回停点' : uploadSource === 'drivers' ? '返回司机' : undefined}/>}
    {project&&route.view==='settings'&&<Settings project={project} changed={refresh} onError={onError}
      engines={engines} engineStatusUnavailable={engineStatusUnavailable}/>}
    {project&&project.id===route.project&&route.view==='export'&&(route.reviewId
      ? <EngineReview key={route.reviewId} projectId={project.id} reviewId={route.reviewId}/>
      : <Export key={project.id} project={project} onError={onError}/>)}
    {route.project!=null&&!project&&!error&&<ViewState kind="loading">加载项目…</ViewState>}
    </Suspense>
  </PageLayout>;
}
