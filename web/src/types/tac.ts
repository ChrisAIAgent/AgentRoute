export interface TacRunSummary {
  run_id: string;
  conversation_id: string;
  project_id: number;
  driver_id: number;
  solution_id: number;
  project_version: number;
  intent: 'analyze' | 'sequence' | 'clarify';
  state: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'taken_over';
  phase: string;
  model: {provider: string; name: string; config_id: string};
  knowledge: {version: string; sha256: string};
  error: {code: string; message: string; detail: Record<string, unknown>} | null;
  created_at: string;
  updated_at: string;
}

export interface TacEvent {
  run_id: string;
  seq: number;
  phase: string;
  payload: {driver_id?: number; message?: string; code?: string; [key: string]: unknown};
  created_at: string;
}

export interface TacMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  metadata: {run_id?: string; candidate_id?: string | null};
  created_at: string;
}

export interface TacCandidate {
  candidate_id: string;
  order: number[];
  distance_km: number;
  late_min: number;
  late_count: number;
  overtime_min: number;
  duration_min: number;
  returned_min: number;
  load: number;
  capacity_ok: boolean;
  group_violations: number[][];
  bank_transitions: number;
  reversals?: number;
  risk?: {
    minimum_close_slack: number | null;
    new_red: {visit_id: number; before: number; after: number; drop: number}[];
    new_red_count?: number;
    red_count: number;
    yellow_deficit: number;
    avoidable_late_min: number;
    unavoidable: {visit_id: number; name: string; minutes: number}[];
    unavoidable_late_min?: number;
    street_reentries: number;
    zone_reentries: number;
  };
  operational?: {street_gaps: number; street_reversals: number; local_gaps: number; tight_window_risk: number};
  late_stops?: {visit_id: number; name: string; late_min: number; unavoidable_at_departure: boolean}[];
  timing?: {
    drive_min: number;
    wait_min: number;
    service_min: number;
    break_min: number;
    waiting_stops: {visit_id: number; name: string; wait_min: number; arrival_min?: number; opening_min?: number | null}[];
  };
}

export type TacChoiceReason = 'avoid_wait' | 'less_distance' | 'fewer_crossings' | 'keep_order';

export interface TacRouteChoice {
  kind: 'apply' | 'keep';
  candidate_id: string;
  reason: TacChoiceReason | null;
}

export interface TacAnalysis {
  driver_id: number;
  driver_name: string;
  solution_id: number;
  project_version: number;
  baseline: TacCandidate;
  candidates: TacCandidate[];
  best_candidate_id: string;
  pipeline_version?: number;
  read_only?: boolean;
  decision_reason?: 'protect_windows' | 'keep_area_together' | 'save_time' | 'save_distance' | 'keep_current';
  alternative_candidates?: string[];
  preference?: TacRouteChoice & {plan_date: string};
  objective_candidates?: Record<'time' | 'distance' | 'smooth', string>;
  recommendation: 'apply' | 'keep' | 'review';
  auto_apply_allowed: boolean;
  findings: {code: string; [key: string]: unknown}[];
  detour_segments: {from_visit_id: number | null; to_visit_id: number; from_name: string; to_name: string; distance_km: number; travel_min: number; late_min: number}[];
  measurement: {source: string; matrix_mode: string; degraded: string | null; fallback_cells: number; geometry_status: string | null; geometry_crossings: number | null; road_km: number | null; river_boundary: string};
  rules: {same_address_groups: number[][]; proximity_groups: number[][]; shift_end: number; locked: boolean; evaluated_orders?: number};
}

export interface TacSnapshot {
  choice?: TacRouteChoice | null;
  run: TacRunSummary;
  events: TacEvent[];
  messages: TacMessage[];
  analysis: TacAnalysis | null;
  result: {decision: {action: string; reply: string; candidate_id: string | null; explanation?: unknown}; applied?: {candidate_id: string; solution_id: number; project_version: number}} | null;
}

export interface TacStatus {
  configured: boolean;
  model: {provider: string; model_name: string; config_id: string};
  knowledge: {ready: boolean; city?: string; version?: string; sha256?: string; code?: string; message?: string; detail?: Record<string, unknown>};
  active_run: TacRunSummary | null;
}
