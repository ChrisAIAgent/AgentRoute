import csv
import io
import zipfile

from test_jobs import load_small
from test_local_routes import action, active, visits


def test_one_review_per_download_copies_engine_and_export_orders(client, project, small_snapshot):
    load_small(client, project, small_snapshot)
    draft = active(client, project)
    driver = draft["drivers"][0]["id"]
    ids = [row["visit_id"] for row in draft["unserved"][:4]]
    optimized = action(client, draft, "steps", {
        "moves": [{"visit_id": vid, "driver_id": driver} for vid in ids], "optimize": True,
    })
    engine_order = visits(optimized["drivers"][0])
    edited = action(client, optimized, "steps", {
        "moves": [{"visit_id": engine_order[0], "driver_id": driver, "position": None}],
    })
    base = f"/api/projects/{project['id']}"
    download = client.get(f"{base}/export/solution")
    assert download.is_success
    assert all(len(row) == 31 for row in csv.reader(io.StringIO(download.text)))
    token = download.headers["X-Dispatch-Engine-Review"]
    zipped = client.get(f"{base}/export/all")
    assert zipped.headers["X-Dispatch-Engine-Review"] == token
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:
        name = next(name for name in archive.namelist() if "solution" in name)
        assert archive.read(name) == download.content
    assert client.get(f"{base}/export/summary").headers.get("X-Dispatch-Engine-Review") is None
    url = f"{base}/engine-reviews/{token}"
    review = client.get(url).json()
    assert review["project_name"] == project["name"]
    assert review["version_no"] == edited["version_no"]
    route, = review["routes"]
    assert route["engine"] == {"name": "ChrisDispatchEngine", "version": "v1.0"}
    assert [s["id"] for s in route["engine_route"]["stops"]] == engine_order
    assert [s["id"] for s in route["exported"]["stops"]] == [*engine_order[1:], engine_order[0]]
    feedback = {"entries": [{"driver_id": driver, "rating": "minor", "notes": "首站放到最后"}]}
    assert client.post(url, json=feedback).json()["submission"] == feedback["entries"]
    assert client.post(url, json=feedback).status_code == 409
    assert client.get(f"{base}/export/solution").headers["X-Dispatch-Engine-Review"] == token
    assert client.get(url).json()["submission"] == feedback["entries"]
    assert active(client, project)["id"] == edited["id"]
    assert client.get(f"/api/projects/{project['id']+999}/engine-reviews/{token}").status_code == 404


def test_route_with_no_engine_evidence_accepts_comment_only(client, project, small_snapshot):
    load_small(client, project, small_snapshot)
    draft = active(client, project)
    driver = draft["drivers"][0]["id"]
    vid = draft["unserved"][0]["visit_id"]
    action(client, draft, "steps", {"moves": [{"visit_id": vid, "driver_id": driver}]})
    base = f"/api/projects/{project['id']}"
    token = client.get(f"{base}/export/solution").headers["X-Dispatch-Engine-Review"]
    url = f"{base}/engine-reviews/{token}"
    assert client.get(url).json()["routes"][0]["engine"] is None
    assert client.post(url, json={"entries": [{"driver_id": driver, "rating": "exact"}]}).status_code == 422
    response = client.post(url, json={"entries": [{"driver_id": driver, "notes": "人工安排"}]})
    assert response.is_success
