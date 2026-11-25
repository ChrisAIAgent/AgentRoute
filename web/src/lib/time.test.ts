import {it,expect} from 'vitest';
import {hhmm,duration} from './time';

it('formats clock and overnight minutes',()=>{
  expect([0,660,711,1439,1440,1470,1500].map(hhmm)).toEqual(['00:00','11:00','11:51','23:59','00:00+1','00:30+1','01:00+1']);
  expect(hhmm(null)).toBe('');expect(hhmm(undefined)).toBe('');
});
it('formats Chinese durations',()=>{
  expect([0,20,80,120].map(duration)).toEqual(['0 分钟','20 分钟','1 小时 20 分钟','2 小时']);
});
