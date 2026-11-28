import {useCallback,useEffect,useRef,useState} from 'react';
import {api,ApiError} from '../api';
import type {Project,Solution} from '../types';
import type {Move} from '../lib/drag';

type EditAction = 'steps'|'undo'|'redo'|'revert-to-solved'|'force-schedule-all'|'optimize-routes'|'assign-and-optimize';
type EditPayload = Move[] | {driver_ids:number[];visit_ids?:number[]};

export interface AgentActivity {
  phase: 'preparing' | 'assigning' | 'optimizing' | 'completed' | 'paused';
  driver: string;
  batch: number;
  batches: number;
  note: string;
}

export function useSolution(project:Project,onError:(e:unknown)=>void,syncPaused=false){
  const [solution,setSolution]=useState<Solution|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [agentActivity,setAgentActivity]=useState<AgentActivity|null>(null);
  const [externalUpdate,setExternalUpdate]=useState<{before:Solution|null;after:Solution}|null>(null);
  const [loading,setLoading]=useState(true);
  const current=useRef(solution);current.current=solution;
  const mounted=useRef(true),onErrorRef=useRef(onError);onErrorRef.current=onError;
  const writing=useRef(false);
  const accept=useCallback((s:Solution)=>{current.current=s;setSolution(s);},[]);
  const acceptLocal=useCallback((s:Solution)=>{
    current.current=s;setSolution(s);
    setExternalUpdate(current=>current?.after.id===s.id?null:current);
  },[accept]);
  const reload=useCallback(async()=>{
    const p=await api<Project>(`/projects/${project.id}`);
    if(p.current_solution){
      const s=await api<Solution>(`/solutions/${p.current_solution}`);
      if(mounted.current)accept(s);
      return s;
    }
    if(mounted.current){current.current=null;setSolution(null);}
    return null;
  },[project.id,accept]);
  useEffect(()=>{mounted.current=true;void reload().catch(onErrorRef.current).finally(()=>{if(mounted.current)setLoading(false);});return()=>{mounted.current=false;};},[reload]);
  useEffect(()=>{
    if(syncPaused || loading)return;
    let stopped=false;
    let checking=false;
    async function check(force=false){
      if(stopped || checking || writing.current || (document.hidden && !force))return;
      checking=true;
      const before=current.current;
      try{
        const latest=await api<Project & {agent_activity?:AgentActivity|null}>(`/projects/${project.id}`);
        if(stopped || writing.current || current.current!==before)return;
        setAgentActivity(latest.agent_activity??null);
        if(latest.current_solution==null)return;
        if(latest.current_solution===before?.id && latest.version===before.project_version)return;
        const next=await api<Solution>(`/solutions/${latest.current_solution}`);
        if(!stopped && !writing.current && current.current===before && next.project_version===latest.version){
          if(next.id!==before?.id)setExternalUpdate({before,after:next});
          accept(next);
        }
      }catch{
        // A failed background check leaves the current plan usable. Retry on the next tick.
      }finally{checking=false;}
    }
    // Server push delivers changes instantly, even to a background tab; the 1s poll
    // remains only as a fallback for a dropped EventSource connection.
    const source=new EventSource(`/api/projects/${project.id}/events`);
    source.onmessage=()=>{void check(true);};
    const onVisible=()=>{void check(true);};
    const timer=window.setInterval(()=>void check(),1000);
    document.addEventListener('visibilitychange',onVisible);
    void check();
    return ()=>{
      stopped=true;
      source.close();
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange',onVisible);
    };
  },[project.id,loading,syncPaused,accept]);
  async function runExclusive<T>(task:()=>Promise<T>){
    if(writing.current)throw new Error('正在保存方案，请稍后重试');
    writing.current=true;
    setBusy(true);setError('');
    try{return await task();}
    finally{writing.current=false;if(mounted.current)setBusy(false);}
  }
  async function write(action:EditAction,payload?:EditPayload,optimize=false,onSaved?:()=>void,expected?:Solution){
    const s=expected??current.current;if(!s||writing.current)return;
    writing.current=true;
    setBusy(true);setError('');
    try{
      const next=await api<Solution>(`/solutions/${s.id}/${action}`,action==='steps'?'PATCH':'POST',Array.isArray(payload)?{moves:payload,optimize}:payload,s.project_version);
      if(mounted.current){acceptLocal(next);onSaved?.();} // Complete response; no second GET.
    }catch(e){
      if(e instanceof ApiError&&e.status===409){
        setError('方案已被其他窗口修改');await reload();
      }else{setError(e instanceof Error?e.message:String(e));onErrorRef.current(e);}
    }finally{writing.current=false;if(mounted.current)setBusy(false);}
  }
  return {solution,accept,acceptLocal,busy,error,loading,write,runExclusive,reload,externalUpdate,agentActivity};
}
