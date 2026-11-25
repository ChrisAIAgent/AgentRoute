import threading
import time

from sqlalchemy import select,func

from app.models import Solution,Step
from app.services.solver import solve
from conftest import preview,commit,xlsx


def load_small(client,project,snapshot):
    drivers=xlsx([['Driver Name','Start Address','Shift Start','Shift End','Capacity']]+[
        [d['name'],'depot','11:30','17:00',d['capacity']] for d in snapshot['drivers']])
    visits=xlsx([['Name','Address','lat','lng','Duration','Load','FromG','ToG']]+[
        [v['name'],'address',v['lat'],v['lng'],v['duration_min'],v['load'],'11:30','16:30'] for v in snapshot['visits']])
    for version,kind,content in [(0,'drivers',drivers),(1,'visits',visits)]:
        report=preview(client,project,'small.xlsx',content,kind)
        assert commit(client,project,report,version).status_code==200


def wait_job(client,key):
    for _ in range(500):
        response=client.get(f'/api/jobs/{key}')
        if response.json()['state']!='running':return response
        time.sleep(.01)
    raise AssertionError('small solve timed out')


def test_concurrent_and_input_changed_without_rows(client,project,small_snapshot):
    load_small(client,project,small_snapshot)
    draft_id=client.get(f"/api/projects/{project['id']}").json()['current_solution']
    entered,release=threading.Event(),threading.Event()
    def delayed(snapshot,options,progress):
        entered.set()
        assert release.wait(5)
        return solve(snapshot,options,progress)
    client.app.state.jobs.solve_function=delayed
    path=f"/api/projects/{project['id']}/solve"
    first=client.post(path,json={'options':{'time_limit_s':1}})
    assert first.status_code==202 and entered.wait(2)
    try:
        second=client.post(path,json={})
        assert second.status_code==409 and second.json()['code']=='E_SOLVE_IN_PROGRESS'
        assert second.json()['detail']['job_id']==first.json()['job_id']
        assert client.patch(f"/api/projects/{project['id']}",json={'name':'input changed'},headers={'If-Match':'2'}).status_code==200
    finally:release.set()
    result=wait_job(client,first.json()['job_id'])
    assert result.status_code==409 and result.json()['code']=='E_INPUT_CHANGED'
    with client.app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Solution).where(Solution.id!=draft_id))==0
        assert db.scalar(select(func.count()).select_from(Step).where(Step.solution_id!=draft_id))==0


def test_async_persist_activate_and_solution_isolation(client,project,small_snapshot):
    load_small(client,project,small_snapshot)
    path=f"/api/projects/{project['id']}/solve"
    ids=[]
    for _ in range(2):
        started=client.post(path,json={'options':{'time_limit_s':1}})
        job=wait_job(client,started.json()['job_id'])
        assert job.status_code==200,job.text
        ids.append(job.json()['result']['solution_id'])
    first=client.get(f'/api/solutions/{ids[0]}').json()
    second=client.get(f'/api/solutions/{ids[1]}').json()
    assert first['fingerprint']==second['fingerprint']
    assert first['unserved']==[]
    detail=client.get(f"/api/projects/{project['id']}").json()
    assert detail['current_solution']==ids[1] and detail['status']=='solved'
    assert client.post(f'/api/solutions/{ids[0]}/activate').status_code==428
    activated=client.post(f'/api/solutions/{ids[0]}/activate',headers={'If-Match':str(detail['version'])})
    assert activated.status_code==200
    assert client.get(f"/api/projects/{project['id']}").json()['current_solution']==ids[0]
    history=client.get(f"/api/projects/{project['id']}/solutions").json()['items']
    assert len([item for item in history if item['status']=='solved'])==2
    assert [item['version_no'] for item in history if item['status']=='draft']==[1]
    with client.app.state.sessions() as db:
        earlier=db.get(Solution,ids[0])
        assert earlier.unserved=='[]' and earlier.fingerprint==first['fingerprint']
        assert all(isinstance(s.arrival_min,int) for s in db.scalars(select(Step)))
    current=client.get(f"/api/projects/{project['id']}").json()
    visit=client.get(f"/api/projects/{project['id']}/visits").json()['items'][0]
    assert client.patch(f"/api/visits/{visit['id']}",json={'load':100},headers={'If-Match':str(current['version'])}).status_code==200
    third=client.post(path,json={'options':{'time_limit_s':1}})
    third_job=wait_job(client,third.json()['job_id'])
    third_plan=client.get(f"/api/solutions/{third_job.json()['result']['solution_id']}").json()
    assert third_plan['unserved'][0]['reason']=='capacity'
    assert client.get(f'/api/solutions/{ids[0]}').json()['unserved']==[]
    assert client.get(f'/api/solutions/{ids[1]}').status_code==404
    assert third_job.json()['result']['solution_id'] not in ids


def test_async_hard_infeasible_is_422(client,project,small_snapshot):
    load_small(client,project,small_snapshot)
    row=client.get(f"/api/projects/{project['id']}/visits").json()['items'][0]
    assert client.patch(f"/api/visits/{row['id']}",json={'tw_start':0,'tw_end':600},headers={'If-Match':'2'}).status_code==200
    started=client.post(f"/api/projects/{project['id']}/solve",json={'options':{'tw_mode':'hard','allow_unserved':False,'time_limit_s':1}})
    failed=wait_job(client,started.json()['job_id'])
    assert failed.status_code==422 and failed.json()['code']=='E_INFEASIBLE'
    assert failed.json()['detail']['constraints']
