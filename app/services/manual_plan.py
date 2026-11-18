"""Manual order policy; all route arithmetic belongs to scheduler.lay_out_route."""
import math
from app.services.matrix import build_matrix
from app.services.scheduler import lay_out_route, fingerprint, shift_end


def recompute(snapshot, orders, departures, unserved, solver_version, start_overrides=None):
    visits = {v['id']: v for v in snapshot['visits']}
    indices = {v['id']: i for i, v in enumerate(snapshot['visits'])}
    matrix = build_matrix(snapshot)
    drivers, warnings = [], []
    distance, total_time, late, late_count, overtime, used = 0.0, 0, 0, 0, 0, 0
    for number, driver in enumerate(snapshot['drivers']):
        indices[('depot', driver['id'])] = len(visits)+number
        departure = departures.get(driver['id'], driver['shift_start'])
        ids = orders[driver['id']]
        overrides = start_overrides.get(driver['id']) if start_overrides else None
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
    occupied = [d for d in drivers if d['number_of_stops']]
    for i, a in enumerate(occupied):
        for b in occupied[i+1:]:
            if a['person_key'] == b['person_key'] and max(a['steps'][0]['arrival_min'], b['steps'][0]['arrival_min']) < min(a['steps'][-1]['arrival_min'], b['steps'][-1]['arrival_min']):
                warnings.append(dict(code='ROUTE_OCCUPANCY_OVERLAP', driver_ids=[a['id'], b['id']], detail='同人实际路线占用时间重叠'))
    start = math.floor((min(min(d['shift_start'], d['steps'][0]['arrival_min']) for d in drivers)-30)/30)*30
    end = math.ceil((max(max(shift_end(d), d['steps'][-1]['arrival_min']) for d in drivers)+30)/30)*30
    return dict(drivers=drivers, unserved=sorted(unserved, key=lambda u:u['visit_id']), warnings=warnings,
                fingerprint=fingerprint(drivers), timeline=dict(start_min=start, end_min=end, ticks=list(range(start, end+1, 30))),
                metrics=dict(vehicles_used=used, unserved=len(unserved), total_distance_km=distance/1000,
                             total_time_min=total_time, late_minutes=late, late_count=late_count, overtime_minutes=overtime,
                             solve_ms=0, feasible=not any(w['code'] in ('OVER_CAPACITY','LATE','OVERTIME') for w in warnings),
                             solver='ortools', solver_version=solver_version))
