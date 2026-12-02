"""Per-tab leases and an account-scoped journal for the single-process Plan service."""
import json
import re
import threading
import time
from contextlib import contextmanager

from sqlalchemy import select, update

from app.errors import AppError
from app.models import Job, PlanEdit
from app.services.manual_plan import STEP_FIELDS, recompute
from app.services import audit
from app.services.projects import expected_version, get_project


def resources(drivers=(), visits=()):
    return {f'd:{key}' for key in drivers} | {f'v:{key}' for key in visits}


def overlap(left, right):
    return left & right or (left and right and ('*' in left or '*' in right))


class Collaboration:
    ttl = 24

    def __init__(self):
        self.mutex = threading.Lock()
        self.tabs = {}
        self.saves = {}

    def expire(self):
        now = time.monotonic()
        for key, (_, expires, _) in list(self.tabs.items()):
            if expires <= now:
                del self.tabs[key]

    def check(self, pid, actor, keys):
        held = [(tab, owner, locks) for (project, tab), (owner, _, locks) in self.tabs.items() if project == pid]
        held += [(tab, owner, locks) for project, owner, tab, locks in self.saves.values() if project == pid]
        for tab, owner, locks in held:
            if (owner, tab) != actor and overlap(keys, locks):
                raise AppError(409, 'E_PLAN_OCCUPIED', f'{owner} 正在操作相关车辆或停点',
                               {'account': owner, 'resources': sorted(keys & locks or locks)})

    def heartbeat(self, pid, actor, keys=None):
        account, tab = actor
        with self.mutex:
            self.expire()
            current = self.tabs.get((pid, tab))
            if current and current[0] != account:
                raise AppError(409, 'E_PLAN_OCCUPIED', '该页面会话已被占用')
            if keys is None:
                keys = current[2] if current else set()
            self.check(pid, actor, keys)
            self.tabs[pid, tab] = (account, time.monotonic()+self.ttl, keys)

    def leave(self, pid, actor):
        with self.mutex:
            current = self.tabs.get((pid, actor[1]))
            if current and current[0] == actor[0]:
                del self.tabs[pid, actor[1]]

    def view(self, pid, actor):
        with self.mutex:
            self.expire()
            tabs = [(owner, tab, keys) for (project, tab), (owner, _, keys) in self.tabs.items() if project == pid]
            saves = [(owner, tab, keys) for project, owner, tab, keys in self.saves.values() if project == pid]
            locks = {}
            for owner, tab, keys in tabs+saves:
                for key in keys:
                    locks[key] = {'resource': key, 'account': owner, 'mine': (owner, tab) == actor}
            return {'accounts': sorted({owner for owner, _, _ in tabs+saves}), 'locks': list(locks.values())}

    @contextmanager
    def reserve(self, pid, actor, keys):
        lease = object()
        with self.mutex:
            self.expire()
            self.check(pid, actor, keys)
            self.saves[lease] = (pid, *actor, keys)
        try:
            yield
        finally:
            with self.mutex:
                self.saves.pop(lease, None)


def actor_for(request):
    tab = request.headers.get('X-Plan-Tab', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{16,80}', tab):
        raise AppError(422, 'E_PLAN_TAB', '请刷新 Plan 后继续操作')
    return request.state.account, tab


def require_idle(db, pid):
    if db.scalar(select(Job.id).where(Job.project_id==pid, Job.state.in_(['queued','running','cancelling']))):
        raise AppError(409, 'E_SOLVE_IN_PROGRESS', '项目正在全局求解，完成后可继续分单')


def history(db, pid, account, state):
    return db.scalar(select(PlanEdit).where(PlanEdit.project_id==pid, PlanEdit.account==account,
                                           PlanEdit.state==state, PlanEdit.journal.is_(True),
                                           PlanEdit.orphaned_at.is_(None)).order_by(
        (PlanEdit.version if state=='applied' else PlanEdit.transition_version).desc()).limit(1))


def intervening(db, project, version):
    rows = list(db.scalars(select(PlanEdit).where(
        PlanEdit.project_id==project.id, PlanEdit.journal.is_(True), PlanEdit.version>version,
        PlanEdit.version<=project.version).order_by(PlanEdit.version)))
    if version < 0 or project.version-version != len(rows):
        raise AppError(409, 'E_VERSION_CONFLICT', '项目条件已改变，请刷新后重试')
    return rows


def move_resources(current, driver_ids, visit_ids):
    from app.services.solution_edits import route_state
    orders, _, pending = route_state(current)
    known = {v for order in orders.values() for v in order} | set(pending)
    if set(driver_ids)-orders.keys() or set(visit_ids)-known:
        raise AppError(409, 'E_VERSION_CONFLICT', '相关车辆或停点已变动，请刷新后重试')
    return resources(set(driver_ids) | {did for did, order in orders.items() if set(visit_ids).intersection(order)},
                     visit_ids)


class PlanCommand:
    def __init__(self, request):
        self.store = request.app.state.plan_collaboration
        self.actor = actor_for(request)

    def active(self, db, sid, header, drivers=(), visits=()):
        from app.services import solution_edits as edits
        base = edits.require_solution(db, sid)
        project = get_project(db, base.project_id)
        row = edits.require_solution(db, project.active_solution_id)
        edits.claim_active(db, row, str(project.version), check_only=True)
        require_idle(db, project.id)
        current = edits.complete(db, row)
        keys = move_resources(current, drivers, visits)
        updates = intervening(db, project, expected_version(header))
        if (updates[0].before_solution if updates else row.id) != sid:
            raise AppError(409, 'E_VERSION_CONFLICT', '方案已更新，请刷新后重试')
        if any(overlap(keys, set(json.loads(update.resources))) for update in updates):
            raise AppError(409, 'E_PLAN_EDIT_CONFLICT', '相关车辆或停点已变更，请核对后重新操作')
        return project, row, current, keys

    def record(self, db, project, before, after, *, kind, detail):
        delta = changes(before, after)
        if delta['drivers'] or delta['pending']:
            db.execute(update(PlanEdit).where(PlanEdit.project_id==project.id, PlanEdit.account==self.actor[0],
                PlanEdit.state=='undone').values(state='superseded'))
            self.event(db, project, before, after, changed_keys(delta), kind, {**detail, **delta}, 'applied')
        else:
            self.event(db, project, before, after, set(), kind, detail)

    def event(self, db, project, before, after, keys, kind, delta=None, state='noop'):
        return audit.record_event(db, project, self.actor[0], kind, before=before, after=after,
                                  delta=delta, resources=keys, state=state, journal=True,
                                  transition_version=project.version if state == 'applied' else None)


def layouts(sol):
    return {str(d['id']): [{k: s[k] for k in STEP_FIELDS} for s in d['steps']] for d in sol['drivers']}


def pending_rows(sol):
    return {str(u['visit_id']): {k:v for k,v in u.items() if k!='visit'} for u in sol['unserved']}


def changes(before, after):
    drivers_before, drivers_after = layouts(before), layouts(after)
    pending_before, pending_after = pending_rows(before), pending_rows(after)
    return {label: {key: [left.get(key), right.get(key)] for key in left.keys() | right.keys()
                    if left.get(key)!=right.get(key)}
            for label, left, right in (('drivers',drivers_before,drivers_after), ('pending',pending_before,pending_after))}


def changed_keys(delta):
    return resources(delta['drivers'], delta['pending'])


def navigate(db, command, sid, action, header):
    from app.services import solution_edits as edits
    with edits.lease_transaction(db) as leases:
        project, row, before, _ = command.active(db, sid, header)
        undo = action=='undo'
        target = history(db, project.id, command.actor[0], 'applied' if undo else 'undone')
        if target is None:
            raise AppError(409, 'E_NO_UNDO' if undo else 'E_NO_REDO', '当前账号没有可以撤销或恢复的操作')
        delta = json.loads(target.delta)
        keys = changed_keys(delta)
        edits_since = intervening(db, project, target.transition_version)
        if any(e.account!=command.actor[0] and overlap(keys, set(json.loads(e.resources))) for e in edits_since):
            raise AppError(409, 'E_PLAN_EDIT_CONFLICT', '其他账号已修改相关路线，无法撤销或恢复这次操作')
        leases.enter_context(command.store.reserve(project.id, command.actor, keys))
        current_layouts, pending = layouts(before), pending_rows(before)
        from_index, to_index = (1,0) if undo else (0,1)
        for label, records in (('drivers',current_layouts),('pending',pending)):
            for key, pair in delta[label].items():
                if records.get(key)!=pair[from_index]:
                    raise AppError(409, 'E_PLAN_EDIT_CONFLICT', '相关路线已变动，无法撤销或恢复这次操作')
                if pair[to_index] is None:
                    records.pop(key, None)
                else:
                    records[key] = pair[to_index]
        edits.require_current_locations(before, {int(key) for key in delta['drivers']})
        stored = json.loads(row.options)
        snapshot = stored['_snapshot']
        orders = {int(did):[s['visit_id'] for s in steps if s['visit_id'] is not None] for did,steps in current_layouts.items()}
        departures = {int(did):steps[0]['arrival_min'] for did,steps in current_layouts.items()}
        retained = {int(did):{'steps':steps} for did,steps in current_layouts.items()}
        project = edits.claim_active(db, row, str(project.version))
        plan = recompute(snapshot, orders, departures, list(pending.values()), before['metrics']['solver_version'],
                         retained=retained)
        for key in ('matrix_mode','distance_source','degraded','fallback_cells'):
            plan['metrics'][key] = before['metrics'].get(key, plan['metrics'][key])
        after = edits.complete(db, edits.append_version(db, row, snapshot, stored, plan))
        target.state = 'undone' if undo else 'applied'
        target.transition_version = project.version
        command.event(db, project, before, after, keys, action,
                      {'target_edit_id': target.id, 'sequence_changed': audit.route_order(before) != audit.route_order(after)})
        return after
