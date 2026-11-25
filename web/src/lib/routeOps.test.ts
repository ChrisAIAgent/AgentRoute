import {describe,it,expect} from 'vitest';
import {reverseMoves} from './routeOps';
import type {Move} from './drag';
import type {Solution,Step} from '../types';

const step=(visit_id:number|null,minute:number):Step=>({visit_id,arrival_min:minute,start_min:minute,finish_min:minute+10,
  visit:visit_id==null?null:{id:visit_id,name:`#${visit_id}`}}) as Step;

function plan(routes:Record<number,number[]>):Solution {
  return {drivers:Object.entries(routes).map(([id,ids])=>({id:+id,name:`车${id}`,
    steps:[step(null,540),...ids.map((v,i)=>step(v,600+i*40)),step(null,600+ids.length*40)]}))} as unknown as Solution;
}

/** Mirrors app/services/solution_edits.py move(): depots are re-added by recompute, orders hold service stops only. */
function apply(routes:Record<number,number[]>,moves:Move[]) {
  const orders=new Map(Object.entries(routes).map(([id,ids])=>[+id,[...ids]]));
  for(const move of moves){
    for(const order of orders.values()){const at=order.indexOf(move.visit_id);if(at>=0){order.splice(at,1);break;}}
    if(move.driver_id==null)continue;
    const order=orders.get(move.driver_id)!;
    const position=move.position;
    order.splice(position!=null&&position>=1&&position<=order.length+1?position-1:order.length,0,move.visit_id);
  }
  return orders;
}

describe('reverse route',()=>{
  it('reverses the service stops in one bulk edit that survives sequential application',()=>{
    const routes={1:[10,20,30,40],2:[50,60]};
    const moves=reverseMoves(plan(routes),1)!;
    expect(moves).not.toBeNull();
    expect(apply(routes,moves).get(1)).toEqual([40,30,20,10]);
    expect(apply(routes,moves).get(2)).toEqual([50,60]);
    expect(moves.every(m=>m.driver_id===1||m.driver_id===null)).toBe(true);
    expect(moves.filter(m=>m.driver_id===null).length).toBe(4);
    expect(moves.slice(0,4).every(m=>m.driver_id===null)).toBe(true);
    expect(moves.slice(4).map(m=>m.position)).toEqual([1,2,3,4]);
  });
  it('keeps the first and last depot out of the edit',()=>{
    const moves=reverseMoves(plan({1:[10,20,30]}),1)!;
    expect([...new Set(moves.map(m=>m.visit_id))].sort((a,b)=>a-b)).toEqual([10,20,30]);
  });
  it('is disabled for an empty car, a single stop and an unknown driver',()=>{
    expect(reverseMoves(plan({1:[]}),1)).toBeNull();
    expect(reverseMoves(plan({1:[10]}),1)).toBeNull();
    expect(reverseMoves(plan({1:[10]}),99)).toBeNull();
  });
});