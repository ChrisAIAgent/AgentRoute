"""Separate live 150-stop acceptance; not collected by pytest."""
import hashlib
import json
import time
import sys
from pathlib import Path

import httpx

ROOT=Path(__file__).resolve().parent.parent


def check(response):
    response.raise_for_status()
    return response.json()


def main():
    with httpx.Client(base_url='http://127.0.0.1:8080',trust_env=False,timeout=40) as client:
        health=check(client.get('/api/health'))
        assert health['solver_version']=='9.15.6755'
        project=check(client.post('/api/projects',json={'name':f'11.17阶段2验收-{time.time_ns()}','plan_date':'2026-11-17'}))
        pid=project['id']
        for kind,path,count in [('drivers','Daily Data/司机Excel表/11.17/二车sample-drivers.xlsx',6),('visits','Daily Data/停点/11.17/11.17蒙特全部停点（23点）.xlsx',150)]:
            source=ROOT/path
            key=check(client.post(f'/api/projects/{pid}/imports/preview',data={'kind':kind},files={'file':(source.name,source.read_bytes())}))['import_id']
            for _ in range(300):
                report=check(client.get(f'/api/projects/{pid}/imports/{key}'))
                if report['state'] in ('ready','failed'):break
                time.sleep(.02)
            assert report['state']=='ready' and report['done']==count and report['blockers']==0,report
            version=check(client.get(f'/api/projects/{pid}'))['version']
            check(client.post(f'/api/projects/{pid}/imports/commit',json={'import_id':key},headers={'If-Match':str(version)}))
        results=[]
        for repeat in range(2):
            began=time.monotonic()
            started=check(client.post(f'/api/projects/{pid}/solve',json={'options':{'seed':0}}))
            for _ in range(400):
                job=check(client.get(f"/api/jobs/{started['job_id']}"))
                if job['state']!='running':break
                time.sleep(.1)
            wall=time.monotonic()-began
            assert job['state']=='succeeded',job
            plan=check(client.get(f"/api/solutions/{job['result']['solution_id']}"))
            assert wall<30,(wall,plan['metrics'])
            assert len(plan['drivers'])==6
            assert sum(d['number_of_stops'] for d in plan['drivers'])+len(plan['unserved'])==150
            canonical=[]
            for d in sorted(plan['drivers'],key=lambda d:d['id']):
                assert not d['capacity'] or d['total_load']<=d['capacity']
                assert d['steps'][0]['arrival_min']>=d['shift_start']
                assert d['steps'][-1]['arrival_min']<=d['shift_end']+(1440 if d['shift_end']<d['shift_start'] else 0)
                for s in sorted(d['steps'],key=lambda s:s['seq']):
                    canonical.append(f"{d['id']}:{s['seq']}:{s['visit_id'] or 0}:{s['arrival_min']}")
                    assert isinstance(s['arrival_min'],int)
            assert plan['fingerprint']==hashlib.sha256('|'.join(canonical).encode()).hexdigest()
            assert all(u['reason'] in ('capacity','time_window','shift','distance','no_route') for u in plan['unserved'])
            results.append({'wall_s':round(wall,3),'solution_id':plan['id'],'metrics':plan['metrics'],'fingerprint':plan['fingerprint']})
        assert results[0]['fingerprint']==results[1]['fingerprint'],results
        output={'project_id':pid,'visits':150,'drivers':6,'replay_identical':True,'runs':results}
        (ROOT/'data/acceptance').mkdir(parents=True,exist_ok=True)
        (ROOT/'data/acceptance/stage2-http.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(output,ensure_ascii=True,indent=2))


def verify_empty_rows():
    with httpx.Client(base_url='http://127.0.0.1:8080',trust_env=False,timeout=10) as client:
        project=check(client.post('/api/projects',json={'name':f'阶段2空车行验收-{time.time_ns()}','plan_date':'2026-11-17'}))
        pid=project['id']
        source=ROOT/'Daily Data/司机Excel表/11.17/二车sample-drivers.xlsx'
        for kind,name,content in [('drivers',source.name,source.read_bytes()),
                                  ('visits','invalid-coordinate.csv',b'Name,Address,lat,lng,Duration,Load\r\ncoordinate-check,depot,0,-73.5,10,1\r\n')]:
            key=check(client.post(f'/api/projects/{pid}/imports/preview',data={'kind':kind},files={'file':(name,content)}))['import_id']
            for _ in range(300):
                report=check(client.get(f'/api/projects/{pid}/imports/{key}'))
                if report['state']=='ready':break
                time.sleep(.02)
            assert report['blockers']==0
            version=check(client.get(f'/api/projects/{pid}'))['version']
            check(client.post(f'/api/projects/{pid}/imports/commit',json={'import_id':key},headers={'If-Match':str(version)}))
        job_id=check(client.post(f'/api/projects/{pid}/solve',json={'options':{'time_limit_s':1}}))['job_id']
        for _ in range(300):
            job=check(client.get(f'/api/jobs/{job_id}'))
            if job['state']=='succeeded':break
            time.sleep(.02)
        solution=check(client.get(f"/api/solutions/{job['result']['solution_id']}"))
        assert len(solution['drivers'])==6 and all(d['number_of_stops']==0 and len(d['steps'])==2 for d in solution['drivers'])
        print(json.dumps({'project_id':pid,'project_name':project['name'],'solution_id':solution['id'],'empty_rows':6}))


if __name__=='__main__':
    verify_empty_rows() if '--empty' in sys.argv else main()
