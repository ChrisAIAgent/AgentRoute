"""Seed the isolated B3 Optimize-decision acceptance project.

Run from repo root (once per isolated database):
  PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/optimize-decision/app.db \
    CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 \
    .venv/Scripts/python.exe tests/seed_optimize_decision.py

Creates TWO versions carrying IDENTICAL stop orders: v1 geometric, v2 road (OSRM).
That pair is the fixed-order measurement comparison (same order, two matrix models).
Four cars: OD-1 target (cross-river + one unavoidable-late stop L-early), OD-2 other normal,
OD-挂单号1 normal pending-order car (ADR-021), OD-Lock locked. Orders are deliberately
suboptimal so single-car Optimize has room to reorder. No global solve is used: the road
baseline preserves the seed distribution so the target car keeps its cross-river late route.
"""
import json
import os

from sqlalchemy.orm import Session

from app.db import make_engine, migrate
from app.models import Driver, Visit
from app.services.manual_plan import recompute
from app.services.projects import create_project
from app.services.solution_edits import save_plan
from app.services.solutions import capture_inputs

engine = make_engine(os.environ['CHRISDISPATCH_DATABASE_URL'])
migrate(engine)
with Session(engine) as db:
    project = create_project(db, {'name': 'Optimize决策验收', 'plan_date': '2026-11-19',
                                  'depot_lat': 45.40021, 'depot_lng': -73.51757})
    pid = project['id']
    cars = [
        Driver(project_id=pid, seq=1, name='OD-1', person_key='OD-1', capacity=0,
               shift_start=480, shift_end=1200, start_address='depot'),
        Driver(project_id=pid, seq=2, name='OD-2', person_key='OD-2', capacity=0,
               shift_start=480, shift_end=1200, start_address='depot'),
        Driver(project_id=pid, seq=3, name='OD-挂单号1', person_key='OD-挂单号1', capacity=0,
               shift_start=480, shift_end=1200, start_address='depot'),
        Driver(project_id=pid, seq=4, name='OD-Lock', person_key='OD-Lock', capacity=0,
               shift_start=480, shift_end=1200, start_address='depot', locked=True),
    ]
    db.add_all(cars)
    db.flush()
    od1, od2, odg, odl = cars
    # name, lat, lng, duration, tw_start, tw_end
    specs = [
        ('Downtown', 45.5019, -73.5674, 10, None, None),
        ('Plateau', 45.5225, -73.5820, 10, None, None),
        ('OldPort', 45.5048, -73.5540, 10, None, None),
        ('Verdun', 45.4580, -73.5670, 10, None, None),
        ('L-early', 45.5019, -73.5674, 10, None, 485),   # unavoidable late on OD-1
        ('Brossard', 45.4500, -73.4600, 10, None, None),
        ('Longueuil', 45.5310, -73.5180, 10, None, None),
        ('Brossard2', 45.4600, -73.4700, 10, None, None),
        ('Verdun2', 45.4560, -73.5700, 10, None, None),
        ('OldPort2', 45.5060, -73.5560, 10, None, None),
        ('Downtown2', 45.5030, -73.5690, 10, None, None),
        ('Plateau2', 45.5240, -73.5840, 10, None, None),
    ]
    visits = [Visit(project_id=pid, name=n, lat=la, lng=lo, duration_min=d, load=1,
                    tw_start=ts, tw_end=te) for (n, la, lo, d, ts, te) in specs]
    db.add_all(visits)
    db.commit()
    vid = {v.name: v.id for v in visits}
    orders = {
        od1.id: [vid['Downtown'], vid['Plateau'], vid['OldPort'], vid['Verdun'], vid['L-early']],
        od2.id: [vid['Brossard'], vid['Longueuil']],
        odg.id: [vid['Brossard2'], vid['Verdun2'], vid['OldPort2']],
        odl.id: [vid['Downtown2'], vid['Plateau2']],
    }
    departures = {d.id: 480 for d in cars}

    # v1: geometric baseline (project default settings).
    snap1, opt1 = capture_inputs(db, pid, {})
    plan1 = recompute(snap1, orders, departures, [], 'seed')
    r1 = save_plan(db, snap1, opt1, plan1)

    # v2: road baseline, SAME orders. Switch only this snapshot's matrix_mode so the
    # persisted road version carries an OSRM snapshot while the seed distribution is kept.
    snap2, opt2 = capture_inputs(db, pid, {})
    settings = snap2['project']['settings']
    settings = json.loads(settings) if isinstance(settings, str) else dict(settings)
    settings['matrix_mode'] = 'road'
    snap2['project']['settings'] = settings
    plan2 = recompute(snap2, orders, departures, [], 'seed')
    r2 = save_plan(db, snap2, opt2, plan2)

    print(json.dumps({'project_id': pid, 'geo_solution_id': r1['solution_id'],
                      'road_solution_id': r2['solution_id'],
                      'target_driver': od1.id, 'other_driver': od2.id,
                      'pending_driver': odg.id, 'locked_driver': odl.id,
                      'visits': vid, 'orders': orders,
                      'geo_metrics': plan1['metrics'], 'road_metrics': plan2['metrics']}, ensure_ascii=False))
