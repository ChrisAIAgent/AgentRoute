import { describe,it,expect } from 'vitest';
import { insertPosition,timePosition,resolveMove,changesOrder,visibleRange,shiftRange,dragGroup,resolveLanding,landingLabel } from './drag';
import type { Move } from './drag';
import type { Solution,Step } from '../types';

describe('positions use complete order after removal',()=>{
  it('reorders forward and backward without off-by-one',()=>{
    expect(insertPosition([1,2,3,4],1,3,true)).toBe(3);
    expect(insertPosition([1,2,3,4],4,2,false)).toBe(2);
    expect(insertPosition([],1)).toBe(1);
  });
  it('filtered display never changes full route positions',()=>{
    expect(insertPosition([10,20,30,40],99,40)).toBe(4);
    expect(insertPosition([10,20,30,40],99,40)).not.toBe(insertPosition([40],99,40));
  });
  it('row uses service times and excludes moving point',()=>{
    const steps=[{visit_id:1,start_min:600},{visit_id:2,start_min:650},{visit_id:3,start_min:700}] as Step[];
    expect(timePosition(steps,1,680)).toBe(2);
    expect(timePosition(steps,2,999)).toBe(3);
  });
  it('resolves empty car, cross car, and unassigned without times',()=>{
    const s={drivers:[{id:1,steps:[{visit_id:10,start_min:600}]},{id:2,steps:[]}]} as Solution;
    expect(resolveMove(s,10,{kind:'cell',driverId:2,visitId:99})).toEqual({visit_id:10,driver_id:2,position:1});
    expect(resolveMove(s,10,{kind:'unassigned'})).toEqual({visit_id:10,driver_id:null});
    expect(changesOrder(s,{visit_id:10,driver_id:1,position:1})).toBe(false);
    expect(resolveMove(s,10,{kind:'block',driverId:1,visitId:10})).toEqual({visit_id:10,driver_id:1,position:1});
  });
  it('virtual ranges include overscan and are bounded',()=>{
    expect(visibleRange(3200,320,32,150)).toEqual([90,120]);
    expect(visibleRange(0,320,32,5)).toEqual([0,5]);
  });
});

const step=(visit_id:number|null,minute:number):Step=>({visit_id,arrival_min:minute,start_min:minute,finish_min:minute+10,
  visit:visit_id==null?null:{id:visit_id,name:`#${visit_id}`}}) as Step;

function plan(routes:Record<number,number[]>,unserved:number[]=[]):Solution {
  return {drivers:Object.entries(routes).map(([id,ids])=>({id:+id,name:`车${id}`,steps:[step(null,540),...ids.map((v,i)=>step(v,600+i*40)),step(null,600+ids.length*40)]})),
    unserved:unserved.map(v=>({visit_id:v,reason:'manual',detail:{},visit:{id:v,name:`#${v}`}}))} as unknown as Solution;
}

/** Mirrors app/services/solution_edits.py move(): each item removes first, then inserts at its 1-based position. */
function apply(routes:Record<number,number[]>,unserved:number[],moves:Move[]) {
  const orders=new Map(Object.entries(routes).map(([id,ids])=>[+id,[...ids]]));
  const pending=new Set(unserved);
  for(const move of moves){
    for(const order of orders.values()){const at=order.indexOf(move.visit_id);if(at>=0){order.splice(at,1);break;}}
    if(move.driver_id==null){pending.add(move.visit_id);continue;}
    const order=orders.get(move.driver_id)!;
    const position=move.position;
    order.splice(position!=null&&position>=1&&position<=order.length+1?position-1:order.length,0,move.visit_id);
    pending.delete(move.visit_id);
  }
  return {orders:[...orders.values()],pending:[...pending].sort((a,b)=>a-b)};
}

describe('shift range and group drag',()=>{
  it('closes the interval in complete route order in both directions',()=>{
    const s=plan({1:[10,20,30,40,50]});
    expect(shiftRange(s,20,40)).toEqual([20,30,40]);
    expect(shiftRange(s,40,20)).toEqual([20,30,40]);
    expect(shiftRange(s,30,30)).toEqual([30]);
    expect(shiftRange(s,10,50)).toEqual([10,20,30,40,50]);
  });
  it('refuses to span two rows or the unassigned pool',()=>{
    const s=plan({1:[10,20],2:[30,40]},[90]);
    expect(shiftRange(s,10,30)).toBeNull();
    expect(shiftRange(s,90,10)).toBeNull();
  });
  it('moves the grabbed row subset in route order, never another row',()=>{
    const s=plan({1:[10,20,30,40],2:[50,60]},[90,91]);
    expect(dragGroup(s,new Set([40,20,30]),20)).toEqual([20,30,40]);
    expect(dragGroup(s,new Set([20,50]),50)).toEqual([50]);
    expect(dragGroup(s,new Set([20,30]),99)).toEqual([99]);
    expect(dragGroup(s,new Set([91,90]),90)).toEqual([90,91]);
  });
});

describe('one landing drives preview and the submitted moves',()=>{
  it('inserts a single stop between two stops of another driver',()=>{
    const routes={1:[1,2,3],2:[10,20,30]};
    const landing=resolveLanding(plan(routes),[2],{kind:'block',driverId:2,visitId:20})!;
    expect(landing.gap).toBe(1);
    expect(landing.moves).toEqual([{visit_id:2,driver_id:2,position:2}]);
    expect(apply(routes,[],landing.moves).orders[1]).toEqual([10,2,20,30]);
    expect(landingLabel(plan(routes),landing)).toBe('车2 · 在 #10、#20 之间');
  });
  it('inserts a three stop group as A X Y Z B across cars',()=>{
    const routes={1:[1,2,3,4,5],2:[10,20]};
    const landing=resolveLanding(plan(routes),[2,3,4],{kind:'block',driverId:2,visitId:20})!;
    expect(landing.moves).toEqual([{visit_id:2,driver_id:2,position:2},{visit_id:3,driver_id:2,position:3},{visit_id:4,driver_id:2,position:4}]);
    expect(apply(routes,[],landing.moves).orders).toEqual([[1,5],[10,2,3,4,20]]);
  });
  it('removes a same-row group before re-inserting it, forward and backward',()=>{
    const forward={1:[1,2,3,4,5,6,7]};
    const a=resolveLanding(plan(forward),[3,4,5],{kind:'block',driverId:1,visitId:6,after:true})!;
    expect(a.moves.slice(0,3)).toEqual([{visit_id:3,driver_id:null},{visit_id:4,driver_id:null},{visit_id:5,driver_id:null}]);
    expect(apply(forward,[],a.moves).orders[0]).toEqual([1,2,6,3,4,5,7]);
    const b=resolveLanding(plan(forward),[4,5,6],{kind:'block',driverId:1,visitId:2})!;
    expect(apply(forward,[],b.moves).orders[0]).toEqual([1,4,5,6,2,3,7]);
  });
  it('handles first, last and the empty car',()=>{
    const routes={1:[1,2,3,4,5,6,7],2:[]};
    const first=resolveLanding(plan(routes),[4,5],{kind:'block',driverId:1,visitId:1})!;
    expect(apply(routes,[],first.moves).orders[0]).toEqual([4,5,1,2,3,6,7]);
    const last=resolveLanding(plan(routes),[2,3],{kind:'block',driverId:1,visitId:7,after:true})!;
    expect(apply(routes,[],last.moves).orders[0]).toEqual([1,4,5,6,7,2,3]);
    const empty=resolveLanding(plan(routes),[2,3],{kind:'row',driverId:2},false,600)!;
    expect(empty.moves).toEqual([{visit_id:2,driver_id:2,position:1},{visit_id:3,driver_id:2,position:2}]);
    expect(apply(routes,[],empty.moves).orders).toEqual([[1,4,5,6,7],[2,3]]);
  });
  it('lets the overlap popover name the edge instead of the pointer half',()=>{
    const routes={1:[1,2],2:[10,20,30]};
    const before=resolveLanding(plan(routes),[2],{kind:'block',driverId:2,visitId:20,after:false,float:true},true)!;
    const after=resolveLanding(plan(routes),[2],{kind:'block',driverId:2,visitId:20,after:true,float:true},false)!;
    expect(apply(routes,[],before.moves).orders[1]).toEqual([10,2,20,30]);
    expect(apply(routes,[],after.moves).orders[1]).toEqual([10,20,2,30]);
  });
  it('row drops keep the complete route time order',()=>{
    const routes={1:[1,2],2:[10,20,30]};
    const landing=resolveLanding(plan(routes),[2],{kind:'row',driverId:2},false,660)!;
    expect(landing.gap).toBe(2);
    expect(apply(routes,[],landing.moves).orders[1]).toEqual([10,20,2,30]);
  });
  it('reports no change when the group lands back where it started',()=>{
    const routes={1:[10,20,30,40]};
    expect(resolveLanding(plan(routes),[20],{kind:'block',driverId:1,visitId:20})!.changed).toBe(false);
    expect(resolveLanding(plan(routes),[20,30],{kind:'block',driverId:1,visitId:20})!.changed).toBe(false);
    expect(resolveLanding(plan(routes),[20,30],{kind:'block',driverId:1,visitId:30,after:true})!.changed).toBe(false);
    expect(resolveLanding(plan(routes,[90]),[90],{kind:'unassigned'})!.changed).toBe(false);
    expect(resolveLanding(plan(routes),[20,30],{kind:'block',driverId:1,visitId:40,after:true})!.changed).toBe(true);
  });
  it('moves a whole group back to unassigned in one submission',()=>{
    const routes={1:[10,20,30,40]};
    const landing=resolveLanding(plan(routes),[20,30],{kind:'unassigned'})!;
    expect(landing.moves).toEqual([{visit_id:20,driver_id:null},{visit_id:30,driver_id:null}]);
    const applied=apply(routes,[],landing.moves);
    expect(applied.orders[0]).toEqual([10,40]);
    expect(applied.pending).toEqual([20,30]);
  });
  it('labels before, between, end and the empty car',()=>{
    const s=plan({1:[10,20,30],2:[]});
    const at=(visitId:number,after=false)=>landingLabel(s,resolveLanding(s,[99],{kind:'block',driverId:1,visitId,after})!);
    expect(at(10)).toBe('车1 · 在 #10 前');
    expect(at(20)).toBe('车1 · 在 #10、#20 之间');
    expect(at(30,true)).toBe('车1 · 在 #30 后（末尾）');
    expect(landingLabel(s,resolveLanding(s,[99,98],{kind:'row',driverId:2})!)).toBe('2 站 · 车2 · 空车首位');
  });
});
