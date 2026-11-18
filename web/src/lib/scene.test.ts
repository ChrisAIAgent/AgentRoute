import {beforeEach, describe, it, expect} from 'vitest';
import {clampRatio, emptyScene, mergeScene, pruneScene, readScene, saveScene} from './scene';

const store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  (globalThis as {localStorage?: unknown}).localStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
  };
});

describe('the dispatch scene is saved per project', () => {
  it('keeps two projects apart', () => {
    saveScene(1, {view: {lat: 45.5, lng: -73.5, zoom: 12}, gantt: {top: 180, left: 40}, ratio: 42, selected: [10, 11], detailId: 10, solutionId: 90});
    saveScene(2, {view: {lat: 43.7, lng: -79.4, zoom: 10}, ratio: 25, selected: [20]});
    expect(readScene(1)).toEqual({view: {lat: 45.5, lng: -73.5, zoom: 12}, gantt: {top: 180, left: 40}, ratio: 42, selected: [10, 11], detailId: 10, solutionId: 90});
    expect(readScene(2).gantt).toEqual({top: 0, left: 0});
    expect(readScene(2).detailId).toBeNull();
    expect(readScene(3)).toEqual(emptyScene);
  });
  it('merges patches without dropping untouched fields', () => {
    saveScene(1, {gantt: {top: 90, left: 12}, selected: [5]});
    const next = saveScene(1, {gantt: {top: 200, left: 12}});
    expect(next.gantt).toEqual({top: 200, left: 12});
    expect(next.selected).toEqual([5]);
    expect(mergeScene(emptyScene, {gantt: {top: 7, left: 0}}).gantt).toEqual({top: 7, left: 0});
  });
  it('clamps the split ratio to the draggable range', () => {
    expect(clampRatio(5)).toBe(20);
    expect(clampRatio(99)).toBe(80);
    expect(clampRatio(Number.NaN)).toBe(30);
    saveScene(1, {ratio: 400});
    expect(readScene(1).ratio).toBe(80);
  });
  it('drops selection and details for stops the server no longer has', () => {
    const scene = mergeScene(emptyScene, {selected: [1, 2, 3], detailId: 2});
    expect(pruneScene(scene, new Set([1, 3]))).toEqual({...scene, selected: [1, 3], detailId: null});
    const deletedDetail = pruneScene(scene, new Set([1, 2, 3]));
    expect(deletedDetail).toBe(scene);
    expect(pruneScene(scene, new Set([1, 3])).detailId).toBeNull();
    expect(pruneScene(mergeScene(emptyScene, {selected: [1], detailId: 9}), new Set([1])).detailId).toBeNull();
  });
  it('survives corrupted storage without throwing', () => {
    store.set('chrisdispatch.scenes', '{not json');
    expect(readScene(1)).toEqual(emptyScene);
  });
});
