import {expect, it} from 'vitest';
import {isEmptyDriver, isStopVisible, nothingHidden, pruneSelection, visibleDriverRows, visibleVisitIds} from './visibility';
import type {PlannedDriver, Solution, Step, Visit} from '../types';

const visit = (id: number): Visit => ({id, name: `stop ${id}`, address: '', lat: 45.5, lng: -73.5, tw_start: null, tw_end: null, duration_min: 10, load: 1, notes: null, notes2: null, types: null, custom_notes: {}, geocode_state: 'ok'});
const step = (id: number, visitId: number | null): Step => ({id, driver_id: 0, visit_id: visitId, seq: id, stop_number: visitId == null ? 0 : id, arrival_min: 0, start_min: null, finish_min: null, idle_min: 0, duration_min: 10, distance_m: null, distance_km: null, load: null, visit: visitId == null ? null : visit(visitId)});
const driver = (id: number, visitIds: (number | null)[]): PlannedDriver => {
  const steps = visitIds.map((visitId, index) => step(index + 1, visitId));
  return {id, name: `driver ${id}`, person_key: `p${id}`, trip_seq: 1, plate: null, phone: null, capacity: 100, shift_start: 0, shift_end: 720, start_address: '', steps, total_load: 0, number_of_stops: steps.filter(s => s.visit_id != null).length};
};
const solution = {
  drivers: [driver(1, [null, 101, 102, null]), driver(2, [null, null]), driver(3, [null, 103, null])],
  unserved: [{visit_id: 201, reason: 'capacity', detail: '', visit: visit(201)}, {visit_id: 202, reason: 'manual', detail: '', visit: visit(202)}],
} as unknown as Solution;

it('treats a depot-only route as an empty vehicle', () => {
  expect(isEmptyDriver(solution.drivers[0])).toBe(false);
  expect(isEmptyDriver(solution.drivers[1])).toBe(true);
});

it('filters empty vehicles from the view without reordering the survivors', () => {
  expect(visibleDriverRows(solution.drivers, false).map(d => d.id)).toEqual([1, 2, 3]);
  expect(visibleDriverRows(solution.drivers, true).map(d => d.id)).toEqual([1, 3]);
  expect(solution.drivers.map(d => d.id)).toEqual([1, 2, 3]);
});

it('hides a stop through its own flag or through its route (ADR-023)', () => {
  expect(isStopVisible(101, 1, nothingHidden)).toBe(true);
  expect(isStopVisible(101, 1, {drivers: new Set([1]), stops: new Set()})).toBe(false);
  expect(isStopVisible(101, 1, {drivers: new Set(), stops: new Set([101])})).toBe(false);
  expect(isStopVisible(201, null, {drivers: new Set([1, 2, 3]), stops: new Set()})).toBe(true);
});

it('lists visible ids for assigned and unserved stops', () => {
  expect([...visibleVisitIds(solution, nothingHidden)].sort()).toEqual([101, 102, 103, 201, 202]);
  expect([...visibleVisitIds(solution, {drivers: new Set([1]), stops: new Set([202])})].sort()).toEqual([103, 201]);
});

it('prunes the selection immediately and keeps identity when nothing is hidden', () => {
  const selected = new Set([101, 102, 103, 201]);
  expect(pruneSelection(selected, visibleVisitIds(solution, nothingHidden))).toBe(selected);
  const pruned = pruneSelection(selected, visibleVisitIds(solution, {drivers: new Set([1]), stops: new Set()}));
  expect([...pruned]).toEqual([103, 201]);
  expect([...selected]).toEqual([101, 102, 103, 201]);
});