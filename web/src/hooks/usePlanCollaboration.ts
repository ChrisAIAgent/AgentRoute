import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {ApiError,api,planTab} from '../api';
import {collaborationOutcome} from '../lib/collaboration';

interface Presence {
  enabled: boolean;
  accounts?: string[];
  locks?: {resource:string;account:string;mine:boolean}[];
  can_undo?: boolean;
  can_redo?: boolean;
}

export function usePlanCollaboration(pid:number){
  const path=`/projects/${pid}/collaboration`;
  const [state,setState]=useState<Presence>({enabled:false});
  const [gone,setGone]=useState(false);
  const enabled=useRef<boolean>();
  const dead=useRef(false);
  const holding=useRef(false);
  const generation=useRef(0);
  const pending=useRef<Promise<unknown>>(Promise.resolve());
  const stop=useCallback((error:unknown)=>{
    if(collaborationOutcome(error)==='stop'){
      // The project itself is gone (deleted in another window); stop the
      // poll/heartbeat loop instead of hammering a 404 forever.
      dead.current=true;
      enabled.current=false;
      setGone(true);
      setState({enabled:false});
      return true;
    }
    return false;
  },[]);
  const write=useCallback((body?:{driver_ids?:number[];visit_ids?:number[]})=>{
    if(dead.current)return Promise.reject(new ApiError(404,'项目已删除','E_NOT_FOUND'));
    const version=generation.current;
    const next=pending.current.then(async()=>{
      if(version!==generation.current||enabled.current===false)return;
      const result=await api<Presence>(path,'PUT',body);
      if(version===generation.current){enabled.current=result.enabled;setState(result);}
    });
    pending.current=next.catch(stop);
    return next;
  },[path,stop]);
  const refresh=useCallback(async()=>{
    if(dead.current||!enabled.current)return;
    const version=generation.current;
    try{
      const result=await api<Presence>(path);
      if(version===generation.current)setState(result);
    }catch(error){
      stop(error);
      throw error;
    }
  },[path,stop]);
  useEffect(()=>{
    enabled.current=undefined;
    holding.current=false;
    generation.current++;
    const join=()=>{if(dead.current)return;void write(holding.current?undefined:{}).catch(()=>{});};
    const leave=()=>{
      if(enabled.current)void fetch('/api'+path,{method:'DELETE',headers:{'X-Plan-Tab':planTab},keepalive:true}).catch(()=>{});
    };
    join();
    const poll=window.setInterval(()=>{if(!dead.current)void refresh().catch(()=>{});},1000);
    const heartbeat=window.setInterval(join,6000);
    window.addEventListener('pagehide',leave);
    return ()=>{
      generation.current++;
      window.clearInterval(poll);
      window.clearInterval(heartbeat);
      window.removeEventListener('pagehide',leave);
      leave();
    };
  },[path,refresh,write]);
  const foreign=useMemo(()=>{
    const drivers=new Map<number,string>(),visits=new Map<number,string>();
    for(const lock of state.locks??[]){
      if(lock.mine)continue;
      if(lock.resource==='*'){ drivers.set(-1,lock.account); continue; }
      const [kind,key]=lock.resource.split(':');
      (kind==='d'?drivers:visits).set(Number(key),lock.account);
    }
    return {drivers,visits};
  },[state.locks]);
  return {state,foreign,refresh,gone,
    lease:(visit_ids:number[],driver_ids:number[]=[])=>{
      holding.current=true;
      return write({visit_ids,driver_ids});
    },
    release:()=>{
      holding.current=false;
      return write({});
    }};
}
