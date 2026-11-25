import {useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {Search,X} from 'lucide-react';
import {searchStops,type StopHit} from '../lib/search';
import type {Hidden} from '../lib/visibility';
import type {Solution} from '../types';

interface Props {
  solution: Solution;
  hidden: Hidden;
  drawing: boolean;
  onOpen: (visitId:number)=>void;
  onLocate: (visitId:number)=>void;
  onShowRoute: (driverId:number)=>void;
}

interface Anchor { left:number; top:number; width:number; maxHeight:number; }

export default function StopSearch({solution,hidden,drawing,onOpen,onLocate,onShowRoute}:Props) {
  const [query,setQuery]=useState('');
  const [open,setOpen]=useState(false);
  const [active,setActive]=useState(0);
  const [anchor,setAnchor]=useState<Anchor|null>(null);
  const input=useRef<HTMLInputElement>(null);
  const box=useRef<HTMLDivElement>(null);
  const list=useRef<HTMLDivElement>(null);
  const hits=useMemo(()=>searchStops(solution,query,hidden),[solution,query,hidden]);
  // The lasso needs the canvas: a result list covering it would swallow vertices.
  useEffect(()=>{if(drawing)setOpen(false);},[drawing]);
  // The map panel is only ~150px tall and its selection bar / attribution paint above the search,
  // so the list lives in a body-level fixed layer anchored to the box instead of inside the panel.
  useLayoutEffect(()=>{
    if(!open||!query.trim()){setAnchor(null);return;}
    let frame=0;
    let last='';
    const measure=()=>{
      const r=box.current?.getBoundingClientRect();
      if(r){
        const top=Math.round(r.bottom)+4;
        const next:Anchor={left:Math.round(r.left),top,width:Math.round(r.width),
          maxHeight:Math.max(96,Math.min(264,window.innerHeight-top-8))};
        const key=JSON.stringify(next);
        if(key!==last){last=key;setAnchor(next);}
      }
      frame=requestAnimationFrame(measure);
    };
    measure();
    return ()=>cancelAnimationFrame(frame);
  },[open,query]);
  useEffect(()=>{
    if(!open)return;
    const down=(event:PointerEvent)=>{
      const target=event.target as Node;
      if(box.current?.contains(target)||list.current?.contains(target))return;
      setOpen(false);
    };
    document.addEventListener('pointerdown',down,true);
    return ()=>document.removeEventListener('pointerdown',down,true);
  },[open]);
  const choose=(hit:StopHit)=>{onOpen(hit.visitId);onLocate(hit.visitId);setOpen(false);};
  const keyDown=(event:React.KeyboardEvent<HTMLInputElement>)=>{
    if(event.key==='Escape'){
      if(open){setOpen(false);event.stopPropagation();return;}
      if(query){setQuery('');event.stopPropagation();return;}
      return;
    }
    if(!hits.length)return;
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      event.preventDefault();setOpen(true);
      setActive(previous=>(previous+(event.key==='ArrowDown'?1:-1)+hits.length)%hits.length);
    }else if(event.key==='Enter'&&open){event.preventDefault();choose(hits[active]);}
  };
  return <div className="map-search">
    <div className="map-search-box" ref={box}>
      <Search size={13} aria-hidden="true"/>
      <input ref={input} aria-label="搜索停点" value={query} placeholder="订单号 / 名称 / 地址 / 备注"
        onChange={event=>{setQuery(event.target.value);setOpen(true);setActive(0);}}
        onFocus={()=>{if(query.trim())setOpen(true);}} onKeyDown={keyDown}/>
      {query&&<button aria-label="清空搜索" onClick={()=>{setQuery('');setOpen(false);input.current?.focus();}}><X size={12}/></button>}
    </div>
    {open&&query.trim()&&anchor&&createPortal(<div className="map-search-results" ref={list} role="region" aria-label="停点搜索结果"
      style={{left:anchor.left,top:anchor.top,width:anchor.width,maxHeight:anchor.maxHeight}}>
      <header><span>{hits.length} 条结果</span><button onClick={()=>setOpen(false)}>收起</button></header>
      {hits.length?<ul>{hits.map((hit,index)=><li key={hit.visitId} className={index===active?'active':''}>
        <button className="search-hit" data-visit-id={hit.visitId} onClick={()=>choose(hit)} onMouseEnter={()=>setActive(index)}>
          <strong>{hit.name}</strong>
          <small>{hit.address}</small>
          <span className="search-where">{hit.driverId==null?'未分配':`${hit.driverName} · 第 ${hit.sequence} 站`}</span>
          {hit.routeHidden&&<em className="search-flag">路线已隐藏</em>}
          {hit.stopHidden&&<em className="search-flag">停点已隐藏</em>}
        </button>
        {hit.routeHidden&&hit.driverId!=null&&<button className="search-show" data-driver-id={hit.driverId} onClick={()=>onShowRoute(hit.driverId!)}>显示路线</button>}
      </li>)}</ul>:<p className="search-empty">无匹配停点</p>}
    </div>,document.body)}
  </div>;
}