"""Keep engine review data separate from dispatch operations and Agent feedback."""

import hashlib
import json
import logging

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert

from app.errors import AppError
from app.models import EngineReview, timestamp
from app.services.route_history import input_key
from app.services.driver_locations import driver_locations

LOG = logging.getLogger(__name__)


def route_view(driver, visits, project):
    steps = driver["steps"]
    stops = []
    for step in steps:
        if step["visit_id"] is None:
            continue
        visit = visits[step["visit_id"]]
        stops.append({
            "id": visit["id"], "position": step["stop_number"], "address": visit.get("address"),
            "lat": visit.get("lat"), "lng": visit.get("lng"),
            "open": visit["tw_start"], "close": visit["tw_end"],
            "arrival": step["arrival_min"], "start": step["start_min"], "finish": step["finish_min"],
            "wait": max(0, (visit["tw_start"] or 0)-step["arrival_min"]),
        })
    start, end = driver_locations(driver, project)
    return {"stops": stops, "start": start, "end": end,
            "departure": steps[0]["arrival_min"], "return_at": steps[-1]["arrival_min"]}


def sources_for_edit(snapshot, plan, previous):
    identity = plan["metrics"].get("local_engine")
    targets = set(identity["driver_ids"]) if identity else set()
    visits = {v["id"]: v for v in snapshot["visits"]}
    drivers = {d["id"]: d for d in snapshot["drivers"]}
    sources = {}
    for driver in plan["drivers"]:
        did = driver["id"]
        source = previous.get(str(did))
        if did not in targets and source is None:
            continue
        order = [s["visit_id"] for s in driver["steps"] if s["visit_id"] is not None]
        if not order:
            continue
        signature = input_key(snapshot, did, driver["steps"][0]["arrival_min"], order)
        if did in targets:
            sources[str(did)] = {
                "signature": signature,
                "engine": {"name": identity["name"], "version": identity["version"]},
                "route": route_view({**drivers[did], "steps": driver["steps"]}, visits, snapshot["project"]),
            }
        elif signature == source["signature"]:
            sources[str(did)] = source
    return sources


def key_for(project, plan, digest):
    return hashlib.sha256(json.dumps([project["id"], project["name"], project["plan_date"], plan["id"],
                                     plan["version_no"], digest],
                                    ensure_ascii=False).encode()).hexdigest()


def capture(sessions, review_id, project, plan, snapshot, sources):
    try:
        if plan["metrics"].get("local_engine") and not sources:
            sources = sources_for_edit(snapshot, plan, {})
        visits = {v["id"]: v for v in snapshot["visits"]}
        routes = []
        for driver in plan["drivers"]:
            if not driver["number_of_stops"]:
                continue
            source = sources.get(str(driver["id"]))
            exported = route_view(driver, visits, snapshot["project"])
            if source and source["signature"] != input_key(
                snapshot, driver["id"], exported["departure"], [s["id"] for s in exported["stops"]]
            ):
                source = None
            routes.append({"driver_id": driver["id"], "driver": driver["name"], "exported": exported,
                           "engine": source["engine"] if source else None,
                           "engine_route": source["route"] if source else None})
        data = {"project_name": project["name"], "plan_date": project["plan_date"], "solution_id": plan["id"],
                "version_no": plan["version_no"], "routes": routes}
        with sessions.begin() as db:
            db.execute(insert(EngineReview).values(id=review_id, project_id=project["id"],
                      snapshot=json.dumps(data, ensure_ascii=False), created_at=timestamp()).on_conflict_do_nothing())
    except Exception:
        LOG.exception("Could not save engine review %s", review_id)


def get(db, pid, review_id):
    row = db.get(EngineReview, review_id)
    if row is None or row.project_id != pid:
        raise AppError(404, "E_NOT_FOUND", "评审链接尚未生成或不属于此项目")
    return row


def read(row):
    return {**json.loads(row.snapshot), "created_at": row.created_at, "submitted_at": row.submitted_at,
            "submission": json.loads(row.submission) if row.submission else None}


def submit(db, row, entries):
    routes = {route["driver_id"]: route for route in json.loads(row.snapshot)["routes"]}
    if len({item["driver_id"] for item in entries}) != len(entries) or any(
        item["driver_id"] not in routes or (item["rating"] and not routes[item["driver_id"]]["engine"])
        or not (item["rating"] or item["notes"].strip()) for item in entries
    ):
        raise AppError(422, "E_VALIDATION", "评分车辆、引擎记录或备注无效")
    result = db.execute(update(EngineReview).where(EngineReview.id == row.id, EngineReview.submitted_at.is_(None))
                        .values(submitted_at=timestamp(), submission=json.dumps(entries, ensure_ascii=False)))
    if result.rowcount != 1:
        raise AppError(409, "E_REVIEW_SUBMITTED", "这份评审已提交")
    db.commit()
    db.refresh(row)
    return read(row)
