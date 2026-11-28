import asyncio
import json

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.db import get_db
from app.models import Project
from app.schemas import TacApply, TacKeep, TacModelConfig, TacStart
from app.services import model_provider
from app.services.projects import get_project
from app.api.events import publish_project


router = APIRouter(prefix='/api/projects')
model_router = APIRouter(prefix='/api/tac/model')


def user_key(request: Request):
    return (request.headers.get('X-TAC-User') or 'local').strip()[:80] or 'local'


@router.get('/{pid}/tac/status')
def status(pid: int, request: Request, db=Depends(get_db)):
    get_project(db, pid)
    return request.app.state.tac.status(pid)


@router.post('/{pid}/tac/runs', status_code=202)
def start(pid: int, data: TacStart, request: Request, idempotency_key: str | None = Header(None)):
    identity = user_key(request)
    return request.app.state.idempotency.execute(
        idempotency_key, f'{pid}:tac:start', {'user': identity, **data.model_dump(mode='json')}, 202,
        lambda: request.app.state.tac.start(pid, identity, data),
    )


@router.get('/{pid}/tac/runs/{run_id}')
def read(pid: int, run_id: str, request: Request):
    return request.app.state.tac.get(pid, run_id, user_key(request))


@router.post('/{pid}/tac/runs/{run_id}/apply')
def apply(pid: int, run_id: str, data: TacApply, request: Request, idempotency_key: str | None = Header(None)):
    identity = user_key(request)
    result = request.app.state.idempotency.execute(
        idempotency_key, f'{pid}:tac:apply:{run_id}', {'user': identity, **data.model_dump(mode='json')}, 200,
        lambda: request.app.state.tac.apply(pid, run_id, identity, data),
    )
    publish_project(request, pid)
    return result


@router.post('/{pid}/tac/runs/{run_id}/keep')
def keep(pid: int, run_id: str, data: TacKeep, request: Request, idempotency_key: str | None = Header(None)):
    identity = user_key(request)
    return request.app.state.idempotency.execute(
        idempotency_key, f'{pid}:tac:keep:{run_id}', {'user': identity, **data.model_dump(mode='json')}, 200,
        lambda: request.app.state.tac.keep(pid, run_id, identity, data),
    )


@router.post('/{pid}/tac/runs/{run_id}/takeover')
def takeover(pid: int, run_id: str, request: Request):
    return request.app.state.tac.takeover(pid, run_id, user_key(request))


@router.get('/{pid}/tac/runs/{run_id}/events')
async def events(pid: int, run_id: str, request: Request, after: int = Query(0, ge=0)):
    identity = user_key(request)
    store = request.app.state.tac
    channel = f'tac:{pid}'
    queue = request.app.state.events.subscribe(channel)
    try:
        initial = store.events(pid, run_id, identity, after)
    except Exception:
        request.app.state.events.unsubscribe(channel, queue)
        raise
    seen = {event['seq'] for event in initial}

    async def stream():
        try:
            for event in initial:
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            yield ': connected\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ': ping\n\n'
                    continue
                payload = json.loads(message)
                if payload.get('tac_run_id') != run_id:
                    continue
                for event in store.events(pid, run_id, identity, max(seen) if seen else after):
                    if event['seq'] in seen:
                        continue
                    seen.add(event['seq'])
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            request.app.state.events.unsubscribe(channel, queue)

    return StreamingResponse(stream(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@model_router.get('')
def model_configuration():
    return model_provider.configuration()


@model_router.put('')
def update_model_configuration(data: TacModelConfig):
    return model_provider.save_configuration(data.model_dump())


@model_router.post('/test')
def test_model_configuration():
    return model_provider.connection_test()


@model_router.delete('')
def clear_model_configuration():
    return model_provider.clear_configuration()
