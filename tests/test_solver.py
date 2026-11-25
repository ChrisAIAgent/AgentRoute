import pytest

from app.errors import AppError
from app.schemas import SolveOptions
from app.services.solver import solve
from app.services.scheduler import fingerprint,shift_end


def test_twenty_stops_constraints_and_replay(small_snapshot):
    options=SolveOptions(time_limit_s=2,first_solution_s=1).model_dump()
    first=solve(small_snapshot,options)
    second=solve(small_snapshot,options)
    assert first['fingerprint']==second['fingerprint']==fingerprint(first['drivers'])
    assert first['metrics']['solver_version']=='9.15.6755'
    assert not first['unserved']
    assert sum(d['number_of_stops'] for d in first['drivers'])==20
    for d in first['drivers']:
        assert d['total_load']<=d['capacity']
        assert d['steps'][0]['arrival_min']>=d['shift_start']
        assert d['steps'][-1]['arrival_min']<=shift_end(d)
    assert all(isinstance(s['arrival_min'],int) for d in first['drivers'] for s in d['steps'])


def test_soft_late_report_and_hard_infeasible(small_snapshot):
    small_snapshot['visits']=small_snapshot['visits'][:1]
    small_snapshot['visits'][0]['tw_start']=None
    small_snapshot['visits'][0]['tw_end']=689
    plan=solve(small_snapshot,SolveOptions(time_limit_s=1).model_dump())
    assert plan['metrics']['late_count']==1 and plan['metrics']['late_minutes']>0
    assert plan['metrics']['overtime_minutes']==0
    hard=SolveOptions(time_limit_s=1,tw_mode='hard',allow_unserved=False).model_dump()
    with pytest.raises(AppError) as exc:
        solve(small_snapshot,hard)
    assert exc.value.status==422 and exc.value.code=='E_INFEASIBLE'
    assert exc.value.detail['constraints'][0]['visit_id']==1


@pytest.mark.parametrize('reason',['capacity','shift','time_window','no_route'])
def test_unserved_reason(small_snapshot,reason):
    small_snapshot['visits']=small_snapshot['visits'][:1]
    visit=small_snapshot['visits'][0]
    options=SolveOptions(time_limit_s=1,tw_mode='hard' if reason=='time_window' else 'soft').model_dump()
    if reason=='capacity':visit['load']=100
    if reason=='shift':visit['duration_min']=1000
    if reason=='time_window':visit.update(tw_start=None,tw_end=600)
    if reason=='no_route':visit['lat']=0
    result=solve(small_snapshot,options)
    assert result['unserved'][0]['reason']==reason
    assert all(len(d['steps'])==2 for d in result['drivers'])
    assert all(d['steps'][0]['arrival_min']==d['steps'][-1]['arrival_min'] for d in result['drivers'])
