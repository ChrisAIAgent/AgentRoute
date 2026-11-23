import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError } from './api';
import { Project } from './types';
import PageLayout from './components/PageLayout';
import Planning from './pages/Planning';
import Projects from './pages/Projects';
import Drivers from './pages/Drivers';
import Stops from './pages/Stops';
import Upload from './pages/Upload';
import Timeline from './pages/Timeline';
import Settings from './pages/Settings';
import Export from './pages/Export';
import ViewState from './components/ViewState';
import { hrefFor, isManagement, parseHash, projectList, sameRoute, type ProjectView, type Route } from './lib/route';

const MANAGE_TITLE: Record<string, string> = {drivers: '司机班次', stops: '停点清单', upload: '导入数据'};

export default function App(){
  const [route,setRoute]=useState<Route>(()=>parseHash(location.hash));
  const planningDirty=useRef(false);
  const canLeavePlanning=()=>!planningDirty.current||window.confirm('离开后本次规划会清空。确定离开？');
  const routeRef=useRef(route);routeRef.current=route;
  const [project,setProject]=useState<Project|null>(null),[error,setError]=useState(''),[refreshKey,setRefreshKey]=useState(0);
  const [loadedId,setLoadedId]=useState<number|null>(null);
  const [inputKey,setInputKey]=useState(0);

  useEffect(()=>{
    const sync=()=>{
      const previous=routeRef.current, next=parseHash(location.hash);
      if(sameRoute(previous,next))return;
      if(previous.view==='planning'&&!canLeavePlanning()){history.pushState(null,'',hrefFor(previous));return;}
      planningDirty.current=false;setRoute(next);
    };
    window.addEventListener('popstate',sync);window.addEventListener('hashchange',sync);
    return()=>{window.removeEventListener('popstate',sync);window.removeEventListener('hashchange',sync);};
  },[]);

  const navigate=useCallback((view:ProjectView|'projects'|'planning',replace=false)=>{
    setError('');
    const previous=routeRef.current;
    if(previous.view==='planning'&&!canLeavePlanning())return;
    planningDirty.current=false;
    const next:Route=view==='projects'||view==='planning'?{project:null,view}:{project:previous.project!,view};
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
  const manageNode=management==='drivers'?<Drivers project={project!} onError={onError} changed={inputsChanged}/>
    :management==='stops'?<Stops key={project!.id} project={project!} changed={inputsChanged} onError={onError} onOptimize={()=>navigate('plan')}/>
    :management==='upload'?<Upload key={project!.id} project={project!} onError={onError} complete={async kind=>{await inputsChanged();navigate(kind==='visits'?'stops':'drivers');}}/>
    :null;

  return <PageLayout view={route.view} project={project} navigate={navigate}>
    {error&&<ViewState kind="error" hint="请按提示检查数据或刷新后重试。若仍失败，可在设置下载诊断包。">{error}</ViewState>}
    {route.view==='projects'&&<Projects refreshKey={refreshKey} onError={onError} open={open} onPlanning={()=>navigate('planning')}/>}
    {route.view==='planning'&&<Planning onDirty={dirty=>{planningDirty.current=dirty;}}/>}
    {project&&route.project!=null&&route.view!=='export'&&route.view!=='settings'&&
      <Timeline key={project.id} project={project} changed={refresh} inputKey={inputKey} onError={onError} onExport={()=>navigate('export')}
        manage={manageNode} manageTitle={MANAGE_TITLE[management??'']??''} onBack={()=>navigate('plan')}/>}
    {project&&route.view==='settings'&&<Settings project={project} changed={refresh} onError={onError}/>}
    {project&&route.view==='export'&&<Export project={project} onError={onError}/>}
    {route.project!=null&&!project&&!error&&<ViewState kind="loading">加载项目…</ViewState>}
  </PageLayout>;
}
