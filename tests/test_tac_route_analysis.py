import json
import time

from app.services import route_analysis, route_pipeline
from app.services.route_analysis import analyze_driver, same_address_groups


def snapshot():
    visits = [
        {'id': 1, 'name': 'A', 'address': '10 Main', 'location_name': '', 'lat': 45.401, 'lng': -73.518, 'tw_start': 600, 'tw_end': 720, 'duration_min': 10, 'load': 1},
        {'id': 2, 'name': 'B', 'address': '20 Main', 'location_name': '', 'lat': 45.406, 'lng': -73.523, 'tw_start': 600, 'tw_end': 720, 'duration_min': 10, 'load': 1},
        {'id': 3, 'name': 'C', 'address': '30 Main', 'location_name': '', 'lat': 45.411, 'lng': -73.528, 'tw_start': 600, 'tw_end': 720, 'duration_min': 10, 'load': 1},
        {'id': 4, 'name': 'D', 'address': '10 Main', 'location_name': '', 'lat': 45.401, 'lng': -73.518, 'tw_start': 600, 'tw_end': 720, 'duration_min': 10, 'load': 1},
    ]
    driver = {'id': 1, 'name': 'D1', 'capacity': 20, 'shift_start': 570, 'shift_end': 900,
              'start_lat': None, 'start_lng': None, 'end_lat': None, 'end_lng': None,
              'speed_kmh': None, 'speed_factor': None, 'breaks': [], 'locked': 0}
    return {'project': {'id': 1, 'version': 0, 'depot_lat': 45.4, 'depot_lng': -73.5, 'settings': {}},
            'drivers': [driver], 'visits': visits}


def solution(snap=None):
    snap = snap or snapshot()
    steps = [{'visit_id': None, 'arrival_min': 570, 'start_min': 570, 'finish_min': None, 'distance_m': 0}]
    for index, visit in enumerate(snap['visits'], 1):
        vid = visit['id']
        steps.append({'visit_id': vid, 'arrival_min': 570 + index * 10, 'start_min': 570 + index * 10,
                      'finish_min': 580 + index * 10, 'distance_m': 1000})
    steps.append({'visit_id': None, 'arrival_min': 590 + len(snap['visits']) * 10,
                  'start_min': 590 + len(snap['visits']) * 10, 'finish_min': None, 'distance_m': 1000})
    return {'id': 1, 'project_version': 0, 'drivers': [{**snap['drivers'][0], 'steps': steps}],
            'options': {'_snapshot': snap}}


def test_same_address_groups_use_confirmed_address():
    assert same_address_groups(snapshot()['visits']) == [[1, 4]]


def test_candidates_preserve_membership_and_do_not_auto_apply_geometric():
    result = analyze_driver(solution(), 1)
    expected = [1, 2, 3, 4]
    assert result['baseline']['order'] == expected
    assert result['candidates']
    for candidate in result['candidates']:
        assert sorted(candidate['order']) == expected
        assert len(candidate['order']) == len(set(candidate['order']))
    assert result['measurement']['source'] == 'geometric'
    assert result['auto_apply_allowed'] is False
    assert result['recommendation'] != 'apply'


def test_analysis_reports_split_same_address_group():
    result = analyze_driver(solution(), 1)
    assert {'code': 'SAME_ADDRESS_SPLIT', 'groups': [[1, 4]]} in result['findings']
    assert result['baseline']['group_violations'] == [[1, 4]]


def sixty_stop_snapshot():
    snap = snapshot()
    snap['visits'] = [
        {'id': index + 1, 'name': f'V{index + 1}', 'address': f'{index + 1} Main', 'location_name': '',
         'lat': 45.40 + (index % 10) * .0015, 'lng': -73.55 + (index // 10) * .0015,
         'tw_start': 600, 'tw_end': 1200, 'duration_min': 5, 'load': 1}
        for index in range(60)
    ]
    snap['drivers'][0].update(capacity=100, shift_end=1200)
    return snap


def test_sixty_stop_analysis_budgets_details_and_keeps_small_json(monkeypatch):
    real_layout = route_pipeline.lay_out_route
    evaluations = []
    initial = []
    detailed = []

    def counted_layout(driver, order, *args, **kwargs):
        evaluations.append(order)
        if kwargs.get('collect_timing'):
            detailed.append(order)
        else:
            initial.append(order)
        return real_layout(driver, order, *args, **kwargs)

    monkeypatch.setattr(route_pipeline, 'lay_out_route', counted_layout)
    started = time.monotonic()
    result = analyze_driver(solution(sixty_stop_snapshot()), 1)
    elapsed = time.monotonic() - started

    assert elapsed < 5, elapsed
    assert 20 < result['diagnostics']['candidate_count'] <= route_analysis._MAX_GENERATED_ORDERS
    assert len(initial) >= result['diagnostics']['candidate_count']
    assert len(evaluations) == result['diagnostics']['evaluation_count'] + result['diagnostics']['direct_floor_evaluations'] + 1
    assert 0 < result['solve_ms']
    assert len(evaluations) == len(initial) + len(detailed)
    assert len(result['candidates']) == len(detailed) <= 2
    assert result['candidates'][0]['candidate_id'] == 'current'
    assert result['baseline'] == result['candidates'][0]
    expected = list(range(1, 61))
    for candidate in [result['baseline'], *result['candidates']]:
        assert sorted(candidate['order']) == expected
        assert 'steps' not in candidate
        assert set(candidate['timing']) == {'drive_min', 'wait_min', 'service_min', 'break_min', 'waiting_stops'}
        assert candidate['duration_min'] == candidate['returned_min'] - 570
    ids = {candidate['candidate_id'] for candidate in result['candidates']}
    assert result['best_candidate_id'] in ids
    assert len(json.dumps(result, ensure_ascii=False).encode('utf-8')) < 100_000

    repeated = analyze_driver(solution(sixty_stop_snapshot()), 1)
    assert {k:v for k,v in repeated.items() if k != 'solve_ms'} == {k:v for k,v in result.items() if k != 'solve_ms'}


def hundred_twenty_stop_snapshot():
    snap = snapshot()
    snap['visits'] = [
        {'id': index + 1, 'name': f'V{index + 1}', 'address': f'{index + 1} Main', 'location_name': '',
         'lat': 45.40 + (index % 10) * .012, 'lng': -73.55 + (index // 10) * .0015,
         'tw_start': 600, 'tw_end': 2400, 'duration_min': 5, 'load': 1}
        for index in range(120)
    ]
    snap['drivers'][0].update(capacity=120, shift_end=3000)
    return snap


def test_hundred_twenty_stop_analysis_budgets_generation_and_evaluation(monkeypatch):
    real_candidate_orders = route_analysis._candidate_orders
    real_layout = route_pipeline.lay_out_route
    real_flatten = route_analysis._flatten
    generated = []
    evaluations = []
    initial = []
    detailed = []
    flattened = []

    def counted_candidate_orders(*args, **kwargs):
        orders = real_candidate_orders(*args, **kwargs)
        generated.append(orders)
        return orders

    def counted_flatten(blocks):
        flattened.append(blocks)
        return real_flatten(blocks)

    def counted_layout(driver, order, *args, **kwargs):
        evaluations.append(order)
        if kwargs.get('collect_timing'):
            detailed.append(order)
        else:
            initial.append(order)
        return real_layout(driver, order, *args, **kwargs)

    monkeypatch.setattr(route_analysis, '_candidate_orders', counted_candidate_orders)
    monkeypatch.setattr(route_analysis, '_flatten', counted_flatten)
    monkeypatch.setattr(route_pipeline, 'lay_out_route', counted_layout)
    started = time.monotonic()
    result = analyze_driver(solution(hundred_twenty_stop_snapshot()), 1)
    elapsed = time.monotonic() - started

    assert elapsed < 5, elapsed
    assert len(generated) == 1
    assert 20 < len(generated[0]) <= route_analysis._MAX_GENERATED_ORDERS
    assert len(flattened) <= route_analysis._MAX_GENERATED_ORDERS + 5
    assert 20 < result['diagnostics']['candidate_count'] <= route_analysis._MAX_GENERATED_ORDERS
    assert len(initial) >= result['diagnostics']['candidate_count']
    assert len(evaluations) == result['diagnostics']['evaluation_count'] + result['diagnostics']['direct_floor_evaluations'] + 1
    assert 0 < result['solve_ms']
    assert len(evaluations) == len(initial) + len(detailed)
    assert len(result['candidates']) == len(detailed) <= 2
    assert result['candidates'][0]['candidate_id'] == 'current'
    assert result['baseline'] == result['candidates'][0]
    expected = list(range(1, 121))
    for candidate in [result['baseline'], *result['candidates']]:
        assert sorted(candidate['order']) == expected
        assert len(candidate['order']) == len(set(candidate['order']))
        assert 'steps' not in candidate
        assert set(candidate['timing']) == {'drive_min', 'wait_min', 'service_min', 'break_min', 'waiting_stops'}
        assert candidate['duration_min'] == candidate['returned_min'] - 570
    ids = {candidate['candidate_id'] for candidate in result['candidates']}
    assert result['best_candidate_id'] in ids
    assert len(json.dumps(result, ensure_ascii=False).encode('utf-8')) < 100_000

    repeated = analyze_driver(solution(hundred_twenty_stop_snapshot()), 1)
    assert {k:v for k,v in repeated.items() if k != 'solve_ms'} == {k:v for k,v in result.items() if k != 'solve_ms'}


def test_exhausted_neighbourhood_budget_keeps_deterministic_seeds(monkeypatch):
    visits = {
        1: {'id': 1, 'lat': 45.49, 'lng': -73.65, 'tw_start': 0, 'tw_end': 400, 'duration_min': 1},
        2: {'id': 2, 'lat': 45.51, 'lng': -73.65, 'tw_start': 0, 'tw_end': 300, 'duration_min': 1},
        3: {'id': 3, 'lat': 45.48, 'lng': -73.65, 'tw_start': 0, 'tw_end': 200, 'duration_min': 1},
        4: {'id': 4, 'lat': 45.52, 'lng': -73.65, 'tw_start': 0, 'tw_end': 100, 'duration_min': 1},
    }
    indices = {vid: index for index, vid in enumerate(visits)}
    matrix = {'travel': [[0] * 5 for _ in range(5)], 'metres': [[0] * 5 for _ in range(5)]}
    monkeypatch.setattr(route_analysis, '_MAX_GENERATED_ORDERS', 7)

    orders = route_analysis._candidate_orders(
        [1, 2, 3, 4], visits, indices, matrix, 570, ('driver', 4), [], [])

    assert len(orders) <= 7
    assert [1, 2, 3, 4] in orders
    assert [4, 3, 2, 1] in orders
    assert [1, 3, 2, 4] in orders
    assert [2, 4, 1, 3] in orders
