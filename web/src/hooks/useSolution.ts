import {useCallback,useEffect,useRef,useState} from 'react';
import {api,ApiError} from '../api';
import type {Project,Solution} from '../types';
import type {Move} from '../lib/drag';

type EditAction = 'steps'|'undo'|'redo'|'revert-to-solved'|'force-schedule-all'|'optimize-routes'|'assign-and-optimize';
type EditPayload = Move[] | {driver_ids:number[];visit_ids?:number[]};

export function useSolution(project:Project,onError:(e:unknown)=>void){
  const [solution,setSolution]=useState<Solution|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  const current=useRef(solution);current.current=solution;
  const mounted=useRef(true),onErrorRef=useRef(onError);onErrorRef.current=onError;
  const writing=useRef(false);
  const accept=useCallback((s:Solution)=>{current.current=s;setSolution(s);},[]);
  const reload=useCallback(async()=>{
    const p=await api<Project>(`/projects/${project.id}`);
    if(p.current_solution){const s=await api<Solution>(`/solutions/${p.current_solution}`);if(mounted.current)accept(s);}
    else if(mounted.current){current.current=null;setSolution(null);}
  },[project.id,accept]);
  useEffect(()=>{mounted.current=true;void reload().catch(onErrorRef.current).finally(()=>{if(mounted.current)setLoading(false);});return()=>{mounted.current=false;};},[reload]);
  async function write(action:EditAction,payload?:EditPayload,optimize=false,onSaved?:()=>void,expected?:Solution){
    const s=expected??current.current;if(!s||writing.current)return;
    writing.current=true;
    setBusy(true);setError('');
    try{
      const next=await api<Solution>(`/solutions/${s.id}/${action}`,action==='steps'?'PATCH':'POST',Array.isArray(payload)?{moves:payload,optimize}:payload,s.project_version);
      if(mounted.current){accept(next);onSaved?.();} // Complete response; no second GET.
    }catch(e){
      if(e instanceof ApiError&&e.status===409){
        setError('方案已被其他窗口修改');await reload();
      }else{setError(e instanceof Error?e.message:String(e));onErrorRef.current(e);}
    }finally{writing.current=false;if(mounted.current)setBusy(false);}
  }
  return {solution,accept,busy,error,loading,write,reload};
}
