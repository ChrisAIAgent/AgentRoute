from app.errors import AppError
from app.models import Visit
from app.services.projects import claim_version, serialize, get_project


def patch_visit(db, vid, data, header):
    import json
    from app.models import Solution
    from app.services import solution_edits as edits
    from app.services.manual_plan import recompute

    with edits.transaction(db):
        visit = db.get(Visit, vid)
        if visit is None or visit.archived:
            raise AppError(404, "E_NOT_FOUND", "停点不存在，请刷新列表")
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
                                 current['metrics']['solver_version'], retained=retained)
                edits.append_version(db, active, snapshot, stored, plan)
        return {"item": serialize(visit), "version": project.version, "project_id": visit.project_id}


def delete_visit(db, vid, header):
    import json
    from sqlalchemy import select, func
    from app.models import Solution
    from app.services import solution_edits as edits
    from app.services.manual_plan import recompute
    with edits.transaction(db):
        visit = db.get(Visit, vid)
        if visit is None or visit.archived:
            from app.errors import AppError
            raise AppError(404, 'E_NOT_FOUND', '停点不存在')
        claim_version(db, visit.project_id, header)
        project = get_project(db, visit.project_id)
        visit.archived = 1
        active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
        if active:
            current = edits.complete(db, active)
            stored = json.loads(active.options)
            snapshot = stored['_snapshot']
            snapshot['visits'] = [v for v in snapshot['visits'] if v['id'] != vid]
            orders = {d['id']: [s['visit_id'] for s in d['steps'] if s['visit_id'] is not None and s['visit_id'] != vid] for d in current['drivers']}
            departures = {d['id']: d['steps'][0]['arrival_min'] for d in current['drivers'] if d['steps']}
            unserved = [{k:v for k,v in u.items() if k != 'visit'} for u in current['unserved'] if u['visit_id'] != vid]
            plan = recompute(snapshot, orders, departures, unserved, current['metrics']['solver_version'])
            identity = (db.scalar(select(func.max(Solution.id))) or 0) + 1
            edits.truncate(db, project.id, active.version_no)
            edits.persist(db, snapshot, {k:v for k,v in stored.items() if not k.startswith('_')}, plan, active.version_no + 1, 'edited', identity)
        return {'version': project.version, 'project_id': visit.project_id}
