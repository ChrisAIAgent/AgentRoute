"""Manual order policy; all route arithmetic belongs to scheduler.lay_out_route."""
import math
from app.services.matrix import build_matrix
from app.services.driver_locations import require_driver_locations
from app.services.scheduler import lay_out_route, fingerprint, shift_end

STEP_FIELDS = ('visit_id', 'stop_number', 'seq', 'arrival_min', 'start_min', 'finish_min', 'idle_min', 'distance_m', 'load')


def retained_layout(driver, previous, visits):
    steps = [{field: step[field] for field in STEP_FIELDS} for step in previous['steps']]
    tardiness = [max(0, step['start_min'] - visits[step['visit_id']]['tw_end'])
                 for step in steps[1:-1] if visits[step['visit_id']]['tw_end'] is not None]
    returned = steps[-1]['arrival_min']
    return dict(steps=steps, load=sum(s['load'] or 0 for s in steps),
                distance_m=sum(s['distance_m'] or 0 for s in steps),
                late_min=sum(tardiness), late_count=sum(t > 0 for t in tardiness),
                returned_min=returned, overtime_min=max(0, returned-shift_end(driver)))


def recompute(snapshot, orders, departures, unserved, solver_version, start_overrides=None, *, retained=None, matrix=None):
    visits = {v['id']: v for v in snapshot['visits']}
    indices = {v['id']: i for i, v in enumerate(snapshot['visits'])}
    retained = retained or {}
    require_driver_locations(
        (d for d in snapshot['drivers'] if orders[d['id']] and not retained.get(d['id'], {}).get('steps')),
        snapshot['project'],
    )
    drivers, warnings = [], []
    distance, total_time, late, late_count, overtime, used = 0.0, 0, 0, 0, 0, 0
    matrix_used = False
    for number, driver in enumerate(snapshot['drivers']):
        indices[('depot', driver['id'])] = len(visits)+number
        departure = departures.get(driver['id'], driver['shift_start'])
        ids = orders[driver['id']]
        overrides = start_overrides.get(driver['id']) if start_overrides else None
        previous = retained.get(driver['id'])
        if previous and previous['steps']:
            layout = retained_layout(driver, previous, visits)
        else:
            if matrix is None:
                matrix = build_matrix(snapshot)
            matrix_used = True
            layout = lay_out_route(driver, ids, visits, indices, matrix, departure, overrides)
        steps = layout['steps']
        drivers.append(dict(driver, steps=steps, total_load=layout['load'], number_of_stops=len(ids)))
        for step in steps[1:-1]:
            upper = visits[step['visit_id']]['tw_end']
            if upper is not None and step['start_min'] > upper:
                warnings.append(dict(code='LATE', visit_id=step['visit_id'], late_min=step['start_min']-upper))
        if driver['capacity'] and layout['load'] > driver['capacity']:
            warnings.append(dict(code='OVER_CAPACITY', driver_id=driver['id'], load=layout['load'], capacity=driver['capacity']))
        if layout['overtime_min']:
            warnings.append(dict(code='OVERTIME', driver_id=driver['id'], overtime_min=layout['overtime_min']))
        distance += layout['distance_m']
        total_time += layout['returned_min']-departure
        late += layout['late_min']
        late_count += layout['late_count']
        overtime += layout['overtime_min']
        used += int(bool(ids))
    start = math.floor((min((min(d['shift_start'], d['steps'][0]['arrival_min']) for d in drivers), default=0)-30)/30)*30
    end = math.ceil((max((max(shift_end(d), d['steps'][-1]['arrival_min']) for d in drivers), default=1440)+30)/30)*30
    if matrix_used and matrix.get('degraded'):
        warnings.append(dict(code='MATRIX_DEGRADED', mode=matrix.get('mode'), reason=matrix['degraded']))
    if matrix_used and matrix.get('fallback_cells'):
        warnings.append(dict(code='MATRIX_FALLBACK_CELLS', count=matrix['fallback_cells']))
    return dict(drivers=drivers, unserved=sorted(unserved, key=lambda u:u['visit_id']), warnings=warnings,
                fingerprint=fingerprint(drivers), timeline=dict(start_min=start, end_min=end, ticks=list(range(start, end+1, 30))),
                metrics=dict(vehicles_used=used, unserved=len(unserved), total_distance_km=distance/1000,
                             total_time_min=total_time, late_minutes=late, late_count=late_count, overtime_minutes=overtime,
                             solve_ms=0, feasible=not any(w['code'] in ('OVER_CAPACITY','LATE','OVERTIME') for w in warnings),
                             solver='ortools', solver_version=solver_version,
                             matrix_mode=matrix.get('mode', 'geometric') if matrix_used else 'retained',
                             distance_source=matrix.get('source', 'geometric') if matrix_used else 'retained',
                             fallback_cells=matrix.get('fallback_cells', 0) if matrix_used else 0,
                             degraded=matrix.get('degraded') if matrix_used else None))
