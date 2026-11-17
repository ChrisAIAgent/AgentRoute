import json

from sqlalchemy import select, func

from app.errors import AppError
from app.models import Driver, Project, Solution, Step, Visit
from app.schemas import SolveOptions
from app.services.projects import claim_version, get_project, serialize


def capture_inputs(db, pid, overrides):
    project=get_project(db,pid)
    version=project.version
    stored=json.loads(project.options)
    requested={**stored,**overrides}
    requested['weights']={**stored.get('weights',{}),**overrides.get('weights',{})}
    options=SolveOptions.model_validate(requested).model_dump()
    snapshot={'project':serialize(project),
              'drivers':[serialize(d) for d in db.scalars(select(Driver).where(Driver.project_id==pid).order_by(Driver.id))],
              'visits':[serialize(v) for v in db.scalars(select(Visit).where(Visit.project_id==pid).order_by(Visit.id))]}
    if db.scalar(select(Project.version).where(Project.id==pid)) != version:
        raise AppError(409,'E_INPUT_CHANGED','读取输入期间数据已变更，请重跑')
    return snapshot,options


def save_plan(db, snapshot, options, plan, *, commit=True):
    pid,version=snapshot['project']['id'],snapshot['project']['version']
    try:
        claim_version(db,pid,str(version))
    except AppError as exc:
        if exc.status in (404,409):
            raise AppError(409,'E_INPUT_CHANGED','求解期间输入已变更，结果未保存，请重跑',{'input_version':version})
        raise
    number=(db.scalar(select(func.max(Solution.version_no)).where(Solution.project_id==pid)) or 0)+1
    solution=Solution(project_id=pid,version_no=number,status='solved',solver='ortools',
                      options=json.dumps({**options,'_snapshot':snapshot,'_timeline':plan['timeline'],'_warnings':plan['warnings']}),
                      metrics=json.dumps(plan['metrics']),unserved=json.dumps(plan['unserved']),fingerprint=plan['fingerprint'])
    db.add(solution)
    db.flush()
    for driver in plan['drivers']:
        for step in driver['steps']:
            db.add(Step(solution_id=solution.id,driver_id=driver['id'],**step))
    get_project(db,pid).active_solution_id=solution.id
    if commit:
        db.commit()
    else:
        db.flush()
    return {'solution_id':solution.id,'version':version+1,'fingerprint':solution.fingerprint}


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
    return {**summary(solution),'drivers':list(grouped.values()),'unserved':unserved,
            'timeline':options.get('_timeline'),'warnings':options.get('_warnings',[]),
            'options':{k:v for k,v in options.items() if not k.startswith('_')}}


def activate(db,sid,header):
    solution=db.get(Solution,sid)
    if solution is None:
        raise AppError(404,'E_NOT_FOUND','方案不存在，请刷新')
    claim_version(db,solution.project_id,header)
    project=get_project(db,solution.project_id)
    project.active_solution_id=sid
    db.commit()
    return {'solution_id':sid,'version':project.version}
