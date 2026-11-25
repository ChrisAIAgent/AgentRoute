from copy import deepcopy
import pytest
from sqlalchemy import select, func
from app.models import Driver, Visit, Solution
from app.services.solutions import capture_inputs
from app.services.solution_edits import save_plan
from app.services.manual_plan import recompute


def seed(client, project, count=8):
    with client.app.state.sessions() as db:
        ds = [Driver(project_id=project['id'], seq=i+1, name=f'D{i}', person_key=f'P{i}',
                     capacity=10, shift_start=660+i*10, shift_end=1000, start_address='depot') for i in range(6)]
        db.add_all(ds)
        vs = [Visit(project_id=project['id'], name=f'V{i:03}', lat=45.401+i*.001, lng=-73.518,
                    duration_min=10, load=3, tw_start=690, tw_end=950) for i in range(count)]
        db.add_all(vs)
        db.commit()
        snapshot, options = capture_inputs(db, project['id'], {})
        orders = {d.id:[] for d in ds}
        for i, v in enumerate(vs):
            orders[ds[i % 6].id].append(v.id)
        plan = recompute(snapshot, orders, {d.id:720+i*10 for i,d in enumerate(ds)}, [], 'test')
        result = save_plan(db, snapshot, options, plan)
    return client.get(f"/api/solutions/{result['solution_id']}").json()


def patch(client, s, moves, **extra):
    return client.patch(f"/api/solutions/{s['id']}/steps", json={'moves':moves, **extra},
                        headers={'If-Match':str(s['project_version'])})


def navigation(client, s, action):
    return client.post(f"/api/solutions/{s['id']}/{action}", headers={'If-Match':str(s['project_version'])})


def test_cross_car_full_response_refresh_and_all_times(client, project):
    s = seed(client, project)
    a, b = s['drivers'][:2]
    vid = a['steps'][1]['visit_id']
    response = patch(client, s, [dict(visit_id=vid, driver_id=b['id'], position=1)])
    assert response.status_code == 200, response.text
    after = response.json()
    assert all(k in after for k in ('drivers','unserved','can_undo','can_redo','can_revert','version_total','project_version'))
    assert after['version_no'] == s['version_no']+1 and after['status'] == 'edited'
    assert after == client.get(f"/api/solutions/{after['id']}").json()
    aa, bb = after['drivers'][:2]
    assert aa['number_of_stops'] == a['number_of_stops']-1
    assert bb['number_of_stops'] == b['number_of_stops']+1
    assert aa['steps'][-1]['arrival_min'] != a['steps'][-1]['arrival_min']
    assert bb['steps'][-1]['arrival_min'] != b['steps'][-1]['arrival_min']
    for old, new in zip((a,b),(aa,bb)):
        assert sum(t['distance_m'] for t in old['steps']) != sum(t['distance_m'] for t in new['steps'])
        assert old['steps'][0]['arrival_min'] == new['steps'][0]['arrival_min']
    all_ids = [t['visit_id'] for d in after['drivers'] for t in d['steps'] if t['visit_id'] is not None]
    assert len(set(all_ids)) == len(all_ids) == 8


def test_manual_unserved_and_restore_out_of_bounds(client, project):
    s = seed(client, project)
    d = s['drivers'][0]; vid = d['steps'][1]['visit_id']
    moved = patch(client,s,[dict(visit_id=vid,driver_id=None)]).json()
    assert moved['unserved'][0]['reason'] == 'manual'
    assert moved['unserved'][0]['detail'] == {'from_driver_id':d['id'],'previous_position':1}
    back = patch(client,moved,[dict(visit_id=vid,driver_id=d['id'],position=-10)]).json()
    assert back['unserved'] == []
    assert back['drivers'][0]['steps'][-2]['visit_id'] == vid


def test_overload_late_overtime_allowed(client, project):
    s = seed(client, project, 45)
    d = s['drivers'][0]
    vids = [t['visit_id'] for driver in s['drivers'] for t in driver['steps'] if t['visit_id']]
    response = patch(client,s,[dict(visit_id=v,driver_id=d['id'],position=9999) for v in vids])
    assert response.status_code == 200, response.text
    result = response.json()
    assert {'OVER_CAPACITY','LATE','OVERTIME'} <= {w['code'] for w in result['warnings']}
    assert result['metrics']['late_count'] > 0
    assert result['drivers'][0]['total_load'] == 135
    assert result['drivers'][1]['steps'][0]['arrival_min'] == result['drivers'][1]['steps'][-1]['arrival_min']


def test_atomic_invalid_second_move(client, project):
    s=seed(client,project); vid=s['drivers'][0]['steps'][1]['visit_id']
    response=patch(client,s,[dict(visit_id=vid,driver_id=None),dict(visit_id=-999,driver_id=None)])
    assert response.status_code==422
    assert client.get(f"/api/solutions/{s['id']}").json()==s


@pytest.mark.parametrize('field', ['arrival_min','start_min','finish_min','arrival','start','finish'])
def test_time_fields_specific_error(client,project,field):
    s=seed(client,project); vid=s['drivers'][0]['steps'][1]['visit_id']
    for body in ({'moves':[dict(visit_id=vid,driver_id=None,**{field:10})]}, {'moves':[dict(visit_id=vid,driver_id=None)],field:10}):
        r=client.patch(f"/api/solutions/{s['id']}/steps",json=body,headers={'If-Match':str(s['project_version'])})
        assert r.status_code==422 and r.json()['code']=='E_TIME_FIELD_NOT_ALLOWED'
        assert any(p.endswith(field) for p in r.json()['detail']['fields'])


def test_departure_fallback_and_idle_boundary(small_snapshot):
    snapshot=deepcopy(small_snapshot)
    orders={d['id']:[] for d in snapshot['drivers']}; orders[1]=[1]
    snapshot['visits'][0]['tw_start']=800
    result=recompute(snapshot,orders,{},[dict(visit_id=v['id'],reason='manual',detail={}) for v in snapshot['visits'][1:]],'test')
    d=result['drivers'][0]
    assert d['steps'][0]['arrival_min']==snapshot['drivers'][0]['shift_start']
    assert d['steps'][1]['start_min']==800 and d['steps'][1]['idle_min']>0
    assert not any(w['code']=='LATE' for w in result['warnings'])
    assert result['drivers'][1]['steps'][0]['arrival_min']==snapshot['drivers'][1]['shift_start']


def test_front_insertion_can_be_late_without_changing_departure(small_snapshot):
    snapshot=deepcopy(small_snapshot)
    snapshot['visits'][0]['tw_end']=600
    orders={d['id']:[] for d in snapshot['drivers']};orders[1]=[1]
    result=recompute(snapshot,orders,{1:710},[dict(visit_id=v['id'],reason='manual',detail={}) for v in snapshot['visits'][1:]],'test')
    step=result['drivers'][0]['steps'][1]
    assert result['drivers'][0]['steps'][0]['arrival_min']==710
    assert step['idle_min']==0 and step['start_min']==step['arrival_min']
    assert {'code':'LATE','visit_id':1,'late_min':step['start_min']-600} in result['warnings']
