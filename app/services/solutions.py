import json

from sqlalchemy import select, func

from app.errors import AppError
from app.models import Driver, Project, Solution, Step, Visit
from app.schemas import SolveOptions
from app.services.projects import claim_version, get_project, serialize


def capture_inputs(db, pid, overrides):
    project=get_project(db,pid)
    version=project.version
    if db.scalar(select(Driver.id).where(Driver.project_id==pid,Driver.dispatch_status=='DISPATCHED')):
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
              'drivers':[serialize(d) for d in db.scalars(select(Driver).where(Driver.project_id==pid).order_by(Driver.id))],
              'visits':[serialize(v) for v in db.scalars(select(Visit).where(Visit.project_id==pid,Visit.archived==0).order_by(Visit.id))]}
    ids={d['id'] for d in snapshot['drivers']}
    for driver in snapshot['drivers']:
        if driver.get('end_address') and driver['end_address'] != driver['start_address'] and driver.get('end_lat') is None:
            raise AppError(422,'E_VALIDATION','终点不同于起点，请补充终点坐标',{'driver_id':driver['id']})
    if set(options['driver_ids'])-ids:
        raise AppError(422,'E_DRIVER_NOT_FOUND','参与求解的司机不属于该项目',{'driver_ids':sorted(set(options['driver_ids'])-ids)})
    if (options['relax_shift'] or options['ignore_capacity']) and not options['driver_ids']:
        raise AppError(422,'E_VALIDATION','预优化放宽约束必须明确选择参与车辆')
    if any(d['locked'] for d in snapshot['drivers']) and project.active_solution_id:
        previous=read_solution(db,project.active_solution_id)
        snapshot['locked_routes']={str(d['id']):{'visits':[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None],
                                  'departure':d['steps'][0]['arrival_min']} for d in previous['drivers'] if d['steps']}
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
    for row in db.scalars(select(Step).where(Step.solution_id==sid).order_by(Step.driver_id,Step.seq)):
        step=serialize(row)
        step['visit']=visits.get(row.visit_id)
        step['duration_min']=row.finish_min-row.start_min if row.finish_min is not None and row.start_min is not None else 0
        step['distance_km']=row.distance_m/1000 if row.distance_m is not None else None
        grouped[row.driver_id]['steps'].append(step)
    for driver in grouped.values():
        driver['total_load']=sum(s['load'] or 0 for s in driver['steps'])
        driver['number_of_stops']=sum(s['visit_id'] is not None for s in driver['steps'])
    unserved=json.loads(solution.unserved)
    for item in unserved:
        item['visit']=visits.get(item['visit_id'])
    history = list(db.execute(select(Solution.id, Solution.version_no, Solution.status).where(Solution.project_id==solution.project_id)))
    first_solved = next((r.id for r in sorted(history,key=lambda r:r.version_no) if r.status=='solved'),None)
    return {'solution_id':solution.id,'project_version':get_project(db,solution.project_id).version,
            'version_total':len(history),
            'can_undo':any(r.version_no==solution.version_no-1 for r in history),
            'can_redo':any(r.version_no==solution.version_no+1 for r in history),
            'can_revert':first_solved is not None and first_solved!=solution.id,
            **summary(solution),'drivers':list(grouped.values()),'unserved':unserved,
            'timeline':options.get('_timeline'),'warnings':options.get('_warnings',[]),
            'options':{k:v for k,v in options.items() if not k.startswith('_')}}


# Compatibility import for existing callers; all write implementation lives in edits.
from app.services.solution_edits import save_plan
