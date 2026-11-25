import {describe, it, expect} from 'vitest';
import {roadOverlayLines} from './road';
import type {RoadRoute} from '../types';

const payload = (driverId: number, coordinates: [number, number][] | null): RoadRoute => ({
  solution_id: 1, driver_id: driverId, version_no: 1, project_version: 1, order: [],
  plan_distance_km: 1, depot: [45.4, -73.5], endpoint: [45.4, -73.5],
  status: coordinates ? 'ok' : 'offline', source: coordinates ? 'osrm' : 'offline', reason: null,
  geometry: coordinates ? {type: 'LineString', coordinates} : null,
  road_km: 1, base_drive_min: 1, legs: [], waypoints: [],
});

const drivers = [{id: 11}, {id: 22}, {id: 33}];
const colors = ['#a', '#b', '#c'];
const coords: [number, number][] = [[-73.5, 45.4], [-73.6, 45.5]];

describe('the default road overlay', () => {
  it('draws one polyline per driver with geometry, in the driver colour', () => {
    const lines = roadOverlayLines(drivers, [payload(11, coords), payload(22, coords), payload(33, coords)], new Set(), colors, null);
    expect(lines.map(l => l.driverId)).toEqual([11, 22, 33]);
    expect(lines.map(l => l.color)).toEqual(colors);
    expect(lines[0].points).toEqual([{lat: 45.4, lng: -73.5}, {lat: 45.5, lng: -73.6}]);
  });
  it('skips hidden drivers and drivers without geometry', () => {
    const lines = roadOverlayLines(drivers, [payload(11, coords), payload(22, null), payload(33, coords)], new Set([33]), colors, null);
    expect(lines.map(l => l.driverId)).toEqual([11]);
  });
  it('skips drivers the batch did not return', () => {
    const lines = roadOverlayLines(drivers, [payload(22, coords)], new Set(), colors, null);
    expect(lines.map(l => l.driverId)).toEqual([22]);
    expect(lines[0].color).toBe('#b');
  });
  it('an isolated driver suppresses the overlay (single-driver layer draws it)', () => {
    expect(roadOverlayLines(drivers, [payload(11, coords)], new Set(), colors, 11)).toEqual([]);
  });
  it('no payloads means no overlay', () => {
    expect(roadOverlayLines(drivers, null, new Set(), colors, null)).toEqual([]);
    expect(roadOverlayLines(drivers, [], new Set(), colors, null)).toEqual([]);
  });
});