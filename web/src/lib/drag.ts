import type { Solution, Step } from '../types';

export interface Move { visit_id:number; driver_id:number|null; position?:number|null }
export interface DropTarget {kind:'row'|'block'|'cell'|'unassigned'; driverId?:number; visitId?:number}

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
