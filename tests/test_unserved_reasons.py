import pytest
from app.schemas import SolveOptions
from app.services.solver import solve,dropped_reason
from app.services.matrix import build_matrix


@pytest.mark.parametrize('reason,fields',[
    ('capacity',{'load','max_free_capacity'}),('shift',{'required_minutes','max_free_minutes'}),
    ('time_window',{'earliest_arrival','tw_end'}),('no_route',{'lat','lng','geocode_state'})])
def test_reason_constraints(small_snapshot,reason,fields):
    small_snapshot['visits']=small_snapshot['visits'][:1]
    visit=small_snapshot['visits'][0]
    if reason=='capacity':visit['load']=100
    if reason=='shift':visit['duration_min']=1000
    if reason=='time_window':visit.update(tw_start=None,tw_end=600)
    if reason=='no_route':visit['lat']=0
    result=solve(small_snapshot,SolveOptions(time_limit_s=1,tw_mode='hard' if reason=='time_window' else 'soft').model_dump())
    item=result['unserved'][0]
    assert item['reason']==reason
    assert fields<=item['detail'].keys()


def test_distance_cost_not_an_invented_limit(small_snapshot):
    small_snapshot['visits']=small_snapshot['visits'][:1]
    small_snapshot['visits'][0].update(lat=46,lng=-73,tw_start=None,tw_end=None)
    options=SolveOptions(time_limit_s=1,weights={'unserved':1}).model_dump()
    result=solve(small_snapshot,options)
    item=result['unserved'][0]
    assert item['reason']=='distance'
    assert item['detail']['extra_km']>0 and item['detail']['extra_cost']>1
    assert item['detail']['best_driver_id'] in {d['id'] for d in small_snapshot['drivers']}
