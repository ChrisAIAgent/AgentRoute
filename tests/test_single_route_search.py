from app.services.route_optimization import LocalRoutes, relocations
from app.services.scheduler import lay_out_route


def make_engine():
    visits = [
        dict(id=i, lat=45.40+i*.008, lng=-73.50, duration_min=8, load=i,
             tw_start=1340 if i == 5 else None, tw_end=1380 if i == 5 else None)
        for i in range(1, 8)
    ]
    # Duplicated coordinates, a distinct end depot, and an overnight shift with a break.
    visits[2]['lat'] = visits[1]['lat']
    driver = dict(id=1, shift_start=1260, shift_end=60, start_lat=45.40, start_lng=-73.50,
                  end_lat=45.47, end_lng=-73.50, breaks='[{"start":1295,"end":1305}]',
                  speed_factor=0.9)
    snapshot = dict(project=dict(id=-123, version=1, depot_lat=45.40, depot_lng=-73.50),
                    drivers=[driver], visits=visits)
    return LocalRoutes(snapshot, {1: 1260}, {})


def test_route_search_preserves_membership_and_respects_return_bound():
    engine = make_engine()
    original = [6, 1, 7, 2, 5, 4, 3]
    latest = engine.score(1, original)[1]
    result = engine.sort(1, original, latest)
    assert engine.cost(1, result, latest) < engine.cost(1, original, latest)
    assert sorted(result) == sorted(original)
    assert original == [6, 1, 7, 2, 5, 4, 3]
    assert engine.sort(1, original, latest) == result
    assert engine.sort(1, original, 1250) == original
    assert engine.sort(1, []) == []
    assert engine.sort(1, [1]) == [1]


def test_scoring_without_steps_matches_persisted_schedule():
    engine = make_engine()
    args = (engine.drivers[1], [3, 1, 2, 4, 6, 7, 5], engine.visits, engine.indices,
            engine.matrix, engine.departures[1])
    full = lay_out_route(*args)
    summary = lay_out_route(*args, collect_steps=False)
    assert summary == dict(full, steps=[])
    assert full['steps'][0]['stop_number'] == 0 and full['steps'][-1]['stop_number'] == 999


def test_or_opt_moves_contiguous_blocks_forward_and_backward():
    options = set(relocations((1, 2, 3, 4, 5, 6)))
    assert (3, 4, 5, 6, 1, 2) in options
    assert (4, 5, 6, 1, 2, 3) in options
    assert (1, 2, 3, 4, 5, 6) not in options


def test_assign_keeps_capacity_and_shift_reasons():
    engine = make_engine()
    engine.drivers[1]['capacity'] = 7
    engine.visits[1]['duration_min'] = 1000
    orders, pending = {1: [2]}, {}
    bounds = engine.assign(orders, [1], {1, 6}, pending)
    assert orders == {1: [2]}
    assert bounds == {1: 1500}
    assert {vid: result['reason'] for vid, result in pending.items()} == {1: 'shift', 6: 'capacity'}
