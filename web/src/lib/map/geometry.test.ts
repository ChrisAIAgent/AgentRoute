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

// M6-09 regression: fixed marker coordinates + fixed geographic polygon + expected id set.
// Markers are 28px circles centred on the stop coordinate, so the hit point is the centre,
// never the icon silhouette (docs/11 §8.5).
const ZOOM = 12, WORLD = 256 * 2 ** ZOOM, RADIUS = 14;
function toGeo(x: number, y: number) {
  const n = Math.PI - 2 * Math.PI * y / WORLD;
  return {lat: 180 / Math.PI * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n))), lng: x / WORLD * 360 - 180};
}
function toPixel(lat: number, lng: number) {
  const siny = Math.sin(lat * Math.PI / 180);
  return {x: (lng + 180) / 360 * WORLD, y: (0.5 - Math.log((1 + siny) / (1 - siny)) / (4 * Math.PI)) * WORLD};
}
const centre = toPixel(45.5, -73.57);
const px = (dx: number, dy: number) => toGeo(centre.x + dx, centre.y + dy);

it('keeps the fixed lasso fixture: centre inside, boundary, icon overlap and notch', () => {
  // Notched polygon in marker-pixel space: 0,0 → 200,0 → 200,160 → 120,160 → 120,80 → 0,80.
  const shape = [[0, 0], [200, 0], [200, 160], [120, 160], [120, 80], [0, 80]];
  const polygon = shape.map(([dx, dy]) => px(dx, dy));
  const stops = [
    {id: 11, ...px(60, 40)},    // centre well inside
    {id: 12, ...px(0, 40)},     // centre exactly on the left edge
    {id: 13, ...px(210, 40)},   // centre 10px outside, icon still overlaps the edge
    {id: 14, ...px(60, 120)},   // inside the bounding box but inside the notch
    {id: 15, ...px(400, 400)},  // far away
    {id: 16, ...px(160, 120)},  // inside the lower arm
  ];
  expect(210 - 200).toBeLessThan(RADIUS);
  expect(selectPolygon(stops, polygon)).toEqual([11, 12, 16]);
  expect(toPixel(px(60, 40).lat, px(60, 40).lng).x - centre.x).toBeCloseTo(60, 6);
});

it('drops hidden stops from the lasso hit set without touching geometry (ADR-023)', () => {
  const polygon = [[0, 0], [200, 0], [200, 160], [0, 160]].map(([dx, dy]) => px(dx, dy));
  const stops = [{id: 21, ...px(40, 40)}, {id: 22, ...px(80, 80)}, {id: 23, ...px(120, 120)}];
  expect(selectPolygon(stops, polygon)).toEqual([21, 22, 23]);
  const hiddenStops = new Set([22]);
  const visible = stops.filter(stop => !hiddenStops.has(stop.id));
  expect(selectPolygon(visible, polygon)).toEqual([21, 23]);
  const selection = mergeSelection(new Set([21, 22, 23]), selectPolygon(visible, polygon), 'replace');
  expect([...selection]).toEqual([21, 23]);
});
