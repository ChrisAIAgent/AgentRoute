"""Only owner of solution writes and version transactions."""
import json
from contextlib import contextmanager, ExitStack
from sqlalchemy import select, delete, func, or_
from app.config import retired_placeholder_name
from app.engine_versions import local_engine_identity
from app.errors import AppError
from app.models import Driver, PlanEdit, Solution, Step, Visit
from app.services import audit
from app.services.projects import claim_version, get_project, serialize
from app.services.manual_plan import recompute
from app.services.matrix import build_matrix
from app.services.engine_reviews import sources_for_edit
from app.services.driver_locations import require_driver_locations
from app.services.route_optimization import LocalRoutes


@contextmanager
def transaction(db):
    if db.in_transaction():
        db.rollback()
    with db.begin():
        # Acquire the SQLite writer before reads, so stale snapshots become 409s.
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
        yield


@contextmanager
def lease_transaction(db):
    # Release the route lease only after the SQL transaction commits or rolls back.
    with ExitStack() as leases, transaction(db):
        yield leases


def require_solution(db, sid):
    row = db.get(Solution, sid)
    if row is None:
        raise AppError(404, 'E_NOT_FOUND', '方案不存在，请重新打开项目')
    return row


def claim_active(db, row, header, *, check_only=False):
    claim_version(db, row.project_id, header, check_only=check_only)
    project = get_project(db, row.project_id)
    if db.scalar(select(Driver.id).where(Driver.project_id == project.id, Driver.dispatch_status == 'DISPATCHED')):
        raise AppError(409, 'E_READ_ONLY', '方案已派单，请先在 Dispatch 撤回派单状态')
    if project.active_solution_id != row.id:
        raise AppError(409, 'E_VERSION_CONFLICT', '方案已被其他窗口修改')
    return project


def truncate(db, pid, number):
    removed = list(db.scalars(select(Solution.id).where(Solution.project_id == pid, Solution.version_no > number)))
    audit.orphan_solutions(db, pid, removed)
    db.execute(delete(Solution).where(Solution.project_id == pid, Solution.version_no > number))


def prune(db, pid, current_id):
    rows = list(db.scalars(select(Solution).where(Solution.project_id == pid).order_by(Solution.version_no)))
    solved = [r for r in rows if r.status == 'solved']
    edited = [r for r in rows if r.status == 'edited']
    keep = {r.id for r in edited[-20:]}
    keep.update(r.id for r in rows if r.status == 'draft')
    keep.add(current_id)
    if solved:
        keep.update((solved[0].id, solved[-1].id))
    if get_project(db, pid).city_code == 'montreal':
        # Keep the latest 60 audit references available in MTL. Older audit rows
        # retain their embedded replay evidence even when a solution is pruned.
        events = db.scalars(select(PlanEdit).where(
            PlanEdit.project_id == pid, PlanEdit.orphaned_at.is_(None),
        ).order_by(PlanEdit.id.desc()).limit(60))
        keep.update(sid for event in events for sid in (event.before_solution, event.after_solution) if sid is not None)
    removed = [row for row in rows if row.id not in keep]
    audit.orphan_solutions(db, pid, [row.id for row in removed])
    for row in removed:
        db.delete(row)
    db.flush()


def purge_input_history(db, pid, *, driver_ids=(), visit_ids=(), keep_solution_id=None):
    from app.models import EngineReview, TacConversation, TacRouteChoice
    from app.models import TacRun, TacRouteSnapshot, TacExportObservation

    driver_ids = set(driver_ids)
    visit_ids = set(visit_ids)
    removed_solutions = set()
    for row in db.scalars(select(Solution).where(Solution.project_id == pid)):
        if row.id == keep_solution_id:
            continue
        snapshot = json.loads(row.options).get('_snapshot', {})
        unserved = json.loads(row.unserved)
        if ({d['id'] for d in snapshot.get('drivers', [])} & driver_ids
                or {v['id'] for v in snapshot.get('visits', [])} & visit_ids
                or {item.get('visit_id') for item in unserved} & visit_ids):
            removed_solutions.add(row.id)

    if removed_solutions:
        audit.orphan_solutions(db, pid, removed_solutions)
        for review in db.scalars(select(EngineReview).where(EngineReview.project_id == pid)):
            data = json.loads(review.snapshot)
            routes = data.get('routes', [])
            if (data.get('solution_id') in removed_solutions
                    or any(route.get('driver_id') in driver_ids for route in routes)
                    or any(stop.get('id') in visit_ids
                           for route in routes
                           for stop in route.get('exported', {}).get('stops', []))):
                db.delete(review)
        for choice in db.scalars(select(TacRouteChoice).where(TacRouteChoice.project_id == pid)):
            payload = json.loads(choice.payload_json)
            saved = payload.get('saved') or {}
            if payload.get('solution_id') in removed_solutions or saved.get('id') in removed_solutions:
                db.delete(choice)

    affected_driver_ids = set(driver_ids)
    if visit_ids:
        affected_driver_ids.update(db.scalars(select(Step.driver_id).where(Step.visit_id.in_(visit_ids))))
    run_conditions = []
    if driver_ids:
        run_conditions.append(TacRun.driver_id.in_(driver_ids))
    if removed_solutions:
        run_conditions.append(TacRun.solution_id.in_(removed_solutions))
    run_ids = set(db.scalars(select(TacRun.id).where(or_(*run_conditions)))) if run_conditions else set()
    if run_ids:
        db.execute(delete(TacRouteChoice).where(TacRouteChoice.run_id.in_(run_ids)))
        db.execute(delete(TacRun).where(TacRun.id.in_(run_ids)))
    if affected_driver_ids:
        db.execute(delete(TacRouteSnapshot).where(TacRouteSnapshot.driver_id.in_(affected_driver_ids)))
        db.execute(delete(TacExportObservation).where(TacExportObservation.driver_id.in_(affected_driver_ids)))
    if driver_ids:
        db.execute(delete(TacConversation).where(TacConversation.driver_id.in_(driver_ids)))

    conditions = []
    if driver_ids:
        conditions.append(Step.driver_id.in_(driver_ids))
    if visit_ids:
        conditions.append(Step.visit_id.in_(visit_ids))
    if conditions:
        db.execute(delete(Step).where(or_(*conditions)))
    if removed_solutions:
        db.execute(delete(Solution).where(Solution.id.in_(removed_solutions)))
    db.flush()


def insert_steps(db, solution_id, plan):
    step_rows = [dict(solution_id=solution_id, driver_id=d['id'], **s) for d in plan['drivers'] for s in d['steps']]
    if step_rows:
        db.execute(Step.__table__.insert(), step_rows)


def speed_sources(snapshot):
    sources = {}
    for d in snapshot['drivers']:
        kmh, ratio = d.get('speed_kmh'), d.get('speed_factor')
        effective = 'kmh' if kmh is not None else 'factor' if ratio not in (None, 1) else 'default'
        sources[str(d['id'])] = {'speed_kmh': kmh, 'speed_factor': ratio, 'effective': effective}
    return sources


def matrix_provenance(plan):
    metrics = plan['metrics']
    return {key: metrics.get(key) for key in ('matrix_mode', 'distance_source', 'fallback_cells', 'degraded')}


def persist(db, snapshot, options, plan, number, status, identity):
    placeholders={d['id'] for d in snapshot['drivers']
                  if d.get('is_placeholder') and not retired_placeholder_name(d.get('name'))}
    if any(d['id'] in placeholders and d['number_of_stops'] for d in plan['drivers']):
        raise AppError(422, 'E_VALIDATION', '占位司机不能分配停点')
    row = Solution(id=identity, project_id=snapshot['project']['id'], version_no=number, status=status, solver='ortools',
                   options=json.dumps({**options, '_snapshot':snapshot, '_timeline':plan['timeline'], '_warnings':plan['warnings'],
                                       '_speed_sources':speed_sources(snapshot), '_matrix':matrix_provenance(plan)}),
                   metrics=json.dumps(plan['metrics']), unserved=json.dumps(plan['unserved']), fingerprint=plan['fingerprint'])
    db.add(row)
    db.flush()
    insert_steps(db, row.id, plan)
    get_project(db, row.project_id).active_solution_id = row.id
    db.flush()
    prune(db, row.project_id, row.id)
    return row


def save_plan(db, snapshot, options, plan, *, commit=True):
    """Worker owns its existing job+solution transaction when commit=False."""
    pid, version = snapshot['project']['id'], snapshot['project']['version']
    try:
        claim_version(db, pid, str(version))
    except AppError as exc:
        if exc.status in (404, 409):
            raise AppError(409, 'E_INPUT_CHANGED', '求解期间输入已变化，未保存，请重试', {'input_version':version})
        raise
    project = get_project(db, pid)
    active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
    identity = (db.scalar(select(func.max(Solution.id))) or 0)+1
    number = active.version_no+1 if active else 1
    if active:
        truncate(db, pid, active.version_no)
    row = persist(db, snapshot, options, plan, number, 'solved', identity)
    if commit:
        db.commit()
    return dict(solution_id=row.id, version=version+1, fingerprint=row.fingerprint)


def complete(db, row):
    from app.services.solutions import read_solution
    return read_solution(db, row.id)


def require_current_locations(plan, driver_ids=None):
    if any(d['route_location_stale'] for d in plan['drivers'] if driver_ids is None or d['id'] in driver_ids):
        raise AppError(409, 'E_INPUT_CHANGED', '该方案的司机起终点已过期，请核对司机坐标后重新求解')


def best_gap(db, sid, group, did, header, *, command=None):
    if command:
        _, row, current, _ = command.active(db, sid, header, [did], group)
    else:
        row = require_solution(db, sid)
        claim_active(db, row, header, check_only=True)
        current = complete(db,row)
    stored = json.loads(row.options)
    routes = {d['id']: [s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
    moving = set(group)
    known = {v['id'] for v in stored['_snapshot']['visits']}
    if did not in routes or len(moving) != len(group) or not moving <= known:
        raise AppError(422, 'E_VALIDATION', '停点或司机无效')
    require_current_locations(current, {did})
    snapshot = stored['_snapshot']
    require_driver_locations((d for d in snapshot['drivers'] if d['id'] == did), snapshot['project'])
    departures = {d['id']: d['steps'][0]['arrival_min'] for d in current['drivers'] if d['steps']}
    engine = LocalRoutes(stored['_snapshot'], departures, stored)
    original = routes[did]
    base = [v for v in original if v not in moving]
    def rank(i):
        candidate = base[:i] + group + base[i:]
        return engine.cost(did, candidate), candidate != original, i
    return {'gap': min(range(len(base) + 1), key=rank)}


def move(db, sid, moves, header, *, optimize=False, on_saved=None, command=None, actor="local", kind=None):
    # Pre-warm matrix cache outside write lock to avoid OSRM HTTP inside transaction
    matrix = None
    if optimize or command:
        _pre = require_solution(db, sid)
        if not command:
            claim_active(db, _pre, header, check_only=True)
        _snap = json.loads(_pre.options).get('_snapshot')
        if _snap:
            matrix = build_matrix(_snap)
    with lease_transaction(db) as leases:
        if command:
            project, row, current, keys = command.active(db, sid, header,
                [m['driver_id'] for m in moves if m['driver_id'] is not None], [m['visit_id'] for m in moves])
            leases.enter_context(command.store.reserve(project.id, command.actor, keys))
            project = claim_active(db, row, str(project.version))
        else:
            row = require_solution(db, sid)
            current = complete(db, row)
            project = claim_active(db, row, header)
        stored = json.loads(row.options)
        snapshot = stored['_snapshot']
        orders = {d['id']:[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
        departures = {d['id']:d['steps'][0]['arrival_min'] for d in current['drivers'] if d['steps']}
        remaining = {u['visit_id']:{k:v for k,v in u.items() if k != 'visit'} for u in current['unserved']}
        ids = {v['id'] for v in snapshot['visits']}
        previous = {did: list(order) for did, order in orders.items()}
        for item in moves:
            vid, target = item['visit_id'], item['driver_id']
            if vid not in ids or (target is not None and target not in orders):
                raise AppError(422, 'E_VALIDATION', '停点或司机不属于此方案', item)
            source, previous_position = None, None
            for did, order in orders.items():
                if vid in order:
                    source, previous_position = did, order.index(vid)+1
                    order.remove(vid)
                    break
            if target is None:
                if source is not None:
                    remaining[vid] = dict(visit_id=vid, reason='manual', detail=dict(from_driver_id=source, previous_position=previous_position))
            else:
                position = item.get('position')
                order = orders[target]
                index = position-1 if position is not None and 1 <= position <= len(order)+1 else len(order)
                order.insert(index, vid)
                remaining.pop(vid, None)
        if any(orders[d['id']] for d in current['drivers'] if d.get('is_placeholder')):
            raise AppError(422, 'E_VALIDATION', '占位司机不能分配停点')
        assigned = [vid for order in orders.values() for vid in order]
        if len(assigned) != len(set(assigned)) or set(assigned) & set(remaining) or set(assigned) | set(remaining) != ids:
            raise AppError(422, 'E_VALIDATION', '停点去向校验失败')
        touched = {did for did, order in orders.items() if order != previous[did]}
        moved_ids = {item['visit_id'] for item in moves}
        recipients = {did for did, order in orders.items() if moved_ids.intersection(order)}
        require_current_locations(current, touched | (recipients if optimize else set()))
        if optimize and recipients:
            engine = LocalRoutes(snapshot, departures, stored, matrix=matrix)
            for did in sorted(recipients):
                orders[did] = engine.sort(did, orders[did])
            touched.update(recipients)
        retained = {d['id']: d for d in current['drivers'] if d['id'] not in touched}
        plan = recompute(snapshot, orders, departures, list(remaining.values()), current['metrics']['solver_version'],
                         retained=retained, matrix=matrix)
        if optimize and recipients:
            plan['metrics']['local_engine'] = {**local_engine_identity(engine.version), 'driver_ids': sorted(recipients)}
        saved = complete(db, append_version(db, row, snapshot, stored, plan))
        audit.record_route(db, project, actor, kind or ('move_optimize' if optimize else 'move'),
                           current, saved, command, moves=moves, engine=optimize)
        if on_saved:
            on_saved(saved)
        return saved


def append_version(db, active, snapshot, stored, plan, *, status='edited'):
    identity = (db.scalar(select(func.max(Solution.id))) or 0)+1
    pid = snapshot['project']['id']
    if active:
        truncate(db, pid, active.version_no)
    options = {k:v for k,v in stored.items() if not k.startswith('_')}
    sources = sources_for_edit(snapshot, plan, stored.get('_engine_review_sources', {}))
    if sources:
        options['_engine_review_sources'] = sources
    return persist(db, snapshot, options, plan,
                   active.version_no+1 if active else 1, status, identity)


def route_state(current):
    orders = {d['id']: [s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
    departures = {d['id']: d['steps'][0]['arrival_min'] for d in current['drivers'] if d['steps']}
    pending = {u['visit_id']: {k:v for k,v in u.items() if k != 'visit'} for u in current['unserved']}
    return orders, departures, pending


def optimize_selection(db, sid, driver_ids, header, *, visit_ids=None, command=None, actor="local"):
    # Pre-warm matrix cache outside write lock to avoid OSRM HTTP inside transaction
    _pre = require_solution(db, sid)
    if not command:
        claim_active(db, _pre, header, check_only=True)
    _snap = json.loads(_pre.options).get('_snapshot')
    matrix = build_matrix(_snap) if _snap else None
    with lease_transaction(db) as leases:
        if command:
            project, active, current, keys = command.active(db, sid, header, driver_ids, visit_ids or ())
            leases.enter_context(command.store.reserve(project.id, command.actor, keys))
            header = str(project.version)
        else:
            active = require_solution(db, sid)
            claim_active(db, active, header, check_only=True)
            current = complete(db, active)
        stored = json.loads(active.options)
        snapshot = stored['_snapshot']
        targets = sorted(set(driver_ids))
        if not targets:
            raise AppError(422, 'E_VALIDATION', '至少选择一辆车')
        allowed = {d['id'] for d in current['drivers'] if not d.get('is_placeholder')}
        if set(targets) - allowed:
            raise AppError(422, 'E_VALIDATION', '请选择本方案的实际司机', {'driver_ids': sorted(set(targets) - allowed)})
        require_current_locations(current, set(targets))
        orders, departures, pending = route_state(current)
        if visit_ids is None and not any(orders[did] for did in targets):
            audit.record_route(db, project if command else get_project(db, active.project_id), actor,
                               'optimize', current, current, driver_ids=targets)
            return current
        if visit_ids is not None:
            selected = set(visit_ids)
            unknown = selected - {v['id'] for v in snapshot['visits']}
            if unknown:
                raise AppError(422, 'E_VALIDATION', '停点不属于此方案', {'visit_ids': sorted(unknown)})
            sources = {did for did, order in orders.items() if selected.intersection(order)}
            if sources - set(targets):
                raise AppError(422, 'E_VALIDATION', '请将选中停点的原司机一并纳入优化范围', {'driver_ids': sorted(sources - set(targets))})
        project = claim_active(db, active, header)
        engine = LocalRoutes(snapshot, departures, stored, matrix=matrix)
        bounds = engine.assign(orders, targets, selected, pending) if visit_ids is not None else {}
        for did in targets:
            orders[did] = engine.sort(did, orders[did], bounds.get(did))
        retained = {d['id']: d for d in current['drivers'] if d['id'] not in targets}
        if visit_ids is None:
            retained.update({d['id']: d for d in current['drivers'] if not orders[d['id']]})
        plan = recompute(snapshot, orders, departures, list(pending.values()), current['metrics']['solver_version'],
                         retained=retained, matrix=matrix)
        plan['metrics']['local_engine'] = {**local_engine_identity(engine.version), 'driver_ids': targets}
        after = complete(db, append_version(db, active, snapshot, stored, plan))
        audit.record_route(db, project, actor, 'assign_optimize' if visit_ids is not None else 'optimize',
                           current, after, command, driver_ids=targets, visit_ids=visit_ids or [])
        return after


def refresh_import(db, project, *, is_visits):
    """Enlist draft creation and additions in the import's existing transaction."""
    active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
    if active is None and not is_visits:
        return
    db.flush()
    drivers = [serialize(d) for d in db.scalars(select(Driver).where(Driver.project_id==project.id).order_by(Driver.seq, Driver.id))]
    visits = [serialize(v) for v in db.scalars(select(Visit).where(Visit.project_id==project.id).order_by(Visit.id))]
    snapshot = dict(project=serialize(project), drivers=drivers, visits=visits)
    stored = json.loads(active.options if active else project.options)
    if active:
        current = complete(db, active)
        orders, departures, pending = route_state(current)
        retained = {d['id']:d for d in current['drivers']}
        solver_version = current['metrics']['solver_version']
        # Keep the values used by existing versioned routes; imported rows are appended.
        old = stored['_snapshot']
        old_drivers = {d['id']: d for d in old['drivers']}
        old_visits = {v['id']: v for v in old['visits']}
        snapshot['drivers'] = [dict(old_drivers.get(d['id'], d), is_placeholder=d['is_placeholder']) for d in drivers]
        snapshot['visits'] = [old_visits.get(v['id'], v) for v in visits]
    else:
        orders, departures, pending, retained, solver_version = {}, {}, {}, {}, ''
    for d in drivers:
        orders.setdefault(d['id'], [])
    accounted = {vid for route in orders.values() for vid in route}
    for v in visits:
        if v['id'] not in accounted:
            pending.setdefault(v['id'], dict(visit_id=v['id'], reason='not_assigned', detail={}))
    plan = recompute(snapshot, orders, departures, list(pending.values()), solver_version, retained=retained)
    hydrate = (active is not None and active.status == 'draft' and not is_visits
               and db.scalar(select(func.count()).select_from(Solution).where(Solution.project_id == project.id)) == 1)
    if active is None or hydrate:
        plan['metrics']['unserved'] = 0  # Draft numeric metrics are zero; unserved list contains real count.
    if hydrate:
        # Both initial upload orders yield the same v1, until an actual edit is made.
        db.execute(delete(Step).where(Step.solution_id == active.id))
        insert_steps(db, active.id, plan)
        active.options = json.dumps({**stored, '_snapshot':snapshot, '_timeline':plan['timeline'], '_warnings':plan['warnings'],
                                     '_matrix':matrix_provenance(plan)})
        active.metrics = json.dumps(plan['metrics'])
        active.fingerprint = plan['fingerprint']
        return
    append_version(db, active, snapshot, stored, plan, status='edited' if active else 'draft')


def navigate(db, sid, action, header, *, actor="local"):
    with transaction(db):
        row = require_solution(db, sid)
        before = complete(db, row)
        project = claim_active(db, row, header)
        query = select(Solution).where(Solution.project_id == row.project_id)
        if action == 'revert-to-solved':
            query = query.where(Solution.status == 'solved').order_by(Solution.version_no)
            code = 'E_NO_REVERT'
        else:
            query = query.where(Solution.version_no == row.version_no+(-1 if action == 'undo' else 1))
            code = 'E_NO_UNDO' if action == 'undo' else 'E_NO_REDO'
        target = db.scalar(query)
        if target is None:
            raise AppError(409, code, '没有可回退或恢复的方案')
        from app.models import Visit
        snapshot = json.loads(target.options).get('_snapshot', {})
        live_drivers = set(db.scalars(select(Driver.id).where(Driver.project_id == row.project_id)))
        live_visits = set(db.scalars(select(Visit.id).where(Visit.project_id == row.project_id)))
        if ({d['id'] for d in snapshot.get('drivers', [])} - live_drivers
                or {v['id'] for v in snapshot.get('visits', [])} - live_visits):
            raise AppError(409, 'E_INPUT_CHANGED', '该历史版本含已删除输入，不能恢复，请重新优化')
        restored = complete(db, target)
        require_current_locations(restored)
        project.active_solution_id = target.id
        db.flush()
        audit.record_route(db, project, actor, 'revert' if action == 'revert-to-solved' else action,
                           before, restored)
        return restored


def activate(db, sid, header):
    with transaction(db):
        row = require_solution(db, sid)
        claim_version(db, row.project_id, header)
        project = get_project(db, row.project_id)
        require_current_locations(complete(db, row))
        project.active_solution_id = row.id
        db.flush()
        return dict(solution_id=sid, version=project.version, project_id=row.project_id)


def swap(db, sid, driver_a, driver_b, header, *, command=None, actor="local"):
    current = complete(db, require_solution(db, sid))
    orders = {d['id']:[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
    if driver_a == driver_b or driver_a not in orders or driver_b not in orders:
        raise AppError(422, 'E_DRIVER_NOT_FOUND', '请选择本方案中两个不同司机')
    moves = [{'visit_id':vid, 'driver_id':target, 'position':i+1}
             for source,target in ((driver_a,driver_b),(driver_b,driver_a))
             for i,vid in enumerate(orders[source])]
    db.rollback()
    if not moves:
        raise AppError(422, 'E_VALIDATION', '两条路线均为空，无需交换')
    return move(db, sid, moves, header, command=command, actor=actor, kind="swap")


def force_schedule(db, sid, header, *, actor="local"):
    # Pre-warm matrix cache outside write lock to avoid OSRM HTTP inside transaction
    _pre = require_solution(db, sid)
    claim_active(db, _pre, header, check_only=True)
    _snap = json.loads(_pre.options).get('_snapshot')
    if _snap:
        build_matrix(_snap)
    with transaction(db):
        row = require_solution(db, sid)
        current = complete(db, row)
        project = claim_active(db, row, header)
        require_current_locations(current)
        stored = json.loads(row.options)
        snapshot = stored['_snapshot']
        orders = {d['id']:[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
        departures = {d['id']:d['steps'][0]['arrival_min'] for d in current['drivers']}
        pending = []
        hard = stored.get('tw_mode') == 'hard'
        for item in current['unserved']:
            vid = item['visit_id']
            best = None
            reasons = []
            for driver in current['drivers']:
                if driver.get('locked') or driver.get('is_placeholder'):
                    continue
                for position in range(len(orders[driver['id']])+1):
                    candidate = {did:list(ids) for did,ids in orders.items()}
                    candidate[driver['id']].insert(position,vid)
                    trial = recompute(snapshot,candidate,departures,[],current['metrics']['solver_version'])
                    warnings = [w for w in trial['warnings'] if w.get('driver_id') == driver['id'] or w.get('visit_id') in candidate[driver['id']]]
                    blocked = next((code for code in ('OVER_CAPACITY','OVERTIME','LATE') if (code != 'LATE' or hard) and any(w['code'] == code for w in warnings)),None)
                    if blocked:
                        reasons.append(blocked)
                        continue
                    cost = trial['metrics']['total_distance_km']
                    if best is None or cost < best[0]:
                        best = (cost,candidate)
            if best:
                orders = best[1]
            else:
                reason = 'capacity' if reasons and all(r == 'OVER_CAPACITY' for r in reasons) else 'shift' if 'OVERTIME' in reasons else 'time_window' if 'LATE' in reasons else 'no_route'
                pending.append({'visit_id':vid, 'reason':reason, 'detail':{'message':'所有未锁定车辆的插入位置均违反此约束' if reasons else '没有可用的未锁定车辆', 'checked_constraints':sorted(set(reasons))}})
        plan = recompute(snapshot,orders,departures,pending,current['metrics']['solver_version'])
        identity = (db.scalar(select(func.max(Solution.id))) or 0)+1
        truncate(db,row.project_id,row.version_no)
        new = persist(db,snapshot,{k:v for k,v in stored.items() if not k.startswith('_')},plan,row.version_no+1,'edited',identity)
        saved = complete(db, new)
        audit.record_route(db, project, actor, 'force_schedule', current, saved)
        return saved
