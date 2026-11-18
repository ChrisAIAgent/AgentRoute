import {expect, it} from 'vitest';
import {inside, mergeSelection, selectPolygon} from './geometry';

it('selects geographic points including the boundary', () => {
  const polygon = [{lat: 0, lng: 0}, {lat: 0, lng: 3}, {lat: 3, lng: 3}, {lat: 3, lng: 0}];
  expect(inside({lat: 1, lng: 1}, polygon)).toBe(true);
  expect(inside({lat: 0, lng: 0}, polygon)).toBe(true);
  expect(inside({lat: 4, lng: 0}, polygon)).toBe(false);
  expect(selectPolygon([{id: 1, lat: 1, lng: 1}, {id: 2, lat: 4, lng: 0}], polygon)).toEqual([1]);
});

it('unions and subtracts without mutating the previous selection', () => {
  const previous = new Set([1, 2]);
  expect([...mergeSelection(previous, [2, 3], 'union')]).toEqual([1, 2, 3]);
  expect([...mergeSelection(previous, [2], 'subtract')]).toEqual([1]);
  expect([...previous]).toEqual([1, 2]);
});

it('checks 218 stops against a 200-vertex polygon within 50ms', () => {
  const stops = Array.from({length: 218}, (_, id) => ({id, lat: 45.4 + id / 10000, lng: -73.5 + id / 10000}));
  const polygon = Array.from({length: 200}, (_, index) => ({lat: 45.41 + Math.sin(index / 200 * Math.PI * 2), lng: -73.49 + Math.cos(index / 200 * Math.PI * 2)}));
  const started = performance.now();
  expect(selectPolygon(stops, polygon)).toHaveLength(218);
  const elapsed = performance.now() - started;
  console.info('lasso_218_ms', elapsed);
  expect(elapsed).toBeLessThan(50);
});
