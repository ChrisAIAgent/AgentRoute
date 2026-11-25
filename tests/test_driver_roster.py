from test_placeholder_retirement import golden_plan, store_plan
from app.services.solutions import read_solution


def test_roster_edit_preserves_history_and_releases_stops(client, project):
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
    assert client.get(f'/api/solutions/{sid}').json()['drivers'] == original['drivers']
