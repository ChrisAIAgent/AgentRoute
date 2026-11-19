import type { Solution, Step } from '../types';

export interface Move { visit_id:number; driver_id:number|null; position?:number|null }
export interface DropTarget {kind:'best'|'optimize'|'row'|'block'|'cell'|'unassigned'; driverId?:number; visitId?:number; after?:boolean; axis?:'y'; startMin?:number; endMin?:number; float?:boolean}

/** Position in the COMPLETE target route after removing the moving visit. */
export function insertPosition(fullIds:number[],movingId:number,targetId?:number,after=false):number {
  const ids=fullIds.filter(id=>id!==movingId);
  const index=targetId==null?-1:ids.indexOf(targetId);
  return index<0?ids.length+1:index+1+(after?1:0);
}

export function timePosition(steps:Step[],movingId:number,minute:number):number {
  const full=steps.filter(s=>s.visit_id!=null&&s.visit_id!==movingId);
  const next=full.findIndex(s=>(s.start_min??s.arrival_min)>=minute);
  return next<0?full.length+1:next+1;
}

export function resolveMove(solution:Solution,movingId:number,target:DropTarget,after=false,minute?:number):Move|null {
  if(target.kind==='unassigned')return {visit_id:movingId,driver_id:null};
  const driver=solution.drivers.find(d=>d.id===target.driverId);
  if(!driver)return null;
  const steps=driver.steps.filter(s=>s.visit_id!=null);
  if(target.visitId===movingId&&steps.some(s=>s.visit_id===movingId)){
    return {visit_id:movingId,driver_id:driver.id,position:steps.findIndex(s=>s.visit_id===movingId)+1};
  }
  const position=target.kind==='row'&&minute!=null?timePosition(steps,movingId,minute):
    insertPosition(steps.map(s=>s.visit_id!),movingId,target.visitId,after);
  return {visit_id:movingId,driver_id:driver.id,position};
}

export function changesOrder(solution:Solution,move:Move):boolean {
  const source=solution.drivers.find(d=>d.steps.some(s=>s.visit_id===move.visit_id));
  if(move.driver_id==null)return source!=null;
  if(source?.id!==move.driver_id)return true;
  const ids=source.steps.filter(s=>s.visit_id!=null).map(s=>s.visit_id!);
  return ids.indexOf(move.visit_id)+1!==move.position;
}

export function visibleRange(scroll:number,viewport:number,size:number,total:number,buffer=1):[number,number] {
  return [Math.max(0,Math.floor((scroll-viewport*buffer)/size)),Math.min(total,Math.ceil((scroll+viewport*(1+buffer))/size))];
}

export function routeIds(driver:{steps:Step[]}|undefined):number[] {
  return driver?driver.steps.filter(s=>s.visit_id!=null).map(s=>s.visit_id!):[];
}

export function sourceDriver(solution:Solution,visitId:number):number|null {
  return solution.drivers.find(d=>d.steps.some(s=>s.visit_id===visitId))?.id??null;
}

/** Shift-click closes the interval in the COMPLETE route, so hidden members still travel with the group. */
export function shiftRange(solution:Solution,anchor:number,click:number):number[]|null {
  const owner=sourceDriver(solution,anchor);
  if(owner==null||owner!==sourceDriver(solution,click))return null;
  const ids=routeIds(solution.drivers.find(d=>d.id===owner));
  const a=ids.indexOf(anchor),b=ids.indexOf(click);
  return a<0||b<0?null:ids.slice(Math.min(a,b),Math.max(a,b)+1);
}

/** A selection spanning several rows only moves the grabbed stop's own row, in its original order. */
export function dragGroup(solution:Solution,selected:Set<number>,grabbed:number):number[] {
  if(!selected.has(grabbed))return [grabbed];
  const order=[...solution.drivers.flatMap(routeIds),...solution.unserved.map(u=>u.visit_id)];
  const group=order.filter(id=>selected.has(id));
  return group.length?group:[grabbed];
}

export interface Landing {
  mode?:'best'|'optimize';
  driverId:number|null;
  /** Gap in the target route once the whole group is removed; drives both the preview line and the moves. */
  gap:number;
  base:number[];
  group:number[];
  moves:Move[];
  changed:boolean;
}

function gapIndex(driver:{steps:Step[]},full:number[],base:number[],moving:Set<number>,target:DropTarget,after:boolean,minute?:number):number {
  if(target.visitId!=null){
    if(moving.has(target.visitId)){
      const at=full.indexOf(target.visitId);
      return at-full.slice(0,at).filter(id=>moving.has(id)).length;
    }
    const index=base.indexOf(target.visitId);
    // An explicit edge (the overlap popover) outranks the pointer half of the target.
    return index<0?base.length:index+((target.after??after)?1:0);
  }
  if(target.kind==='row'&&minute!=null){
    const times=new Map(driver.steps.filter(s=>s.visit_id!=null).map(s=>[s.visit_id!,s.start_min??s.arrival_min]));
    return base.filter(id=>(times.get(id)??0)<minute).length;
  }
  return base.length;
}

/** One landing computation for the hover preview and for the submitted moves. */
export function resolveLanding(solution:Solution,group:number[],target:DropTarget,after=false,minute?:number):Landing|null {
  if(!group.length)return null;
  const moving=new Set(group);
  if(target.kind==='unassigned'){
    return {driverId:null,gap:0,base:[],group,moves:group.map(id=>({visit_id:id,driver_id:null})),
      changed:group.some(id=>sourceDriver(solution,id)!=null)};
  }
  const driver=solution.drivers.find(d=>d.id===target.driverId);
  if(!driver)return null;
  const full=routeIds(driver);
  const base=full.filter(id=>!moving.has(id));
  const gap=gapIndex(driver,full,base,moving,target,after,minute);
  const final=[...base.slice(0,gap),...group,...base.slice(gap)];
  const moves:Move[]=[];
  // The backend applies moves one at a time. A group re-entering its own row must leave first,
  // otherwise every insertion shifts the members that are still waiting their turn.
  if(group.length>1)for(const id of group)if(full.includes(id))moves.push({visit_id:id,driver_id:null});
  group.forEach((id,index)=>moves.push({visit_id:id,driver_id:driver.id,position:gap+1+index}));
  return {driverId:driver.id,gap,base,group,moves,
    changed:final.join()!==full.join()||group.some(id=>sourceDriver(solution,id)!==driver.id)};
}

export function landingLabel(solution:Solution,landing:Landing):string {
  const count=landing.group.length>1?`${landing.group.length} 站 · `:'';
  if(landing.driverId==null)return `${count}移到未分配`;
  const driver=solution.drivers.find(d=>d.id===landing.driverId);
  const name=(id:number)=>driver?.steps.find(s=>s.visit_id===id)?.visit?.name??String(id);
  if(landing.mode)return count+(driver?.name??'')+' · '+(landing.mode==='best'?'最佳插入':'放入并优化该车');
  const {base,gap}=landing;
  const where=!base.length?'空车首位':gap===0?`在 ${name(base[0])} 前`
    :gap>=base.length?`在 ${name(base[base.length-1])} 后（末尾）`
    :`在 ${name(base[gap-1])}、${name(base[gap])} 之间`;
  return `${count}${driver?.name??landing.driverId} · ${where}`;
}
