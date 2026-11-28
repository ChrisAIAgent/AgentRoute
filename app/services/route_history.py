import hashlib
import json

from sqlalchemy import select

from app.models import Solution, Step, TacRouteSnapshot


def input_key(snapshot, driver_id, departure, order):
    driver = next(d for d in snapshot["drivers"] if d["id"] == driver_id)
    fields = ("start_lat", "start_lng", "end_lat", "end_lng", "shift_start", "shift_end",
              "capacity", "breaks", "speed_kmh", "speed_factor")
    visits = {v["id"]: v for v in snapshot["visits"]}
    visits_fields = ("id", "lat", "lng", "duration_min", "tw_start", "tw_end", "load")
    project = snapshot["project"]
    payload = [departure, project.get("depot_lat"), project.get("depot_lng"),
               [driver.get(f) for f in fields],
               [[visits[vid].get(f) for f in visits_fields] for vid in sorted(order)]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def saved_candidates(db, solution, snapshot, driver):
    steps = driver["steps"]
    origin = [s["visit_id"] for s in steps if s["visit_id"] is not None]
    expected = input_key(snapshot, driver["id"], steps[0]["arrival_min"], origin)
    archives = []
    day = snapshot["project"].get("plan_date")
    initial = db.get(TacRouteSnapshot, (solution["project_id"], day, driver["id"])) if day else None
    if initial:
        frozen_initial = json.loads(initial.initial_json)
        if frozen_initial["signature"] == expected:
            archives.append(("first_tac_snapshot", frozen_initial["order"]))
    rows = db.execute(select(Solution.id, Solution.version_no, Solution.options)
                     .where(Solution.project_id == solution["project_id"], Solution.id != solution["id"])
                     .order_by(Solution.version_no.desc(), Solution.id.desc()).limit(20)).all()
    if not rows:
        return archives
    grouped = {}
    for step in db.scalars(select(Step).where(Step.solution_id.in_([r.id for r in rows]),
                                            Step.driver_id == driver["id"]).order_by(Step.solution_id, Step.seq)):
        grouped.setdefault(step.solution_id, []).append(step)
    for sid, version, options in rows:
        older = grouped.get(sid)
        if not older or older[0].seq != 0:
            continue
        order = [s.visit_id for s in older if s.visit_id is not None]
        if sorted(order) != sorted(origin):
            continue
        frozen = json.loads(options).get("_snapshot")
        if not frozen:
            continue
        try:
            signature = input_key(frozen, driver["id"], older[0].arrival_min, order)
        except (KeyError, StopIteration):
            continue
        if signature == expected:
            archives.append((f"v{version}", order))
    return archives
