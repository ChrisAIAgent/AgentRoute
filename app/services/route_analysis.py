import math
from collections import defaultdict

from app.errors import AppError
from app.services.matrix import build_matrix, haversine_m
from app.services.driver_locations import driver_locations, require_driver_locations
from app.services.osrm_endpoint import endpoint_for_city
from app.services.road_route import road_route
from app.services.scheduler import lay_out_route, shift_end
from app.services.route_pipeline import FixedRoute, optimize
from app.services.tac_explanation import explain_facts


_MAX_CANDIDATES = 20
_MAX_GENERATED_ORDERS = 128
_RESERVED_DETERMINISTIC_ORDERS = 4


def _norm(value):
    return ' '.join(str(value or '').strip().lower().split())


def same_address_groups(visits):
    groups = defaultdict(list)
    for visit in visits:
        key = _norm(visit.get('location_name')) or _norm(visit.get('address'))
        if key:
            groups[key].append(visit['id'])
    return [sorted(ids) for ids in groups.values() if len(ids) > 1]


def proximity_groups(visits, threshold=100):
    ids = [visit['id'] for visit in visits]
    parent = {vid: vid for vid in ids}

    def find(vid):
        while parent[vid] != vid:
            parent[vid] = parent[parent[vid]]
            vid = parent[vid]
        return vid

    for index, left in enumerate(visits):
        if left.get('lat') is None or left.get('lng') is None:
            continue
        for right in visits[index + 1:]:
            if right.get('lat') is None or right.get('lng') is None:
                continue
            if haversine_m((left['lat'], left['lng']), (right['lat'], right['lng']), 1) < threshold:
                parent[find(left['id'])] = find(right['id'])
    grouped = defaultdict(list)
    for vid in ids:
        grouped[find(vid)].append(vid)
    return [sorted(ids) for ids in grouped.values() if len(ids) > 1]


def _blocks(order, groups):
    grouped = {vid: tuple(group) for group in groups for vid in group}
    return list(dict.fromkeys(grouped.get(vid, (vid,)) for vid in order))


def _flatten(blocks):
    return [vid for block in blocks for vid in block]


def _group_violations(order, groups):
    positions = {vid: index for index, vid in enumerate(order)}
    violations = []
    for group in groups:
        values = sorted(positions[vid] for vid in group)
        if values != list(range(values[0], values[0] + len(values))):
            violations.append(group)
    return violations


def _bank(lat, lng):
    if lat is None or lng is None:
        return 'unknown'
    boundary = 45.50 + (lng + 73.65) * 0.35
    return 'north' if lat >= boundary else 'south'


def _bank_transitions(order, visits, start):
    banks = [_bank(start[0], start[1])]
    banks.extend(_bank(visits[vid].get('lat'), visits[vid].get('lng')) for vid in order)
    banks.append(banks[0])
    return sum(left != right for left, right in zip(banks, banks[1:]))


def _geometry_crossings(geometry):
    if not geometry or not geometry.get('coordinates'):
        return None
    coordinates = geometry['coordinates']
    crossings = 0
    previous = None
    for lng, lat in coordinates:
        current = _bank(lat, lng)
        if previous is not None and current != previous:
            crossings += 1
        previous = current
    return crossings


def _candidate_orders(current, visits, indices, matrix, departure, depot_index, hard_groups, soft_groups):
    blocks = _blocks(current, hard_groups)
    soft_blocks = _blocks(current, soft_groups)
    orders = [list(current), _flatten(list(reversed(blocks))), _flatten([tuple(reversed(block)) for block in reversed(soft_blocks)])]
    attempted = len(orders)
    neighbourhood_limit = max(attempted, _MAX_GENERATED_ORDERS - _RESERVED_DETERMINISTIC_ORDERS)

    def neighbourhood_full():
        return attempted >= neighbourhood_limit

    for left in range(len(blocks) - 1):
        if neighbourhood_full():
            break
        for right in range(left + 2, len(blocks) + 1):
            if neighbourhood_full():
                break
            orders.append(_flatten(blocks[:left] + list(reversed(blocks[left:right])) + blocks[right:]))
            attempted += 1
    for width in range(1, min(3, len(blocks) - 1) + 1):
        if neighbourhood_full():
            break
        for begin in range(len(blocks) - width + 1):
            if neighbourhood_full():
                break
            block = blocks[begin:begin + width]
            remaining = blocks[:begin] + blocks[begin + width:]
            for gap in range(len(remaining) + 1):
                if neighbourhood_full():
                    break
                if gap != begin:
                    orders.append(_flatten(remaining[:gap] + block + remaining[gap:]))
                    attempted += 1

    travel = matrix.get('vehicle_travel', {}).get(depot_index[0], matrix['travel'])
    driver_id, start_index = depot_index

    def nearest(seed=()):
        order = list(seed)
        remaining = set(current).difference(order)
        previous = indices[order[-1]] if order else start_index
        while remaining:
            vid = min(remaining, key=lambda item: (travel[previous][indices[item]], item))
            order.append(vid)
            remaining.remove(vid)
            previous = indices[vid]
        return order

    orders.append(nearest())
    pending = list(soft_blocks)
    greedy = []
    minute = departure
    previous = start_index
    while pending:
        def rank(block):
            first = block[0]
            arrival = minute + math.ceil(travel[previous][indices[first]])
            deadline = min(visits[vid]['tw_end'] if visits[vid]['tw_end'] is not None else 10**9 for vid in block)
            distance = matrix['metres'][previous][indices[first]]
            return max(0, arrival - deadline), distance, deadline
        block = min(pending, key=rank)
        pending.remove(block)
        for vid in block:
            arrival = minute + math.ceil(travel[previous][indices[vid]])
            start = max(arrival, visits[vid]['tw_start'] or 0)
            minute = start + visits[vid]['duration_min']
            previous = indices[vid]
            greedy.append(vid)
    orders.append(greedy)

    by_bank = defaultdict(list)
    for block in blocks:
        by_bank[_bank(visits[block[0]].get('lat'), visits[block[0]].get('lng'))].append(block)
    if len(by_bank) > 1:
        for names in (('south', 'north'), ('north', 'south')):
            orders.append(_flatten([block for name in names for block in by_bank.get(name, [])]))

    unique = {}
    for order in orders:
        if sorted(order) == sorted(current) and len(order) == len(set(order)):
            unique[tuple(order)] = order
    return list(unique.values())


def _alternative_candidates(allowed, baseline, winners):
    def differs(first, second):
        return (abs(first['duration_min'] - second['duration_min']) >= 5
                or abs(first['distance_km'] - second['distance_km']) >= 0.5
                or first['bank_transitions'] != second['bank_transitions']
                or first['reversals'] != second['reversals'])

    selected = [item for item in allowed if item['candidate_id'] in winners.values()]
    alternatives = []
    for item in sorted(allowed, key=lambda row: (row['duration_min'], row['distance_km'], row['candidate_id'])):
        if len(selected) >= 3:
            break
        if item['order'] == baseline['order'] or not all(differs(item, other) for other in [baseline, *selected]):
            continue
        if not (item['duration_min'] < baseline['duration_min'] or item['distance_km'] < baseline['distance_km']
                or item['bank_transitions'] < baseline['bank_transitions'] or item['reversals'] < baseline['reversals']):
            continue
        selected.append(item)
        alternatives.append(item['candidate_id'])
    return alternatives


def _rank(item):
    return (len(item['group_violations']), item['late_min'], item['overtime_min'],
            not item['capacity_ok'], item['distance_km'], item['duration_min'], item['order'])


def _representative_candidates(evaluated):
    baseline = evaluated[0]
    eligible = [item for item in evaluated if item['capacity_ok'] and not item['group_violations']
                and item['late_min'] <= baseline['late_min'] and item['overtime_min'] <= baseline['overtime_min']]
    best = min(eligible or evaluated, key=_rank)
    allowed = [item for item in eligible if item['bank_transitions'] <= 2] or [baseline]
    objectives = {
        'time': lambda item: (item['duration_min'], item['distance_km']),
        'distance': lambda item: (item['distance_km'], item['duration_min']),
        'smooth': lambda item: (item['bank_transitions'], item['reversals'], item['duration_min']),
    }
    winners = {goal: min(allowed, key=score)['candidate_id'] for goal, score in objectives.items()}
    required = {baseline['candidate_id'], best['candidate_id'], *winners.values(),
                *_alternative_candidates(allowed, baseline, winners)}
    selected = [item for item in evaluated if item['candidate_id'] in required]
    for item in sorted(allowed, key=_rank):
        if len(selected) >= _MAX_CANDIDATES:
            break
        if item['candidate_id'] not in required:
            selected.append(item)
            required.add(item['candidate_id'])
    return [item for item in evaluated if item['candidate_id'] in required]


def _evaluate(driver, order, expected, snapshot, matrix, departure, hard_groups, *,
              collect_timing=False, collect_steps=False):
    visits = {visit['id']: visit for visit in snapshot['visits']}
    indices = {vid: index for index, vid in enumerate(visits)}
    indices[('depot', driver['id'])] = len(visits) + next(index for index, item in enumerate(snapshot['drivers']) if item['id'] == driver['id'])
    if sorted(order) != sorted(expected) or len(order) != len(set(order)):
        raise ValueError('candidate must preserve the complete visit set exactly once')
    layout = lay_out_route(driver, order, visits, indices, matrix, departure,
                           collect_steps=collect_steps, collect_timing=collect_timing)
    violations = _group_violations(order, hard_groups)
    capacity = driver.get('capacity') or 0
    result = {
        'order': order,
        'distance_km': layout['distance_m'] / 1000,
        'late_min': layout['late_min'],
        'late_count': layout['late_count'],
        'overtime_min': layout['overtime_min'],
        'returned_min': layout['returned_min'],
        'duration_min': layout['returned_min'] - departure,
        'load': layout['load'],
        'capacity_ok': not capacity or layout['load'] <= capacity,
        'group_violations': violations,
    }
    if collect_steps:
        result['steps'] = layout['steps']
    if collect_timing:
        result['timing'] = layout['timing']
    return result


def _segments(baseline, visits):
    rows = []
    order = baseline['order']
    steps = baseline['steps']
    for index, vid in enumerate(order):
        step = steps[index + 1]
        previous = steps[index]
        rows.append({
            'from_visit_id': previous['visit_id'],
            'to_visit_id': vid,
            'from_name': '出发仓' if previous['visit_id'] is None else visits[previous['visit_id']]['name'],
            'to_name': visits[vid]['name'],
            'distance_km': (step['distance_m'] or 0) / 1000,
            'travel_min': step['arrival_min'] - previous['finish_min'] if previous['finish_min'] is not None else step['arrival_min'] - previous['arrival_min'],
            'late_min': max(0, step['start_min'] - visits[vid]['tw_end']) if visits[vid]['tw_end'] is not None else 0,
        })
    return sorted(rows, key=lambda row: row['distance_km'], reverse=True)


def card_risk(item):
    return {key: item[key] for key in (
        'minimum_close_slack', 'new_red', 'new_red_count', 'red_count', 'yellow_deficit',
        'avoidable_late_min', 'avoidable_late_count', 'unavoidable', 'unavoidable_late_min',
        'street_reentries', 'zone_reentries')}


def analyze_driver(solution, driver_id, snapshot=None, *, archives=()):
    if driver_id not in {driver['id'] for driver in solution['drivers']}:
        raise ValueError('driver does not belong to this solution')
    driver = next(driver for driver in solution['drivers'] if driver['id'] == driver_id)
    if driver.get('route_location_stale'):
        raise AppError(409, 'E_INPUT_CHANGED', '该方案的司机起终点已过期，请核对坐标后重新求解')
    if driver.get('is_placeholder'):
        raise ValueError('placeholder drivers cannot be analyzed')
    current = [step['visit_id'] for step in driver['steps'] if step['visit_id'] is not None]
    if not current:
        raise ValueError('driver has no assigned stops')
    stored = solution.get('options') or {}
    snapshot = snapshot or stored.get('_snapshot')
    if not snapshot:
        raise ValueError('solution snapshot is unavailable')
    visits = {visit['id']: visit for visit in snapshot['visits']}
    if not set(current) <= set(visits):
        raise ValueError('route references missing visits')
    # Build just the selected driver's matrix. A large fleet must not change
    # the single-route work or introduce a cross-vehicle search.
    current_set = set(current)
    snapshot = {**snapshot, 'drivers': [driver],
                'visits': [visit for visit in snapshot['visits'] if visit['id'] in current_set]}
    visits = {visit['id']: visit for visit in snapshot['visits']}
    require_driver_locations([driver], snapshot['project'])
    matrix = build_matrix(snapshot)
    departure = driver['steps'][0]['arrival_min']
    hard_groups = same_address_groups(list(visits.values()))
    soft_groups = proximity_groups([visits[vid] for vid in current])
    start, end = driver_locations(driver, snapshot['project'])
    depot_index = (driver_id, len(visits) + next(index for index, item in enumerate(snapshot['drivers']) if item['id'] == driver['id']))
    points = {vid: (visits[vid]['lat'], visits[vid]['lng']) for vid in current}
    longitude_scale = math.cos(math.radians(start[0] or 0))

    def reversals(order):
        coordinates = [start, *(points[vid] for vid in order), end]
        if any(lat is None or lng is None for lat, lng in coordinates):
            return 0
        legs = [((b[1] - a[1]) * longitude_scale, b[0] - a[0])
                for a, b in zip(coordinates, coordinates[1:]) if a != b]
        return sum(ax * bx + ay * by < -0.5 * math.hypot(ax, ay) * math.hypot(bx, by)
                   for (ax, ay), (bx, by) in zip(legs, legs[1:]))

    indices = {vid: index for index, vid in enumerate(visits)}
    indices['depot', driver_id] = depot_index[1]
    from app.services.road_topology import load_topology
    source = matrix.get('source', 'geometric')
    road_ready = source == 'osrm' and not matrix.get('degraded') and not matrix.get('fallback_cells')
    topology = load_topology(snapshot['project'], visits.values()) if road_ready else None
    route = FixedRoute(driver, visits, indices, matrix, departure, current, topology=topology, hard_groups=hard_groups)
    local = _candidate_orders(current, visits, indices, matrix, departure, depot_index, hard_groups, soft_groups)
    result = optimize(route, archives=archives, local_orders=local)
    explanation_facts = explain_facts(result, visits)
    baseline, best = result['baseline'], result['selected']
    changed = best is not baseline
    candidates = [baseline, best] if changed else [baseline]
    for item in candidates:
        order = item['order']
        item['group_violations'] = _group_violations(order, hard_groups)
        item['bank_transitions'] = _bank_transitions(order, visits, start)
        item['reversals'] = reversals(order)
        item['risk'] = card_risk(item)
        for field in ('slack', 'avoidable', 'new_red', 'new_red_count', 'unavoidable', 'unavoidable_late_min',
                      'zone_path', 'street_runs', 'precise_streets'):
            item.pop(field)
    detour_segments = _segments(dict(baseline, steps=route.schedule(current)['steps']), visits)[:5]
    auto_apply = bool(changed and not driver.get('locked') and road_ready and not best['group_violations'])
    if not changed:
        reason = 'keep_current'
    elif (best['avoidable_late_min'], best['red_count'], best['yellow_deficit']) < (
            baseline['avoidable_late_min'], baseline['red_count'], baseline['yellow_deficit']):
        reason = 'protect_windows'
    elif (best['street_reentries'], best['zone_reentries']) < (baseline['street_reentries'], baseline['zone_reentries']):
        reason = 'keep_area_together'
    else:
        reason = 'save_time'
    geometry = None
    if source == 'osrm':
        coordinates = [start] + [(visits[vid]['lat'], visits[vid]['lng']) for vid in best['order']] + [end]
        geometry = road_route(coordinates, url=endpoint_for_city((snapshot.get('project') or {}).get('city_code')))
    findings = []
    if baseline['group_violations']:
        findings.append({'code': 'SAME_ADDRESS_SPLIT', 'groups': baseline['group_violations']})
    if baseline['bank_transitions'] > 2:
        findings.append({'code': 'REPEATED_RIVER_CROSSING', 'transitions': baseline['bank_transitions'],
                         'note': '按运营河界启发式统计；跨桥改善以 OSRM 路线几何复核'})
    if not baseline['capacity_ok']:
        findings.append({'code': 'OVER_CAPACITY', 'load': baseline['load'], 'capacity': driver.get('capacity')})
    if matrix.get('degraded'):
        findings.append({'code': 'MATRIX_DEGRADED', 'reason': matrix['degraded']})
    return {
        'driver_id': driver_id,
        'driver_name': driver['name'],
        'solution_id': solution['id'],
        'project_version': solution['project_version'],
        'baseline': baseline,
        'candidates': candidates,
        'pipeline_version': 1,
        'decision_reason': reason,
        'explanation_facts': explanation_facts,
        'solve_ms': result['solve_ms'],
        'diagnostics': result['diagnostics'],
        'best_candidate_id': best['candidate_id'],
        'recommendation': 'apply' if auto_apply else 'keep' if not changed else 'review',
        'auto_apply_allowed': auto_apply,
        'findings': findings,
        'detour_segments': detour_segments,
        'measurement': {
            'source': source,
            'matrix_mode': matrix.get('mode'),
            'degraded': matrix.get('degraded'),
            'fallback_cells': matrix.get('fallback_cells', 0),
            'geometry_status': geometry.get('status') if geometry else None,
            'geometry_crossings': _geometry_crossings(geometry.get('geometry')) if geometry else None,
            'road_km': geometry.get('road_km') if geometry else None,
            'river_boundary': 'operational heuristic; OSRM geometry required for cross-river claims',
        },
        'rules': {'same_address_groups': hard_groups, 'proximity_groups': soft_groups,
                  'shift_end': shift_end(driver), 'locked': bool(driver.get('locked')),
                  'evaluated_orders': result['diagnostics']['candidate_count'],
                  'topology': 'osm' if topology else 'road_distance_proxy',
                  'directed_way_matches': len(topology.ways) if topology else 0},
    }
