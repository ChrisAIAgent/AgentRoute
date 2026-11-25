from concurrent.futures import ThreadPoolExecutor
from test_solution_moves import seed, patch


def test_concurrent_edits_only_one_commit(client,project):
    s=seed(client,project); vid=s['drivers'][0]['steps'][1]['visit_id']
    with ThreadPoolExecutor(2) as pool:
        responses=list(pool.map(lambda _:patch(client,s,[dict(visit_id=vid,driver_id=None)]),range(2)))
    assert sorted(r.status_code for r in responses)==[200,409]
    failed=next(r for r in responses if r.status_code==409)
    assert failed.json()['code']=='E_VERSION_CONFLICT'
    rows=client.get(f"/api/projects/{project['id']}/solutions").json()['items']
    assert len(rows)==2
