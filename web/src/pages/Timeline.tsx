import { useEffect, useRef, useState } from 'react';
import { api, ApiError } from '../api';
import { Job, Project, Solution } from '../types';
import Gantt from '../components/Gantt';
import TimelineToolbar from '../components/TimelineToolbar';
import { hhmm, duration } from '../lib/time';

const phases:Record<string,string>={starting:'启动求解进程',reading_inputs:'读取输入',matrix_ready:'距离矩阵完成',first_solution:'首解已找到',search_finished:'路线搜索完成',saved:'已保存'};

function reasonDetail(detail:string|Record<string,unknown>,solution:Solution):string {
  if(typeof detail==='string')return detail;
  if(typeof detail.extra_km==='number'&&typeof detail.extra_cost==='number'){
    const driver=solution.drivers.find(d=>d.id===detail.best_driver_id);
    return `最合适司机：${driver?.name??detail.best_driver_id}；新增 ${detail.extra_km.toFixed(1)} km，目标成本增加 ${detail.extra_cost.toFixed(1)}`;
  }
  if('max_free_capacity' in detail)return `货量 ${detail.load}，最大剩余容量 ${detail.max_free_capacity}`;
  if('required_minutes' in detail)return `至少需要 ${duration(Number(detail.required_minutes))}，最大剩余班次 ${duration(Number(detail.max_free_minutes))}`;
  if('earliest_arrival' in detail)return `最早到达 ${hhmm(Number(detail.earliest_arrival))}，窗口截止 ${hhmm(Number(detail.tw_end))}；${detail.message??''}`;
  return String(detail.message??'坐标或数据异常，请核对停点');
}

export default function Timeline({project,changed,onError}:{project:Project;changed:()=>Promise<void>;onError:(e:unknown)=>void}){
  const [solution,setSolution]=useState<Solution|null>(null),[jobId,setJobId]=useState<string|null>(()=>localStorage.getItem(`solve-${project.id}`)),[job,setJob]=useState<Job|null>(null),[starting,setStarting]=useState(false),[expanded,setExpanded]=useState(false),[error,setError]=useState('');
  const changedRef=useRef(changed);changedRef.current=changed;
  const key=`solve-${project.id}`;
  useEffect(()=>{let active=true;if(project.current_solution)api<Solution>(`/solutions/${project.current_solution}`).then(s=>{if(active)setSolution(s);}).catch(onError);return()=>{active=false;};},[project.current_solution,project.id]);
  useEffect(()=>{if(!jobId)return;let active=true;let timer:ReturnType<typeof setTimeout>;localStorage.setItem(key,jobId);
    async function poll(){try{const value=await api<Job>(`/jobs/${jobId}`);if(!active)return;setJob(value);if(value.state==='succeeded'&&value.result){const result=await api<Solution>(`/solutions/${value.result.solution_id}`);if(!active)return;setSolution(result);localStorage.removeItem(key);setJobId(null);await changedRef.current();}else if(value.state==='cancelled'){localStorage.removeItem(key);setJobId(null);}else{timer=setTimeout(poll,300);}}
      catch(e){if(active){setError(e instanceof Error?e.message:String(e));localStorage.removeItem(key);setJobId(null);if(e instanceof ApiError&&e.code==='E_INPUT_CHANGED')await changedRef.current();}}}
    void poll();return()=>{active=false;clearTimeout(timer);};
  },[jobId,key]);
  async function start(){setStarting(true);setError('');try{const result=await api<{job_id:string}>(`/projects/${project.id}/solve`,'POST',{options:{}});setJobId(result.job_id);}catch(e){if(e instanceof ApiError&&e.code==='E_SOLVE_IN_PROGRESS'&&typeof e.detail.job_id==='string'){setJobId(e.detail.job_id);}else{setError(e instanceof Error?e.message:String(e));onError(e);}}finally{setStarting(false);}}
  return <><TimelineToolbar expanded={expanded} setExpanded={setExpanded}/>{error&&<p role="alert" className="inline-error">{error}</p>}
    {jobId&&<p role="status">{job?phases[job.progress.phase]||job.progress.phase:'准备求解'}{job?` · ${job.progress.done}/${job.progress.total}`:''}</p>}
    {solution?<><div className="solution-metrics"><span>{solution.drivers.length} 辆车</span><span>{solution.metrics.total_distance_km.toFixed(2)} km</span><span>{solution.metrics.total_time_min} 分钟</span><span>迟到 {solution.metrics.late_count} 单 / {solution.metrics.late_minutes} 分钟</span><span>未分配 {solution.unserved.length}</span></div><Gantt solution={solution} expanded={expanded}/>
      <div className="unserved"><strong>未分配 ({solution.unserved.length})</strong>{solution.unserved.map(u=><div key={u.visit_id}>{u.visit?.name??u.visit_id} · {u.reason} · {reasonDetail(u.detail,solution)}</div>)}</div>{solution.warnings.map((w,i)=><p key={i} className="inline-error">{w.detail}（{w.driver_ids.join(', ')}）</p>)}</>:<p>尚未生成路线</p>}
    <div className="solve-actions"><button className="primary" disabled={starting||!!jobId} onClick={start}>Reoptimize</button></div>
  </>;
}
