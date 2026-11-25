import {describe, expect, it} from 'vitest';
import {searchStops} from './search';
import type {Hidden} from './visibility';
import type {Solution, Step, Visit} from '../types';

const visit = (id:number, over:Partial<Visit> = {}):Visit => ({
  id, name:`99917${id}`, address:`${id} Rue Principale, Montréal`, lat:45.5, lng:-73.6,
  tw_start:null, tw_end:null, duration_min:10, load:1, notes:null, notes2:null, types:null,
  custom_notes:{}, geocode_state:'ok', ...over});
const step = (v:Visit|null, sequence:number):Step => ({
  id:sequence, visit_id:v?.id??null, visit:v, stop_number:sequence, arrival_min:600+sequence*30,
  start_min:600+sequence*30, finish_min:610+sequence*30, duration_min:10, load:1, distance_km:1, distance_m:1000}) as Step;
function plan():Solution {
  return {drivers:[
    {id:1, name:'车1', steps:[step(null,0), step(visit(11,{notes:'混-18 · 住宅'}),1), step(visit(12,{address:'2300 Bd Graham, Mont-Royal'}),2), step(null,3)]},
    {id:2, name:'车2', steps:[step(null,0), step(visit(21,{notes2:'商户备注：后门卸货'}),1), step(visit(22,{custom_notes:{'合并订单号':'MERGE-77'}}),2), step(null,3)]},
  ], unserved:[{visit_id:31, reason:'manual', detail:{}, visit:visit(31,{name:'9991731'})}]} as unknown as Solution;
}
const nothing:Hidden = {drivers:new Set(), stops:new Set()};

describe('searchStops', () => {
  it('matches the order number, name, address and both merchant note fields', () => {
    const s = plan();
    expect(searchStops(s,'9991711',nothing).map(h=>h.visitId)).toEqual([11]);
    expect(searchStops(s,'graham',nothing).map(h=>h.visitId)).toEqual([12]);
    expect(searchStops(s,'混-18',nothing).map(h=>h.visitId)).toEqual([11]);
    expect(searchStops(s,'后门卸货',nothing).map(h=>h.visitId)).toEqual([21]);
    expect(searchStops(s,'merge-77',nothing).map(h=>h.visitId)).toEqual([22]);
  });
  it('reports the driver and stop sequence, or unassigned', () => {
    const hits = searchStops(plan(),'99917',nothing);
    expect(hits.map(h=>[h.visitId,h.driverId,h.sequence])).toEqual([[11,1,1],[12,1,2],[21,2,1],[22,2,2],[31,null,null]]);
    expect(hits.at(-1)!.driverName).toBeNull();
  });
  it('keeps hidden routes findable and labels them', () => {
    const hidden:Hidden = {drivers:new Set([2]), stops:new Set([11])};
    const hits = searchStops(plan(),'99917',hidden);
    expect(hits.map(h=>h.visitId)).toEqual([11,12,21,22,31]);
    expect(hits.find(h=>h.visitId===21)!.routeHidden).toBe(true);
    expect(hits.find(h=>h.visitId===12)!.routeHidden).toBe(false);
    expect(hits.find(h=>h.visitId===11)!.stopHidden).toBe(true);
  });
  it('ignores depot steps and blank queries', () => {
    expect(searchStops(plan(),'   ',nothing)).toEqual([]);
    expect(searchStops(plan(),'600',nothing)).toEqual([]);
  });
});