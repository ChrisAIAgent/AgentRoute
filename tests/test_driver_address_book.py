import csv
import io

from conftest import commit, preview, xlsx


def test_confirmed_addresses_are_reused_for_each_endpoint(client, project):
    base = f"/api/projects/{project['id']}"
    primary = '25 Inverness, Candiac, QC J5R 0W6'
    alias = '25 Inverness, Candiac, QC J5R 0W8'
    temporary = '100 Temporary Dock, Montréal, QC'
    unseen = '25 Inverness, Candiac, QC J5R 0W4'
    headers = ['Driver Name', 'Start Address', 'End Address', 'Shift Start', 'Shift End',
               'Start Latitude', 'Start Longitude']
    normal = ['MTL-A', primary, alias, '08:00', '20:00']
    mixed = ['MTL-B', temporary, primary, '08:00', '20:00']
    explicit = ['MTL-C', primary, primary.lower(), '08:00', '20:00', 45.55, -73.67]
    unknown = ['MTL-D', unseen, '', '08:00', '20:00']
    file = xlsx([headers, normal, mixed, explicit, unknown])
    report = preview(client, project, 'addresses.xlsx', file, 'drivers')
    endpoint = f"{base}/imports/{report['import_id']}/addresses"
    assert report['address_report']['matched'] == 0
    assert len(report['address_report']['pending']) == 4

    depot = {'name': 'Candiac', 'city': 'Montréal', 'lat': 45.40021, 'lng': -73.51757}
    wrong = client.post(endpoint, json={'addresses': ['A location outside the spreadsheet'], 'new_location': depot})
    assert wrong.status_code == 409 and client.get('/api/driver-addresses').json() == []
    bound = client.post(endpoint, json={'addresses': [primary, alias], 'new_location': depot})
    assert bound.is_success, bound.text
    assert bound.json()['address_report']['matched'] == 3
    assert set(item['address'] for item in bound.json()['address_report']['pending']) == {unseen, temporary}

    other = {'name': 'Temporary dock', 'city': 'Montréal', 'lat': 45.45, 'lng': -73.57}
    bound = client.post(endpoint, json={'addresses': [temporary], 'new_location': other})
    assert bound.is_success, bound.text
    assert bound.json()['address_report']['matched'] == 4
    assert bound.json()['address_report']['pending'] == [{'address': unseen, 'start': 1, 'end': 0}]
    assert commit(client, project, bound.json()).is_success
    roster = client.get(f'{base}/drivers').json()['items']
    assert [(d['start_lat'], d['end_lat']) for d in roster] == [
        (depot['lat'], depot['lat']), (other['lat'], depot['lat']), (45.55, None), (None, None),
    ]
    assert roster[3]['location_issues'] == ['发车点', '回仓点']
    assert roster[0]['end_address'] == alias
    assert roster[1]['start_address'] == temporary

    stops = preview(client, project, 'stops.csv',
                    b'Name,Latitude,Longitude,Duration\nA,45.46,-73.56,10\n')
    assert commit(client, project, stops, 1).is_success
    sid = client.get(base).json()['current_solution']
    draft = client.get(f'/api/solutions/{sid}').json()
    did = roster[1]['id']
    vid = draft['unserved'][0]['visit_id']
    assigned = client.patch(f'/api/solutions/{sid}/steps', headers={'If-Match': str(draft['project_version'])},
                            json={'moves': [{'visit_id': vid, 'driver_id': did}]})
    assert assigned.is_success, assigned.text
    route = assigned.json()['drivers'][1]
    assert route['route_start'] == [other['lat'], other['lng']]
    assert route['route_end'] == [depot['lat'], depot['lng']]
    download = client.get(f'{base}/export/solution')
    assert download.is_success
    rows = list(csv.reader(io.StringIO(download.text)))
    assert {len(row) for row in rows} == {31}

    directory = client.get('/api/driver-addresses').json()
    saved = next(item for item in directory if item['name'] == depot['name'])
    new_alias = '25 Inverness, Candiac, QC J5R 0W9'
    other_project = client.post('/api/projects', json={'name': 'Follow-up', 'plan_date': '2026-11-29'}).json()
    second = preview(client, other_project, 'next.xlsx',
                     xlsx([headers, ['Repeat', primary.lower(), new_alias, '08:00', '20:00']]), 'drivers')
    assert second['address_report']['matched'] == 1
    path = f"/api/projects/{other_project['id']}/imports/{second['import_id']}/addresses"
    assert client.post(path, json={'addresses': [new_alias], 'location_id': saved['id']}).is_success
    assert commit(client, other_project, second).json()['warnings'] == 0

    updated = {**depot, 'addresses': saved['addresses'], 'version': saved['version'], 'lat': 45.42}
    edit = f"/api/driver-addresses/{saved['id']}"
    assert client.put(edit, json=updated).status_code == 409  # Another import added an alias first.
    updated['version'] += 1
    updated['addresses'].append(temporary)
    assert client.put(edit, json=updated).status_code == 409
    updated['addresses'].remove(temporary)
    assert client.put(edit, json=updated).status_code == 204
    assert client.get(f'{base}/drivers').json()['items'][0]['start_lat'] == depot['lat']
    third = client.post('/api/projects', json={'name': 'After location correction', 'plan_date': '2026-11-30'}).json()
    final = preview(client, third, 'corrected.xlsx', xlsx([headers, normal]), 'drivers')
    assert final['address_report']['matched'] == 2 and final['warnings'] == 0
    assert commit(client, third, final).is_success
    final_driver = client.get(f"/api/projects/{third['id']}/drivers").json()['items'][0]
    assert final_driver['start_lat'] == updated['lat']
