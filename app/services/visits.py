from app.errors import AppError
from app.services import audit
from app.models import Visit
from app.services.matrix import build_matrix
from app.services.projects import claim_version, serialize, get_project


def _require_visits(db, project_id, ids):
    from sqlalchemy import select
    query = select(Visit).where(Visit.id.in_(ids))
    if project_id is not None:
        query = query.where(Visit.project_id == project_id)
    visits = list(db.scalars(query))
    if not visits or len(visits) != len(ids):
        raise AppError(404, 'E_NOT_FOUND', '部分停点不存在，请刷新后重试')
    return visits


def patch_visit(db, vid, data, header, *, actor="local"):
    import json
    from app.models import Solution
    from app.services import solution_edits as edits
    from app.services.manual_plan import recompute

    visit = db.get(Visit, vid)
    if visit is None:
        raise AppError(404, "E_NOT_FOUND", "停点不存在，请刷新列表")
    claim_version(db, visit.project_id, header, check_only=True)
    project = get_project(db, visit.project_id)
    active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
    warm_matrix = None
    if active:
        stored = json.loads(active.options)
        snapshot = stored.get('_snapshot', {})
        existing = next((v for v in snapshot.get('visits', []) if v['id'] == vid), None)
        if existing is not None:
            updated = dict(existing)
            updated.update(data)
            updated['geocode_state'] = 'manual' if updated['lat'] is not None and updated['lng'] is not None else 'pending'
            if updated != existing:
                warm_snapshot = dict(snapshot)
                warm_snapshot['visits'] = [updated if v['id'] == vid else v for v in snapshot['visits']]
                db.rollback()
                warm_matrix = build_matrix(warm_snapshot)

    with edits.transaction(db):
        visit = db.get(Visit, vid)
        if visit is None:
            raise AppError(404, "E_NOT_FOUND", "停点不存在，请刷新列表")
        project = get_project(db, visit.project_id)
        before = audit.capture(db, project)
        old = serialize(visit)
        claim_version(db, visit.project_id, header)
        for key, value in data.items():
            setattr(visit, key, value)
        if visit.tw_start is not None and visit.tw_end is not None and visit.tw_start > visit.tw_end:
            raise AppError(422, "E_VALIDATION", "时间窗起点晚于终点，请修正")
        visit.geocode_state = "manual" if visit.lat is not None and visit.lng is not None else "pending"
        project = get_project(db, visit.project_id)
        active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
        if active:
            stored = json.loads(active.options)
            snapshot = stored.get('_snapshot', {})
            existing = next((v for v in snapshot.get('visits', []) if v['id'] == vid), None)
            if existing is not None and serialize(visit) != existing:
                current = edits.complete(db, active)
                orders, departures, pending = edits.route_state(current)
                existing.update(serialize(visit))
                retained = {d['id']:d for d in current['drivers'] if vid not in orders[d['id']]}
                plan = recompute(snapshot, orders, departures, list(pending.values()),
                                 current['metrics']['solver_version'], retained=retained, matrix=warm_matrix)
                edits.append_version(db, active, snapshot, stored, plan)
        audit.record_input(db, project, actor, 'visit_edit', before, visit_id=vid,
                           changes=audit.fields_changed(old, serialize(visit)))
        return {"item": serialize(visit), "version": project.version, "project_id": visit.project_id}


def delete_visit(db, vid, header, *, actor="local"):
    return delete_visits(db, None, [vid], header, actor=actor)


def delete_visits(db, project_id, ids, header, *, actor="local"):
    import json
    from sqlalchemy import select, func
    from app.models import Solution
    from app.services import solution_edits as edits
    from app.services.manual_plan import recompute

    ids = set(ids)
    visits = _require_visits(db, project_id, ids)
    project_id = visits[0].project_id
    claim_version(db, project_id, header, check_only=True)
    project = get_project(db, project_id)
    active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
    warm_matrix = None
    if active:
        stored = json.loads(active.options)
        snapshot = stored['_snapshot']
        remaining = [v for v in snapshot['visits'] if v['id'] not in ids]
        if len(remaining) != len(snapshot['visits']):
            warm_snapshot = dict(snapshot)
            warm_snapshot['visits'] = remaining
            db.rollback()
            warm_matrix = build_matrix(warm_snapshot)

    with edits.transaction(db):
        visits = _require_visits(db, project_id, ids)
        project_id = visits[0].project_id
        project = get_project(db, project_id)
        before = audit.capture(db, project)
        owners = {step['visit_id']: driver['id']
                  for driver in (before['solution'] or {}).get('drivers', [])
                  for step in driver['steps'] if step['visit_id'] is not None}
        deleted = [{**serialize(visit), 'driver_id': owners.get(visit.id)} for visit in visits]
        claim_version(db, project_id, header)
        active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
        solution_id = None
        if active:
            current = edits.complete(db, active)
            stored = json.loads(active.options)
            snapshot = stored['_snapshot']
            snapshot['visits'] = [v for v in snapshot['visits'] if v['id'] not in ids]
            previous_orders, departures, pending = edits.route_state(current)
            orders = {did: [vid for vid in order if vid not in ids] for did, order in previous_orders.items()}
            unserved = [item for vid, item in pending.items() if vid not in ids]
            touched = {did for did, order in orders.items() if order != previous_orders[did]}
            retained = {d['id']: d for d in current['drivers'] if d['id'] not in touched}
            plan = recompute(snapshot, orders, departures, unserved, current['metrics']['solver_version'], retained=retained, matrix=warm_matrix)
            identity = (db.scalar(select(func.max(Solution.id))) or 0) + 1
            edits.truncate(db, project.id, active.version_no)
            solution_id = edits.persist(db, snapshot, {k:v for k,v in stored.items() if not k.startswith('_')}, plan, active.version_no + 1, 'edited', identity).id
        edits.purge_input_history(db, project.id, visit_ids=ids, keep_solution_id=solution_id)
        for visit in visits:
            db.delete(visit)
        db.flush()
        audit.record_input(db, project, actor, 'visit_delete', before, visits=deleted)
        return {'version': project.version, 'project_id': project_id, 'deleted': len(ids), 'solution_id': solution_id}
