import {describe, expect, it} from 'vitest';
import type {PlannedDriver} from '../types';
import {resolveTacDriver} from './tac';

const drivers = [{id: 1}, {id: 2}] as PlannedDriver[];

describe('resolveTacDriver', () => {
  it('prefers the last successfully assigned driver', () => {
    expect(resolveTacDriver(drivers, 2, 1)).toBe(2);
  });

  it('keeps an explicit selection when there is no new assignment', () => {
    expect(resolveTacDriver(drivers, null, 2)).toBe(2);
  });

  it('asks for a driver when multiple candidates remain', () => {
    expect(resolveTacDriver(drivers, null, null)).toBeNull();
  });

  it('selects the only available driver automatically', () => {
    expect(resolveTacDriver([drivers[0]], null, null)).toBe(1);
  });

  it('drops a target that no longer exists', () => {
    expect(resolveTacDriver(drivers, 99, 99)).toBeNull();
  });
});
