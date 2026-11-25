import json
import math
from collections import defaultdict

from app.services.matrix import build_matrix, haversine_m
from app.services.road_route import road_route
from app.services.scheduler import lay_out_route, shift_end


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
    for left in range(len(blocks) - 1):
        for right in range(left + 2, len(blocks) + 1):
            orders.append(_flatten(blocks[:left] + list(reversed(blocks[left:right])) + blocks[right:]))
    for width in range(1, min(3, len(blocks) - 1) + 1):
        for begin in range(len(blocks) - width + 1):
            block = blocks[begin:begin + width]
            remaining = blocks[:begin] + blocks[begin + width:]
            for gap in range(len(remaining) + 1):
                if gap != begin:
                    orders.append(_flatten(remaining[:gap] + block + remaining[gap:]))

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
    # Ignore small variations in the same operational outcome.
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


def _evaluate(driver, order, expected, snapshot, matrix, departure, hard_groups):
    visits = {visit['id']: visit for visit in snapshot['visits']}
    indices = {vid: index for index, vid in enumerate(visits)}
    indices[('depot', driver['id'])] = len(visits) + next(index for index, item in enumerate(snapshot['drivers']) if item['id'] == driver['id'])
    if sorted(order) != sorted(expected) or len(order) != len(set(order)):
        raise ValueError('candidate must preserve the complete visit set exactly once')
    layout = lay_out_route(driver, order, visits, indices, matrix, departure, collect_timing=True)
    violations = _group_violations(order, hard_groups)
    capacity = driver.get('capacity') or 0
    return {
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
        'steps': layout['steps'],
        'timing': layout['timing'],
    }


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


def analyze_driver(solution, driver_id, snapshot=None):
    if driver_id not in {driver['id'] for driver in solution['drivers']}:
        raise ValueError('driver does not belong to this solution')
    driver = next(driver for driver in solution['drivers'] if driver['id'] == driver_id)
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
    matrix = build_matrix(snapshot)
    departure = driver['steps'][0]['arrival_min']
    current_set = set(current)
    hard_groups = [group for group in same_address_groups(list(visits.values())) if set(group) <= current_set]
    soft_groups = proximity_groups([visits[vid] for vid in current])
    start = (driver.get('start_lat') if driver.get('start_lat') is not None else snapshot['project']['depot_lat'],
             driver.get('start_lng') if driver.get('start_lng') is not None else snapshot['project']['depot_lng'])
    depot_index = (driver_id, len(visits) + next(index for index, item in enumerate(snapshot['drivers']) if item['id'] == driver['id']))
    end = (driver.get('end_lat') if driver.get('end_lat') is not None else start[0],
           driver.get('end_lng') if driver.get('end_lng') is not None else start[1])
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

    candidates = _candidate_orders(current, visits, {vid: index for index, vid in enumerate(visits)}, matrix,
                                   departure, depot_index, hard_groups, soft_groups)
    evaluated = []
    for index, order in enumerate(candidates):
        result = _evaluate(driver, order, current, snapshot, matrix, departure, hard_groups)
        result['candidate_id'] = f'c{index + 1}'
        result['bank_transitions'] = _bank_transitions(order, visits, start)
        result['reversals'] = reversals(order)
        evaluated.append(result)
    baseline = evaluated[0]
    baseline['candidate_id'] = 'current'

    def rank(item):
        return (len(item['group_violations']), item['late_min'], item['overtime_min'],
                not item['capacity_ok'], item['distance_km'], item['duration_min'], item['order'])

    eligible = [item for item in evaluated if item['capacity_ok'] and not item['group_violations']
                and item['late_min'] <= baseline['late_min'] and item['overtime_min'] <= baseline['overtime_min']]
    best = min(eligible or evaluated, key=rank)
    allowed = [item for item in eligible if item['bank_transitions'] <= 2] or [baseline]
    objectives = {
        'time': lambda item: (item['duration_min'], item['distance_km']),
        'distance': lambda item: (item['distance_km'], item['duration_min']),
        'smooth': lambda item: (item['bank_transitions'], item['reversals'], item['duration_min']),
    }
    winners = {goal: min(allowed, key=score)['candidate_id'] for goal, score in objectives.items()}
    changed = best['order'] != baseline['order']
    rule_ok = not best['group_violations'] and best['capacity_ok'] and best['bank_transitions'] <= 2
    source = matrix.get('source', 'geometric')
    auto_apply = bool(changed and rule_ok and not driver.get('locked') and source == 'osrm' and not matrix.get('degraded')
                      and best['late_min'] <= baseline['late_min'] and best['overtime_min'] <= baseline['overtime_min']
                      and (best['distance_km'] < baseline['distance_km'] - .05 or baseline['group_violations']))
    if best['duration_min'] > baseline['duration_min']:
        auto_apply = False
    geometry = None
    if source == 'osrm':
        coordinates = [start] + [(visits[vid]['lat'], visits[vid]['lng']) for vid in best['order']] + [end]
        geometry = road_route(coordinates)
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
        'candidates': evaluated,
        'objective_candidates': winners,
        'alternative_candidates': _alternative_candidates(allowed, baseline, winners),
        'best_candidate_id': best['candidate_id'],
        'recommendation': 'apply' if auto_apply else 'keep' if not changed else 'review',
        'auto_apply_allowed': auto_apply,
        'findings': findings,
        'detour_segments': _segments(baseline, visits)[:5],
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
                  'shift_end': shift_end(driver), 'locked': bool(driver.get('locked'))},
    }
