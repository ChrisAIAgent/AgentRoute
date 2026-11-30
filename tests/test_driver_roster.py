from unittest.mock import Mock
from sqlalchemy import select
from test_placeholder_retirement import golden_plan, store_plan
from app.models import Driver, Solution, Step
from app.services import manual_plan
from app.services.solutions import read_solution


def test_roster_delete_hard_removes_driver_and_releases_stops(client, project):
    pid = project['id']
    _, plan, visits, _ = golden_plan()
    with client.app.state.sessions() as db:
        sid, _ = store_plan(db, pid, plan, visits, placeholder_flag=0)
        db.commit()
        original = read_solution(db, sid)
    def project_state():
        return client.get(f'/api/projects/{pid}').json()
    def header():
        return {'If-Match': str(project_state()['version'])}
    def active():
        return client.get(f"/api/solutions/{project_state()['current_solution']}").json()
    payload = dict(name='备用', start_address='仓库', start_lat=45, start_lng=-73,
                   shift_start=540, shift_end=1200, capacity=50)
    stale = header()
    created = client.post(f'/api/projects/{pid}/drivers', json=payload, headers=stale)
    assert created.status_code == 201, created.text
    new_id = created.json()['item']['id']
    assert any(d['id'] == new_id and not d['number_of_stops'] for d in active()['drivers'])
    driver = next(d for d in original['drivers'] if d['number_of_stops'])
    url = f"/api/drivers/{driver['id']}"
    assert client.delete(url, headers=stale).status_code == 409
    deleted = client.delete(url, headers=header())
    assert deleted.status_code == 200, deleted.text
    current = active()
    assert driver['id'] not in {d['id'] for d in current['drivers']}
    assert {s['visit_id'] for s in driver['steps'] if s['visit_id']} <= {u['visit_id'] for u in current['unserved']}
    assert client.get(f'/api/solutions/{sid}').status_code == 404
    with client.app.state.sessions() as db:
        assert db.get(Driver, driver['id']) is None
        assert db.get(Solution, sid) is None
        assert db.scalar(select(Step.id).where(Step.driver_id == driver['id'])) is None


def test_add_empty_driver_skips_road_matrix(client, project, monkeypatch):
    _, plan, visits, _ = golden_plan()
    with client.app.state.sessions() as db:
        store_plan(db, project['id'], plan, visits, placeholder_flag=0)
        db.commit()
    matrix = Mock(side_effect=AssertionError('empty driver must not build a road matrix'))
    monkeypatch.setattr(manual_plan, 'build_matrix', matrix)
    state = client.get(f"/api/projects/{project['id']}").json()
    response = client.post(
        f"/api/projects/{project['id']}/drivers",
        json={'name': 'Empty driver', 'start_address': '仓库',
              'shift_start': 540, 'shift_end': 1200, 'capacity': 50},
        headers={'If-Match': str(state['version'])},
    )
    assert response.status_code == 201, response.text
    matrix.assert_not_called()
    current_project = client.get(f"/api/projects/{project['id']}").json()
    current = client.get(f"/api/solutions/{current_project['current_solution']}").json()
    created = next(driver for driver in current['drivers'] if driver['id'] == response.json()['item']['id'])
    assert created['number_of_stops'] == 0
    assert [step['visit_id'] for step in created['steps']] == [None, None]


def test_create_driver_without_coordinates_uses_project_depot(client, project):
    response = client.post(
        f"/api/projects/{project['id']}/drivers",
        json={'name': 'No coordinates', 'start_address': 'Driver address only',
              'shift_start': 540, 'shift_end': 1200, 'capacity': 50},
        headers={'If-Match': '0'},
    )
    assert response.status_code == 201, response.text
    item = response.json()['item']
    assert item['start_lat'] is None and item['start_lng'] is None
    roster = client.get(f"/api/projects/{project['id']}/drivers").json()['items']
    assert roster[0]['location_issues'] == []
