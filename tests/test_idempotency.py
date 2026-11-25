from conftest import preview,xlsx
from test_jobs import load_small,wait_job
from app.services.idempotency import canonical


def test_solve_replay(client,project,small_snapshot):
    load_small(client,project,small_snapshot)
    url=f"/api/projects/{project['id']}/solve"
    headers={'Idempotency-Key':'same'}
    first=client.post(url,json={'options':{'time_limit_s':1}},headers=headers)
    again=client.post(url,json={'options':{'time_limit_s':1}},headers=headers)
    assert first.status_code==again.status_code==202
    assert first.json()==again.json()
    assert again.headers['Idempotent-Replay']=='true'
    result=wait_job(client,first.json()['job_id'])
    assert result.json()['state']=='succeeded'
    mismatch=client.post(url,json={},headers=headers)
    assert mismatch.status_code==409 and mismatch.json()['code']=='E_IDEMPOTENCY_MISMATCH'


def test_import_replay_and_scope(client,project):
    report=preview(client,project,'v.xlsx',xlsx([['Name','Address','lat','lng','Duration'],['one','a',45.4,-73.5,10]]))
    url=f"/api/projects/{project['id']}/imports/commit"
    headers={'If-Match':'0','Idempotency-Key':'same'}
    body={'import_id':report['import_id']}
    a=client.post(url,json=body,headers=headers)
    b=client.post(url,json=body,headers=headers)
    assert a.status_code==b.status_code==200 and a.json()==b.json()
    assert b.headers['Idempotent-Replay']=='true'
    assert client.get(f"/api/projects/{project['id']}/visits").json()['total']==1
    other=client.post('/api/projects',json={'name':'other','plan_date':'2026-11-17'}).json()
    r=client.post(f"/api/projects/{other['id']}/solve",json={},headers=headers)
    assert r.status_code==202


def test_canonical_order_and_restart_replay(client,project):
    assert canonical({'b':2,'a':1})==canonical({'a':1,'b':2})
    store=client.app.state.idempotency
    a=store.execute('k','scope',{'a':1},201,lambda:{'id':9})
    from app.services.idempotency import IdempotencyStore
    restarted=IdempotencyStore(client.app.state.sessions)
    b=restarted.execute('k','scope',{'a':1},201,lambda:1/0)
    assert a.status_code==b.status_code==201 and b.headers['Idempotent-Replay']=='true'


def test_error_replay_and_expiry(client):
    from app.errors import AppError
    from app.models import IdempotencyKey
    from sqlalchemy import select
    store=client.app.state.idempotency
    def fail():
        raise AppError(422,'E_VALIDATION','invalid',{'field':'test'})
    first=store.execute('bad','scope',{},200,fail)
    replay=store.execute('bad','scope',{},200,lambda:1/0)
    assert replay.status_code==first.status_code==422
    with client.app.state.sessions() as db:
        row=db.scalar(select(IdempotencyKey))
        row.expires_at='2000-01-01T00:00:00+00:00'
        db.commit()
    from app.services.idempotency import IdempotencyStore
    renewed=IdempotencyStore(client.app.state.sessions)
    assert renewed.execute('bad','scope',{},201,lambda:{'new':True}).status_code==201


def test_concurrent_replay_only_executes_once(client):
    import time
    from concurrent.futures import ThreadPoolExecutor
    count=[]
    def operation():
        count.append(1)
        time.sleep(.03)
        return {'id':1}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:client.app.state.idempotency.execute('race','scope',{},202,operation),range(2)))
    assert len(count)==1
    assert [r.status_code for r in responses]==[202,202]


def test_response_is_atomic_with_business_write(client):
    import pytest
    from app.services.idempotency import persist_response
    store=client.app.state.idempotency
    def interrupted_after_commit():
        with client.app.state.sessions() as db:
            persist_response(db,{'id':7})
            db.commit()
        raise RuntimeError('connection lost after durable commit')
    with pytest.raises(RuntimeError):
        store.execute('crash','atomic',{},201,interrupted_after_commit)
    replay=store.execute('crash','atomic',{},201,lambda:1/0)
    assert replay.status_code==201 and replay.headers['Idempotent-Replay']=='true'
    import json
    assert json.loads(replay.body)=={'id':7}


def test_failed_import_version_can_be_replayed(client,project):
    report=preview(client,project,'v.csv',b'Name,Address,Duration\r\na,address,10\r\n')
    url=f"/api/projects/{project['id']}/imports/commit"
    body={'import_id':report['import_id']}
    headers={'If-Match':'99','Idempotency-Key':'bad-version'}
    first=client.post(url,json=body,headers=headers)
    replay=client.post(url,json=body,headers=headers)
    assert first.status_code==replay.status_code==409
    assert replay.headers['Idempotent-Replay']=='true'
    assert replay.json()==first.json()
    assert client.post(url,json=body,headers={'If-Match':'0','Idempotency-Key':'fixed-version'}).status_code==200
