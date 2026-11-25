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


def solution():
    snap = snapshot()
    steps = [{'visit_id': None, 'arrival_min': 570, 'start_min': 570, 'finish_min': None, 'distance_m': 0}]
    for index, vid in enumerate([1, 2, 3, 4], 1):
        steps.append({'visit_id': vid, 'arrival_min': 570 + index * 10, 'start_min': 570 + index * 10,
                      'finish_min': 580 + index * 10, 'distance_m': 1000})
    steps.append({'visit_id': None, 'arrival_min': 630, 'start_min': 630, 'finish_min': None, 'distance_m': 1000})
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
