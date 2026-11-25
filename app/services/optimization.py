"""Driver subset/locked-route orchestration; default solver path stays intact."""
import json
import time
from copy import deepcopy
from app.services.manual_plan import recompute
from app.services.scheduler import shift_end


def settings_for(project):
    raw = project.get('settings', {})
    return json.loads(raw) if isinstance(raw, str) else raw


def needs_extended(snapshot, options):
    return bool(options.get('driver_ids') or options.get('ignore_capacity') or options.get('relax_shift')
                or settings_for(snapshot['project']) or any(d.get('is_placeholder') or d.get('locked') or d.get('speed_kmh')
                or (d.get('speed_factor') or 1) != 1 or d.get('end_address')
                or d.get('breaks') not in (None, '[]', []) for d in snapshot['drivers']))


def solve_extended(snapshot, options, progress, core):
    began = time.monotonic()
    original = deepcopy(snapshot)
    chosen = set(options.get('driver_ids') or [d['id'] for d in original['drivers']])
    eligible = {d['id'] for d in original['drivers'] if not d.get('is_placeholder')}
    chosen &= eligible
    locked = {d['id'] for d in original['drivers'] if d.get('locked') and d['id'] in eligible}
    previous = original.get('locked_routes', {})
    orders = {d['id']: list(previous.get(str(d['id']), {}).get('visits', [])) if d['id'] in locked else [] for d in original['drivers']}
    fixed = {vid for ids in orders.values() for vid in ids}
    work = deepcopy(original)
    work['drivers'] = [d for d in work['drivers'] if d['id'] in chosen - locked]
    work['visits'] = [v for v in work['visits'] if v['id'] not in fixed]
    for driver in work['drivers']:
        if options.get('ignore_capacity'):
            driver['capacity'] = 0
        if options.get('relax_shift'):
            driver['_original_shift_end'] = shift_end(driver)
            driver['shift_end'] = max(10080, sum(v['duration_min'] for v in work['visits']) + 5000)
    departures = {d['id']: previous.get(str(d['id']), {}).get('departure', d['shift_start']) for d in original['drivers']}
    overrides = {}
    if work['drivers']:
        result = core(work, options, progress)
        if settings_for(work['project']).get('auto_balance'):
            durations=[d['steps'][-1]['arrival_min']-d['steps'][0]['arrival_min'] for d in result['drivers']]
            remaining=options['time_limit_s']-(time.monotonic()-began)
            if remaining > .1:
                work['project']['settings']={**settings_for(work['project']),'_balance_mean':sum(durations)/len(durations)}
                refined={**options,'time_limit_s':remaining,'first_solution_s':min(options['first_solution_s'],remaining)}
                result=core(work,refined,lambda phase:None)
        for d in result['drivers']:
            orders[d['id']] = [s['visit_id'] for s in d['steps'] if s['visit_id'] is not None]
            departures[d['id']] = d['steps'][0]['arrival_min']
            overrides[d['id']] = [s['start_min'] for s in d['steps'] if s['visit_id'] is not None]
            target = next(item for item in original['drivers'] if item['id'] == d['id'])
            if '_scheduled_breaks' in d:
                target['_scheduled_breaks'] = d['_scheduled_breaks']
        unserved = result['unserved']
        version = result['metrics']['solver_version']
    else:
        if work['visits'] and not options['allow_unserved']:
            from app.errors import AppError
            raise AppError(422, 'E_INFEASIBLE', '没有可用车辆，无法服务全部停点')
        import ortools
        version = ortools.__version__
        unserved = [{'visit_id':v['id'], 'reason':'no_route', 'detail':{'message':'没有未锁定的参与求解车辆'}} for v in work['visits']]
    final = recompute(original, orders, departures, unserved, version, overrides)
    final['metrics']['solve_ms'] = round((time.monotonic() - began) * 1000)
    if options.get('ignore_capacity'):
        final['warnings'].append({'code':'CAPACITY_IGNORED', 'detail':'预优化已忽略容量，不能直接作为装车上限', 'driver_ids':sorted(chosen)})
    if settings_for(original['project']).get('auto_balance'):
        durations = [d['steps'][-1]['arrival_min'] - d['steps'][0]['arrival_min'] for d in final['drivers'] if d['number_of_stops']]
        bound = sum(durations) / max(1, len(durations)) * 1.15
        for d in final['drivers']:
            if d['steps'][-1]['arrival_min'] - d['steps'][0]['arrival_min'] > bound:
                final['warnings'].append({'code':'AUTO_BALANCE_RELAXED', 'driver_id':d['id'], 'detail':'均衡工时软上限已放宽'})
    return final
