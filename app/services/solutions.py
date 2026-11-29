import json

from sqlalchemy import select, func

from app.errors import AppError
from app.config import retired_placeholder_name
from app.models import Driver, Project, Solution, Step, Visit
from app.schemas import SolveOptions
from app.services.projects import claim_version, get_project, serialize
from app.services.scheduler import fingerprint, shift_end
from app.services.driver_locations import driver_locations, coordinate_ok, location_changed, require_driver_locations


def capture_inputs(db, pid, overrides):
    project=get_project(db,pid)
    version=project.version
    if db.scalar(select(Driver.id).where(Driver.archived == 0, Driver.project_id==pid,Driver.dispatch_status=='DISPATCHED')):
        raise AppError(409,'E_READ_ONLY','方案已派单，请先撤回派单状态再优化')
    stored=json.loads(project.options)
    settings=json.loads(project.settings)
    if settings:
        preference=settings.get('optimization_preference','balanced')
        presets={'balanced':{},'distance':{'distance':2,'time':0},'time':{'distance':0,'time':2}}
        stored={**stored,'tw_mode':settings.get('tw_mode','soft'),'weights':{**stored.get('weights',{}),**presets[preference],
                'late':settings.get('stop_lateness_penalty',50),'overtime':settings.get('driver_lateness_penalty',50)}}
    requested={**stored,**overrides}
    requested['weights']={**stored.get('weights',{}),**overrides.get('weights',{})}
    options=SolveOptions.model_validate(requested).model_dump()
    snapshot={'project':serialize(project),
              'drivers':[serialize(d) for d in db.scalars(select(Driver).where(Driver.archived == 0, Driver.project_id==pid).order_by(Driver.id))],
              'visits':[serialize(v) for v in db.scalars(select(Visit).where(Visit.project_id==pid,Visit.archived==0).order_by(Visit.id))]}
    ids={d['id'] for d in snapshot['drivers']}
    if set(options['driver_ids'])-ids:
        raise AppError(422,'E_DRIVER_NOT_FOUND','参与求解的司机不属于该项目',{'driver_ids':sorted(set(options['driver_ids'])-ids)})
    if options['driver_ids'] and not any(d['id'] in options['driver_ids'] and not d.get('is_placeholder') for d in snapshot['drivers']):
        raise AppError(422,'E_DRIVER_NOT_FOUND','请选择至少一辆真实车辆，供求解使用')
    if (options['relax_shift'] or options['ignore_capacity']) and not options['driver_ids']:
        raise AppError(422,'E_VALIDATION','预优化放宽约束必须明确选择参与车辆')
    if any(d['locked'] for d in snapshot['drivers']) and project.active_solution_id:
        previous=read_solution(db,project.active_solution_id)
        snapshot['locked_routes']={str(d['id']):{'visits':[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None],
                                  'departure':d['steps'][0]['arrival_min']} for d in previous['drivers'] if d['steps']}
    selected = set(options['driver_ids']) or ids
    locked_routes = snapshot.get('locked_routes', {})
    require_driver_locations(
        (d for d in snapshot['drivers'] if not d.get('is_placeholder')
         and (d['id'] in selected or (d.get('locked') and locked_routes.get(str(d['id']), {}).get('visits')))),
        snapshot['project'],
    )
    if db.scalar(select(Project.version).where(Project.id==pid)) != version:
        raise AppError(409,'E_INPUT_CHANGED','读取输入期间数据已变更，请重跑')
    return snapshot,options


def summary(solution):
    return {'id':solution.id,'project_id':solution.project_id,'version_no':solution.version_no,
            'status':solution.status,'solver':solution.solver,'metrics':json.loads(solution.metrics),
            'created_at':solution.created_at,'fingerprint':solution.fingerprint}


def read_solution(db,sid):
    solution=db.get(Solution,sid)
    if solution is None:
        raise AppError(404,'E_NOT_FOUND','方案不存在，请重新打开项目')
    options=json.loads(solution.options)
    snapshot=options.get('_snapshot',{})
    visits={v['id']:v for v in snapshot.get('visits',[])}
    grouped={d['id']:dict(d,steps=[]) for d in snapshot.get('drivers',[])}
    unserved=json.loads(solution.unserved)
    metadata=summary(solution)
    warnings=options.get('_warnings',[])
    project = get_project(db, solution.project_id)
    live_project = serialize(project)
    saved_project = snapshot.get('project') or live_project
    roster = {d.id: serialize(d) for d in db.scalars(
        select(Driver).where(Driver.project_id == solution.project_id, Driver.archived == 0))}
    legacy_ids=[did for did,d in grouped.items() if 'is_placeholder' not in d]
    placeholders=set()
    if legacy_ids:
        placeholders=set(db.scalars(select(Driver.id).where(Driver.id.in_(legacy_ids), Driver.is_placeholder==1)))
        for did in placeholders:
            grouped[did]['is_placeholder']=1
    # ADR-021: both snapshot paths (saved flag and legacy driver-table lookup) retire the name rule,
    # so historical 挂单号 routes keep their stops, times and metrics instead of being parked.
    for driver in grouped.values():
        if retired_placeholder_name(driver.get('name')):
            driver['is_placeholder']=0
    parked_any=False
    for row in db.scalars(select(Step).where(Step.solution_id==sid).order_by(Step.driver_id,Step.seq)):
        step=serialize(row)
        step['visit']=visits.get(row.visit_id)
        step['duration_min']=row.finish_min-row.start_min if row.finish_min is not None and row.start_min is not None else 0
        step['distance_km']=row.distance_m/1000 if row.distance_m is not None else None
        grouped[row.driver_id]['steps'].append(step)
    for driver in grouped.values():
        steps=driver['steps']
        if driver.get('is_placeholder') and len(steps)>2:
            parked_any=True
            for step in steps[1:-1]:
                unserved.append({'visit_id':step['visit_id'],'reason':'not_assigned','detail':{'message':'旧方案占位车的停点已恢复为未分配'}})
            metrics=metadata['metrics']
            metrics['total_distance_km']-=sum((s['distance_m'] or 0)/1000 for s in steps)
            metrics['total_time_min']-=steps[-1]['arrival_min']-steps[0]['arrival_min']
            metrics['vehicles_used']-=1
            metrics['unserved']=len(unserved)
            parked={s['visit_id'] for s in steps[1:-1]}
            lateness=[max(0,s['start_min']-s['visit']['tw_end']) for s in steps[1:-1] if s['visit']['tw_end'] is not None]
            metrics['late_count']-=sum(value>0 for value in lateness)
            metrics['late_minutes']-=sum(lateness)
            metrics['overtime_minutes']-=max(0,steps[-1]['arrival_min']-shift_end(driver))
            warnings=[w for w in warnings if w.get('driver_id')!=driver['id'] and w.get('visit_id') not in parked]
            driver['steps']=[steps[0],dict(steps[-1],seq=1,arrival_min=steps[0]['arrival_min'],
                                         start_min=steps[0]['arrival_min'],distance_m=0,distance_km=0)]
        driver['total_load']=sum(s['load'] or 0 for s in driver['steps'])
        driver['number_of_stops']=sum(s['visit_id'] is not None for s in driver['steps'])
        start, end = driver_locations(driver, saved_project)
        driver['route_start'] = list(start) if coordinate_ok(*start) else None
        driver['route_end'] = list(end) if coordinate_ok(*end) else None
        live = roster.get(driver['id'])
        driver['route_location_stale'] = (live is not None
                                          and location_changed(driver, saved_project, live, live_project))
        if driver['number_of_stops']:
            if driver['route_start'] is None or driver['route_end'] is None:
                warnings.append({'code': 'DRIVER_LOCATION_MISSING', 'driver_id': driver['id'],
                                 'detail': f"{driver['name']} 的方案缺少有效起终点，里程和时间待重算。请在司机页补齐坐标。"})
            elif driver['route_location_stale']:
                warnings.append({'code': 'DRIVER_LOCATION_STALE', 'driver_id': driver['id'],
                                 'detail': f"{driver['name']} 的方案起终点已过期，里程和时间待重算。请在司机页核对坐标并重新求解。"})
    for item in unserved:
        item['visit']=visits.get(item['visit_id'])
    history = list(db.execute(select(Solution.id, Solution.version_no, Solution.status).where(Solution.project_id==solution.project_id)))
    first_solved = next((r.id for r in sorted(history,key=lambda r:r.version_no) if r.status=='solved'),None)
    if legacy_ids and parked_any:
        metadata['fingerprint']=fingerprint(grouped.values())
    return {'solution_id':solution.id,'project_version':project.version,
            'version_total':len(history),
            'can_undo':any(r.version_no==solution.version_no-1 for r in history),
            'can_redo':any(r.version_no==solution.version_no+1 for r in history),
            'can_revert':first_solved is not None and first_solved!=solution.id,
            **metadata,'drivers':list(grouped.values()),'unserved':unserved,
            'timeline':options.get('_timeline'),'warnings':[w for w in warnings if w['code']!='ROUTE_OCCUPANCY_OVERLAP'],
            'speed_sources':options.get('_speed_sources'),
            'matrix_provenance':options.get('_matrix'),
            'options':{k:v for k,v in options.items() if not k.startswith('_')}}


# Compatibility import for existing callers; all write implementation lives in edits.
from app.services.solution_edits import save_plan
