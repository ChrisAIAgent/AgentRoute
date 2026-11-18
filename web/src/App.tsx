import { useState } from 'react';
import { Upload as UploadIcon } from 'lucide-react';
import { api, ApiError } from './api';
import { Project } from './types';
import PageLayout from './components/PageLayout';
import Projects from './pages/Projects';
import Drivers from './pages/Drivers';
import Stops from './pages/Stops';
import Upload from './pages/Upload';
import Timeline from './pages/Timeline';
import Settings from './pages/Settings';
import Export from './pages/Export';
import {useLanguage} from './hooks/useLanguage';
import ViewState from './components/ViewState';

export default function App(){
  const [page,setPage]=useState('projects'),[project,setProject]=useState<Project|null>(null),[error,setError]=useState(''),[refreshKey,setRefreshKey]=useState(0);
  async function refresh(){if(project)setProject(await api<Project>(`/projects/${project.id}`));}
  function onError(value:unknown){setError(value instanceof Error?value.message:String(value));if(value instanceof ApiError&&value.status===409&&['E_VERSION_CONFLICT','E_INPUT_CHANGED'].includes(value.code)){void refresh().catch(()=>{});setRefreshKey(k=>k+1);}}
  function navigate(next:string){setError('');setPage(next);}
  const translate=useLanguage();
  const title=page==='export'?'Export':page==='settings'?'Settings':page==='projects'?'Projects':page==='upload'?'Upload':page==='drivers'?'Drivers':page==='timeline'?'Timeline':'Stops';
  return <PageLayout page={page} project={page==='projects'?null:project} navigate={navigate} toolbar={<><h1>{translate(title)}</h1>{project&&page!=='projects'&&page!=='upload'&&<button onClick={()=>navigate('upload')}><UploadIcon size={16}/> Upload</button>}</>} subbar={page==='timeline'?null:page==='stops'?`Manage stops (${project?.visit_count??0})`:page==='drivers'?`Drivers (${project?.driver_count??0})`:title}>
    {error&&<ViewState kind="error" hint="请按提示检查数据或刷新后重试。若仍失败，可在设置下载诊断包。">{error}</ViewState>}
    {page==='projects'&&<Projects refreshKey={refreshKey} onError={onError} open={(p,upload)=>{setProject(p);navigate(upload?'upload':'stops');}}/>}
    {project&&page==='stops'&&<Stops key={project.id} project={project} changed={refresh} onError={onError} onOptimize={()=>navigate('timeline')}/>}
    {project&&page==='drivers'&&<Drivers project={project} onError={onError}/>}
    {project&&page==='upload'&&<Upload key={project.id} project={project} onError={onError} complete={async kind=>{await refresh();navigate(kind==='visits'?'stops':'drivers');}}/>}
    {project&&page==='timeline'&&<Timeline key={project.id} project={project} changed={refresh} onError={onError} onExport={()=>navigate('export')}/>}
    {project&&page==='settings'&&<Settings project={project} changed={refresh} onError={onError}/>}
    {project&&page==='export'&&<Export project={project} onError={onError}/>}
  </PageLayout>;
}
