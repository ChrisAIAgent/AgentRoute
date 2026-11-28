"""Non-blocking Solution export observations keyed to the actual downloaded version."""

import json
import logging
from collections import Counter, defaultdict

from sqlalchemy import case, or_, select, update
from sqlalchemy.dialects.sqlite import insert

from app.models import TacExportObservation, TacRouteSnapshot, timestamp
from app.services.matrix import build_matrix
from app.services.road_topology import load_topology
from app.services.route_history import input_key
from app.services.route_pipeline import FixedRoute
from app.services.tac_choices import usable_road


LOG = logging.getLogger(__name__)
COMPARABLE = ("EXACT", "SKELETON", "REBUILT")
RETRYABLE = ("NO_INITIAL", "ROAD_UNAVAILABLE")


def dump(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def order_for(driver):
    return [s["visit_id"] for s in driver["steps"] if s["visit_id"] is not None]


def freeze_initial(db, project, driver, snapshot, analysis):
    if not analysis.get("pipeline_version") or not snapshot or not usable_road(analysis):
        return
    recommended = next(row for row in analysis["candidates"] if row["candidate_id"] == analysis["best_candidate_id"])
    order = recommended["order"]
    departure = driver["steps"][0]["arrival_min"]
    data = {
        "signature": input_key(snapshot, driver["id"], departure, order), "order": order,
        "solution_id": analysis["solution_id"], "project_version": analysis["project_version"],
        "captured_at": timestamp(),
        "candidate_id": recommended["candidate_id"], "metrics": recommended["risk"],
    }
    db.execute(insert(TacRouteSnapshot).values(project_id=project.id, plan_date=project.plan_date,
                                              driver_id=driver["id"], initial_json=dump(data)).on_conflict_do_nothing())


def cohort(sessions, project_id, day, version):
    with sessions() as db:
        snapshots = dict(db.execute(select(TacRouteSnapshot.driver_id, TacRouteSnapshot.initial_json)
                                    .where(TacRouteSnapshot.project_id == project_id,
                                           TacRouteSnapshot.plan_date == day)).all())
        settled = set(db.scalars(select(TacExportObservation.driver_id).where(
            TacExportObservation.project_id == project_id, TacExportObservation.plan_date == day,
            TacExportObservation.download_version == version, TacExportObservation.status.not_in(RETRYABLE),
        )))
        return snapshots, settled


def summarize(row):
    return {k: row[k] for k in ("duration_min", "distance_km", "overtime_min", "avoidable_late_min", "red_count",
                                  "yellow_deficit", "street_reentries", "zone_reentries")} | {
        "wait_min": row["timing"]["wait_min"],
        "unavoidable_late_min": sum(stop["minutes"] for stop in row["unavoidable"]),
        "minimum_close_slack": row["minimum_close_slack"],
    }


def compare(snapshot, driver, initial):
    final_order = order_for(driver)
    departure = driver["steps"][0]["arrival_min"]
    if input_key(snapshot, driver["id"], departure, final_order) != initial["signature"]:
        return {"status": "INPUT_CHANGED", "order": final_order}
    relevant = {vid for vid in final_order}
    subset = {**snapshot, "drivers": [driver], "visits": [v for v in snapshot["visits"] if v["id"] in relevant]}
    matrix = build_matrix(subset)
    if matrix.get("source") != "osrm" or matrix.get("degraded") or matrix.get("fallback_cells"):
        return {"status": "ROAD_UNAVAILABLE", "order": final_order}
    visits = {v["id"]: v for v in subset["visits"]}
    indices = {vid:i for i,vid in enumerate(visits)}
    indices["depot", driver["id"]] = len(visits)
    topology = load_topology(snapshot["project"], visits.values())
    route = FixedRoute(driver, visits, indices, matrix, departure, initial["order"], topology=topology)
    before = route.measure(initial["order"], {})
    after = route.measure(final_order, before["slack"])
    start_before, start_after = initial["order"][0], final_order[0]
    zone_before, zone_after = route.structural_zone_orders(initial["order"], final_order)
    rebuilt = start_before != start_after or zone_before != zone_after
    a, b = summarize(before), summarize(after)
    deltas = {key: round(value-a[key], 4) for key, value in b.items()
              if value is not None and a[key] is not None}
    return {"status": "REBUILT" if rebuilt else "EXACT" if final_order == initial["order"] else "SKELETON",
            "order": final_order, "before": a, "after": b, "delta": deltas, "new_red": after["new_red"],
            "entry_changed": start_before != start_after, "zone_order_changed": zone_before != zone_after}


def record_download(sessions, project, plan, snapshot, exported_at):
    if not snapshot:
        return
    pid, date, revision = project["id"], project["plan_date"], plan["project_version"]
    snapshots, settled = cohort(sessions, pid, date, revision)
    for driver in plan["drivers"]:
        did = driver["id"]
        if did in settled or driver.get("is_placeholder") or not order_for(driver):
            continue
        try:
            initial = json.loads(snapshots.get(did, "{}"))
            eligible = bool(initial) and initial["project_version"] <= revision and (
                initial.get("captured_at", exported_at) <= exported_at)
            final = compare(snapshot, driver, initial) if eligible else {"status": "NO_INITIAL"}
            final.update(driver_name=driver["name"], solution_id=plan["id"])
            with sessions.begin() as db:
                entry = insert(TacExportObservation).values(project_id=pid, plan_date=date, download_version=revision,
                                                           driver_id=did, status=final["status"], final_json=dump(final))
                inserted = db.execute(entry.on_conflict_do_update(
                    index_elements=["project_id", "plan_date", "download_version", "driver_id"],
                    set_={"status": entry.excluded.status, "final_json": entry.excluded.final_json},
                    where=TacExportObservation.status.in_(RETRYABLE) & (entry.excluded.status != "NO_INITIAL")
                ))
                if not eligible or not inserted.rowcount:
                    continue
                db.execute(update(TacRouteSnapshot)
                           .where(TacRouteSnapshot.project_id == pid, TacRouteSnapshot.plan_date == date,
                                  TacRouteSnapshot.driver_id == did,
                                  or_(TacRouteSnapshot.download_version.is_(None),
                                      TacRouteSnapshot.download_version <= revision))
                           .values(download_version=revision, final_json=dump(final),
                                   reason=case((TacRouteSnapshot.download_version == revision, TacRouteSnapshot.reason))))
        except Exception:
            LOG.exception("TAC export route observation failed for %s/%s", pid, did)


def feedback(db, project, revision):
    rows = db.scalars(select(TacExportObservation).where(
        TacExportObservation.project_id == project.id, TacExportObservation.plan_date == project.plan_date,
        TacExportObservation.download_version == revision, TacExportObservation.reason.is_(None),
        TacExportObservation.status == "REBUILT",
    ))
    return [{"driver_id": row.driver_id, "driver_name": json.loads(row.final_json)["driver_name"]} for row in rows]


def confirm(db, project, driver_id, revision, reason):
    result = db.execute(update(TacExportObservation).where(
        TacExportObservation.project_id == project.id, TacExportObservation.plan_date == project.plan_date,
        TacExportObservation.driver_id == driver_id, TacExportObservation.download_version == revision,
        TacExportObservation.status == "REBUILT",
    ).values(reason=reason))
    if not result.rowcount:
        return False
    db.execute(update(TacRouteSnapshot).where(
        TacRouteSnapshot.project_id == project.id, TacRouteSnapshot.plan_date == project.plan_date,
        TacRouteSnapshot.driver_id == driver_id, TacRouteSnapshot.download_version == revision
    ).values(reason=reason))
    db.commit()
    return True


def daily_summary(db, day, project_id=None):
    stmt = select(TacExportObservation.project_id, TacExportObservation.download_version,
                  TacExportObservation.status, TacExportObservation.reason).where(TacExportObservation.plan_date == day)
    if project_id is not None:
        stmt = stmt.where(TacExportObservation.project_id == project_id)
    batches = defaultdict(list)
    for project, revision, status, reason in db.execute(stmt):
        batches[project, revision].append((status, reason))

    def summarize_batch(rows):
        statuses = Counter(status for status, _ in rows)
        n = sum(statuses[category] for category in COMPARABLE)
        reasons = Counter(reason or "unanswered" for status, reason in rows if status == "REBUILT")
        answered = reasons["temporary_exception"] + reasons["window"] + reasons["corridor"]
        return {"observed_routes": len(rows), "comparable_routes": n,
                "counts": {category: statuses[category] for category in COMPARABLE},
                "shares": {category: statuses[category]/n if n else None for category in COMPARABLE},
                "excluded": {k: v for k, v in sorted(statuses.items()) if k not in COMPARABLE},
                "rebuilt_reasons": dict(sorted(reasons.items())),
                "temporary_exception_share": reasons["temporary_exception"]/answered if answered else None}

    all_rows = [row for rows in batches.values() for row in rows]
    return {"plan_date": day, "batch_count": len(batches), **summarize_batch(all_rows),
            "batches": [{"project_id": pid, "export_version": revision, **summarize_batch(rows)}
                        for (pid, revision), rows in sorted(batches.items())]}
