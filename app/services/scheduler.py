"""Canonical server-side steps, metrics and ADR-009 fingerprint."""
import hashlib
import math
import json

from app.errors import AppError


def shift_end(driver):
    return driver['shift_end'] + (1440 if driver['shift_end'] < driver['shift_start'] else 0)


def fingerprint(drivers):
    canonical = '|'.join(f"{d['id']}:{s['seq']}:{s['visit_id'] or 0}:{s['arrival_min']}"
                         for d in sorted(drivers, key=lambda d:d['id'])
                         for s in sorted(d['steps'], key=lambda s:s['seq']))
    return hashlib.sha256(canonical.encode()).hexdigest()


def lay_out_route(driver, ordered_visit_ids, visits, indices, matrix, departure,
                  start_overrides=None, *, collect_steps=True, collect_timing=False):
    """Pure route arithmetic. No validation, mutation, warnings or database IO."""
    depot = indices[('depot', driver['id'])]
    endpoint = matrix.get('ends', {}).get(driver['id'], depot)
    travel = matrix.get('vehicle_travel', {}).get(driver['id'], matrix['travel'])
    rests = driver.get('_scheduled_breaks', driver.get('breaks', []))
    rests = json.loads(rests) if isinstance(rests, str) else rests
    windows = sorted((b['start'], b['start'] + (b.get('duration_min') or b['end'] - b['start'])) for b in rests)
    def arrive(finish, minutes):
        arrival = finish + minutes
        for begin, end in windows:
            if finish < end and arrival > begin:
                arrival += end - max(finish, begin)
        return arrival
    previous, finish = depot, departure
    steps = []
    if collect_steps:
        steps.append(dict(visit_id=None, stop_number=0, seq=0, arrival_min=departure,
                          start_min=departure, finish_min=None, idle_min=0, distance_m=0.0, load=None))
    distance, load, late, late_count = 0.0, 0, 0, 0
    drive_min = wait_min = service_min = 0
    waiting_stops = []
    for offset, vid in enumerate(ordered_visit_ids):
        visit, index = visits[vid], indices[vid]
        leg_time = travel[previous][index]
        arrival = arrive(finish, leg_time) if windows else finish + leg_time
        opening = visit['tw_start']
        start = (start_overrides[offset] if start_overrides is not None
                 else opening if opening is not None and opening > arrival else arrival)
        if collect_timing:
            drive_min += leg_time
            service_min += visit['duration_min']
            waiting = max(0, start - arrival)
            wait_min += waiting
            if waiting:
                waiting_stops.append({'visit_id': vid, 'name': visit.get('name', str(vid)), 'wait_min': waiting,
                                      'arrival_min': arrival, 'opening_min': opening})
        if start_overrides is None:
            for begin, end in windows:
                if start < end and start + visit['duration_min'] > begin:
                    start = end
        end = start + visit['duration_min']
        closing = visit['tw_end']
        tardiness = start - closing if closing is not None and start > closing else 0
        late += tardiness
        late_count += int(tardiness > 0)
        segment = matrix['metres'][previous][index]
        if collect_steps:
            steps.append(dict(visit_id=vid, stop_number=offset+1, seq=offset+1, arrival_min=arrival,
                              start_min=start, finish_min=end, idle_min=start-arrival,
                              distance_m=segment, load=visit['load']))
        distance += segment
        load += visit['load']
        previous, finish = index, end
    return_drive = travel[previous][endpoint] if ordered_visit_ids else 0
    returned = arrive(finish, return_drive) if ordered_visit_ids else departure
    segment = matrix['metres'][previous][endpoint] if ordered_visit_ids else 0.0
    if collect_steps:
        steps.append(dict(visit_id=None, stop_number=999, seq=len(steps), arrival_min=returned,
                          start_min=returned, finish_min=None, idle_min=0, distance_m=segment, load=None))
    result = dict(steps=steps, distance_m=distance+segment, late_min=late, late_count=late_count,
                  overtime_min=max(0, returned-shift_end(driver)), returned_min=returned, load=load)
    if collect_timing:
        drive_min += return_drive
        result['timing'] = dict(drive_min=drive_min, wait_min=wait_min, service_min=service_min,
                                break_min=returned - departure - drive_min - wait_min - service_min,
                                waiting_stops=waiting_stops)
    return result


def build_plan(snapshot, routes, matrix, unserved, options, solve_ms, solver_version):
    visits = {v['id']:v for v in snapshot['visits']}
    indices = {v['id']:i for i,v in enumerate(snapshot['visits'])}
    drivers, distance, total_time, late, late_count, overtime, used = [], 0.0, 0, 0, 0, 0, 0
    assigned = set()
    for number, driver in enumerate(snapshot['drivers']):
        route = routes[driver['id']]
        departure = route['departure']
        ids = [vid for vid, _ in route['visits']]
        indices[('depot', driver['id'])] = len(visits)+number
        layout = lay_out_route(driver, ids, visits, indices, matrix, departure,
                               [start for _, start in route['visits']])
        steps, load, returned = layout['steps'], layout['load'], layout['returned_min']
        for step in steps[1:-1]:
            vid = step['visit_id']
            if vid in assigned:
                raise AppError(422,'E_INFEASIBLE','求解结果出现重复停点',{'visit_id':vid})
            assigned.add(vid)
            lower, upper = visits[vid]['tw_start'], visits[vid]['tw_end']
            if step['start_min'] < step['arrival_min'] or (lower is not None and step['start_min'] < lower) or (options['tw_mode']=='hard' and upper is not None and step['start_min']>upper):
                raise AppError(422,'E_INFEASIBLE','求解结果时间约束校验失败',{'visit_id':vid,'driver_id':driver['id'],'window':[lower,upper]})
            distance += step['distance_m']
        if departure < driver['shift_start'] or returned>shift_end(driver) or (driver['capacity'] and load>driver['capacity']):
            raise AppError(422,'E_INFEASIBLE','求解结果容量或班次约束校验失败',{'driver_id':driver['id'],'load':load,'return_min':returned})
        distance += steps[-1]['distance_m']
        late += layout['late_min']
        late_count += layout['late_count']
        total_time += returned-departure
        overtime += layout['overtime_min']
        used += int(bool(route['visits']))
        drivers.append(dict(driver,steps=steps,total_load=load,number_of_stops=len(route['visits'])))
    unserved_ids = [u['visit_id'] for u in unserved]
    if len(set(unserved_ids))!=len(unserved_ids) or assigned.intersection(unserved_ids) or assigned.union(unserved_ids)!=set(visits):
        raise AppError(422,'E_INFEASIBLE','停点去向校验失败，请重新求解')
    warnings=[]
    if matrix.get('degraded'):
        warnings.append(dict(code='MATRIX_DEGRADED', mode=matrix.get('mode'), reason=matrix['degraded']))
    if matrix.get('fallback_cells'):
        warnings.append(dict(code='MATRIX_FALLBACK_CELLS', count=matrix['fallback_cells']))
    axis_start = math.floor((min(min(d['shift_start'],d['steps'][0]['arrival_min']) for d in drivers)-30)/30)*30
    axis_end = math.ceil((max(max(shift_end(d),d['steps'][-1]['arrival_min']) for d in drivers)+30)/30)*30
    metrics=dict(vehicles_used=used,unserved=len(unserved),total_distance_km=distance/1000,total_time_min=total_time,
                 late_minutes=late,late_count=late_count,overtime_minutes=overtime,solve_ms=solve_ms,
                 feasible=True,solver='ortools',solver_version=solver_version,
                 matrix_mode=matrix.get('mode','geometric'),distance_source=matrix.get('source','geometric'),
                 fallback_cells=matrix.get('fallback_cells',0),degraded=matrix.get('degraded'))
    return dict(drivers=drivers,unserved=sorted(unserved,key=lambda u:u['visit_id']),metrics=metrics,
                fingerprint=fingerprint(drivers),warnings=warnings,
                timeline={'start_min':axis_start,'end_min':axis_end,'ticks':list(range(axis_start,axis_end+1,30))})
