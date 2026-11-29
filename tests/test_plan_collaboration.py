from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import create_app
from test_solution_moves import seed


def test_three_accounts_lock_merge_and_undo(tmp_path, monkeypatch):
    monkeypatch.setenv('CHRISDISPATCH_AUTH_ACCOUNTS', '{"alice":"test","bob":"test","carol":"test"}')
    app = create_app(f"sqlite:///{(tmp_path/'collaboration.db').as_posix()}")
    with TestClient(app) as alice:
        clients = [alice, TestClient(app), TestClient(app)]
        for idx, (name, client) in enumerate(zip(('alice','bob','carol'), clients)):
            client.headers['X-Plan-Tab'] = f'test-plan-tab-{idx:03}'
            assert client.post('/api/session/login',json={'username':name,'password':'test'}).is_success
        _, bob, carol = clients
        project = alice.post('/api/projects',json={'name':'MTL collab test','plan_date':'2026-11-29',
                                                   'depot_lat':45.40021,'depot_lng':-73.51757}).json()
        base = seed(alice,project,18)
        pid = project['id']
        presence = f'/api/projects/{pid}/collaboration'
        for client in clients:
            assert client.put(presence).is_success
        assert carol.get(presence).json()['accounts']==['alice','bob','carol']
        a,b,c = base['drivers'][:3]
        first = lambda d: d['steps'][1]['visit_id']
        assert alice.put(presence,json={'visit_ids':[first(a)]}).is_success
        locks = bob.get(presence).json()['locks']
        assert {'resource':f'd:{a["id"]}','account':'alice','mine':False} in locks
        assert bob.put(presence,json={'visit_ids':[a['steps'][2]['visit_id']]}).json()['code']=='E_PLAN_OCCUPIED'
        assert carol.put(presence,json={'visit_ids':[first(a)]}).json()['code']=='E_PLAN_OCCUPIED'
        assert bob.put(presence,json={'visit_ids':[first(b)]}).is_success

        def move(client, sol, driver, *, destination=None, position=3):
            return client.patch(f'/api/solutions/{sol["id"]}/steps',
                json={'moves':[{'visit_id':first(driver),'driver_id':destination or driver['id'],'position':position}]},
                headers={'If-Match':str(sol['project_version'])})

        assert move(carol,base,c,destination=a['id']).json()['code']=='E_PLAN_OCCUPIED'
        with ThreadPoolExecutor(2) as pool:
            results = [pool.submit(move,client,base,driver) for client,driver in ((alice,a),(bob,b))]
            for response in (f.result() for f in results):
                assert response.status_code==200, response.text
        assert alice.put(presence,json={}).is_success
        assert bob.put(presence,json={}).is_success

        def current():
            sid = alice.get(f'/api/projects/{pid}').json()['current_solution']
            return alice.get(f'/api/solutions/{sid}').json()

        def order(sol,d):
            route = next(item for item in sol['drivers'] if item['id']==d['id'])
            return [s['visit_id'] for s in route['steps'] if s['visit_id'] is not None]

        after = current()
        assert order(after,a)!=order(base,a) and order(after,b)!=order(base,b)
        assert order(after,c)==order(base,c)
        assert move(carol,base,a).json()['code']=='E_PLAN_EDIT_CONFLICT'
        assert alice.get(presence).json()['can_undo'] and not carol.get(presence).json()['can_undo']

        def undo(client, sol, action='undo'):
            return client.post(f'/api/solutions/{sol["id"]}/{action}',headers={'If-Match':str(sol['project_version'])})

        assert undo(carol,after).json()['code']=='E_NO_UNDO'
        restored = undo(alice,after).json()
        assert order(restored,a)==order(base,a) and order(restored,b)==order(after,b)
        redone = undo(alice,restored,'redo').json()
        assert order(redone,a)==order(after,a) and order(redone,b)==order(after,b)
        assert undo(bob,redone,'revert-to-solved').json()['code']=='E_PLAN_HISTORY'
        assert move(carol,redone,a,position=1).is_success
        assert undo(alice,current()).json()['code']=='E_PLAN_EDIT_CONFLICT'
        assert carol.delete(presence).is_success
        assert alice.get(presence).json()['accounts']==['alice','bob']
