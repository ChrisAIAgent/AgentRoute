import json

from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from app.db import make_engine
from app.main import create_app
from app.models import PlanEdit
from test_migration_0023 import upgrade
from test_solution_moves import seed, patch, navigation
from conftest import preview, commit


def test_migration_single_journal_preserves_legacy_event(tmp_path):
    engine = make_engine(f'sqlite:///{(tmp_path / "legacy.db").as_posix()}')
    upgrade(engine,'0023')
    with engine.begin() as db:
        db.execute(text("""INSERT INTO project
            (id,name,plan_date,timezone,distance_unit,export_prefix,options,settings,version,created_at,updated_at)
            VALUES (1,'legacy','2026-11-24','America/Toronto','km','Routific','{}','{}',1,'t','t')"""))
        db.execute(text("""INSERT INTO plan_edit(id,project_id,version,account,before_solution,after_solution,resources)
            VALUES (7,1,1,'dispatch',1,2,'[]')"""))
    upgrade(engine,'head')
    with engine.begin() as db:
        row = db.execute(text('SELECT created_at,state,kind,journal FROM plan_edit WHERE id=7')).one()
        assert row.created_at and (row.state,row.kind,row.journal)==('noop','move',1)
        db.execute(text("INSERT INTO plan_edit (project_id,version,account,resources,state) VALUES (1,1,'dispatch','[]','noop')"))
        assert db.scalar(text('SELECT max(id) FROM plan_edit')) == 8
        tables = set(inspect(db).get_table_names())
        assert 'audit_shot' in tables and not tables.intersection({'shadow_event','shadow_lesson'})


def make_project(client, city='montreal'):
    return client.post('/api/projects',json={'name':city,'city_code':city,'plan_date':'2026-11-24',
                       'depot_lat':45.40021,'depot_lng':-73.51757}).raise_for_status().json()


def call(client, pid, method, path, payload=None):
    version=client.get(f'/api/projects/{pid}').raise_for_status().json()['version']
    return client.request(method,path,json=payload,headers={'If-Match':str(version)}).raise_for_status()


def audit_feed(client, pid, query='include=delta'):
    return client.get(f'/api/projects/{pid}/plan-edits?{query}').raise_for_status().json()


def test_observation_and_solution_actions_keep_complete_evidence(client):
    project=make_project(client)
    pid=project['id']; sol=seed(client,project)
    did=sol['drivers'][0]['id']; other=sol['drivers'][1]['id']; vid=sol['drivers'][0]['steps'][1]['visit_id']
    observation=f'/api/projects/{pid}/shadow-observations'
    first=client.post(observation,json={'kind':'selection_preview','solution_id':sol['id'],'version':sol['project_version'],
                       'polygon':[{'lat':45.4,'lng':-73.52},{'lat':45.41,'lng':-73.52},{'lat':45.4,'lng':-73.51}],
                       'selected_ids':[vid]}).raise_for_status().json()['id']
    moved=patch(client,sol,[{'visit_id':vid,'driver_id':other,'position':1}]).raise_for_status().json()
    client.post(observation,json={'kind':'selection_clear','solution_id':sol['id'],
                                  'version':sol['project_version']}).raise_for_status()
    restored=navigation(client,moved,'undo').raise_for_status().json()
    redone=navigation(client,restored,'redo').raise_for_status().json()
    fixed=patch(client,redone,[{'visit_id':vid,'driver_id':other,'position':1}]).raise_for_status().json()
    opt=patch(client,fixed,[{'visit_id':vid,'driver_id':None}],optimize=True).raise_for_status().json()
    assigned=call(client,pid,'POST',f'/api/solutions/{opt["id"]}/assign-and-optimize',
                  {'driver_ids':[did],'visit_ids':[vid]}).json()
    ordered=call(client,pid,'POST',f'/api/solutions/{assigned["id"]}/optimize-routes',{'driver_ids':[did]}).json()
    swapped=call(client,pid,'POST',f'/api/solutions/{ordered["id"]}/swap-route',{'driver_a':did,'driver_b':other}).json()
    forced=call(client,pid,'POST',f'/api/solutions/{swapped["id"]}/force-schedule-all').json()
    navigation(client,forced,'revert-to-solved').raise_for_status()
    rows=audit_feed(client,pid)['items']
    assert [e['kind'] for e in rows]==['selection_preview','move','selection_clear','undo','redo','move',
        'move_optimize','assign_optimize','optimize','swap','force_schedule','revert']
    assert rows[0]['delta']['map']['selected_ids']==[vid]
    assert rows[2]['delta']['after']['solution']['id']==moved['id']
    assert rows[5]['delta']['sequence_changed'] is False and rows[5]['state']=='noop'
    after=rows[1]['delta']['after']
    assert after['metrics'] and isinstance(after['warnings'],list)
    assert after['drivers'][0]['shift_start'] and 'breaks' in after['drivers'][0]
    assert after['drivers'][1]['steps'][1]['visit']['tw_end'] is not None
    short=audit_feed(client,pid,f'after_id={first}&through_id={rows[2]["id"]}&limit=1')
    assert short['has_more'] and short['next_after_id']==rows[1]['id']
    assert short['items'][0]['has_delta'] and 'delta' not in short['items'][0]
    timeline=client.get(f'/api/projects/{pid}/timeline?limit=1').raise_for_status().json()
    assert timeline['has_more'] and timeline['items'][0]['source']=='plan_edit'
    tail=client.get(f'/api/projects/{pid}/timeline',params={'after':timeline['next_after']}).raise_for_status().json()
    assert [e['id'] for e in tail['items']]==[e['id'] for e in rows[1:]]


def test_input_operations_record_actual_old_new_values(client):
    p=make_project(client); pid=p['id']
    call(client,pid,'PATCH',f'/api/projects/{pid}',{'name':'updated'})
    call(client,pid,'PATCH',f'/api/projects/{pid}/settings',{'export_prefix':'Audit'})
    add=call(client,pid,'POST',f'/api/projects/{pid}/drivers',
             {'name':'Ugo','shift_start':660,'shift_end':1260,'capacity':80}).json()
    did=add['item']['id']
    call(client,pid,'PATCH',f'/api/drivers/{did}',{'shift_end':1200})
    call(client,pid,'POST',f'/api/projects/{pid}/drivers/lock',{'driver_ids':[did],'locked':True})
    call(client,pid,'PATCH',f'/api/drivers/{did}/dispatch',{'status':'DISPATCHED'})
    call(client,pid,'PATCH',f'/api/drivers/{did}/dispatch',{'status':'WAITING_FOR_DISPATCH'})
    parsed=preview(client,p,'stops.csv',b'Name,Address,Duration,Load,lat,lng\r\nabc,Example,10,5,45.4,-73.51\r\n')
    version=client.get(f'/api/projects/{pid}').json()['version']
    commit(client,p,parsed,version).raise_for_status()
    vid=client.get(f'/api/projects/{pid}/visits').json()['items'][0]['id']
    call(client,pid,'PATCH',f'/api/visits/{vid}',{'load':7})
    call(client,pid,'DELETE',f'/api/visits/{vid}')
    call(client,pid,'DELETE',f'/api/drivers/{did}')
    rows=audit_feed(client,pid)['items']
    kinds=[e['kind'] for e in rows]
    assert kinds==['project_edit','settings_edit','driver_add','driver_edit','driver_lock','dispatch','dispatch',
                   'import_commit','visit_edit','visit_delete','driver_delete']
    assert rows[0]['before_solution'] is None
    assert rows[3]['delta']['changes']['shift_end']==[1260,1200]
    assert rows[-3]['delta']['changes']['load']==[5,7]
    assert rows[-2]['delta']['visits'][0]['load']==7
    assert rows[-1]['delta']['driver']['name']=='Ugo'
    assert rows[-3]['orphaned_at'] and rows[-3]['delta']['before']['visits'][0]['load']==5


def test_active_review_window_survives_regular_prune(client):
    p=make_project(client); s=seed(client,p); pid=p['id']
    vid=s['drivers'][0]['steps'][1]['visit_id']
    s=patch(client,s,[{'visit_id':vid,'driver_id':None}]).raise_for_status().json()
    first=s['id']
    for _ in range(23):
        s=patch(client,s,[{'visit_id':vid,'driver_id':None}]).raise_for_status().json()
    assert client.get(f'/api/solutions/{first}').status_code==200
    assert audit_feed(client,pid)['items'][0]['orphaned_at'] is None


def test_browser_identity_and_collaboration_have_one_row(tmp_path,monkeypatch):
    monkeypatch.setenv('CHRISDISPATCH_AUTH_ACCOUNTS', '{"named":"password","other":"password"}')
    app=create_app(f'sqlite:///{(tmp_path / "named.db").as_posix()}')
    with TestClient(app) as client:
        client.post('/api/session/login',json={'username':'named','password':'password'}).raise_for_status()
        project=make_project(client); pid=project['id']; sol=seed(client,project)
        client.post(f'/api/projects/{pid}/shadow-observations',json={'kind':'trip_open'}).raise_for_status()
        client.headers['X-Plan-Tab']='audit-test-tab-001'
        moved=patch(client,sol,[{'visit_id':sol['drivers'][0]['steps'][1]['visit_id'],
                                'driver_id':sol['drivers'][1]['id'],'position':1}]).raise_for_status().json()
        navigation(client,moved,'undo').raise_for_status()
        with client.app.state.sessions() as db:
            rows=list(db.scalars(select(PlanEdit).order_by(PlanEdit.id)))
            assert [(r.kind,r.account,r.journal) for r in rows]==[
                ('trip_open','named',False),('move','named',True),('undo','named',True)]
            assert json.loads(rows[2].delta)['target_edit_id']==rows[1].id
        monkeypatch.setenv('CHRISDISPATCH_AUTH_ACCOUNTS', '{"named":"password"}')
    app=create_app(f'sqlite:///{(tmp_path / "single.db").as_posix()}')
    with TestClient(app) as client:
        client.post('/api/session/login',json={'username':'named','password':'password'}).raise_for_status()
        p=make_project(client); s=seed(client,p)
        patch(client,s,[{'visit_id':s['drivers'][0]['steps'][1]['visit_id'],'driver_id':None}]).raise_for_status()
        assert audit_feed(client,p['id'])['items'][0]['account']=='named'
