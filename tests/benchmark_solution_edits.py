"""Isolated 150-visit PATCH benchmark; does not touch data/app.db."""
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app.main import create_app
from test_solution_moves import seed,patch


def run():
    with tempfile.TemporaryDirectory() as directory:
        with TestClient(create_app(f"sqlite:///{Path(directory).as_posix()}/benchmark.db")) as client:
            project=client.post('/api/projects',json={'name':'M3 benchmark','plan_date':'2026-11-18'}).json()
            s=seed(client,project,150)
            vid=s['drivers'][0]['steps'][1]['visit_id']
            times=[]
            for i in range(25):
                before=time.perf_counter()
                r=patch(client,s,[dict(visit_id=vid,driver_id=s['drivers'][i%6]['id'],position=1)])
                times.append((time.perf_counter()-before)*1000)
                assert r.status_code==200,r.text
                s=r.json()
            result={'visits':150,'drivers':6,'requests':25,'median_ms':round(statistics.median(times),3),
                    'p95_ms':round(sorted(times)[23],3),'max_ms':round(max(times),3)}
            batch=[dict(visit_id=t['visit_id'],driver_id=s['drivers'][0]['id'],position=9999)
                   for d in s['drivers'] for t in d['steps'] if t['visit_id'] is not None]
            before=time.perf_counter()
            response=patch(client,s,batch)
            result['batch_150_moves_ms']=round((time.perf_counter()-before)*1000,3)
            assert response.status_code==200,response.text
            print(json.dumps(result))
            assert max(times)<150,result
            assert result['batch_150_moves_ms']<150,result
            return result


if __name__=='__main__':run()
