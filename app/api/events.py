import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.services.projects import get_project

router = APIRouter(prefix="/api")


def publish_project(request: Request, pid: int):
    request.app.state.events.publish(pid, {"pid": pid})


@router.get("/projects/{pid}/events")
async def project_events(pid: int, request: Request):
    with request.app.state.sessions() as db:
        get_project(db, pid)
    bus = request.app.state.events
    queue = bus.subscribe(pid)

    async def stream():
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                else:
                    yield f"data: {data}\n\n"
        finally:
            bus.unsubscribe(pid, queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )