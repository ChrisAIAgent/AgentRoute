"""Live HTTP acceptance, not a product CLI. Start python -m app first."""
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


def check(response):
    response.raise_for_status()
    return response.json()


def main():
    with httpx.Client(base_url="http://127.0.0.1:8080", timeout=30, trust_env=False) as client:
        assert client.get('/').status_code == 200
        assert check(client.get('/api/health'))['status']=='ok'
        name = f"11.17阶段1验收-{time.time_ns()}"
        project = check(client.post('/api/projects', json={'name':name,'plan_date':'2026-11-17'}))
        pid, blockers = project['id'], 0
        for kind, path, expected in [('drivers','Daily Data/司机Excel表/11.17/二车sample-drivers.xlsx',6),('visits','Daily Data/停点/11.17/11.17蒙特全部停点（23点）.xlsx',150)]:
            source=ROOT/path
            key=check(client.post(f'/api/projects/{pid}/imports/preview',data={'kind':kind},files={'file':(source.name,source.read_bytes())}))['import_id']
            for _ in range(300):
                report=check(client.get(f'/api/projects/{pid}/imports/{key}'))
                if report['state'] in ('ready','failed'): break
                time.sleep(.05)
            assert report['state']=='ready' and report['done']==expected,report
            blockers+=report['blockers']
            version=check(client.get(f'/api/projects/{pid}'))['version']
            check(client.post(f'/api/projects/{pid}/imports/commit',json={'import_id':key},headers={'If-Match':str(version)}))
        project=check(client.get(f'/api/projects/{pid}'))
        assert project['visit_count']==150 and project['driver_count']==6 and blockers==0
        pages=[check(client.get(f'/api/projects/{pid}/visits',params={'limit':50,'offset':offset})) for offset in (0,50,100)]
        assert all(p['total']==150 for p in pages) and len({v['id'] for p in pages for v in p['items']})==150
        print(f'HTTP 8080: OK\nproject_id={pid}\n150 visits / 6 drivers / 0 blockers\nPagination: 50 + 50 + 50; unique IDs: 150')


if __name__=='__main__':
    main()
