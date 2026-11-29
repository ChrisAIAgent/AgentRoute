"""Seed the isolated B1 acceptance project (one driver, six stops, solved v1 at 100%).

Run from repo root:
  PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/speed-factor/app.db \
    .venv/Scripts/python.exe tests/seed_speed_factor.py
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
    project = create_project(db, {'name': '司机速度倍率验收', 'plan_date': '2026-11-19',
                                  'depot_lat': 45.40021, 'depot_lng': -73.51757})
    pid = project['id']
    driver = Driver(project_id=pid, seq=1, name='SPEED-1', person_key='SPEED-1',
                    capacity=0, shift_start=480, shift_end=1200, start_address='depot')
    db.add(driver)
    db.flush()
    durations = [10, 15, 10, 20, 10, 15]
    visits = [Visit(project_id=pid, name=f'SF-{i+1:02d}', lat=45.421+i*.03, lng=-73.518,
                    duration_min=durations[i], load=1) for i in range(6)]
    db.add_all(visits)
    db.commit()
    snapshot, options = capture_inputs(db, pid, {})
    plan = recompute(snapshot, {driver.id: [v.id for v in visits]}, {driver.id: 480}, [], 'seed')
    result = save_plan(db, snapshot, options, plan)
    print(json.dumps({'project_id': pid, 'solution_id': result['solution_id'],
                      'driver_id': driver.id, 'visits': [v.id for v in visits]}, ensure_ascii=False))
