import json
from copy import deepcopy
from app.schemas import SolveOptions
from app.services.solver import solve
from app.services.matrix import build_matrix
from app.services.solutions import capture_inputs
from test_solution_moves import seed


def test_single_driver_preoptimization_serves_all(small_snapshot):
    options=SolveOptions(time_limit_s=1,first_solution_s=.3,driver_ids=[1],relax_shift=True,ignore_capacity=True).model_dump()
    result=solve(small_snapshot,options)
    assert result['drivers'][0]['number_of_stops']==20
    assert result['unserved']==[]
    assert all(not d['number_of_stops'] for d in result['drivers'][1:])
    assert any(w['code']=='CAPACITY_IGNORED' for w in result['warnings'])


def test_bad_driver_rejected_before_job_creation(client,project):
    seed(client,project)
    r=client.post(f"/api/projects/{project['id']}/solve",json={'options':{'driver_ids':[-999]}})
    assert r.status_code==422 and r.json()['code']=='E_DRIVER_NOT_FOUND'


def test_settings_roundtrip_and_weights(client,project):
    r=client.patch(f"/api/projects/{project['id']}/settings",json={'road_factor':1.5,'optimization_preference':'distance','avoid_tolls':True},headers={'If-Match':'0'})
    assert r.status_code==200,r.text
    stored=client.get(f"/api/projects/{project['id']}/settings").json()
    assert stored['settings']['road_factor']==1.5 and stored['settings']['avoid_tolls']
    with client.app.state.sessions() as db:
        _,options=capture_inputs(db,project['id'],{})
    assert options['weights']['distance']==2 and options['weights']['time']==0
    assert client.patch(f"/api/projects/{project['id']}/settings",json={'language':'en'},headers={'If-Match':'1'}).status_code==200
    assert client.get(f"/api/projects/{project['id']}/settings").json()['settings']['road_factor']==1.5


def test_per_vehicle_speed_and_end_are_real(small_snapshot):
    snapshot=deepcopy(small_snapshot)
    slow,fast=snapshot['drivers'][:2]
    slow['speed_kmh']=20
    fast['speed_kmh']=80
    slow['end_lat']=45.5
    slow['end_lng']=-73.6
    matrix=build_matrix(snapshot)
    endpoint=matrix['ends'][slow['id']]
    assert matrix['vehicle_travel'][slow['id']][20][endpoint]>matrix['vehicle_travel'][fast['id']][20][endpoint]
    assert matrix['ends'][slow['id']]!=20
    assert matrix['metres'][0][matrix['ends'][slow['id']]]>matrix['metres'][0][20]
    snapshot['visits']=snapshot['visits'][:1]
    snapshot['visits'][0]['lat']=45.5
    snapshot['drivers'][0].pop('end_lat')
    snapshot['drivers'][0].pop('end_lng')
    options=SolveOptions(time_limit_s=.5,first_solution_s=.2,driver_ids=[1],allow_unserved=False).model_dump()
    a=solve(snapshot,options)
    snapshot['drivers'][0]['speed_kmh']=80
    b=solve(snapshot,options)
    assert a['metrics']['total_time_min']>b['metrics']['total_time_min']


def test_mandatory_vehicle_break_not_a_customer_step(small_snapshot):
    snapshot=deepcopy(small_snapshot)
    snapshot['visits']=snapshot['visits'][:6]
    snapshot['drivers'][0]['capacity']=100
    snapshot['drivers'][0]['breaks']=json.dumps([{'start':720,'end':780}])
    snapshot['project']['settings']={'fixed_departure':True}
    options=SolveOptions(time_limit_s=1,first_solution_s=.3,driver_ids=[1]).model_dump()
    plan=solve(snapshot,options)
    assert plan['unserved']==[]
    steps=plan['drivers'][0]['steps']
    assert len([s for s in steps if s['visit_id'] is not None])==6
    assert all(s['finish_min']<=720 or s['start_min']>=780 for s in steps[1:-1])
    assert steps[0]['arrival_min']==690


def test_locked_two_routes_keep_exact_orders(client,project):
    old=seed(client,project,18)
    ids=[d['id'] for d in old['drivers'][:2]]
    r=client.post(f"/api/projects/{project['id']}/drivers/lock",json={'locked':True,'driver_ids':ids},headers={'If-Match':str(old['project_version'])})
    assert r.status_code==200,r.text
    with client.app.state.sessions() as db:
        snapshot,options=capture_inputs(db,project['id'],{'time_limit_s':1,'first_solution_s':.3})
    plan=solve(snapshot,options)
    for before,after in zip(old['drivers'][:2],plan['drivers'][:2]):
        assert [s['visit_id'] for s in before['steps']]==[s['visit_id'] for s in after['steps']]
