import type {Solution} from '../types';
import type {Hidden} from './visibility';

export interface StopHit {
  visitId:number;
  name:string;
  address:string;
  driverId:number|null;
  driverName:string|null;
  sequence:number|null;
  routeHidden:boolean;
  stopHidden:boolean;
}

/** Order number, name, address and merchant notes; the merged order number counts as an order number too. */
function haystack(visit:{name:string;address:string;notes:string|null;notes2:string|null;custom_notes:Record<string,string>}):string {
  return [visit.name, visit.address, visit.notes, visit.notes2, visit.custom_notes['合并订单号']]
    .filter(Boolean).join('\n').toLowerCase();
}

/** Project-wide stop search over the reviewed plan: hidden routes stay findable and are labelled,
 *  because ADR-023 hides markers only — the dispatcher must still be able to reach the stop. */
export function searchStops(solution:Solution, query:string, hidden:Hidden):StopHit[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const hits:StopHit[] = [];
  for (const driver of solution.drivers) {
    for (const step of driver.steps) {
      const visit = step.visit;
      if (step.visit_id == null || !visit || !haystack(visit).includes(q)) continue;
      hits.push({visitId: visit.id, name: visit.name, address: visit.address, driverId: driver.id,
        driverName: driver.name, sequence: step.stop_number,
        routeHidden: hidden.drivers.has(driver.id), stopHidden: hidden.stops.has(visit.id)});
    }
  }
  for (const item of solution.unserved) {
    const visit = item.visit;
    if (!visit || !haystack(visit).includes(q)) continue;
    hits.push({visitId: visit.id, name: visit.name, address: visit.address, driverId: null,
      driverName: null, sequence: null, routeHidden: false, stopHidden: hidden.stops.has(visit.id)});
  }
  return hits;
}