from app import cities


def test_provinces_payload_lists_registered_cities(client):
    rows = client.get('/api/geo/provinces').json()
    assert len(rows) == 13
    on = next(r for r in rows if r['code'] == 'on')
    assert (on['name_zh'], on['name_en']) == ('安大略省', 'Ontario')
    assert [c['code'] for c in on['cities']] == ['toronto', 'ottawa']
    qc = next(r for r in rows if r['code'] == 'qc')
    assert [c['code'] for c in qc['cities']] == ['montreal']
    assert all(r['cities'] == [] for r in rows if r['code'] not in ('on', 'qc'))


def test_registry_lookup_normalizes_code():
    assert cities.require_city(' Montreal ')['code'] == 'montreal'
    assert cities.city_or_none('chicago') is None


def test_city_is_explicit_and_lists_filter_by_it(client):
    unassigned = client.post('/api/projects', json={'name': 'No city', 'plan_date': '2026-12-01'}).json()
    assert unassigned['city_code'] is None
    toronto = client.post('/api/projects',
                          json={'name': 'TOR', 'plan_date': '2026-12-01', 'city_code': 'Toronto'}).json()
    assert toronto['city_code'] == 'toronto'
    montreal = client.post('/api/projects',
                           json={'name': 'MTL', 'plan_date': '2026-12-01', 'city_code': 'montreal'}).json()
    assert montreal['city_code'] == 'montreal'
    only_toronto = client.get('/api/projects?city=toronto').json()
    assert [p['id'] for p in only_toronto['items']] == [toronto['id']]
    only_montreal = client.get('/api/projects?city=montreal').json()
    assert [p['id'] for p in only_montreal['items']] == [montreal['id']]
    assert unassigned['id'] not in {p['id'] for p in only_toronto['items'] + only_montreal['items']}


def test_unknown_city_rejected(client):
    response = client.post('/api/projects',
                           json={'name': 'X', 'plan_date': '2026-12-01', 'city_code': 'chicago'})
    assert response.status_code == 422
    assert client.get('/api/projects?city=chicago').status_code == 422


def test_duplicate_inherits_city(client):
    source = client.post('/api/projects',
                         json={'name': 'Ottawa plan', 'plan_date': '2026-12-01', 'city_code': 'ottawa'}).json()
    copy = client.post(f"/api/projects/{source['id']}/duplicate", json={'name': 'copy'}).json()
    assert copy['city_code'] == 'ottawa'
