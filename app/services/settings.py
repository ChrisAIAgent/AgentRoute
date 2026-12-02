import json
from sqlalchemy import select
from app.errors import AppError
from app.services import audit
from app.models import Job, Driver, Solution
from app.schemas import ProjectSettings
from app.services.projects import get_project, claim_version, serialize
from app.services.driver_locations import LOCATION_FIELDS, require_driver_locations
from app.services.matrix import build_matrix

ROUTE_INPUT_FIELDS = frozenset({
    *LOCATION_FIELDS, 'shift_start', 'speed_kmh', 'speed_factor', 'breaks',
})


def read(db, pid):
    project = get_project(db, pid)
    return {'settings': ProjectSettings.model_validate(json.loads(project.settings)).model_dump(),
            'version': project.version, 'needs_reoptimize': project.active_solution_id is not None,
            'disabled_reason': 'SETTINGS_CANNOT_BE_CHANGED' if unavailable(db, project) else ''}


def unavailable(db, project):
    return bool(db.scalar(select(Driver.id).where(Driver.project_id == project.id, Driver.dispatch_status == 'DISPATCHED')) or db.scalar(select(Job.id).where(Job.project_id == project.id, Job.state.in_(['running', 'cancelling']))))


def patch(db, pid, data, header, *, actor="local"):
    project = get_project(db, pid)
    if unavailable(db, project):
        raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '设置不可更改：求解中或方案已派单')
    original = json.loads(project.settings)
    values = ProjectSettings.model_validate({**original, **data}).model_dump()
    before = audit.capture(db, project)
    claim_version(db, pid, header)
    project.settings = json.dumps(values, ensure_ascii=False)
    project.export_prefix = values['export_prefix']
    audit.record_input(db, project, actor, 'settings_edit', before, changes=audit.fields_changed(original, values))
    db.commit()
    return read(db, pid)


def driver_patch(db, did, values, header, *, actor="local"):
    from app.services import solution_edits as edits
    from app.services.manual_plan import recompute

    driver = db.get(Driver, did)
    if driver is None:
        raise AppError(404, 'E_NOT_FOUND', '司机不存在')
    pid = driver.project_id
    project = get_project(db, pid)
    claim_version(db, pid, header, check_only=True)
    if unavailable(db, project):
        raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '求解中或已派单，不能更改司机约束')
    if 'name' in values:
        values['name'] = (values['name'] or '').strip()
        if not values['name']:
            raise AppError(422, 'E_VALIDATION', '司机姓名不能为空')
    for key in ('capacity', 'shift_start', 'shift_end'):
        if key in values and values[key] is None:
            raise AppError(422, 'E_VALIDATION', f'{key} 不可为空')
    for rest in values.get('breaks') or []:
        duration = rest.get('duration_min') or rest['end'] - rest['start']
        if rest['end'] <= rest['start'] or duration > rest['end'] - rest['start']:
            raise AppError(422, 'E_VALIDATION', '休息结束必须晚于开始，休息时长不能大于窗口')
    if 'start_address' in values:
        values['start_address'] = (values['start_address'] or '').strip()
    if 'end_address' in values:
        values['end_address'] = (values['end_address'] or '').strip() or None
    after = {**serialize(driver), **values}
    location_edit = not set(LOCATION_FIELDS).isdisjoint(values)
    if location_edit:
        for side, label in (('start', '发车点'), ('end', '回仓点')):
            address = f'{side}_address'
            coords = (f'{side}_lat', f'{side}_lng')
            if (address in values and (values[address] or '') != (getattr(driver, address) or '')
                    and any(getattr(driver, key) is not None for key in coords)
                    and not all(key in values for key in coords)):
                raise AppError(422, 'E_DRIVER_LOCATION', f'修改{label}地址时，请同时确认纬度和经度')
        require_driver_locations([after], serialize(project))

    # Match Driver's persisted representation in the immutable plan snapshot:
    # breaks are JSON text, while the API and route arithmetic accept a list.
    snapshot_values = {
        key: (int(value) if key == 'locked' else
              json.dumps(value or [], ensure_ascii=False) if key == 'breaks' else value)
        for key, value in values.items()
    }

    # Calculate with OSRM before acquiring the write lock. The version check
    # below prevents publishing a plan calculated from stale inputs.
    sid = project.active_solution_id
    active = db.get(Solution, sid) if sid else None
    stored = snapshot = None
    plan = None
    if active:
        stored = json.loads(active.options)
        snapshot = stored['_snapshot']
        saved = next((item for item in snapshot['drivers'] if item['id'] == did), None)
        if saved is not None:
            changed = {key for key, value in snapshot_values.items() if saved.get(key) != value}
            if changed:
                current = edits.complete(db, active)
                orders, departures, pending = edits.route_state(current)
                saved.update(snapshot_values)
                # An empty driver has no route to recalculate; retained layout
                # still refreshes capacity/overtime warnings and metrics.
                route_changed = bool(orders.get(did)) and not changed.isdisjoint(ROUTE_INPUT_FIELDS)
                retained = {d['id']: d for d in current['drivers']
                            if not (route_changed and d['id'] == did)}
                matrix = build_matrix(snapshot) if route_changed else None
                plan = recompute(snapshot, orders, departures, list(pending.values()),
                                 current['metrics']['solver_version'], retained=retained, matrix=matrix)

    with edits.transaction(db):
        project = get_project(db, pid)
        before = audit.capture(db, project)
        claim_version(db, pid, header)
        if unavailable(db, project):
            raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '求解中或已派单，不能更改司机约束')
        if project.active_solution_id != sid:
            raise AppError(409, 'VERSION_CONFLICT', '方案已被其他窗口修改，请刷新后重试')
        driver = db.get(Driver, did)
        if driver is None:
            raise AppError(404, 'E_NOT_FOUND', '司机不存在')
        old = serialize(driver)
        for key, value in values.items():
            setattr(driver, key, json.dumps(value or []) if key == 'breaks' else value)
        if plan is not None:
            saved.update({key: getattr(driver, key) for key in values})
            snapshot['project']['version'] = project.version
            edits.append_version(db, db.get(Solution, sid), snapshot, stored, plan)
        audit.record_input(db, project, actor, 'driver_edit', before, driver_id=did,
                           changes=audit.fields_changed(old, serialize(driver)))
        response = {'item': serialize(driver), 'version': project.version, 'project_id': pid}
    return response


def lock(db, pid, ids, locked, header, *, actor="local"):
    rows = list(db.scalars(select(Driver).where(Driver.project_id == pid)))
    chosen = set(ids) if ids else {d.id for d in rows}
    if chosen - {d.id for d in rows}:
        raise AppError(422, 'E_DRIVER_NOT_FOUND', '司机不属于此项目')
    project = get_project(db, pid)
    before = audit.capture(db, project)
    previous = {d.id: d.locked for d in rows if d.id in chosen}
    claim_version(db, pid, header)
    for driver in rows:
        if driver.id in chosen:
            driver.locked = int(locked)
    audit.record_input(db, project, actor, 'driver_lock', before,
                       changes={d.id: {'locked': [previous[d.id], d.locked]} for d in rows if d.id in chosen})
    db.commit()
    return {'items': [serialize(d) for d in rows], 'version': get_project(db, pid).version, 'project_id': pid}
