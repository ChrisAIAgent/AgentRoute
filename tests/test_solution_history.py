from sqlalchemy import select
from app.models import Solution
from test_solution_moves import seed, patch, navigation


def test_undo_redo_all_and_branch(client,project):
    first=seed(client,project); s=first
    vid=s['drivers'][0]['steps'][1]['visit_id']; did=s['drivers'][1]['id']
    for number in (2,3,4):
        s=patch(client,s,[dict(visit_id=vid,driver_id=did,position=number)]).json()
        assert s['version_no']==number
    v4=s
    v3=navigation(client,s,'undo').json()
    assert v3['version_no']==3 and v3['can_redo']
    s=navigation(client,v3,'redo').json()
    assert s['id']==v4['id']
    reverted=navigation(client,s,'revert-to-solved').json()
    assert reverted['id']==first['id'] and not reverted['can_undo'] and not reverted['can_revert']
    branch=patch(client,reverted,[dict(visit_id=vid,driver_id=None)]).json()
    assert branch['version_no']==2 and not branch['can_redo']
    history=client.get(f"/api/projects/{project['id']}/solutions").json()['items']
    assert [s['version_no'] for s in history]==[2,1]
    assert navigation(client,branch,'redo').json()['code']=='E_NO_REDO'


def test_prune_preserves_initial_solved(client,project):
    s=seed(client,project); initial=s['id']; vid=s['drivers'][0]['steps'][1]['visit_id']
    for _ in range(24):
        s=patch(client,s,[dict(visit_id=vid,driver_id=None)]).json()
    history=client.get(f"/api/projects/{project['id']}/solutions").json()['items']
    assert len(history)==21
    assert sum(r['status']=='edited' for r in history)==20
    assert any(r['id']==initial for r in history)
    assert navigation(client,s,'revert-to-solved').json()['id']==initial


def test_no_undo_or_solved(client,project):
    s=seed(client,project)
    assert navigation(client,s,'undo').json()['code']=='E_NO_UNDO'
    with client.app.state.sessions() as db:
        db.get(Solution,s['id']).status='edited'; db.commit()
    assert navigation(client,s,'revert-to-solved').json()['code']=='E_NO_REVERT'
