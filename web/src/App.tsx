import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import SessionGate from "./components/SessionGate";
import { api, ApiError } from './api';
import { Project, GeoProvince } from './types';
import PageLayout from './components/PageLayout';
import type { EngineCatalog } from './branding';
import type {PlanningHandoff} from './pages/QuickPlanning';
import Projects from './pages/Projects';
import Provinces from './pages/Provinces';
import ViewState from './components/ViewState';
import { hrefFor, isManagement, parseHash, provincesRoute, cityRoute, citySettingsRoute, settingsHistoryState, sameRoute, type ProjectView, type Route } from './lib/route';
import { resolveCity } from './lib/geo';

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
  const [route,setRoute]=useState<Route>(()=>parseHash(location.hash,history.state?.settingsReturn));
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
  const [geo,setGeo]=useState<GeoProvince[]>();
  const projectId = route.view === 'city-settings' ? route.returnTo?.project ?? null : route.project;
  const settingsProject = route.view === 'city-settings' && project?.id === projectId && project.city_code === route.city ? project : null;

  useEffect(()=>{
    let active=true;
    api<EngineCatalog>('/engines').then(value=>{if(active)setEngines(value);})
      .catch(()=>{if(active)setEngineStatusUnavailable(true);});
    return()=>{active=false;};
  },[]);

  useEffect(()=>{
    let active=true;
    api<GeoProvince[]>('/geo/provinces').then(value=>{if(active)setGeo(value);})
      .catch(value=>{if(active){setGeo([]);setError(value instanceof Error?value.message:String(value));}});
    return()=>{active=false;};
  },[]);

  useEffect(()=>{
    localStorage.setItem(PAGE_ZOOM_KEY, String(pageZoom));
    const frame=requestAnimationFrame(()=>window.dispatchEvent(new Event('resize')));
    return()=>cancelAnimationFrame(frame);
  },[pageZoom]);

  useEffect(()=>{
    const sync=()=>{
      const previous=routeRef.current, next=parseHash(location.hash,history.state?.settingsReturn);
      if(sameRoute(previous,next))return;
      if(previous.view==='planning'&&!canLeavePlanning()){history.pushState(null,'',hrefFor(previous));return;}
      if(previous.view==='quick-planning'&&!canLeaveQuickPlanning()){history.pushState(null,'',hrefFor(previous));return;}
      if(next.view!=='planning') setHandoff(undefined);
      planningDirty.current=false;quickPlanningDirty.current=false;setRoute(next);
    };
    window.addEventListener('popstate',sync);window.addEventListener('hashchange',sync);
    return()=>{window.removeEventListener('popstate',sync);window.removeEventListener('hashchange',sync);};
  },[]);

  useEffect(()=>{
    if(!('city' in route)||geo===undefined)return;
    if(resolveCity(geo,route.city))return;
    history.replaceState(null,'',hrefFor(provincesRoute));
    setRoute(provincesRoute);
  },[route,geo]);

  const navigate=useCallback((view:ProjectView|'projects'|'planning'|'quick-planning',replace=false)=>{
    setError('');
    const previous=routeRef.current;
    if(previous.view==='planning'&&!canLeavePlanning())return;
    if(previous.view==='quick-planning'&&!canLeaveQuickPlanning())return;
    planningDirty.current=false;quickPlanningDirty.current=false;
    if(view!=='planning') setHandoff(undefined);
    let next: Route;
    const contextId = previous.view === 'city-settings'
      ? project?.city_code === previous.city && project.id === previous.returnTo?.project ? project.id : null
      : previous.project;
    if (view === 'projects') {
      if (previous.project!=null&&project?.city_code) next = cityRoute(project.city_code);
      else if ('city' in previous) next = cityRoute(previous.city);
      else next = provincesRoute;
    } else if (view === 'settings') {
      if (previous.view === 'city-settings') return;
      const code = 'city' in previous ? previous.city : project?.city_code;
      if (!code) return;
      next = citySettingsRoute(code, previous.project != null ? previous : undefined);
    } else if (view === 'planning' || view === 'quick-planning') {
      next = {project: null, view};
    } else if (view === 'upload' && (previous.view === 'stops' || previous.view === 'drivers')) {
      next = {project: previous.project, view, uploadKind: previous.view === 'stops' ? 'visits' : 'drivers'};
    } else {
      if (contextId == null) return;
      next = {project: contextId, view};
    }
    if(sameRoute(previous,next))return;
    const state=settingsHistoryState(next);
    history[replace?'replaceState':'pushState'](state && !replace ? {...state,settingsBack:true} : state,'',hrefFor(next));
    setRoute(next);
  },[project]);

  const openCity=useCallback((code:string)=>{
    const next=cityRoute(code);
    if(sameRoute(routeRef.current,next))return;
    setError('');
    history.pushState(null,'',hrefFor(next));setRoute(next);
  },[]);

  const openProvinces=useCallback(()=>{
    if(sameRoute(routeRef.current,provincesRoute))return;
    setError('');
    history.pushState(null,'',hrefFor(provincesRoute));setRoute(provincesRoute);
  },[]);

  useEffect(()=>{
    if(projectId==null){setProject(null);setLoadedId(null);return;}
    if(loadedId===projectId)return;
    let active=true;
    api<Project>(`/projects/${projectId}`).then(value=>{if(active){setProject(value);setLoadedId(value.id);}})
      .catch(e=>{
        if(!active)return;
        const current=routeRef.current;
        const next=current.view==='city-settings' ? citySettingsRoute(current.city) : provincesRoute;
        setError(e instanceof Error?e.message:String(e));setProject(null);setLoadedId(null);
        history.replaceState(null,'',hrefFor(next));setRoute(next);
      });
    return()=>{active=false;};
  },[projectId,loadedId]);

  useEffect(()=>{
    if(route.view!=='settings'||project?.id!==route.project)return;
    const next=project.city_code ? citySettingsRoute(project.city_code,{project:project.id,view:'plan'}) : provincesRoute;
    history.replaceState(settingsHistoryState(next),'',hrefFor(next));
    setRoute(next);
  },[route,project]);

  const refresh=useCallback(async()=>{
    if(route.project==null)return;
    setProject(await api<Project>(`/projects/${route.project}`));
  },[route.project]);

  // The workbench stays mounted across management views, so an input edit has to push the plan
  // to re-read: its If-Match version would otherwise be stale on the next drag.
  const inputsChanged=useCallback(async()=>{await refresh();setInputKey(k=>k+1);},[refresh]);

  function onError(value:unknown){setError(value instanceof Error?value.message:String(value));if(value instanceof ApiError&&value.status===409&&['E_VERSION_CONFLICT','E_INPUT_CHANGED'].includes(value.code)){void refresh().catch(()=>{});setRefreshKey(k=>k+1);}}

  const shadowProjectId=project?.city_code==='montreal' && project.id===projectId ? project.id : null;
  const lastRecordedTrip=useRef<number|null>(null);
  useEffect(()=>{
    if(lastRecordedTrip.current===shadowProjectId)return;
    lastRecordedTrip.current=shadowProjectId;
    if(shadowProjectId==null)return;
    void api(`/projects/${shadowProjectId}/shadow-observations`, 'POST', {kind:'trip_open'})
      .catch(error=>{
        if(lastRecordedTrip.current===shadowProjectId)lastRecordedTrip.current=null;
        console.warn('Shadow trip capture failed', error);
      });
  },[shadowProjectId]);

  const open=(p:Project,upload?:boolean)=>{
    setProject(p);setLoadedId(p.id);setError('');
    const next:Route={project:p.id,view:upload?'upload':'plan'};
    history.pushState(null,'',hrefFor(next));setRoute(next);
  };

  // A 404 from the open project means it was deleted in another window: leave the
  // stale workbench and say why instead of leaving the page on dead data.
  const projectGone=useCallback(()=>{
    navigate('projects',true);
    setError('该项目已被删除，已返回项目列表。');
  },[navigate]);

  const management=project&&isManagement(route.view as ProjectView)?route.view as ProjectView:null;
  const uploadKind = route.view === 'upload' ? route.uploadKind : undefined;
  const uploadSource = uploadKind === 'visits' ? 'stops' : uploadKind === 'drivers' ? 'drivers' : undefined;
  const manageTitle = uploadSource === 'stops' ? '导入停点' : uploadSource === 'drivers' ? '导入司机表' : MANAGE_TITLE[management ?? ''] ?? '';
  const manageNode=management==='drivers'?<Drivers project={project!} onError={onError} changed={inputsChanged}/>
    :management==='stops'?<Stops key={project!.id} project={project!} changed={inputsChanged} onError={onError} onOptimize={()=>navigate('plan')}/>
    :management==='upload'?<Upload key={`${project!.id}:${uploadKind ?? 'any'}`} project={project!} fixedKind={uploadKind} onError={onError} complete={async kind=>{await inputsChanged();navigate(kind==='visits'?'stops':'drivers');}}/>
    :null;
  const city = 'city' in route ? resolveCity(geo, route.city) : null;
  const cityCode = city?.code ?? (project?.id===route.project ? project?.city_code : null);
  function backFromSettings() {
    if (route.view!=='city-settings') return;
    const next=settingsProject && route.returnTo ? route.returnTo : cityRoute(route.city);
    setError('');
    if (settingsProject && history.state?.settingsBack) {
      history.back();
      return;
    }
    history.replaceState(null,'',hrefFor(next));
    setRoute(next);
  }

  return <PageLayout view={uploadSource ?? route.view} uploading={route.view==='upload'} project={route.project==null ? settingsProject : project} cityCode={cityCode} navigate={navigate} zoom={pageZoom} onZoom={setPageZoom} engine={engines?.local}>
    <Suspense fallback={<ViewState kind="loading">正在加载页面…</ViewState>}>
    {error&&<ViewState kind="error" hint="请按提示检查数据或刷新后重试。若仍失败，可在设置下载诊断包。">{error}</ViewState>}
    {route.view==='provinces'&&<Provinces provinces={geo} onOpenCity={openCity}/>}
    {route.view==='city'&&(city
      ? <Projects city={city} refreshKey={refreshKey} onError={onError} open={open} onBack={openProvinces}
          onPlanning={()=>navigate('planning')} onQuickPlanning={()=>navigate('quick-planning')}/>
      : <ViewState kind="loading">加载城市…</ViewState>)}
    {route.view==='planning'&&<Planning handoff={handoff} onDirty={dirty=>{planningDirty.current=dirty;}}/>}
    {route.view==='quick-planning'&&<QuickPlanning onDirty={dirty=>{quickPlanningDirty.current=dirty;}} onOpenPlanning={draft=>{quickPlanningDirty.current=false;setHandoff(draft);navigate('planning');}}/>}
    {project&&route.project!=null&&route.view!=='export'&&route.view!=='settings'&&
      <Timeline key={project.id} project={project} changed={refresh} inputKey={inputKey} onError={onError} onExport={()=>navigate('export')}
        onProjectGone={projectGone}
        manage={manageNode} manageTitle={manageTitle} onBack={()=>navigate(uploadSource ?? 'plan')}
        manageBackLabel={uploadSource === 'stops' ? '返回停点' : uploadSource === 'drivers' ? '返回司机' : undefined}/>}
    {route.view==='city-settings'&&(city
      ? <Settings key={city.code} city={city} onBack={backFromSettings} backToProject={Boolean(settingsProject)} engines={engines} engineStatusUnavailable={engineStatusUnavailable}/>
      : <ViewState kind="loading">加载城市…</ViewState>)}
    {project&&project.id===route.project&&route.view==='export'&&(route.reviewId
      ? <EngineReview key={route.reviewId} projectId={project.id} reviewId={route.reviewId}/>
      : <Export key={project.id} project={project} onError={onError}/>)}
    {route.project!=null&&!project&&!error&&<ViewState kind="loading">加载项目…</ViewState>}
    </Suspense>
  </PageLayout>;
}
