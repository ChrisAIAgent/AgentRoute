import type { EngineIdentity } from './branding';
export interface Project { id: number; name: string; plan_date: string; city_code?: string | null; version: number; visit_count: number; driver_count: number; status: string; current_solution: number | null; depot_lat?:number|null; depot_lng?:number|null; depot_address?:string|null; read_only?:boolean; settings?:string }
export interface GeoCity { code: string; name_zh: string; name_en: string; province: string }
export interface GeoProvince { code: string; name_zh: string; name_en: string; cities: GeoCity[] }
export interface CityContext extends GeoCity { province_zh: string; province_en: string }
export interface Driver { id: number; name: string; person_key: string; trip_seq: number; plate: string | null; phone: string | null; capacity: number; shift_start: number; shift_end: number; start_address: string; start_lat?:number|null; start_lng?:number|null; locked?:number; is_placeholder?:number; speed_kmh?:number|null; speed_factor?:number|null; breaks?:string|{start:number;end:number}[]; end_address?:string|null; end_lat?:number|null; end_lng?:number|null }
export interface Visit { id: number; name: string; address: string; lat: number | null; lng: number | null; tw_start: number | null; tw_end: number | null; duration_min: number; load: number; notes: string | null; notes2: string | null; types: string | null; custom_notes: Record<string,string>; geocode_state: string }
export interface Issue { row: number; level: string; field: string; message: string }
export interface DriverAddressReport {matched: number; pending: {address: string; start: number; end: number}[]}
export interface Preview { import_id: string; state: string; done: number; total: number | null; columns: string[]; fields: string[]; mapping: Record<string,string>; blockers: number; warnings: number; issues: Issue[]; error?: string; address_report?: DriverAddressReport }
export { hhmm } from './lib/time';

export interface Step { id: number; driver_id: number; visit_id: number|null; seq: number; stop_number: number; arrival_min: number; start_min: number|null; finish_min: number|null; idle_min: number; duration_min: number; distance_m: number|null; distance_km: number|null; load: number|null; visit: Visit|null }
export interface PlannedDriver extends Driver { steps: Step[]; total_load: number; number_of_stops: number; route_start?: [number, number] | null; route_end?: [number, number] | null; route_location_stale?: boolean }
export interface PlanWarning {code:string;detail?:string;driver_ids?:number[];driver_id?:number;visit_id?:number;load?:number;capacity?:number;late_min?:number;overtime_min?:number;reason?:string;count?:number;mode?:string}
export interface Solution { id: number; solution_id:number; project_id:number; project_version:number; version_no: number; version_total:number; can_undo:boolean;can_redo:boolean;can_revert:boolean; fingerprint: string; metrics: { vehicles_used: number; unserved: number; total_distance_km: number; total_time_min: number; late_count: number; late_minutes: number; overtime_minutes: number; solve_ms: number; feasible: boolean; solver: string; solver_version: string; local_engine?: EngineIdentity & {driver_ids: number[]}; matrix_mode?: string; distance_source?: string; fallback_cells?: number; degraded?: string|null }; drivers: PlannedDriver[]; unserved: {visit_id:number;reason:string;detail:string|Record<string,unknown>;visit:Visit}[]; timeline: {start_min:number;end_min:number;ticks:number[]}; warnings:PlanWarning[] }
export interface Job {job_id:string;state:'queued'|'running'|'cancelling'|'cancelled'|'succeeded'|'failed';progress:{phase:string;done:number;total:number};result?:{solution_id:number;version:number}}
export interface RoadRouteLeg {distance_m:number;duration_s:number}
export interface RoadRoutes {solution_id:number;version_no:number;project_version:number;drivers:RoadRoute[]}
export interface RoadRoute {
  solution_id:number;driver_id:number;version_no:number;project_version:number;order:number[];
  plan_distance_km:number;depot:[number|null,number|null];endpoint:[number|null,number|null];
  status:'ok'|'offline'|'unreachable'|'error'|'missing_coords';source:'osrm'|'offline';reason:string|null;
  geometry:{type:'LineString';coordinates:[number,number][]}|null;
  road_km:number|null;base_drive_min:number|null;legs:RoadRouteLeg[];
  waypoints:{location:[number,number];snapped_m:number;name:string}[];
  missing?:{kind:'stop'|'depot';label:string;index:number|null;visit_id:number|null;name:string|null}[];
  failed_leg?:{from_index:number;to_index:number;from:[number,number];to:[number,number];cause:string}|null;
}
