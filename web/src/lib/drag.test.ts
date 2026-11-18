import { describe,it,expect } from 'vitest';
import { insertPosition,timePosition,resolveMove,changesOrder,visibleRange } from './drag';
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
