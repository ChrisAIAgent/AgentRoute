import json
from sqlalchemy import select
from app.errors import AppError
from app.models import Job, Driver
from app.schemas import ProjectSettings
from app.services.projects import get_project, claim_version, serialize


def read(db, pid):
    project = get_project(db, pid)
    return {'settings': ProjectSettings.model_validate(json.loads(project.settings)).model_dump(),
            'version': project.version, 'needs_reoptimize': project.active_solution_id is not None,
            'disabled_reason': 'SETTINGS_CANNOT_BE_CHANGED' if unavailable(db, project) else ''}


def unavailable(db, project):
    return bool(db.scalar(select(Driver.id).where(Driver.archived == 0, Driver.project_id == project.id, Driver.dispatch_status == 'DISPATCHED')) or db.scalar(select(Job.id).where(Job.project_id == project.id, Job.state.in_(['running', 'cancelling']))))


def patch(db, pid, data, header):
    project = get_project(db, pid)
    if unavailable(db, project):
        raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '设置不可更改：求解中或方案已派单')
    values = ProjectSettings.model_validate({**json.loads(project.settings), **data}).model_dump()
    claim_version(db, pid, header)
    project.settings = json.dumps(values, ensure_ascii=False)
    project.export_prefix = values['export_prefix']
    db.commit()
    return read(db, pid)


def driver_patch(db, did, values, header):
    driver = db.get(Driver, did)
    if driver is None or driver.archived:
        raise AppError(404, 'E_NOT_FOUND', '司机不存在')
    if unavailable(db, get_project(db, driver.project_id)):
        raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '求解中或已派单，不能更改司机约束')
    if 'name' in values:
        values['name'] = (values['name'] or '').strip()
        if not values['name']:
            raise AppError(422, 'E_VALIDATION', '司机姓名不能为空')
    name_changed = 'name' in values and values['name'] != driver.name
    for rest in values.get('breaks') or []:
        duration = rest.get('duration_min') or rest['end'] - rest['start']
        if rest['end'] <= rest['start'] or duration > rest['end'] - rest['start']:
            raise AppError(422, 'E_VALIDATION', '休息结束必须晚于开始，休息时长不能大于窗口')
    claim_version(db, driver.project_id, header)
    for key, value in values.items():
        setattr(driver, key, json.dumps(value or []) if key == 'breaks' else value)
    if name_changed:
        from app.models import Solution
        project = get_project(db, driver.project_id)
        active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
        if active:
            from app.services import solution_edits as edits
            from app.services.manual_plan import recompute
            current = edits.complete(db, active)
            orders, departures, pending = edits.route_state(current)
            stored = json.loads(active.options)
            snapshot = stored['_snapshot']
            for item in snapshot['drivers']:
                if item['id'] == did:
                    item['name'] = driver.name
            retained = {d['id']: d for d in current['drivers']}
            if did in retained:
                retained[did]['name'] = driver.name
            plan = recompute(snapshot, orders, departures, list(pending.values()), current['metrics']['solver_version'], retained=retained)
            edits.append_version(db, active, snapshot, stored, plan)
    if ({'end_address', 'end_lat', 'end_lng'} & values.keys()) and (
        bool(driver.end_lat is None) != bool(driver.end_lng is None)
        or (driver.end_address and driver.end_address != driver.start_address and driver.end_lat is None)
    ):
        db.rollback()
        raise AppError(422, 'E_VALIDATION', '请同时填写终点地址和坐标；本地版不自动地理编码')
    db.commit()
    return {'item': serialize(driver), 'version': get_project(db, driver.project_id).version, 'project_id': driver.project_id}


def lock(db, pid, ids, locked, header):
    rows = list(db.scalars(select(Driver).where(Driver.archived == 0, Driver.project_id == pid)))
    chosen = set(ids) if ids else {d.id for d in rows}
    if chosen - {d.id for d in rows}:
        raise AppError(422, 'E_DRIVER_NOT_FOUND', '司机不属于此项目')
    claim_version(db, pid, header)
    for driver in rows:
        if driver.id in chosen:
            driver.locked = int(locked)
    db.commit()
    return {'items': [serialize(d) for d in rows], 'version': get_project(db, pid).version, 'project_id': pid}
