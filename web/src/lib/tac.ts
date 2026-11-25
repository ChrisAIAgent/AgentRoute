import type {PlannedDriver} from '../types';

export function resolveTacDriver(drivers: PlannedDriver[], preferredDriverId: number | null, currentDriverId: number | null): number | null {
  if (preferredDriverId != null && drivers.some(driver => driver.id === preferredDriverId)) return preferredDriverId;
  if (currentDriverId != null && drivers.some(driver => driver.id === currentDriverId)) return currentDriverId;
  return drivers.length === 1 ? drivers[0].id : null;
}
