"""Seed the isolated B2 acceptance projects (road matrix + 150-point perf).

Run from repo root (once per isolated database):
  PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix/app.db \
    .venv/Scripts/python.exe tests/seed_road_matrix.py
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
    depot = {'depot_lat': 45.40021, 'depot_lng': -73.51757}
    project = create_project(db, {'name': '路网矩阵验收', 'plan_date': '2026-11-19', **depot})
    pid = project['id']
    driver = Driver(project_id=pid, seq=1, name='RM-1', person_key='RM-1',
                    capacity=0, shift_start=480, shift_end=1200, start_address='depot')
    db.add(driver)
    db.flush()
    durations = [10, 15, 10, 20, 10, 15]
    visits = [Visit(project_id=pid, name=f'RM-{i+1:02d}', lat=45.421+i*.03, lng=-73.518,
                    duration_min=durations[i], load=1,
                    tw_start=900 if i == 2 else None) for i in range(6)]
    db.add_all(visits)
    db.commit()
    snapshot, options = capture_inputs(db, pid, {})
    plan = recompute(snapshot, {driver.id: [v.id for v in visits]}, {driver.id: 480}, [], 'seed')
    result = save_plan(db, snapshot, options, plan)

    perf = create_project(db, {'name': '路网性能150', 'plan_date': '2026-11-19', **depot})
    perf_pid = perf['id']
    for k in range(6):
        db.add(Driver(project_id=perf_pid, seq=k+1, name=f'PERF-{k+1}', person_key=f'PERF-{k+1}',
                      capacity=0, shift_start=480, shift_end=1200, start_address='depot'))
    db.add_all([Visit(project_id=perf_pid, name=f'P-{i+1:03d}', lat=45.40+i*.001,
                      lng=-73.52+(i % 7)*.001, duration_min=5, load=1) for i in range(150)])
    db.commit()
    print(json.dumps({'project_id': pid, 'solution_id': result['solution_id'],
                      'driver_id': driver.id, 'visits': [v.id for v in visits],
                      'perf_project_id': perf_pid}, ensure_ascii=False))
