"""Seed an isolated project for the missing-coordinate road-route acceptance.

Driver 1 (normal):  depot -> A -> B -> C -> depot, every coordinate present.
Driver 2 (missing): depot -> D -> E -> F -> depot, E has no latitude AT SAVE TIME, so the
saved snapshot (the only source read_solution serves) carries the gap into the solution.

Usage:
  PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///F:/Project/ChrisDispatch/data/acceptance/road-missing/app.db \
    .venv/Scripts/python.exe tests/seed_road_missing.py
Prints {project_id, solution_id, normal_driver, missing_driver, missing_visit, order} as JSON.
"""
import json

from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL
from app.db import make_engine, migrate
from app.models import Driver, Visit
from app.services.projects import create_project
from app.services.solutions import capture_inputs
from app.services.solution_edits import save_plan
from app.services.manual_plan import recompute

engine = make_engine(DATABASE_URL)
migrate(engine)
Session = sessionmaker(bind=engine)

with Session() as db:
    project = create_project(db, {'name': '缺坐标道路路线验收', 'plan_date': '2026-11-19',
                                  'depot_lat': 45.40021, 'depot_lng': -73.51757})
    pid = project['id']
    drivers = [Driver(project_id=pid, seq=i + 1, name=name, person_key=f'P{i}', capacity=30,
                      shift_start=480, shift_end=1200, start_address='depot')
               for i, name in enumerate(('NORMAL-3', 'MISSING-3'))]
    db.add_all(drivers)
    specs = [('A', 45.401, -73.518), ('B', 45.402, -73.517), ('C', 45.403, -73.516),
             ('D', 45.411, -73.508), ('E', None, -73.507), ('F', 45.413, -73.506)]
    visits = [Visit(project_id=pid, name=name, lat=lat, lng=lng, duration_min=10, load=3,
                    tw_start=540, tw_end=1100) for name, lat, lng in specs]
    db.add_all(visits)
    db.commit()
    ids = {v.name: v.id for v in visits}
    snapshot, options = capture_inputs(db, pid, {})
    orders = {drivers[0].id: [ids['A'], ids['B'], ids['C']], drivers[1].id: [ids['D'], ids['E'], ids['F']]}
    plan = recompute(snapshot, orders, {drivers[0].id: 540, drivers[1].id: 550}, [], 'seed-missing')
    result = save_plan(db, snapshot, options, plan)
    print(json.dumps({'project_id': pid, 'solution_id': result['solution_id'],
                      'normal_driver': drivers[0].id, 'missing_driver': drivers[1].id,
                      'missing_visit': ids['E'], 'visits': ids,
                      'order': orders[drivers[1].id]}))
