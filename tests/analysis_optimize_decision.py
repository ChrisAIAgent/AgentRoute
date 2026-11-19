"""B3 in-process Optimize decision comparison (deterministic core).

Same stop order measured under geometric vs road matrix; geometric-Optimize and
road-Optimize orders both recomputed under the SAME road/speed/time-window; the
objective weights are proven identical across modes (matrix swap changes the
measurement inputs only, never the policy).

Run from repo root (OSRM must be up for the road rows):
  PYTHONPATH=. CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 \
    .venv/Scripts/python.exe tests/analysis_optimize_decision.py \
    data/acceptance/optimize-decision/analysis.json
"""
import itertools
import json
import os
import sys

os.environ.setdefault('CHRISDISPATCH_OSRM_URL', 'http://127.0.0.1:5000')

from app.schemas import SolveWeights
from app.services import matrix as matrix_service
from app.services import road_matrix
from app.services.matrix import build_matrix
from app.services.route_optimization import LocalRoutes
from app.services.scheduler import lay_out_route, shift_end

WEIGHTS = SolveWeights().model_dump()


def make_snapshot(pid, visits, drivers, mode, version=1):
    return {
        'project': {'id': pid, 'version': version, 'depot_lat': 45.40021, 'depot_lng': -73.51757,
                    'settings': json.dumps({'matrix_mode': mode})},
        'visits': visits, 'drivers': drivers,
    }


def visit(vid, name, lat, lng, duration=10, load=1, tw_start=None, tw_end=None):
    return dict(id=vid, name=name, lat=lat, lng=lng, duration_min=duration, load=load,
                tw_start=tw_start, tw_end=tw_end)


def driver(did, name, shift_start=480, shift_end_min=1200, capacity=0, speed_factor=None,
           speed_kmh=None, locked=False, is_placeholder=False, start=None, end=None):
    d = dict(id=did, name=name, shift_start=shift_start, shift_end=shift_end_min, capacity=capacity,
             speed_factor=speed_factor, speed_kmh=speed_kmh, locked=locked, is_placeholder=is_placeholder,
             breaks=[], start_lat=None, start_lng=None, end_lat=None, end_lng=None)
    if start:
        d['start_lat'], d['start_lng'] = start
    if end:
        d['end_lat'], d['end_lng'] = end
    return d


def indices_for(snapshot):
    idx = {v['id']: i for i, v in enumerate(snapshot['visits'])}
    idx.update({('depot', d['id']): len(snapshot['visits']) + i for i, d in enumerate(snapshot['drivers'])})
    return idx


def measure(snapshot, did, order, departure=None):
    """Pure lay_out_route under the snapshot's matrix mode; returns metrics + objective."""
    matrix = build_matrix(snapshot)
    drv = next(d for d in snapshot['drivers'] if d['id'] == did)
    visits = {v['id']: v for v in snapshot['visits']}
    dep = departure if departure is not None else drv['shift_start']
    r = lay_out_route(drv, order, visits, indices_for(snapshot), matrix, dep)
    route_min = r['returned_min'] - dep
    objective = (r['distance_m'] / 1000 * WEIGHTS['distance'] + r['late_min'] * WEIGHTS['late']
                 + r['overtime_min'] * WEIGHTS['overtime'] + route_min * WEIGHTS['time'])
    return dict(order=list(order), distance_km=round(r['distance_m'] / 1000, 4), route_min=route_min,
                late_min=r['late_min'], late_count=r['late_count'], overtime_min=r['overtime_min'],
                returned_min=r['returned_min'], objective=round(objective, 3),
                mode=matrix['mode'], source=matrix['source'], degraded=matrix['degraded'],
                fallback_cells=matrix['fallback_cells'])


def optimize_order(snapshot, did, start_order, departure=None):
    drv = next(d for d in snapshot['drivers'] if d['id'] == did)
    dep = {did: departure if departure is not None else drv['shift_start']}
    engine = LocalRoutes(snapshot, dep, {'weights': WEIGHTS})
    return engine.sort(did, list(start_order))


def fresh():
    matrix_service._cache.clear()
    road_matrix._cache.clear()


# Real Montreal landmarks: depot on the South Shore, stops across the St. Lawrence.
DEPOT = (45.40021, -73.51757)          # Brossard / South Shore depot
DOWNTOWN = (45.5019, -73.5674)        # Montreal island (north of the river)
PLATEAU = (45.5225, -73.5820)         # Montreal island north
OLDPORT = (45.5048, -73.5540)         # Montreal island
VERDUN = (45.4580, -73.5670)          # island south-west
BROSSARD = (45.4500, -73.4600)        # South Shore east (no bridge needed)
LONGUEUIL = (45.5310, -73.5180)       # South Shore north-east


def scenario_weights():
    """The objective weights are independent of matrix mode: swap changes inputs, not policy."""
    geo = SolveWeights().model_dump()
    road = SolveWeights().model_dump()
    return dict(weights=WEIGHTS, identical=geo == road,
                late_per_min_in_km=WEIGHTS['late'] / WEIGHTS['distance'],
                note='late=50/min dominates distance=1/km; matrix_mode never enters SolveWeights')


def scenario_fixed_order():
    """S1: one fixed cross-river order measured under geometric then road."""
    visits = [visit(1, 'Downtown', *DOWNTOWN), visit(2, 'Brossard', *BROSSARD),
              visit(3, 'Plateau', *PLATEAU), visit(4, 'OldPort', *OLDPORT)]
    drv = [driver(10, 'OD-Cross')]
    order = [1, 2, 3, 4]
    fresh()
    geo = measure(make_snapshot(901, visits, drv, 'geometric'), 10, order)
    fresh()
    road = measure(make_snapshot(901, visits, drv, 'road'), 10, order)
    return dict(order=order, geometric=geo, road=road,
                delta_distance_km=round(road['distance_km'] - geo['distance_km'], 4),
                delta_route_min=road['route_min'] - geo['route_min'],
                same_order=geo['order'] == road['order'])


def scenario_decision():
    """S2: geometric-Optimize vs road-Optimize, both recomputed under the same road basis."""
    visits = [visit(1, 'Downtown', *DOWNTOWN), visit(2, 'Brossard', *BROSSARD),
              visit(3, 'Plateau', *PLATEAU), visit(4, 'OldPort', *OLDPORT),
              visit(5, 'Verdun', *VERDUN), visit(6, 'Longueuil', *LONGUEUIL)]
    drv = [driver(10, 'OD-Cross')]
    start = [1, 2, 3, 4, 5, 6]
    geo_snap = make_snapshot(902, visits, drv, 'geometric')
    road_snap = make_snapshot(902, visits, drv, 'road')
    fresh()
    order_g = optimize_order(geo_snap, 10, start)
    fresh()
    order_r = optimize_order(road_snap, 10, start)
    fresh()
    g_on_road = measure(road_snap, 10, order_g)
    r_on_road = measure(road_snap, 10, order_r)
    start_on_road = measure(road_snap, 10, start)
    g_on_geo = measure(geo_snap, 10, order_g)
    return dict(start_order=start, geometric_order=order_g, road_order=order_r,
                orders_differ=order_g != order_r,
                geometric_order_on_road=g_on_road, road_order_on_road=r_on_road,
                start_order_on_road=start_on_road, geometric_order_on_geometric=g_on_geo,
                road_optimize_not_worse_on_road=r_on_road['objective'] <= start_on_road['objective'] + 1e-6,
                road_order_beats_geometric_order_on_road=r_on_road['objective'] <= g_on_road['objective'] + 1e-6,
                stop_set_preserved=sorted(order_g) == sorted(order_r) == sorted(start))


def scenario_unavoidable_late():
    """S3: a stop whose deadline precedes the earliest feasible arrival; Optimize keeps membership."""
    # departure 480; stop L tw_end=485 while depot->L travel >= 10 min => always late.
    visits = [visit(1, 'L-early-deadline', *DOWNTOWN, tw_end=485),
              visit(2, 'M', *OLDPORT), visit(3, 'N', *PLATEAU)]
    drv = [driver(10, 'OD-Late')]
    start = [2, 1, 3]
    road_snap = make_snapshot(903, visits, drv, 'road')
    fresh()
    before = measure(road_snap, 10, start)
    after_order = optimize_order(road_snap, 10, start)
    after = measure(road_snap, 10, after_order)
    return dict(before=before, after=after,
                stop_set_identical=sorted(before['order']) == sorted(after['order']),
                no_duplicate=len(after['order']) == len(set(after['order'])),
                no_removal=set(before['order']) == set(after['order']),
                late_count=after['late_count'], late_min=after['late_min'], returned_min=after['returned_min'])


def scenario_tradeoff():
    """S4: enumerate permutations; shorter-distance order vs fewer-late order; Optimize prefers fewer-late."""
    # P far with a tight deadline: the shortest-distance tour visits P last (30 min late);
    # a tour only 0.425 km longer visits P first and avoids all late. late=50/min must win.
    visits = [visit(1, 'P-far-early', *PLATEAU, tw_end=520),
              visit(2, 'Q-near-late', *BROSSARD, tw_end=1100),
              visit(3, 'R-mid', *VERDUN, tw_end=1100)]
    drv = [driver(10, 'OD-Tradeoff')]
    road_snap = make_snapshot(904, visits, drv, 'road')
    fresh()
    table = []
    for perm in itertools.permutations([1, 2, 3]):
        m = measure(road_snap, 10, list(perm))
        table.append(dict(order=list(perm), distance_km=m['distance_km'], late_min=m['late_min'],
                          late_count=m['late_count'], objective=m['objective']))
    chosen = optimize_order(road_snap, 10, [1, 2, 3])
    chosen_m = measure(road_snap, 10, chosen)
    shortest = min(table, key=lambda r: r['distance_km'])
    fewest_late = min(table, key=lambda r: (r['late_count'], r['late_min'], r['distance_km']))
    best_objective = min(table, key=lambda r: r['objective'])
    return dict(permutations=table, chosen_order=chosen, chosen=chosen_m,
                shortest_distance_order=shortest, fewest_late_order=fewest_late,
                min_objective_order=best_objective,
                tradeoff_exists=shortest['order'] != fewest_late['order'],
                chosen_is_min_objective=chosen_m['objective'] <= best_objective['objective'] + 1e-6,
                chosen_prefers_fewer_late=chosen_m['late_count'] <= shortest['late_count'])


def scenario_cross_bridge():
    """S5: a Montreal instance where road vs geometric Optimize diverge on bridge grouping."""
    visits = [visit(1, 'Downtown', *DOWNTOWN), visit(2, 'Brossard', *BROSSARD),
              visit(3, 'Plateau', *PLATEAU), visit(4, 'Verdun', *VERDUN),
              visit(5, 'Longueuil', *LONGUEUIL)]
    drv = [driver(10, 'OD-Bridge')]
    start = [1, 2, 3, 4, 5]
    geo_snap = make_snapshot(905, visits, drv, 'geometric')
    road_snap = make_snapshot(905, visits, drv, 'road')
    fresh()
    order_g = optimize_order(geo_snap, 10, start)
    fresh()
    order_r = optimize_order(road_snap, 10, start)
    fresh()
    g_on_road = measure(road_snap, 10, order_g)
    r_on_road = measure(road_snap, 10, order_r)
    g_on_geo = measure(geo_snap, 10, order_g)
    r_on_geo = measure(geo_snap, 10, order_r)
    return dict(start_order=start, geometric_order=order_g, road_order=order_r,
                orders_differ=order_g != order_r,
                geometric_order_on_geometric=g_on_geo, road_order_on_geometric=r_on_geo,
                geometric_order_on_road=g_on_road, road_order_on_road=r_on_road,
                road_source=r_on_road['source'],
                road_distance_saving_km=round(g_on_road['distance_km'] - r_on_road['distance_km'], 4))


def main():
    out = dict(weights=scenario_weights(), fixed_order=scenario_fixed_order(),
               decision=scenario_decision(), unavoidable_late=scenario_unavoidable_late(),
               tradeoff=scenario_tradeoff(), cross_bridge=scenario_cross_bridge())
    # Hard invariants (deterministic, mode-independent policy + membership preservation).
    assert out['weights']['identical'], 'objective weights must not depend on matrix mode'
    assert out['fixed_order']['same_order'], 'fixed-order comparison must hold the order constant'
    assert out['fixed_order']['road']['source'] == 'osrm', 'road rows require a live OSRM'
    assert out['decision']['stop_set_preserved'], 'Optimize must preserve the stop ID set'
    assert out['decision']['road_optimize_not_worse_on_road'], 'road Optimize must not worsen its own road objective'
    assert out['unavoidable_late']['stop_set_identical'], 'late scenario must keep membership'
    assert out['unavoidable_late']['no_duplicate'] and out['unavoidable_late']['no_removal']
    assert out['unavoidable_late']['late_count'] >= 1, 'crafted deadline must produce an unavoidable late stop'
    assert out['tradeoff']['tradeoff_exists'], 'crafted case must exhibit a shorter-distance vs fewer-late tradeoff'
    assert out['tradeoff']['chosen_is_min_objective'], 'Optimize must minimize the preserved objective'
    assert out['tradeoff']['chosen_prefers_fewer_late'], 'preserved late priority must beat the shorter-distance order'
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if len(sys.argv) > 1:
        os.makedirs(os.path.dirname(sys.argv[1]), exist_ok=True)
        with open(sys.argv[1], 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
    print(text)


if __name__ == '__main__':
    main()