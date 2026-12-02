from alembic import command
from alembic.config import Config
from sqlalchemy import select, text, inspect

from app.models import ColumnConfig, Project, Solution
from conftest import ROOT, preview, commit


def test_project_versions_and_defaults(client, project):
    pid = project['id']
    with client.app.state.sessions() as db:
        columns = list(db.scalars(select(ColumnConfig).where(ColumnConfig.project_id == pid).order_by(ColumnConfig.seq)))
        assert len(columns) == 31
        assert [c.label for c in columns][-5:] == ['赠品', '大小件数量', '联系ID', '合并订单号', '支付方式']
        assert db.scalar(text('PRAGMA journal_mode')) == 'wal'
        assert db.scalar(text('PRAGMA foreign_keys')) == 1
    assert client.patch(f'/api/projects/{pid}', json={'name':'changed'}).status_code == 428
    assert client.patch(f'/api/projects/{pid}', json={'name':'changed'}, headers={'If-Match':'1'}).status_code == 409
    assert client.get(f'/api/projects/{pid}').json()['version'] == 0
    assert client.patch(f'/api/projects/{pid}', json={'name':'changed'}, headers={'If-Match':'0'}).json()['version'] == 1
    assert client.delete(f'/api/projects/{pid}', headers={'If-Match':'0'}).status_code == 409
    assert client.delete(f'/api/projects/{pid}', headers={'If-Match':'1'}).status_code == 204
    assert client.get(f'/api/projects/{pid}').status_code == 404


def test_duplicate_and_cascade(client, project):
    report = preview(client, project, 'one.csv', b'Name,Address,Duration,Load\r\na,addr,10,1\r\n')
    assert commit(client, project, report).status_code == 200
    with client.app.state.sessions() as db:
        db.add(Solution(project_id=project['id'], version_no=1, status='draft'))
        db.commit()
    copied = client.post(f"/api/projects/{project['id']}/duplicate", json={'name':'copy'}).json()
    assert copied['version'] == 0 and copied['visit_count'] == 1
    with client.app.state.sessions() as db:
        assert not list(db.scalars(select(Solution).where(Solution.project_id == copied['id'])))
        assert len(list(db.scalars(select(ColumnConfig).where(ColumnConfig.project_id == copied['id'])))) == 31
    assert client.delete(f"/api/projects/{project['id']}", headers={'If-Match':'1'}).status_code == 204
    assert client.get(f"/api/projects/{copied['id']}").json()['visit_count'] == 1


def test_migration_roundtrip(client):
    config = Config(str(ROOT/'alembic.ini'))
    config.set_main_option('script_location', str(ROOT/'migrations'))
    with client.app.state.engine.begin() as connection:
        config.attributes['connection'] = connection
        command.downgrade(config, 'base')
        assert 'visit' not in inspect(connection).get_table_names()
        command.upgrade(config, 'head')
        assert 'visit' in inspect(connection).get_table_names()


def test_depot_coordinates_persist_and_new_driver_uses_them(client):
    created = client.post('/api/projects', json={'name': 'Depot persistence', 'plan_date': '2026-11-30'}).json()
    base = f"/api/projects/{created['id']}"
    saved = client.patch(base, json={'depot_lat': 45.401, 'depot_lng': -73.518},
                         headers={'If-Match': str(created['version'])})
    assert saved.status_code == 200, saved.text
    assert (saved.json()['depot_lat'], saved.json()['depot_lng']) == (45.401, -73.518)
    reread = client.get(base).json()
    assert (reread['depot_lat'], reread['depot_lng']) == (45.401, -73.518)
    with client.app.state.sessions() as db:
        project = db.get(Project, created['id'])
        assert (project.depot_lat, project.depot_lng) == (45.401, -73.518)

    driver = client.post(
        f"{base}/drivers",
        json={'name': 'Depot fallback', 'start_address': '', 'shift_start': 480,
              'shift_end': 1200, 'capacity': 10},
        headers={'If-Match': str(reread['version'])},
    )
    assert driver.status_code == 201, driver.text
    roster = client.get(f"{base}/drivers").json()['items']
    assert roster[0]['location_issues'] == []


def test_city_depot_is_inherited_on_create(client):
    cases = {
        'montreal': (45.40021, -73.51757),
        'ottawa': (45.3753034, -75.670233),
    }
    for city, (lat, lng) in cases.items():
        created = client.post('/api/projects', json={'name': f'City depot {city}', 'plan_date': '2026-12-02',
                                                     'city_code': city})
        assert created.status_code == 201, created.text
        project = created.json()
        assert (project['depot_lat'], project['depot_lng']) == (lat, lng)

    explicit = client.post('/api/projects', json={'name': 'City depot explicit', 'plan_date': '2026-12-02',
                                                  'city_code': 'montreal',
                                                  'depot_lat': 45.5, 'depot_lng': -73.6})
    assert explicit.status_code == 201, explicit.text
    assert (explicit.json()['depot_lat'], explicit.json()['depot_lng']) == (45.5, -73.6)

    toronto = client.post('/api/projects', json={'name': 'City depot toronto', 'plan_date': '2026-12-02',
                                                 'city_code': 'toronto'})
    assert toronto.status_code == 201, toronto.text
    assert (toronto.json()['depot_lat'], toronto.json()['depot_lng']) == (None, None)


def test_optional_project_depot_resolves_existing_draft(client):
    response = client.post('/api/projects', json={'name': 'No city default', 'plan_date': '2026-11-29'})
    assert response.status_code == 201
    project = response.json()
    assert (project['depot_lat'], project['depot_lng']) == (None, None)
    base = f"/api/projects/{project['id']}"
    bad = client.patch(base, json={'depot_lat': 45.4}, headers={'If-Match': '0'})
    assert bad.status_code == 422
    assert client.get(base).json()['version'] == 0

    drivers = preview(
        client, project, 'drivers.csv',
        b'Driver Name,Shift Start,Shift End,Start Address,Start Latitude,Start Longitude,End Latitude,End Longitude\n'
        b'Fallback,08:00,20:00,,,,,\n'
        b'Explicit,08:00,20:00,Driver depot,45.41,-73.51,45.43,-73.53\n',
        'drivers',
    )
    assert drivers['warnings'] == 1 and '项目仓库均未填写' in drivers['issues'][0]['message']
    assert commit(client, project, drivers).is_success
    stops = preview(client, project, 'stops.csv',
                    b'Name,Latitude,Longitude,Duration\nA,45.42,-73.52,10\nB,45.43,-73.54,10\n')
    assert commit(client, project, stops, 1).is_success

    def active():
        sid = client.get(base).json()['current_solution']
        return client.get(f'/api/solutions/{sid}').json()

    def update_depot(plan, lat, lng):
        return client.patch(base, json={'depot_lat': lat, 'depot_lng': lng},
                            headers={'If-Match': str(plan['project_version'])})

    def assign(plan, vid, driver):
        return client.patch(f"/api/solutions/{plan['id']}/steps",
                            json={'moves': [{'visit_id': vid, 'driver_id': driver['id']}]},
                            headers={'If-Match': str(plan['project_version'])})

    draft = active()
    fallback, explicit = draft['drivers']
    a, b = [item['visit_id'] for item in draft['unserved']]
    rejected = assign(draft, a, fallback)
    assert rejected.status_code == 422
    assert rejected.json()['detail']['drivers'][0]['project_depot_missing']
    accepted = assign(draft, b, explicit)
    assert accepted.is_success
    assert accepted.json()['drivers'][1]['route_end'] == [45.43, -73.53]

    assert update_depot(active(), 45.4, -73.5).is_success
    routed = assign(active(), a, fallback)
    assert routed.is_success
    original_fallback, original_explicit = routed.json()['drivers']
    assert original_fallback['route_start'] == [45.4, -73.5]

    assert update_depot(active(), 45.5, -73.6).is_success
    changed_fallback, unchanged_explicit = active()['drivers']
    assert changed_fallback['route_start'] == [45.5, -73.6]
    assert changed_fallback['steps'][1]['distance_m'] != original_fallback['steps'][1]['distance_m']
    assert unchanged_explicit['route_start'] == original_explicit['route_start']
    assert unchanged_explicit['steps'][1]['distance_m'] == original_explicit['steps'][1]['distance_m']

    assert update_depot(active(), None, None).is_success
    assert active()['drivers'][0]['route_start'] is None
    assert client.get(f'{base}/export/solution').json()['code'] == 'E_EXPORT_BLOCKED'
