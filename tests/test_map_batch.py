from test_solution_moves import seed, patch, navigation

def test_nine_stops_one_atomic_version(client, project):
    original = seed(client, project, 150)
    ids = [s['visit_id'] for d in original['drivers'] for s in d['steps'] if s['visit_id'] is not None][:9]
    response = patch(client, original, [{'visit_id':vid, 'driver_id':original['drivers'][-1]['id'], 'position':None} for vid in ids])
    assert response.status_code == 200
    result = response.json()
    assert result['version_no'] == original['version_no'] + 1
    assert len(client.get(f"/api/projects/{project['id']}/solutions").json()['items']) == 2
    assert [s['visit_id'] for s in result['drivers'][-1]['steps'] if s['visit_id'] in ids] == ids
    assert navigation(client, result, 'undo').json()['id'] == original['id']

def test_delete_retains_historical_identity_without_restoring_input(client, project):
    original = seed(client, project)
    vid = original['drivers'][0]['steps'][1]['visit_id']
    response = client.delete(f'/api/visits/{vid}', headers={'If-Match':str(original['project_version'])})
    assert response.status_code == 200
    current = client.get(f"/api/projects/{project['id']}").json()
    assert current['visit_count'] == 7
    result = client.get(f"/api/solutions/{current['current_solution']}").json()
    assert all(s['visit_id'] != vid for d in result['drivers'] for s in d['steps'])
    assert navigation(client, result, 'undo').json()['code'] == 'E_INPUT_CHANGED'
