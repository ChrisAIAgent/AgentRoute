import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {api,planTab} from '../api';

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
  const enabled=useRef<boolean>();
  const holding=useRef(false);
  const generation=useRef(0);
  const pending=useRef<Promise<unknown>>(Promise.resolve());
  const write=useCallback((body?:{driver_ids?:number[];visit_ids?:number[]})=>{
    const version=generation.current;
    const next=pending.current.then(async()=>{
      if(version!==generation.current||enabled.current===false)return;
      const result=await api<Presence>(path,'PUT',body);
      if(version===generation.current){enabled.current=result.enabled;setState(result);}
    });
    pending.current=next.catch(()=>{});
    return next;
  },[path]);
  const refresh=useCallback(async()=>{
    if(!enabled.current)return;
    const version=generation.current;
    const result=await api<Presence>(path);
    if(version===generation.current)setState(result);
  },[path]);
  useEffect(()=>{
    enabled.current=undefined;
    holding.current=false;
    generation.current++;
    const join=()=>{void write(holding.current?undefined:{}).catch(()=>{});};
    const leave=()=>{
      if(enabled.current)void fetch('/api'+path,{method:'DELETE',headers:{'X-Plan-Tab':planTab},keepalive:true}).catch(()=>{});
    };
    join();
    const poll=window.setInterval(()=>void refresh().catch(()=>{}),1000);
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
  return {state,foreign,refresh,
    lease:(visit_ids:number[],driver_ids:number[]=[])=>{
      holding.current=true;
      return write({visit_ids,driver_ids});
    },
    release:()=>{
      holding.current=false;
      return write({});
    }};
}
