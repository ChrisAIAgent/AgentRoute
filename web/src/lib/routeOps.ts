import type {Solution} from '../types';
import {resolveLanding,routeIds,type Move} from './drag';

/** Reverses the service stops only, through the same landing computation the drag uses. */
export function reverseMoves(solution:Solution,driverId:number):Move[]|null {
  const ids=routeIds(solution.drivers.find(d=>d.id===driverId));
  if(ids.length<2)return null;
  const landing=resolveLanding(solution,[...ids].reverse(),{kind:'row',driverId});
  return landing?.changed?landing.moves:null;
}