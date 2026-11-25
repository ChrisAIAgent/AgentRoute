from copy import deepcopy
import pytest
from app.services.matrix import build_matrix
from app.services.scheduler import lay_out_route, build_plan
from app.schemas import SolveOptions


@pytest.mark.parametrize('ids', [[], [1], [1, 2, 3, 4]])
def test_lay_out_parity(small_snapshot, ids):
    snapshot = deepcopy(small_snapshot)
    matrix = build_matrix(snapshot)
    visits = {v['id']: v for v in snapshot['visits']}
    indices = {v['id']: i for i, v in enumerate(snapshot['visits'])}
    indices[('depot', 1)] = len(visits)
    driver = snapshot['drivers'][0]
    before = deepcopy((driver, visits, indices, matrix))
    manual = lay_out_route(driver, ids, visits, indices, matrix, 690, None)
    starts = [s['start_min'] for s in manual['steps'][1:-1]]
    solved = lay_out_route(driver, ids, visits, indices, matrix, 690, starts)
    assert solved == manual
    assert before == (driver, visits, indices, matrix)
    routes = {d['id']: {'departure': 690, 'visits': list(zip(ids, starts)) if d['id'] == 1 else []}
              for d in snapshot['drivers']}
    unserved = [{'visit_id': vid, 'reason': 'no_route', 'detail': {}} for vid in visits if vid not in ids]
    plan = build_plan(snapshot, routes, matrix, unserved, SolveOptions().model_dump(), 0, 'test')
    assert plan['drivers'][0]['steps'] == manual['steps']
    assert plan['drivers'][0]['total_load'] == manual['load']
