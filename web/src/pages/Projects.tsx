import { FormEvent, useEffect, useState } from 'react';
import { api, listAll } from '../api';
import './projects-index.css';
import { Project, CityContext } from '../types';
import ViewState from '../components/ViewState';
import { ArrowLeft } from 'lucide-react';

export default function Projects({city,onBack,open,refreshKey,onError,onPlanning,onQuickPlanning}: {city:CityContext; onBack:()=>void; onPlanning:()=>void; onQuickPlanning:()=>void; open:(project:Project, upload?:boolean)=>void; refreshKey:number; onError:(error:unknown)=>void}) {
  const [projects,setProjects]=useState<Project[]>([]), [form,setForm]=useState<'create'|'upload'|null>(null), [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(true),[failed,setFailed]=useState(false);
  const load=()=>{setLoading(true);setFailed(false);return listAll<Project>(`/projects?city=${encodeURIComponent(city.code)}`).then(setProjects).catch(e=>{setFailed(true);onError(e);}).finally(()=>setLoading(false));};
  useEffect(()=>{void load();},[refreshKey,city.code]);
  async function create(event:FormEvent<HTMLFormElement>) {event.preventDefault(); const data=new FormData(event.currentTarget); setBusy(true); try {const project=await api<Project>('/projects','POST',{name:data.get('name'),plan_date:data.get('date'),city_code:city.code}); setForm(null); open(project,form==='upload');} catch(error){onError(error);} finally{setBusy(false);}}
  async function remove(project:Project) {if(!confirm(`删除项目“${project.name}”及其司机、停点？`))return; try {await api(`/projects/${project.id}`,'DELETE',undefined,project.version); await load();}catch(error){onError(error);await load();}}
  async function duplicate(project:Project) {const name=prompt('新项目名称',`${project.name} 副本`);if(!name)return;try{await api(`/projects/${project.id}/duplicate`,'POST',{name});await load();}catch(error){onError(error);}}
  return <section className="projects-index"><header className="projects-index-header"><div className="projects-heading">
      <button className="link city-back" onClick={onBack}><ArrowLeft size={16}/> 省份 Provinces</button>
      <h1>{city.name_zh} <span className="city-name-en">{city.name_en}</span></h1>
      <p className="city-breadcrumb">{city.province_zh} {city.province_en} · 城市项目</p>
    </div><div className="actions"><button className="primary" onClick={()=>setForm('create')}>Create</button><button onClick={()=>setForm('upload')}>Upload</button><button onClick={onPlanning}>规划</button><button className="primary" onClick={onQuickPlanning}>快速规划</button></div></header>
    {form&&<form className="project-form" onSubmit={create}><h2>Create</h2><label>项目名<input name="name" required maxLength={200}/></label><label>日期<input name="date" type="date" required defaultValue={new Date().toLocaleDateString('en-CA')}/></label><button className="primary" disabled={busy}>Create</button><button type="button" onClick={()=>setForm(null)}>Cancel</button></form>}
    <div className="projects-index-scroll"><table><thead><tr><th>项目名</th><th>日期</th><th>停点数</th><th>司机数</th><th>状态</th><th>操作</th></tr></thead><tbody>{projects.map(p=><tr key={p.id}><td><button className="link" onClick={()=>open(p)}>{p.name}</button></td><td>{p.plan_date}</td><td>{p.visit_count}</td><td>{p.driver_count}</td><td>{p.status==='draft'?'草稿':'已排'}</td><td><button onClick={()=>open(p)}>打开</button> <button onClick={()=>duplicate(p)}>Duplicate</button> <button onClick={()=>remove(p)}>Delete</button></td></tr>)}</tbody></table></div>{loading?<ViewState kind="loading">加载项目…</ViewState>:!failed&&!projects.length&&<ViewState kind="empty" hint="点击 Create 建项目，再导入司机和停点。">没有项目</ViewState>}</section>;
}
