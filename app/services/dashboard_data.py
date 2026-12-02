"""Read-only dashboard aggregation for the current ChrisDispatch project state."""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from pathlib import Path

from app import cities


CITY_RULES = [
    ("project_name", r"蒙特利尔|Montreal|Montréal|MTL", "Montreal", "QC", "MTL"),
    ("project_name", r"多伦多|Toronto|TRT", "Toronto", "ON", "TRT"),
    ("driver_prefix", r"^MTL-", "Montreal", "QC", "MTL"),
    ("driver_prefix", r"^TRT-", "Toronto", "ON", "TRT"),
    ("visit_state", r"^(QC|QUÉBEC|QUEBEC)$", "Montreal", "QC", "MTL"),
    ("visit_state", r"^(ON|ONTARIO)$", "Toronto", "ON", "TRT"),
]
DRIVER_MERGE_RE = re.compile(r"^(?P<base>.+)-2$")

# 测试/沙盘项目不进入运营看板。判据用项目名，不按城市过滤，
# 这样将来多伦多/渥太华出现真实业务项目时仍会自动纳入。
# 中文「测试」可直接匹配（如「蒙特利尔测试项目A」）；英文 test/demo 需词边界，
# 避免误伤 latest 之类的项目名。按项目名而非城市过滤，其他城市的真实项目仍会纳入。
TEST_PROJECT_RE = re.compile(r"OSRM\s*测试|测试|(?:^|[-_\s])(?:test|demo)(?:[-_\s]|$)", re.I)


def is_test_project(name: str | None) -> bool:
    return bool(TEST_PROJECT_RE.search(name or ""))


def canonical_driver(name: str) -> str:
    match = DRIVER_MERGE_RE.match(name or "")
    if not match:
        return name or ""
    base = match.group("base")
    return base if base and not base.endswith("-") else name


def resolve_city(project_name: str, driver_name: str, visit_state: str) -> dict[str, str]:
    candidates = {
        "project_name": project_name or "",
        "driver_prefix": driver_name or "",
        "visit_state": (visit_state or "").strip(),
    }
    for source, pattern, city, province, code in CITY_RULES:
        if re.search(pattern, candidates[source], re.I):
            return {"city": city, "province": province, "city_code": code}
    return {"city": "未分类", "province": "未知", "city_code": "UNK"}


# Historical dashboard codes kept for continuity; new cities derive theirs.
DASHBOARD_CITY_CODES = {"montreal": "MTL", "toronto": "TRT"}


def resolve_explicit_city(city_code: str | None) -> dict[str, str] | None:
    """Authoritative city from project.city_code; None keeps legacy name rules."""
    city = cities.city_or_none(city_code) if city_code else None
    if city is None:
        return None
    return {
        "city": city["name_en"],
        "province": city["province"].upper(),
        "city_code": DASHBOARD_CITY_CODES.get(city["code"], city["code"][:3].upper()),
    }


def resolve_project_city(city_code: str | None, project_name: str, driver_name: str,
                         visit_state: str) -> dict[str, str]:
    return resolve_explicit_city(city_code) or resolve_city(project_name, driver_name, visit_state)


def _list_length(raw: str | None) -> int:
    try:
        value = json.loads(raw or "[]")
        return len(value) if isinstance(value, list) else 0
    except (TypeError, ValueError):
        return 0


def _dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def collect_dashboard_data(connection: sqlite3.Connection, db_path: Path,
                           include_test_projects: bool = False, project_filter=None) -> dict:
    """Build current project summaries and route metrics from one read snapshot."""
    project_rows = connection.execute(
        "SELECT id, name, plan_date, timezone, distance_unit, active_solution_id, city_code "
        "FROM project ORDER BY plan_date, id"
    ).fetchall()

    projects: list[dict] = []
    rows: list[dict] = []
    quality_notes: list[dict] = []
    excluded_projects: list[dict] = []
    project_query = connection.execute

    for project_row in project_rows:
        project = dict(project_row)
        if project_filter and not project_filter(project['id'], project.get('city_code')):
            continue
        if not include_test_projects and is_test_project(project["name"]):
            excluded_projects.append({
                "id": project["id"],
                "name": project["name"],
                "date": project["plan_date"],
                "city_code": project["city_code"],
                "reason": "test_project_name",
            })
            continue
        project_id = project["id"]
        solution = None
        active_solution_id = project["active_solution_id"]
        if active_solution_id is not None:
            solution = _dict(project_query(
                "SELECT id, project_id, version_no, status, unserved FROM solution "
                "WHERE id=? AND project_id=?",
                (active_solution_id, project_id),
            ).fetchone())

        visit_count = project_query(
            "SELECT COUNT(*) FROM visit WHERE project_id=?", (project_id,)
        ).fetchone()[0]
        roster_count = project_query(
            "SELECT COUNT(*) FROM driver WHERE project_id=?", (project_id,)
        ).fetchone()[0]
        state_row = project_query(
            "SELECT v.state FROM visit v "
            "JOIN step s ON s.visit_id=v.id "
            "WHERE v.project_id=? AND v.state IS NOT NULL AND v.state<>'' "
            "AND s.solution_id=? LIMIT 1" if solution else
            "SELECT state FROM visit WHERE project_id=? AND state IS NOT NULL AND state<>'' LIMIT 1",
            (project_id, solution["id"]) if solution else (project_id,),
        ).fetchone()
        visit_state = state_row[0] if state_row else ""
        project_city = resolve_project_city(project.get("city_code"), project["name"], "", visit_state)
        unserved_orders = _list_length(solution["unserved"]) if solution else 0
        project_summary = {
            "id": project_id,
            "name": project["name"],
            "date": project["plan_date"],
            "timezone": project["timezone"],
            "city": project_city["city"],
            "province": project_city["province"],
            "city_code": project_city["city_code"],
            "active_solution_id": solution["id"] if solution else None,
            "solution_version": solution["version_no"] if solution else None,
            "solution_status": solution["status"] if solution else "no_solution",
            "has_solution": bool(solution),
            "visit_count": int(visit_count),
            "roster_driver_count": int(roster_count),
            "routed_driver_count": 0,
            "stop_count": 0,
            "unserved_orders": unserved_orders,
        }

        if solution is None:
            quality_notes.append({
                "project_id": project_id,
                "project_name": project["name"],
                "date": project["plan_date"],
                "code": "no_active_solution",
                "note": "项目没有当前有效方案；项目计数保留，配送指标为零。",
            })
            projects.append(project_summary)
            continue

        route_sql = """
        SELECT d.id AS driver_id, d.name AS driver_raw,
               COUNT(CASE WHEN s.visit_id IS NOT NULL AND s.stop_number NOT IN (0,999) THEN 1 END) AS stops,
               SUM(CASE WHEN s.visit_id IS NOT NULL AND s.stop_number NOT IN (0,999)
                        THEN COALESCE(s.load,0) ELSE 0 END) AS boxes,
               SUM(CASE WHEN s.distance_m IS NOT NULL AND s.distance_m > 0
                        THEN s.distance_m ELSE 0 END) AS distance_m,
               SUM(CASE WHEN s.distance_m IS NOT NULL AND s.distance_m < 0 THEN 1 ELSE 0 END) AS negative_distance,
               MAX(CASE WHEN s.visit_id IS NOT NULL THEN s.finish_min END) AS max_finish,
               MIN(CASE WHEN s.visit_id IS NOT NULL THEN s.start_min END) AS min_start,
               MAX(CASE WHEN s.visit_id IS NOT NULL THEN s.arrival_min END) AS max_arrival,
               MIN(CASE WHEN s.visit_id IS NOT NULL THEN s.arrival_min END) AS min_arrival,
               SUM(CASE WHEN v.tw_end IS NOT NULL AND s.start_min IS NOT NULL AND s.start_min > v.tw_end
                        THEN s.start_min - v.tw_end ELSE 0 END) AS late_minutes,
               SUM(CASE WHEN v.tw_end IS NOT NULL AND s.start_min IS NOT NULL AND s.start_min > v.tw_end
                        THEN 1 ELSE 0 END) AS late_count
        FROM step s
        JOIN driver d ON d.id=s.driver_id AND d.project_id=?
        LEFT JOIN visit v ON v.id=s.visit_id AND v.project_id=?
        WHERE s.solution_id=?
        GROUP BY d.id,d.name
        ORDER BY d.id
        """
        route_drivers = project_query(
            route_sql, (project_id, project_id, solution["id"])
        ).fetchall()

        for driver_row in route_drivers:
            raw = dict(driver_row)
            if not raw["stops"]:
                continue
            driver_raw = raw["driver_raw"] or ""
            driver = canonical_driver(driver_raw)
            city = resolve_project_city(project.get("city_code"), project["name"], driver, visit_state)
            if raw["max_finish"] is not None and raw["min_start"] is not None:
                elapsed_minutes = raw["max_finish"] - raw["min_start"]
                hours_basis = "finish_start"
            else:
                elapsed_minutes = (raw["max_arrival"] or 0) - (raw["min_arrival"] or 0)
                hours_basis = "arrival"

            flags = []
            if solution["status"] == "edited":
                flags.append("solution_edited")
            elif solution["status"] == "draft":
                flags.append("solution_draft")
            if raw["negative_distance"]:
                flags.append("negative_distance_clamped")
            if raw["stops"] < 20:
                flags.append("sparse_data")
            if city["city_code"] == "UNK":
                flags.append("city_unresolved")

            rows.append({
                "project_id": project_id,
                "project_name": project["name"],
                "date": project["plan_date"],
                "city": city["city"],
                "province": city["province"],
                "city_code": city["city_code"],
                "driver_id": raw["driver_id"],
                "driver_raw": driver_raw,
                "driver": driver,
                "driver_key": driver,
                "solution_id": solution["id"],
                "solution_version": solution["version_no"],
                "solution_status": solution["status"],
                "source": "active_project_solution",
                "hours_basis": hours_basis,
                "stops": int(raw["stops"]),
                "boxes": int(raw["boxes"] or 0),
                "distance_km": round(max(0, raw["distance_m"] or 0) / 1000.0, 6),
                "hours": round(max(0, elapsed_minutes) / 60.0, 6),
                "late_minutes": int(raw["late_minutes"] or 0),
                "late_count": int(raw["late_count"] or 0),
                "unserved_orders": unserved_orders,
                "unserved_scope": "project",
                "data_quality": flags,
            })
            project_summary["stop_count"] += int(raw["stops"])
            project_summary["routed_driver_count"] += 1
            if project_city["city_code"] == "UNK" and city["city_code"] != "UNK":
                project_summary["city"] = city["city"]
                project_summary["province"] = city["province"]
                project_summary["city_code"] = city["city_code"]

        projects.append(project_summary)

    return {
        "rows": rows,
        "projects": projects,
        "meta": {
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "db": {"mode": "ro", "query_only": True},
            "project_count": len(projects),
            "route_row_count": len(rows),
            "quality_notes": quality_notes,
            "excluded_projects": excluded_projects,
            "excluded_project_ids": [p["id"] for p in excluded_projects],
            "excluded_project_count": len(excluded_projects),
            "test_project_rule": TEST_PROJECT_RE.pattern,
            "city_rules": [
                {"match": source, "pattern": pattern, "city": city,
                 "province": province, "city_code": code}
                for source, pattern, city, province, code in CITY_RULES
            ],
            "driver_merge": {
                "rule": "同日期、同城市下，司机名末尾 -2 归并到基础姓名",
                "regex": DRIVER_MERGE_RE.pattern,
            },
            "selection": "all_existing_projects_current_active_solution_excluding_tests",
        },
    }


def load_dashboard_data(db_path: Path, include_test_projects: bool = False, project_filter=None) -> dict:
    if not db_path.is_file():
        raise FileNotFoundError("本地 ChrisDispatch 数据库不存在")
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("BEGIN")
        return collect_dashboard_data(connection, db_path.resolve(), include_test_projects, project_filter)
    finally:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        connection.close()
