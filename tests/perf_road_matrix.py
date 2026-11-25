"""In-process road matrix cold/hot timing for the 150-point perf project.

Run from repo root (optional argv[1] = JSON output path, read by the browser harness):
  PYTHONPATH=. CHRISDISPATCH_DATABASE_URL=sqlite:///data/acceptance/road-matrix/app.db \
    CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000 .venv/Scripts/python.exe tests/perf_road_matrix.py \
    data/acceptance/road-matrix/perf-inprocess.json
"""
import json
import os
import sys
import time

from sqlalchemy.orm import Session

from app.db import make_engine
from app.services import matrix as matrix_service
from app.services import road_matrix
from app.services.solutions import capture_inputs

engine = make_engine(os.environ['CHRISDISPATCH_DATABASE_URL'])
with Session(engine) as db:
    snapshot, _ = capture_inputs(db, 2, {})
settings = json.loads(snapshot['project']['settings'] or '{}')
settings['matrix_mode'] = 'road'
snapshot['project']['settings'] = json.dumps(settings)
points = len(snapshot['visits']) + 1 + len(snapshot['drivers'])

matrix_service._cache.clear()
road_matrix._cache.clear()
start = time.perf_counter()
cold = matrix_service.build_matrix(snapshot)
cold_ms = (time.perf_counter() - start) * 1000
start = time.perf_counter()
hot = matrix_service.build_matrix(snapshot)
hot_ms = (time.perf_counter() - start) * 1000
assert hot is cold
payload = {'points': points, 'cold_ms': round(cold_ms, 1), 'hot_ms': round(hot_ms, 3),
           'mode': cold['mode'], 'source': cold['source'], 'degraded': cold['degraded'],
           'fallback_cells': cold['fallback_cells']}
text = json.dumps(payload, ensure_ascii=False)
if len(sys.argv) > 1:
    with open(sys.argv[1], 'w', encoding='utf-8') as fh:
        fh.write(text + '\n')
print(text)