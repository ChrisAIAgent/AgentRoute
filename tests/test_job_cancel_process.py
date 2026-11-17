import subprocess
import sys
import time
from sqlalchemy import select,func
from app.models import Solution
from test_jobs import load_small


def test_cancel_reaps_real_process_without_solution(client,project,small_snapshot,monkeypatch,tmp_path):
    load_small(client,project,small_snapshot)
    pidfile=tmp_path/"worker.pid"
    original=subprocess.Popen
    children=[]
    def slow_worker(args,**kwargs):
        proc=original([getattr(sys,'_base_executable',sys.executable),'-u','-c',f"import os,sys,time;from pathlib import Path;Path({str(pidfile)!r}).write_text(str(os.getpid()));sys.stdin.readline();time.sleep(60)"],**kwargs)
        children.append(proc)
        return proc
    monkeypatch.setattr('app.services.jobs.subprocess.Popen',slow_worker)
    started=client.post(f"/api/projects/{project['id']}/solve",json={}).json()
    deadline=time.monotonic()+3
    while not children and time.monotonic()<deadline:time.sleep(.01)
    assert children
    proc=children[0]
    while not pidfile.exists() and time.monotonic()<deadline:time.sleep(.01)
    assert int(pidfile.read_text())==proc.pid
    assert proc.poll() is None
    with client.app.state.sessions() as db:
        before=db.scalar(select(func.count()).select_from(Solution))
    began=time.monotonic()
    response=client.delete(f"/api/jobs/{started['job_id']}")
    assert response.status_code==200 and response.json()['state']=='cancelled'
    assert proc.poll() is not None
    assert proc.wait(timeout=.1)==proc.returncode
    assert time.monotonic()-began<3
    time.sleep(.05)
    with client.app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Solution))==before
    assert client.delete(f"/api/jobs/{started['job_id']}").json()['state']=='cancelled'
