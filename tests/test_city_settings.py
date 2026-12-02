import json

from conftest import commit, preview, xlsx


def create(client, city, name, **values):
    return client.post('/api/projects', json={'name': name, 'plan_date': '2026-12-02',
                                             'city_code': city, **values}).raise_for_status().json()


def test_city_defaults_are_copied_at_create_and_do_not_rewrite_projects(client):
    path = '/api/geo/cities/montreal/settings'
    original = client.get(path).raise_for_status().json()
    mtl = create(client, 'montreal', 'Earlier MTL')
    ottawa = create(client, 'ottawa', 'Earlier Ottawa')
    defaults = {**original, 'depot_address': '18 Test Dock, Montréal, QC', 'depot_lat': 45.5, 'depot_lng': -73.6,
                'settings': {**original['settings'], 'export_prefix': 'MTL', 'distance_unit': 'mi',
                             'plan_basemap': 'positron', 'default_duration_min': 14, 'default_load': 2}}
    saved = client.put(path, json=defaults).raise_for_status().json()
    assert saved['version'] == 1
    assert client.put(path, json=defaults).status_code == 409
    assert client.get(f"/api/projects/{mtl['id']}").json()['depot_address'] == mtl['depot_address']
    assert client.get(f"/api/projects/{mtl['id']}").json()['version'] == mtl['version']
    assert client.get(f"/api/projects/{ottawa['id']}").json()['depot_lng'] == ottawa['depot_lng']
    newer = create(client, 'montreal', 'New MTL')
    assert (newer['depot_address'], newer['depot_lat'], newer['distance_unit'], newer['export_prefix']) == (
        defaults['depot_address'], defaults['depot_lat'], 'mi', 'MTL')
    assert json.loads(newer['settings'])['plan_basemap'] == 'positron'
    rows = xlsx([['Name', 'Latitude', 'Longitude', 'Manual duration'], ['Stop 1', 45.51, -73.6, None],
                 ['Stop 2', 45.52, -73.61, 19]])
    result = preview(client, newer, 'custom.xlsx', rows, mapping={'name': 'Name', 'lat': 'Latitude',
                     'lng': 'Longitude', 'duration_min': 'Manual duration'})
    assert result['blockers'] == 0
    assert commit(client, newer, result).is_success
    stops = client.get(f"/api/projects/{newer['id']}/visits").json()['items']
    assert [(v['duration_min'], v['load']) for v in stops] == [(14, 2), (19, 2)]
    assert create(client, 'ottawa', 'New Ottawa')['depot_lat'] == ottawa['depot_lat']
    copy = client.post(f"/api/projects/{mtl['id']}/duplicate", json={'name': 'Copy'}).raise_for_status().json()
    assert copy['depot_address'] == mtl['depot_address'] and copy['settings'] == mtl['settings']


def test_city_driver_import_uses_project_warehouse_for_both_endpoints(client):
    mtl = create(client, 'montreal', 'MTL')
    ottawa = create(client, 'ottawa', 'Ottawa')
    path = '/api/geo/cities/ottawa/settings'
    defaults = client.get(path).raise_for_status().json()
    updated = {**defaults, 'depot_address': '18 Test Dock, Ottawa, ON', 'depot_lat': 45.39, 'depot_lng': -75.68}
    assert client.put(path, json=updated).is_success
    headers = ['Driver Name', 'Start Address', 'End Address', 'Shift Start', 'Shift End',
               'Start Latitude', 'Start Longitude', 'End Latitude', 'End Longitude']
    variant = "25 Av. d'Inverness, Candiac, QC J5R 0W10, Canada"
    for project, foreign in ((ottawa, variant), (mtl, defaults['depot_address'])):
        rows = xlsx([headers, ['Driver A', foreign, foreign, '08:00', '20:00', 'ignored', -70, 45, -70]])
        mapping = dict(zip(('name', 'start_address', 'end_address', 'shift_start', 'shift_end',
                            'start_lat', 'start_lng', 'end_lat', 'end_lng'), headers))
        report = preview(client, project, 'drivers.xlsx', rows, 'drivers', mapping)
        assert report['issues'] == []
        assert all(not field.startswith(('start_', 'end_')) for field in report['fields'])
        assert report['address_report'] is None
        assert commit(client, project, report).raise_for_status().json()['imported'] == 1
        base = f"/api/projects/{project['id']}"
        driver = client.get(base+'/drivers').json()['items'][0]
        assert driver['start_address'] == driver['end_address'] == project['depot_address']
        assert all(driver[field] is None for field in ('start_lat','start_lng','end_lat','end_lng'))
        stops = preview(client, project, 'stops.xlsx', xlsx([
            ['Name', 'Latitude', 'Longitude'], ['Test stop', project['depot_lat']+.001, project['depot_lng']]]))
        assert commit(client, project, stops, 1).is_success
        sid = client.get(base).json()['active_solution_id']
        draft = client.get(f'/api/solutions/{sid}').raise_for_status().json()
        plan = client.patch(f'/api/solutions/{sid}/steps', headers={'If-Match': str(draft['project_version'])},
                            json={'moves': [{'driver_id': driver['id'], 'visit_id': draft['unserved'][0]['visit_id']}]
                                  }).raise_for_status().json()
        point = [project['depot_lat'], project['depot_lng']]
        assert plan['drivers'][0]['route_start'] == plan['drivers'][0]['route_end'] == point
