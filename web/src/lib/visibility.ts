import type {PlannedDriver, Solution} from '../types';

export interface Hidden {
  drivers: Set<number>;
  stops: Set<number>;
}

export const nothingHidden: Hidden = {drivers: new Set(), stops: new Set()};

/** A driver with only depot steps is an empty vehicle (docs/11 §8.6). */
export function isEmptyDriver(driver: PlannedDriver): boolean {
  return !driver.steps.some(step => step.visit_id != null);
}

/** View-only filter: never reorders, recolors or renumbers the remaining drivers. */
export function visibleDriverRows(drivers: PlannedDriver[], hideEmpty: boolean): PlannedDriver[] {
  return hideEmpty ? drivers.filter(driver => !isEmptyDriver(driver)) : drivers;
}

/** ADR-023: visibility is route hide + stop hide; unserved stops have no route to hide. */
export function isStopVisible(visitId: number, driverId: number | null | undefined, hidden: Hidden): boolean {
  if (hidden.stops.has(visitId)) return false;
  return driverId == null || !hidden.drivers.has(driverId);
}

export function visibleVisitIds(solution: Solution, hidden: Hidden): Set<number> {
  const ids = new Set<number>();
  for (const driver of solution.drivers) {
    if (hidden.drivers.has(driver.id)) continue;
    for (const step of driver.steps) {
      if (step.visit_id != null && !hidden.stops.has(step.visit_id)) ids.add(step.visit_id);
    }
  }
  for (const item of solution.unserved) {
    if (!hidden.stops.has(item.visit_id)) ids.add(item.visit_id);
  }
  return ids;
}

/** Hiding a stop drops it from the selection immediately; identity is kept when nothing changes. */
export function pruneSelection(selected: Set<number>, visible: Set<number>): Set<number> {
  const next = new Set([...selected].filter(id => visible.has(id)));
  return next.size === selected.size ? selected : next;
}