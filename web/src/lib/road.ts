import type {RoadRoute} from '../types';

export interface OverlayLine {driverId: number; points: {lat: number; lng: number}[]; color: string}

/** Default map overlay: one road polyline per visible driver with geometry.
 *  An isolated driver (focusId) suppresses the overlay; the single-driver layer draws it instead. */
export function roadOverlayLines(drivers: {id: number}[], payloads: RoadRoute[] | null | undefined,
                                 hiddenDrivers: Set<number>, colors: string[], focusId: number | null): OverlayLine[] {
  if (!payloads || focusId != null) return [];
  const byId = new Map(payloads.map(p => [p.driver_id, p]));
  const lines: OverlayLine[] = [];
  drivers.forEach((driver, index) => {
    if (hiddenDrivers.has(driver.id)) return;
    const payload = byId.get(driver.id);
    if (!payload?.geometry) return;
    lines.push({driverId: driver.id, color: colors[index],
                points: payload.geometry.coordinates.map(([lng, lat]) => ({lat, lng}))});
  });
  return lines;
}