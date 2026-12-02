import json

from sqlalchemy import select, update, func

from app import cities
from app.errors import AppError
from app.services import audit, city_settings
from app.models import Project, Driver, Visit, Solution, ColumnConfig, timestamp
from app.services.driver_locations import coordinate_ok, driver_locations, missing_endpoints

DEFAULT_COLUMNS = [
    "Driver Name", "Driver Phone", "Stop Number", "Visit Name", "Address", "Street",
    "City", "State", "Zip code", "Latitude", "Longitude", "Time window start",
    "Time window end", "Arrive at", "Start at", "Finish by", "Duration", "Idle time",
    "Distance(km)", "Load", "Phone", "Email", "Types", "Notes", "Notes 2", "Photo Url",
    "赠品", "大小件数量", "联系ID", "合并订单号", "支付方式",
]
DEPOT_FIELDS = ('depot_lat', 'depot_lng')


def get_project(db, pid):
    project = db.get(Project, pid)
    if project is None:
        raise AppError(404, "E_NOT_FOUND", "项目不存在，请返回项目列表")
    return project


def serialize(entity):
    result = {c.name: getattr(entity, c.name) for c in entity.__table__.columns}
    if "custom_notes" in result:
        result["custom_notes"] = json.loads(result["custom_notes"])
    return result


def detail(db, project):
    result = serialize(project)
    result["visit_count"] = db.scalar(select(func.count()).select_from(Visit).where(Visit.project_id == project.id))
    result["driver_count"] = db.scalar(select(func.count()).select_from(Driver).where(Driver.project_id == project.id))
    solution=db.get(Solution,project.active_solution_id) if project.active_solution_id else None
    result["current_solution"] = solution.id if solution else None
    result["status"] = solution.status if solution else "draft"
    result['read_only'] = bool(db.scalar(select(Driver.id).where(Driver.project_id == project.id, Driver.dispatch_status == 'DISPATCHED')))
    return result


def create_project(db, data):
    if data.get("city_code") is not None:
        data["city_code"] = cities.require_city(data["city_code"])["code"]
        defaults = city_settings.read(db, data['city_code'])
        settings = defaults['settings']
        point = tuple(data.get(field) for field in DEPOT_FIELDS)
        city_point = tuple(defaults[field] for field in DEPOT_FIELDS)
        if point == (None, None):
            data.update(zip(DEPOT_FIELDS, city_point))
            point = city_point
        if not data.get('depot_address') and point == city_point:
            data['depot_address'] = defaults['depot_address'] or None
        data.setdefault('distance_unit', settings['distance_unit'])
        settings['distance_unit'] = data['distance_unit']
        data['export_prefix'] = settings['export_prefix']
        data['settings'] = json.dumps(settings, ensure_ascii=False)
    validate_depot(tuple(data.get(field) for field in DEPOT_FIELDS))
    project = Project(**data)
    db.add(project)
    db.flush()
    for seq, label in enumerate(DEFAULT_COLUMNS):
        db.add(ColumnConfig(project_id=project.id, kind="base" if seq < 26 else "custom",
                            key=label, label=label, seq=seq, enabled=1))
    db.commit()
    return detail(db, project)


def expected_version(header):
    if header is None:
        raise AppError(428, "VERSION_REQUIRED", "缺少 If-Match，请刷新后重试")
    try:
        return int(header.strip('"'))
    except ValueError:
        raise AppError(422, "E_VALIDATION", "If-Match 必须为项目版本整数")


def claim_version(db, pid, header, *, check_only=False):
    project = get_project(db, pid)
    expected = expected_version(header)
    if check_only:
        if project.version != expected:
            raise AppError(409, "VERSION_CONFLICT", "方案已被其他窗口修改，请刷新")
        return
    result = db.execute(update(Project).where(Project.id == pid, Project.version == expected)
                        .values(version=Project.version + 1, updated_at=timestamp()))
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, "VERSION_CONFLICT", "数据已被其他窗口修改，已刷新")


def validate_depot(point):
    if point != (None, None) and not coordinate_ok(*point):
        raise AppError(422, 'E_VALIDATION', '项目仓库需同时填写有效的纬度和经度，或同时留空')


def prepare_depot_update(db, project, depot):
    from app.services import solution_edits as edits
    from app.services.manual_plan import recompute

    active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
    if active is None:
        return None
    stored = json.loads(active.options)
    snapshot = stored.get('_snapshot')
    if not snapshot:
        return None
    current = edits.complete(db, active)
    orders, departures, pending = edits.route_state(current)
    before = snapshot['project']
    after = {**before, **dict(zip(DEPOT_FIELDS, depot))}
    affected = {d['id'] for d in snapshot['drivers'] if orders[d['id']]
                and driver_locations(d, before) != driver_locations(d, after)
                and not missing_endpoints(d, after)}
    snapshot['project'] = after
    retained = {d['id']: d for d in current['drivers'] if d['id'] not in affected}
    plan = recompute(snapshot, orders, departures, list(pending.values()),
                     current['metrics']['solver_version'], retained=retained)
    return active.id, snapshot, stored, plan


def patch_project(db, pid, data, header, *, actor="local"):
    from app.services import settings, solution_edits as edits

    claim_version(db, pid, header, check_only=True)
    project = get_project(db, pid)
    original_depot = tuple(getattr(project, field) for field in DEPOT_FIELDS)
    depot = tuple(data.get(field, previous) for field, previous in zip(DEPOT_FIELDS, original_depot))
    depot_changed = depot != original_depot
    if any(field in data for field in DEPOT_FIELDS):
        validate_depot(depot)
    for key, value in data.items():
        if key not in DEPOT_FIELDS and value is None:
            raise AppError(422, "E_VALIDATION", f"{key} 不可为空")
    prepared = None
    if depot_changed:
        if settings.unavailable(db, project):
            raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '求解中或已派单，不能更改项目仓库')
        prepared = prepare_depot_update(db, project, depot)
    before = audit.capture(db, project)
    claim_version(db, pid, header)
    if depot_changed and settings.unavailable(db, project):
        raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '求解中或已派单，不能更改项目仓库')
    for key, value in data.items():
        setattr(project, key, value)
    if depot_changed:
        project.depot_address = None
    if prepared:
        sid, snapshot, stored, plan = prepared
        snapshot['project']['version'] = project.version
        edits.append_version(db, db.get(Solution, sid), snapshot, stored, plan)
    current = serialize(project)
    audit.record_input(db, project, actor, 'project_edit', before,
                       changes=audit.fields_changed({k:before['project'][k] for k in data},
                                                    {k:current[k] for k in data}))
    db.commit()
    return detail(db, project)


def delete_project(db, pid, header):
    claim_version(db, pid, header)
    db.delete(get_project(db, pid))
    db.commit()


def duplicate_project(db, pid, name):
    source = get_project(db, pid)
    data = serialize(source)
    for key in ("id", "version", "created_at", "updated_at", "active_solution_id"):
        data.pop(key)
    copy = Project(**{**data, "name": name, "version": 0})
    db.add(copy)
    db.flush()
    for model in (Driver, Visit, ColumnConfig):
        for row in db.scalars(select(model).where(model.project_id == pid)):
            values = {c.name: getattr(row, c.name) for c in model.__table__.columns if c.name != "id"}
            db.add(model(**{**values, "project_id": copy.id}))
    db.commit()
    return detail(db, copy)
