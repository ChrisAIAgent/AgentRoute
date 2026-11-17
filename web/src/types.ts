export interface Project { id: number; name: string; plan_date: string; version: number; visit_count: number; driver_count: number; status: string }
export interface Driver { id: number; name: string; person_key: string; trip_seq: number; plate: string | null; phone: string | null; capacity: number; shift_start: number; shift_end: number; start_address: string }
export interface Visit { id: number; name: string; address: string; lat: number | null; lng: number | null; tw_start: number | null; tw_end: number | null; duration_min: number; load: number; notes: string | null; notes2: string | null; types: string | null; custom_notes: Record<string,string>; geocode_state: string }
export interface Issue { row: number; level: string; field: string; message: string }
export interface Preview { import_id: string; state: string; done: number; total: number | null; columns: string[]; fields: string[]; mapping: Record<string,string>; blockers: number; warnings: number; issues: Issue[]; error?: string }
export const hhmm = (n: number | null) => n == null ? '' : `${String(Math.floor(n / 60)).padStart(2,'0')}:${String(n % 60).padStart(2,'0')}`;
