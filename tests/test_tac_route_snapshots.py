import json

from app.models import Project, Solution, TacRouteSnapshot, timestamp
from app.services import route_snapshots
from app.services.projects import serialize
from app.services.solutions import read_solution
from tests.test_tac_api import seed_tac_project


def test_export_keeps_first_tac_snapshot_and_only_prompts_for_rebuilt(client, monkeypatch):
    pid = seed_tac_project(client)
    sessions = client.app.state.sessions
    with sessions.begin() as db:
        project = db.get(Project, pid)
        snapshot = json.loads(db.get(Solution, 1).options)["_snapshot"]
        driver = read_solution(db, 1)["drivers"][0]
        analysis = {
            "pipeline_version": 1, "solution_id": 1, "project_version": project.version,
            "best_candidate_id": "c1", "measurement": {"source": "osrm", "degraded": None, "fallback_cells": 0},
            "candidates": [{"candidate_id": "c1", "order": [3, 2, 1], "risk": {}}],
        }
        route_snapshots.freeze_initial(db, project, driver, snapshot, analysis)
        analysis["candidates"][0]["order"] = [2, 3, 1]
        route_snapshots.freeze_initial(db, project, driver, snapshot, analysis)
        revision, day = project.version, project.plan_date
    key = (pid, day, 1)
    url = f"/api/projects/{pid}/export"
    feedback_url = f"{url}/feedback/{revision}"

    monkeypatch.setattr(route_snapshots, "load_topology", lambda *args, **kwargs: None)
    monkeypatch.setattr(route_snapshots, "build_matrix", lambda *_: {
        "source": "osrm", "travel": [[0 if a == b else 2 for b in range(4)] for a in range(4)],
        "metres": [[0 if a == b else 1000 for b in range(4)] for a in range(4)],
    })
    assert client.get(f"{url}/summary").status_code == 200
    assert client.get(feedback_url).json() == []
    downloaded = client.get(f"{url}/solution")
    assert downloaded.status_code == 200
    assert downloaded.headers["X-Dispatch-Export-Version"] == str(revision)
    assert len(downloaded.content.splitlines()[0].split(b",")) == 31
    with sessions() as db:
        stored = db.get(TacRouteSnapshot, key)
        final = json.loads(stored.final_json)
        assert json.loads(stored.initial_json)["order"] == [3, 2, 1]
        assert final["order"] == [1, 2, 3] and final["status"] == "REBUILT"
        assert final["delta"]["duration_min"] == 0
    assert client.get(feedback_url).json() == [{"driver_id": 1, "driver_name": "MTL-Reda-2"}]
    assert client.patch(f"{feedback_url}/1", json={"reason": "temporary_exception"}).status_code == 200
    assert client.get(f"{url}/solution").content == downloaded.content
    assert client.get(feedback_url).json() == []
    with sessions() as db:
        assert db.get(TacRouteSnapshot, key).reason == "temporary_exception"
    stats = client.get(f"{url}/observations").json()
    assert stats["counts"] == {"EXACT": 0, "SKELETON": 0, "REBUILT": 1}
    assert stats["batch_count"] == 1 and stats["observed_routes"] == 1
    assert stats["rebuilt_reasons"] == {"temporary_exception": 1}
    assert stats["temporary_exception_share"] == 1
    assert client.get(f"/api/projects/export-observations/{day}").json() == stats
    assert client.get("/api/solutions/1").json()["id"] == 1


def test_shadow_counts_distinct_versions_and_discloses_missing_baseline(client, monkeypatch):
    pid = seed_tac_project(client)
    url = f"/api/projects/{pid}/export"
    assert client.get(f"{url}/solution").status_code == 200
    no_initial = client.get(f"{url}/observations").json()
    assert no_initial["excluded"] == {"NO_INITIAL": 1}
    assert no_initial["comparable_routes"] == 0 and no_initial["shares"]["EXACT"] is None
    sessions = client.app.state.sessions
    with sessions.begin() as db:
        project = db.get(Project, pid)
        snapshot = json.loads(db.get(Solution, 1).options)["_snapshot"]
        plan = read_solution(db, 1)
        driver = plan["drivers"][0]
        analysis = {"pipeline_version":1, "solution_id":1, "project_version":project.version,
                    "best_candidate_id":"new", "measurement":{"source":"osrm","degraded":None,"fallback_cells":0},
                    "candidates":[{"candidate_id":"new","order":[1,3,2],"risk":{}}]}
        route_snapshots.freeze_initial(db, project, driver, snapshot, analysis)
        project_data = serialize(project)
    monkeypatch.setattr(route_snapshots, "load_topology", lambda *args, **kwargs: None)
    monkeypatch.setattr(route_snapshots, "build_matrix", lambda *_: {
        "source": "osrm", "travel": [[2] * 4 for _ in range(4)], "metres": [[1000] * 4 for _ in range(4)],
    })
    assert client.get(f"{url}/solution").status_code == 200
    plan["project_version"] += 1
    driver["steps"][2]["visit_id"], driver["steps"][3]["visit_id"] = (3, 2)
    route_snapshots.record_download(sessions, project_data, plan, snapshot, timestamp())
    stats = client.get(f"{url}/observations").json()
    assert stats["batch_count"] == 2 and stats["comparable_routes"] == 2
    assert stats["counts"] == {"EXACT": 1, "SKELETON": 1, "REBUILT": 0}
    assert stats["shares"] == {"EXACT": .5, "SKELETON": .5, "REBUILT": 0}
    assert client.get(f"{url}/feedback/{plan['project_version']}").json() == []
