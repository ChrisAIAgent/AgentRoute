"""Isolated empty-directory acceptance; all workflow actions use the real CLI."""
import csv
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


def run():
    began=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='dispatch-e2e-') as directory:
        work=Path(directory)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        env={**os.environ,'PYTHONPATH':os.pathsep.join([str(ROOT),*sys.path]),'PYTHONUTF8':'1',
             'CHRISDISPATCH_DATABASE_URL':f"sqlite:///{(work/'app.db').as_posix()}",
             'DISPATCH_BASE_URL':f'http://127.0.0.1:{port}'}
        def cli(*args):
            remaining=175-(time.monotonic()-began)
            if remaining<=0:raise AssertionError('CLI workflow exceeded three minutes')
            result=subprocess.run([sys.executable,str(ROOT/'dispatch.py'),*map(str,args),'--json'],
                                  cwd=work,env=env,capture_output=True,text=True,encoding='utf-8',timeout=remaining)
            assert result.returncode==0,(args,result.returncode,result.stdout,result.stderr)
            assert len(result.stdout.splitlines())==1,result.stdout
            return json.loads(result.stdout)
        with (work/'server.log').open('w',encoding='utf-8') as log:
            server=subprocess.Popen([getattr(sys,'_base_executable',sys.executable),'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)],
                                    cwd=work,env=env,stdout=log,stderr=log)
            try:
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    try:
                        with socket.create_connection(('127.0.0.1',port),timeout=.1):break
                    except OSError:
                        if server.poll() is not None:raise AssertionError((work/'server.log').read_text())
                        time.sleep(.1)
                assert cli('health')['status']=='ok'
                project=cli('project','create','--name','CLI E2E','--date','2026-11-17')
                pid=project['id']
                for kind,count in [('drivers',6),('visits',150)]:
                    path=work/f'{kind}.csv'
                    with path.open('w',newline='',encoding='utf-8') as stream:
                        writer=csv.writer(stream)
                        if kind=='drivers':
                            writer.writerow(['Driver Name','Start Address','Shift Start','Shift End','Capacity'])
                            writer.writerows([[f'D{i}','depot','11:30','23:59',100] for i in range(count)])
                        else:
                            writer.writerow(['Name','Address','lat','lng','Duration','Load','FromG','ToG'])
                            writer.writerows([[f'V{i}','address',45.401+(i%15)*.0005,-73.518-(i//15)*.0003,2,1,'11:30','23:00'] for i in range(count)])
                    result=cli('import','--project',pid,'--kind',kind,'--file',path,'--commit')
                    assert result['imported']==count and result['blockers']==0
                job=cli('solve','--project',pid,'--time-limit',15,'--wait')
                solution=cli('solution','get',job['solution_id'])
                assert len(solution['drivers'])==6
                assert sum(d['number_of_stops'] for d in solution['drivers'])+len(solution['unserved'])==150
                assert cli('solution','list','--project',pid)['total']==1
                cli('solution','activate',job['solution_id'])
                assert cli('project','get',pid)['current_solution']==job['solution_id']
                elapsed=round(time.monotonic()-began,3)
                assert elapsed<=180
                print(json.dumps({'status':'passed','elapsed_s':elapsed,'visits':150,'drivers':6,'solution_id':job['solution_id']}))
            finally:
                server.terminate()
                try:server.wait(timeout=5)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=2)
    return 0


if __name__=='__main__':
    sys.exit(run())
