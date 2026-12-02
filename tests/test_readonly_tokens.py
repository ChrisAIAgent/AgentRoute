import json

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import create_app
from app.models import AuditShot, EngineReview, timestamp
from app.services.shots import MAX_SHOT, cleanup
from test_shadow_audit import make_project
from test_solution_moves import seed


def bearer(secret):
    return {'Authorization':f'Bearer {secret}'}


def test_dual_scope_is_same_source_without_writes(tmp_path, monkeypatch):
    monkeypatch.setenv('CHRISDISPATCH_READONLY_TOKENS',json.dumps({
        'first':{'name':'hermes-a','cities':['montreal']},
        'second':{'name':'hermes-b','cities':['montreal']},
        'restricted':{'name':'restricted','projects':[2]},
        'intersection':{'name':'intersection','cities':['montreal'],'projects':[2]},
        'single':{'name':'single','projects':[1]},
    }))
    app=create_app(f'sqlite:///{(tmp_path/"scope.db").as_posix()}')
    with TestClient(app) as c:
        mtl,trt=make_project(c),make_project(c,'toronto')
        s1,s2=seed(c,mtl),seed(c,trt)
        mid,tid=mtl['id'],trt['id']
        a,b=bearer('first'),bearer('second')
        prefix=f'/api/projects/{mid}'
        c.post(prefix+'/shadow-observations',json={'kind':'trip_open'}).raise_for_status()
        url=prefix+'/plan-edits?include=delta'
        one=c.get(url,headers=a).raise_for_status()
        two=c.get(url,headers=b).raise_for_status()
        assert one.json()==two.json() and one.headers['Cache-Control']=='no-store'
        assert c.head(url,headers=b).status_code==200
        assert c.options(url,headers=b).status_code==204
        for token in (a,b):
            for path in (f'/api/projects/{tid}', f'/api/solutions/{s2["id"]}',
                         f'/api/projects/{tid}/plan-edits',f'/api/projects/{tid}/shots',
                         prefix+f'/export/loading-sheet?project_ids={mid},{tid}'):
                r=c.get(path,headers=token)
                assert (r.status_code,r.json()['code'])==(403,'E_READONLY_SCOPE')
            for method in ('POST','PATCH','PUT','DELETE'):
                assert c.request(method,prefix+'/shadow-observations',headers=token).status_code==403
                assert c.request(method,prefix,headers=token).status_code==403
            assert c.get('/api/projects',headers=token).json()['total']==1
            data=c.get('/api/dashboard-data',headers=token).raise_for_status().json()
            assert {x['id'] for x in data['projects']}=={mid}
            assert not [x for x in data['rows'] if x['project_id']!=mid]
            response=c.get(prefix+'/export/solution',headers=token).raise_for_status()
            assert 'X-Dispatch-Engine-Review' not in response.headers
            assert c.get(f'/api/solutions/{s1["id"]}/road-routes',headers=token).is_success
        assert c.get('/api/projects',headers=bearer('restricted')).json()['items'][0]['id']==tid
        assert c.get('/api/projects',headers=bearer('intersection')).json()['total']==0
        assert c.get(f'/api/projects/{tid}',headers=bearer('intersection')).status_code==403
        assert c.get(url,headers=bearer('unknown')).status_code==403
        with c.app.state.sessions() as db:
            assert db.scalar(select(func.count()).select_from(EngineReview))==0
        exported=c.get(prefix+'/export/solution').raise_for_status()
        assert exported.headers['X-Dispatch-Engine-Review']
        with c.app.state.sessions() as db:
            assert db.scalar(select(func.count()).select_from(EngineReview))==1
        other_mtl=make_project(c)
        candidates=prefix+'/export/loading-sheet/projects'
        assert {p['id'] for p in c.get(candidates,headers=a).raise_for_status().json()['items']}=={mid,other_mtl['id']}
        assert [p['id'] for p in c.get(candidates,headers=bearer('single')).raise_for_status().json()['items']]==[mid]


def test_shot_scope_media_size_timeline_and_cleanup(tmp_path,monkeypatch):
    monkeypatch.setenv('CHRISDISPATCH_READONLY_TOKENS','{"alpha":{"name":"a","cities":["montreal"]}}')
    app=create_app(f'sqlite:///{(tmp_path/"shot.db").as_posix()}')
    with TestClient(app) as c:
        p=make_project(c); pid=p['id']; url=f'/api/projects/{pid}'
        observed=c.post(url+'/shadow-observations',json={'kind':'trip_open'}).raise_for_status().json()['id']
        png=b'\x89PNG\r\n\x1a\nfixture'
        upload=lambda body,**kwargs:c.post(url+'/shots',data={'plan_edit_id':str(observed)},
                                           files={'file':('view.png',body,'image/png')},**kwargs)
        assert upload(b'not PNG').status_code==422
        assert upload(png+b'0'*MAX_SHOT).status_code==413
        assert upload(png,headers=bearer('alpha')).status_code==403
        shot=upload(png).raise_for_status().json()
        raw=c.get(f'{url}/shots/{shot["id"]}?raw=true',headers=bearer('alpha')).raise_for_status()
        assert raw.content==png and raw.headers['Content-Type']=='image/png'
        assert c.get(url+'/timeline',headers=bearer('alpha')).json()['items'][0]['shots']==[shot]
        folder=tmp_path/'shots'
        with app.state.sessions() as db:
            db.get(AuditShot,shot['id']).created_at='2020-01-01T00:00:00+00:00'
            cleanup(db,folder)
        assert c.get(url+'/shots',headers=bearer('alpha')).json()['items']==[]
        assert not list(folder.glob('*.png'))
