import csv
import io
import json

from app.models import Solution
from conftest import commit, preview


def test_driver_import_location_guard_and_route_recalculation(client, project, monkeypatch):
    pid = project['id']
    base = f'/api/projects/{pid}'
    roster = (
        'Driver Name,发车地址,发车纬度,发车经度,回仓地址,回仓纬度,回仓经度,Shift Start,Shift End\n'
        'Toronto,Toronto Dock,,,Toronto Return,43.69,-79.38,08:00,20:00\n'
        'Montreal,Montreal Dock,45.41,-73.51,Montreal Return,45.43,-73.53,08:00,20:00\n'
        'Fallback,,,,,,,08:00,20:00\n'
    )
    drivers = preview(client, project, 'drivers.csv', roster.encode(), 'drivers')
    assert drivers['blockers'] == 0 and drivers['warnings'] == 1
    assert drivers['issues'][0]['field'] == 'start_lat/start_lng'
    assert commit(client, project, drivers).is_success
    stops = preview(client, project, 'stops.csv',
                    b'Name,Address,Latitude,Longitude,Duration\nTO,Toronto,43.65,-79.39,10\nMTL,Montreal,45.42,-73.52,10\n')
    assert commit(client, project, stops, 1).is_success

    def active():
        sid = client.get(base).json()['current_solution']
        return client.get(f'/api/solutions/{sid}').json()

    draft = active()
    toronto, montreal, fallback = draft['drivers']
    toronto_id, montreal_id = toronto['id'], montreal['id']
    assert toronto['route_start'] is None
    assert toronto['route_end'] == [43.69, -79.38]
    assert fallback['route_start'] == [project['depot_lat'], project['depot_lng']]
    assert client.get(f'{base}/drivers').json()['items'][0]['location_issues'] == ['发车点']
    blocked = client.post(f'{base}/solve', json={})
    assert blocked.status_code == 422 and blocked.json()['code'] == 'E_DRIVER_LOCATION'
    to_id, mtl_id = [item['visit_id'] for item in draft['unserved']]
    steps = f"/api/solutions/{draft['id']}/steps"
    blocked = client.patch(steps, json={'moves': [{'visit_id': to_id, 'driver_id': toronto_id}]},
                           headers={'If-Match': '2'})
    assert blocked.status_code == 422 and blocked.json()['code'] == 'E_DRIVER_LOCATION'
    assert active()['project_version'] == 2

    def patch_driver(did, version, **payload):
        return client.patch(f'/api/drivers/{did}', json=payload, headers={'If-Match': str(version)})

    half_pair = patch_driver(toronto_id, 2, start_lat=43.64)
    assert half_pair.status_code == 422 and half_pair.json()['code'] == 'E_DRIVER_LOCATION'
    assert patch_driver(toronto_id, 2, start_lat=43.64, start_lng=-79.39).is_success
    fixed = active()
    attached = client.patch(f"/api/solutions/{fixed['id']}/steps",
                            json={'moves': [{'visit_id': to_id, 'driver_id': toronto_id},
                                            {'visit_id': mtl_id, 'driver_id': montreal_id}]},
                            headers={'If-Match': str(fixed['project_version'])})
    assert attached.is_success, attached.text
    before = attached.json()

    edited = patch_driver(toronto_id, before['project_version'],
                          start_address='Toronto New Dock', start_lat=43.59, start_lng=-79.45,
                          end_address='Toronto New Return', end_lat=43.72, end_lng=-79.42)
    assert edited.is_success, edited.text
    current = active()
    assert current['id'] != before['id']
    toronto, montreal, _ = current['drivers']
    assert [step['visit_id'] for step in toronto['steps']] == [None, to_id, None]
    assert toronto['steps'][0]['arrival_min'] == before['drivers'][0]['steps'][0]['arrival_min']
    for index in (1, 2):
        assert toronto['steps'][index]['distance_m'] != before['drivers'][0]['steps'][index]['distance_m']
        assert toronto['steps'][index]['arrival_min'] != before['drivers'][0]['steps'][index]['arrival_min']
    def step_data(driver):
        return [{key: value for key, value in step.items() if key not in ('id', 'solution_id')}
                for step in driver['steps']]

    assert step_data(montreal) == step_data(before['drivers'][1])

    captured = []
    def road(points):
        captured.extend(points)
        return {'status': 'ok'}
    monkeypatch.setattr('app.api.road_routes.road_route', road)
    result = client.get(f"/api/solutions/{current['id']}/drivers/{toronto_id}/road-route").json()
    assert result['status'] == 'ok'
    assert captured == [(43.59, -79.45), (43.65, -79.39), (43.72, -79.42)]
    download = client.get(f'{base}/export/solution')
    assert download.is_success
    assert all(len(row) == 31 for row in csv.reader(io.StringIO(download.text)))
    rows = {(r['Driver Name'], r['Stop Number']): r for r in csv.DictReader(io.StringIO(download.text))}
    assert rows['Toronto', '0']['Address'] == 'Toronto New Dock'
    assert rows['Toronto', '0']['Latitude'] == '43.59'
    assert rows['Toronto', '999']['Address'] == 'Toronto New Return'
    assert rows['Toronto', '999']['Longitude'] == '-79.42'
    assert rows['Montreal', '999']['Longitude'] == '-73.53'

    restored = client.post(f"/api/solutions/{before['id']}/activate",
                           headers={'If-Match': str(current['project_version'])})
    assert restored.status_code == 409
    old = client.get(f"/api/solutions/{before['id']}").json()
    assert old['drivers'][0]['route_start'] == [43.64, -79.39]
    assert old['drivers'][0]['route_location_stale']

    # Simulate a pre-fix solution whose metrics were saved with a borrowed depot.
    with client.app.state.sessions.begin() as db:
        saved = db.get(Solution, current['id'])
        options = json.loads(saved.options)
        options['_snapshot']['drivers'][0].update(start_lat=None, start_lng=None)
        saved.options = json.dumps(options)
    assert active()['drivers'][0]['route_start'] is None
    assert client.get(f'{base}/export/solution').json()['code'] == 'E_EXPORT_BLOCKED'
    assert patch_driver(toronto_id, current['project_version'], start_lat=43.59, start_lng=-79.45).is_success
    assert client.get(f'{base}/export/solution').is_success
