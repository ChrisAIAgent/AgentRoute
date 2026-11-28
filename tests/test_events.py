"""Deterministic checks for the SSE push bus and the per-project events endpoint."""
import asyncio
import threading

from app.services.events import EventBus


def test_event_bus_bridges_sync_publish_to_async_queue():
    async def scenario():
        bus = EventBus()
        bus.bind_loop(asyncio.get_running_loop())
        queue = bus.subscribe(1)
        # Publish from a worker thread, exactly like a sync write route in the threadpool.
        await asyncio.get_running_loop().run_in_executor(None, bus.publish, 1, {"pid": 1})
        data = await asyncio.wait_for(queue.get(), 2)
        assert '"pid"' in data and "1" in data
        bus.unsubscribe(1, queue)
        assert 1 not in bus._subscribers
        # Publishing with no subscribers and no loop must be a no-op, never raise.
        bus.publish(1, {"pid": 1})
        EventBus().publish(99)

    asyncio.run(scenario())


def test_event_bus_isolates_tac_channel_from_project_channel():
    async def scenario():
        bus = EventBus()
        bus.bind_loop(asyncio.get_running_loop())
        project_queue = bus.subscribe(7)
        tac_queue = bus.subscribe('tac:7')

        bus.publish('tac:7', {'pid': 7, 'tac_run_id': 'run-1'})
        await asyncio.sleep(0)
        assert 'tac_run_id' in await asyncio.wait_for(tac_queue.get(), 1)
        assert project_queue.empty(), 'TAC activity must not refresh useSolution'

        bus.publish(7, {'pid': 7})
        await asyncio.sleep(0)
        assert '"pid"' in await asyncio.wait_for(project_queue.get(), 1)
        assert tac_queue.empty(), 'project activity must not enter the TAC stream'
        bus.unsubscribe(7, project_queue)
        bus.unsubscribe('tac:7', tac_queue)
        assert not bus._subscribers

    asyncio.run(scenario())


def test_sse_endpoint_pushes_on_agent_activity_write(client, project):
    pid = project["id"]
    connected = threading.Event()
    received = []

    def reader():
        with client.stream("GET", f"/api/projects/{pid}/events") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            for line in response.iter_lines():
                if line.startswith(": connected"):
                    connected.set()
                elif line.startswith("data:"):
                    received.append(line)
                    break

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert connected.wait(5), "SSE stream did not open"
    response = client.put(f"/api/projects/{pid}/agent-activity", json={"phase": "preparing"})
    assert response.status_code == 200, response.text
    thread.join(5)
    assert not thread.is_alive(), "SSE reader did not receive a pushed event"
    assert received, "no SSE data event received after write"
    assert f'"pid": {pid}' in received[0] or f'"pid":{pid}' in received[0]


def test_sse_endpoint_pushes_on_project_patch(client, project):
    pid = project["id"]
    connected = threading.Event()
    received = []

    def reader():
        with client.stream("GET", f"/api/projects/{pid}/events") as response:
            for line in response.iter_lines():
                if line.startswith(": connected"):
                    connected.set()
                elif line.startswith("data:"):
                    received.append(line)
                    break

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert connected.wait(5), "SSE stream did not open"
    version = client.get(f"/api/projects/{pid}").json()["version"]
    response = client.patch(f"/api/projects/{pid}", json={"name": "改名验证"},
                            headers={"If-Match": str(version)})
    assert response.status_code == 200, response.text
    thread.join(5)
    assert received, "no SSE data event received after project patch"


def test_sse_endpoint_rejects_unknown_project(client):
    response = client.get("/api/projects/999999/events")
    assert response.status_code == 404
    assert response.json()["code"] == "E_NOT_FOUND"


def test_sse_pushes_on_step_move_and_plan_updates(client, project, small_snapshot):
    from test_jobs import load_small, wait_job

    pid = project["id"]
    load_small(client, project, small_snapshot)
    started = client.post(f"/api/projects/{pid}/solve", json={"options": {"time_limit_s": 1}})
    assert started.status_code == 202, started.text
    job = wait_job(client, started.json()["job_id"])
    assert job.status_code == 200, job.text
    sid = job.json()["result"]["solution_id"]
    plan = client.get(f"/api/solutions/{sid}").json()
    source = next(d for d in plan["drivers"] if d["number_of_stops"] >= 1)
    target = next(d for d in plan["drivers"] if d["id"] != source["id"] and not d.get("is_placeholder"))
    vid = next(s["visit_id"] for s in source["steps"] if s["visit_id"] is not None)

    connected = threading.Event()
    received = []

    def reader():
        with client.stream("GET", f"/api/projects/{pid}/events") as response:
            for line in response.iter_lines():
                if line.startswith(": connected"):
                    connected.set()
                elif line.startswith("data:"):
                    received.append(line)
                    break

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert connected.wait(5), "SSE stream did not open"
    version = client.get(f"/api/projects/{pid}").json()["version"]
    moved = client.patch(f"/api/solutions/{sid}/steps",
                         json={"moves": [{"visit_id": vid, "driver_id": target["id"], "position": 1}], "optimize": False},
                         headers={"If-Match": str(version)})
    assert moved.status_code == 200, moved.text
    thread.join(5)
    assert received, "no SSE event pushed after step move"
    # The pushed viewer re-fetches and sees the stop under its new driver.
    after = client.get(f"/api/solutions/{moved.json()['id']}").json()
    target_after = next(d for d in after["drivers"] if d["id"] == target["id"])
    assert vid in [s["visit_id"] for s in target_after["steps"]]