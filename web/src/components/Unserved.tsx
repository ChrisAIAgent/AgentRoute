import {forwardRef,useCallback,useEffect,useImperativeHandle,useMemo,useRef} from 'react';
import type {Solution} from '../types';
import {DragVisit,DropZone} from './DragParts';

const REASONS:Record<string,string>={capacity:'容量不足',shift:'班次不足',time_window:'时间窗冲突',distance:'距离过远',no_route:'无可行路线',manual:'手动移出',not_assigned:'尚未分配'};


export function reasonLabel(reason:string):string {
  return REASONS[reason]?`${REASONS[reason]}（${reason}）`:reason;
}

export interface UnservedHandle { locate:(visitId:number)=>void }

const LOCATE_MS=1500;

/** 地图点击未分配停点后把对应条目滚到可见范围并高亮约 1.5 秒；条目本身仍可直接拖到司机路线。 */
function useLocate(axis:'x'|'y'){
  const box=useRef<HTMLDivElement>(null);
  const timer=useRef<number>();
  useEffect(()=>()=>window.clearTimeout(timer.current),[]);
  const locate=useCallback((visitId:number)=>{
    const root=box.current;
    const el=root?.querySelector<HTMLElement>(`[data-visit-id="${visitId}"]`);
    if(!root||!el)return;
    window.clearTimeout(timer.current);
    // 用 data 属性而非 class：选择变化会重渲染条目，React 会按 props 重写 className。
    root.querySelectorAll<HTMLElement>('[data-located]').forEach(node=>{delete node.dataset.located;});
    const instant=window.matchMedia('(prefers-reduced-motion: reduce)').matches||window.innerWidth<768;
    el.scrollIntoView({behavior:instant?'auto':'smooth',block:'nearest',inline:axis==='x'?'center':'nearest'});
    el.dataset.located='1';
    timer.current=window.setTimeout(()=>{delete el.dataset.located;},LOCATE_MS);
  },[axis]);
  return {box,locate};
}

interface RailProps {
  occupiedVisits?:Map<number,string>;
  solution:Solution;selected:Set<number>;busy:boolean;onSelect:(id:number,shift?:boolean)=>void;onOpen:()=>void;drawerOpen:boolean;group?:number[];
}

/** M6-06: 25px vertical rail left of the gantt. It stays the unassigned drop zone, so dragging back still works. */
export const UnservedRail=forwardRef<UnservedHandle,RailProps>(function UnservedRail({solution,selected,busy,onSelect,onOpen,drawerOpen,group=[],occupiedVisits},ref){
  const items=solution.unserved;
  const shown=useMemo(()=>[...items].sort((a,b)=>a.visit_id-b.visit_id),[items]);
  const {box,locate}=useLocate('x');
  useImperativeHandle(ref,()=>({locate}),[locate]);
  return <DropZone id="unassigned" target={{kind:'unassigned'}} className={`unserved-rail${items.length?'':' rail-empty'}`}>
    <button className="rail-count" onClick={onOpen} aria-expanded={drawerOpen} aria-label={`未分配 ${items.length} 个停点，展开查看原因`} title={`未分配 ${items.length} 个停点 · 点击展开原因抽屉`}>未分配 {items.length}</button>
    <div className="rail-chips" ref={box}>
      {shown.map((u,index)=><DragVisit key={u.visit_id} id={`unassigned-${u.visit_id}`} visitId={u.visit_id} onSelect={onSelect} disabled={busy||occupiedVisits?.has(u.visit_id)} selected={selected.has(u.visit_id)} className="rail-chip" inGroup={group.includes(u.visit_id)} attributes={{'data-visit-id':u.visit_id}} title={occupiedVisits?.has(u.visit_id)?occupiedVisits.get(u.visit_id)+' 正在操作':`${u.visit?.name??u.visit_id} · ${reasonLabel(u.reason)} · 拖到司机行即可分配`}>{index+1}</DragVisit>)}
    </div>
    {!items.length&&<span className="rail-done" title="全部停点已排入路线">✓</span>}
  </DropZone>;
});

interface DrawerProps {
  occupiedVisits?:Map<number,string>;
  solution:Solution;selected:Set<number>;busy:boolean;detail:(item:Solution['unserved'][number])=>string;
  onSelect:(id:number,shift?:boolean)=>void;onClose:()=>void;onForceAll:()=>void;group?:number[];
}

/** Full unassigned list grouped by reason; every row keeps its own select / details / drag path. */
export const UnservedDrawer=forwardRef<UnservedHandle,DrawerProps>(function UnservedDrawer({solution,selected,busy,detail,onSelect,onClose,onForceAll,group=[],occupiedVisits},ref){
  const {box,locate}=useLocate('y');
  useImperativeHandle(ref,()=>({locate}),[locate]);
  useEffect(()=>{
    const key=(e:KeyboardEvent)=>{if(e.key==='Escape'){e.stopPropagation();onClose();}};
    document.addEventListener('keydown',key,true);
    return()=>document.removeEventListener('keydown',key,true);
  },[onClose]);
  const groups=useMemo(()=>{
    const map=new Map<string,Solution['unserved']>();
    for(const item of solution.unserved){const list=map.get(item.reason);if(list)list.push(item);else map.set(item.reason,[item]);}
    return [...map.entries()].sort((a,b)=>b[1].length-a[1].length||a[0].localeCompare(b[0]));
  },[solution.unserved]);
  return <aside className="unserved-drawer" role="dialog" aria-label="未分配停点抽屉">
    <header><strong>未分配 {solution.unserved.length} 个停点</strong><button onClick={onClose} aria-label="关闭未分配抽屉">×</button></header>
    <div className="drawer-actions">
      <button disabled={busy||!solution.unserved.length} onClick={onForceAll}>Force Schedule All</button>
      <small>强制排入全部未分配停点，可能产生超载／迟到告警；拖拽单个停点到司机行可精确分配。</small>
    </div>
    <div className="drawer-groups" ref={box}>
      {!groups.length&&<p className="drawer-empty">全部停点已排入路线。把甘特块拖回未分配栏即可移出。</p>}
      {groups.map(([reason,items])=><section key={reason}>
        <h3>{reasonLabel(reason)} · {items.length}</h3>
        {items.map(u=><DragVisit key={u.visit_id} id={`drawer-${u.visit_id}`} visitId={u.visit_id} onSelect={onSelect} disabled={busy||occupiedVisits?.has(u.visit_id)} selected={selected.has(u.visit_id)} className="drawer-item" inGroup={group.includes(u.visit_id)} attributes={{'data-visit-id':u.visit_id}} title={occupiedVisits?.has(u.visit_id)?occupiedVisits.get(u.visit_id)+' 正在操作':`${u.visit?.name??u.visit_id} · ${reasonLabel(u.reason)}`}>
          <strong>{u.visit?.name??u.visit_id}</strong>
          <small>{detail(u)}</small>
        </DragVisit>)}
      </section>)}
    </div>
  </aside>;
});