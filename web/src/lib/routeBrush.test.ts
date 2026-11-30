import {describe, expect, it} from 'vitest';
import {brushHits} from './routeBrush';

describe('brushHits', () => {
  const stops = [
    {id: 1, x: 100, y: 0, radius: 10},
    {id: 2, x: 30, y: 8, radius: 10},
    {id: 3, x: 50, y: 12, radius: 10},
  ];
  const line = [{x: 0, y: 0}, {x: 150, y: 0}];
  it('picks up near misses along fast pointer movement while excluding stops outside the hit area', () => {
    expect(brushHits(line, stops)).toEqual([2, 1]);
  });
  it('orders contacts by stroke direction, not input order', () => {
    expect(brushHits([...line].reverse(), stops)).toEqual([1, 2]);
  });
  it('counts a repeated crossing once', () => {
    expect(brushHits([...line, line[0]], stops)).toEqual([2, 1]);
  });
});
