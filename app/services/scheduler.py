"""Canonical server-side steps, metrics and ADR-009 fingerprint."""
import hashlib
import math

from app.errors import AppError


def shift_end(driver):
    return driver['shift_end'] + (1440 if driver['shift_end'] < driver['shift_start'] else 0)


def fingerprint(drivers):
    canonical = '|'.join(f"{d['id']}:{s['seq']}:{s['visit_id'] or 0}:{s['arrival_min']}"
                         for d in sorted(drivers, key=lambda d:d['id'])
                         for s in sorted(d['steps'], key=lambda s:s['seq']))
    return hashlib.sha256(canonical.encode()).hexdigest()


def build_plan(snapshot, routes, matrix, unserved, options, solve_ms, solver_version):
    visits = {v['id']:v for v in snapshot['visits']}
    indices = {v['id']:i for i,v in enumerate(snapshot['visits'])}
    drivers, distance, total_time, late, late_count, overtime, used = [], 0.0, 0, 0, 0, 0, 0
    assigned = set()
    for number, driver in enumerate(snapshot['drivers']):
        route = routes[driver['id']]
        depot = len(visits)+number
        departure = route['departure']
        previous, finish = depot, departure
        steps = [dict(visit_id=None, stop_number=0, seq=0, arrival_min=departure,
                      start_min=departure, finish_min=None, idle_min=0, distance_m=0.0, load=None)]
        load = 0
        for seq, (vid,start) in enumerate(route['visits'],1):
            visit, index = visits[vid], indices[vid]
            if vid in assigned:
                raise AppError(422,'E_INFEASIBLE','求解结果包含重复停点',{'visit_id':vid})
            assigned.add(vid)
            arrival = finish + matrix['travel'][previous][index]
            end = start + visit['duration_min']
            lower, upper = visit['tw_start'], visit['tw_end']
            if start < arrival or (lower is not None and start < lower) or (options['tw_mode']=='hard' and upper is not None and start>upper):
                raise AppError(422,'E_INFEASIBLE','求解结果时间约束不满足',{'visit_id':vid,'driver_id':driver['id'],'window':[lower,upper]})
            tardiness = max(0,start-upper) if upper is not None else 0
            late += tardiness
            late_count += int(tardiness>0)
            segment = matrix['metres'][previous][index]
            steps.append(dict(visit_id=vid,stop_number=seq,seq=seq,arrival_min=arrival,start_min=start,
                              finish_min=end,idle_min=start-arrival,distance_m=segment,load=visit['load']))
            distance += segment
            load += visit['load']
            previous, finish = index, end
        returned = finish + matrix['travel'][previous][depot] if route['visits'] else departure
        segment = matrix['metres'][previous][depot] if route['visits'] else 0.0
        steps.append(dict(visit_id=None,stop_number=999,seq=len(steps),arrival_min=returned,
                          start_min=returned,finish_min=None,idle_min=0,distance_m=segment,load=None))
        if departure < driver['shift_start'] or returned>shift_end(driver) or (driver['capacity'] and load>driver['capacity']):
            raise AppError(422,'E_INFEASIBLE','求解结果容量或班次约束不满足',{'driver_id':driver['id'],'load':load,'return_min':returned})
        distance += segment
        total_time += returned-departure
        overtime += max(0,returned-shift_end(driver))
        used += int(bool(route['visits']))
        drivers.append(dict(driver,steps=steps,total_load=load,number_of_stops=len(route['visits'])))
    unserved_ids = [u['visit_id'] for u in unserved]
    if len(set(unserved_ids))!=len(unserved_ids) or assigned.intersection(unserved_ids) or assigned.union(unserved_ids)!=set(visits):
        raise AppError(422,'E_INFEASIBLE','停点去向校验失败，请重新求解')
    warnings=[]
    occupied=[d for d in drivers if d['number_of_stops']]
    for i,a in enumerate(occupied):
        for b in occupied[i+1:]:
            if a['person_key']==b['person_key'] and max(a['steps'][0]['arrival_min'],b['steps'][0]['arrival_min']) < min(a['steps'][-1]['arrival_min'],b['steps'][-1]['arrival_min']):
                warnings.append({'code':'ROUTE_OCCUPANCY_OVERLAP','person_key':a['person_key'],
                                 'driver_ids':[a['id'],b['id']],'detail':'同人两趟实际路线占用时间重叠，请人工复核'})
    axis_start = math.floor((min(min(d['shift_start'],d['steps'][0]['arrival_min']) for d in drivers)-30)/30)*30
    axis_end = math.ceil((max(max(shift_end(d),d['steps'][-1]['arrival_min']) for d in drivers)+30)/30)*30
    metrics=dict(vehicles_used=used,unserved=len(unserved),total_distance_km=distance/1000,total_time_min=total_time,
                 late_minutes=late,late_count=late_count,overtime_minutes=overtime,solve_ms=solve_ms,
                 feasible=True,solver='ortools',solver_version=solver_version)
    return dict(drivers=drivers,unserved=sorted(unserved,key=lambda u:u['visit_id']),metrics=metrics,
                fingerprint=fingerprint(drivers),warnings=warnings,
                timeline={'start_min':axis_start,'end_min':axis_end,'ticks':list(range(axis_start,axis_end+1,30))})
