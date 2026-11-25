from app.schemas import SolveOptions
from app.services.matrix import build_matrix
from app.services.scheduler import build_plan
from app.services.solver import solve


def test_wait_duration_and_dynamic_axis(small_snapshot):
    small_snapshot['visits']=small_snapshot['visits'][:1]
    small_snapshot['visits'][0].update(tw_start=780,duration_min=25)
    small_snapshot['drivers'][0].update(shift_start=750,shift_end=1439)
    result=solve(small_snapshot,SolveOptions(time_limit_s=1).model_dump())
    for d in result['drivers']:
        for s in d['steps']:
            if s['visit_id']:
                assert s['start_min']>=780
                assert s['finish_min']-s['start_min']==25
                assert s['idle_min']==s['start_min']-s['arrival_min']
    assert result['timeline']['start_min']==660
    assert result['timeline']['end_min']==1470
    assert all(t%30==0 for t in result['timeline']['ticks'])


def test_empty_and_overnight_rows(small_snapshot):
    small_snapshot['visits']=[]
    small_snapshot['drivers'][0].update(shift_start=1380,shift_end=120)
    plan=solve(small_snapshot,SolveOptions(time_limit_s=1).model_dump())
    assert len(plan['drivers'])==3
    assert plan['timeline']['end_min']==1590
    for d in plan['drivers']:
        assert [s['stop_number'] for s in d['steps']]==[0,999]
        assert all(s['load'] is None and s['idle_min']==0 and s['distance_m']==0 for s in d['steps'])


def test_independent_driver_rows_ignore_person_metadata(small_snapshot):
    small_snapshot['project']['settings'] = {'matrix_mode': 'geometric'}
    small_snapshot['visits']=small_snapshot['visits'][:2]
    small_snapshot['drivers']=small_snapshot['drivers'][:2]
    for d in small_snapshot['drivers']:d['person_key']='same-person'
    matrix=build_matrix(small_snapshot)
    routes={1:{'departure':690,'visits':[(1,700)]},2:{'departure':690,'visits':[(2,700)]}}
    plan=build_plan(small_snapshot,routes,matrix,[],SolveOptions().model_dump(),0,'9.15.6755')
    assert [warning for warning in plan['warnings'] if warning['code'] != 'MATRIX_DEGRADED']==[]
    routes[2]={'departure':800,'visits':[(2,810)]}
    plan=build_plan(small_snapshot,routes,matrix,[],SolveOptions().model_dump(),0,'9.15.6755')
    assert [warning for warning in plan['warnings'] if warning['code'] != 'MATRIX_DEGRADED']==[]  # Availability overlaps; actual routes do not.
