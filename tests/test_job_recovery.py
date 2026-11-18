import json
from sqlalchemy import select,inspect
from app.models import Job
from app.services.jobs import JobStore


def test_restart_marks_stale_and_job_constraints(client,project):
    with client.app.state.sessions() as db:
        db.add(Job(id='interrupted',project_id=project['id'],kind='solve',state='running',phase='starting',done=0,total=5,input_version=0))
        db.commit()
    recovered=JobStore(client.app.state.sessions)
    try:
        job=recovered.get('interrupted')
        assert job['state']=='failed' and job['stale'] is True
        assert job['error']['code']=='E_JOB_INTERRUPTED'
        assert not hasattr(recovered,'jobs') and not hasattr(recovered,'active')
        inspector=inspect(client.app.state.engine)
        fks=inspector.get_foreign_keys('job')
        assert {f['constrained_columns'][0]:f['options']['ondelete'] for f in fks}=={'project_id':'CASCADE','result_solution_id':'SET NULL'}
        assert any(i['unique'] for i in inspector.get_indexes('job'))
    finally:recovered.close()


def test_real_server_kill_and_restart(tmp_path):
    import os,socket,subprocess,sys,time
    import httpx
    from conftest import ROOT
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env={**os.environ,'PYTHONPATH':os.pathsep.join([str(ROOT),*sys.path]),
         'CHRISDISPATCH_DATABASE_URL':f"sqlite:///{(tmp_path/'restart.db').as_posix()}"}
    command=[getattr(sys,'_base_executable',sys.executable),'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)]
    def start():
        proc=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            try:
                if httpx.get(f'http://127.0.0.1:{port}/api/health',trust_env=False,timeout=.2).status_code==200:return proc
            except httpx.TransportError:pass
            if proc.poll() is not None:raise AssertionError('server exited')
            time.sleep(.05)
        proc.kill();proc.wait();raise AssertionError('startup timed out')
    server=start()
    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=5) as http:
            pid=http.post('/api/projects',json={'name':'restart','plan_date':'2026-11-17'}).json()['id']
            key=http.post(f'/api/projects/{pid}/solve',json={}).json()['job_id']
            assert http.get(f'/api/jobs/{key}').json()['state']=='running'
            server.kill();server.wait(timeout=2)
            server=start()
            response=http.get(f'/api/jobs/{key}')
            assert response.json()['state']=='failed'
            assert response.json()['stale'] is True
            assert response.json()['code']=='E_JOB_INTERRUPTED'
    finally:
        server.kill();server.wait(timeout=2)


def test_solution_and_success_state_share_transaction(client,project,small_snapshot,monkeypatch):
    from test_jobs import load_small,wait_job
    from app.models import Solution
    from app.services.solutions import save_plan
    from app.errors import AppError
    from sqlalchemy import func
    load_small(client,project,small_snapshot)
    draft_id=client.get(f"/api/projects/{project['id']}").json()['current_solution']
    def fail_finalization(db,snapshot,options,plan,**kwargs):
        save_plan(db,snapshot,options,plan,**kwargs)
        raise AppError(409,'E_TEST_FINALIZATION','simulated interruption')
    monkeypatch.setattr('app.services.jobs.save_plan',fail_finalization)
    key=client.post(f"/api/projects/{project['id']}/solve",json={'options':{'time_limit_s':1}}).json()['job_id']
    assert wait_job(client,key).json()['state']=='failed'
    with client.app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Solution).where(Solution.id!=draft_id))==0
