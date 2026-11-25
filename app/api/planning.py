import asyncio

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from app.db import get_db
from app.schemas import (
    PlanningAgentRequest,
    PlanningDocumentCreate,
    PlanningDocumentPatch,
)
from app.services import planning

router = APIRouter(prefix='/api/planning')


def publish_planning(request: Request, document_id: int, version: int, actor: str):
    request.app.state.events.publish(f'planning:{document_id}', {
        'type': 'planning.updated',
        'document_id': document_id,
        'version': version,
        'actor': actor,
    })


def publish_planning_list(request: Request, action: str, document_id: int):
    request.app.state.events.publish('planning:list', {
        'type': 'planning.list.updated',
        'action': action,
        'document_id': document_id,
    })


@router.get('/documents')
def list_documents(db=Depends(get_db)):
    return {'items': planning.list_documents(db)}


@router.post('/documents', status_code=201)
def create_document(data: PlanningDocumentCreate, request: Request, db=Depends(get_db)):
    result = planning.create_document(db, data)
    publish_planning(request, result['id'], result['version'], result['updated_by'])
    publish_planning_list(request, 'created', result['id'])
    return result


@router.get('/documents/{document_id}')
def read_document(document_id: int, db=Depends(get_db)):
    return planning.get_document(db, document_id)


@router.patch('/documents/{document_id}')
def patch_document(document_id: int, data: PlanningDocumentPatch, request: Request,
                   if_match: str | None = Header(None), db=Depends(get_db)):
    result = planning.update_document(db, document_id, data, if_match, data.actor)
    publish_planning(request, document_id, result['version'], result['updated_by'])
    return result


@router.delete('/documents/{document_id}', status_code=204)
def delete_document(document_id: int, request: Request,
                    if_match: str | None = Header(None), db=Depends(get_db)):
    planning.delete_document(db, document_id, if_match)
    publish_planning(request, document_id, 0, 'human')
    publish_planning_list(request, 'deleted', document_id)


@router.post('/documents/{document_id}/confirm')
def confirm_document(document_id: int, request: Request,
                     if_match: str | None = Header(None), db=Depends(get_db)):
    result = planning.confirm_document(db, document_id, if_match)
    publish_planning(request, document_id, result['version'], result['updated_by'])
    return result


@router.post('/documents/{document_id}/agent/preview')
def agent_preview(document_id: int, data: PlanningAgentRequest, db=Depends(get_db)):
    return planning.preview_document(db, document_id, data)


@router.post('/documents/{document_id}/agent/apply')
def agent_apply(document_id: int, data: PlanningAgentRequest, request: Request,
                if_match: str | None = Header(None), db=Depends(get_db)):
    patch = PlanningDocumentPatch(regions=data.regions, actor=data.actor)
    result = planning.update_document(db, document_id, patch, if_match, data.actor)
    publish_planning(request, document_id, result['version'], result['updated_by'])
    return result


@router.get('/events')
async def planning_events(request: Request):
    bus = request.app.state.events
    queue = bus.subscribe('planning:list')

    async def stream():
        try:
            yield ': connected\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ': ping\n\n'
                else:
                    yield f'data: {data}\n\n'
        finally:
            bus.unsubscribe('planning:list', queue)

    return StreamingResponse(
        stream(),
        media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )


@router.get('/documents/{document_id}/events')
async def document_events(document_id: int, request: Request):
    with request.app.state.sessions() as db:
        planning.get_document(db, document_id)
    bus = request.app.state.events
    queue = bus.subscribe(f'planning:{document_id}')

    async def stream():
        try:
            yield ': connected\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ': ping\n\n'
                else:
                    yield f'data: {data}\n\n'
        finally:
            bus.unsubscribe(f'planning:{document_id}', queue)

    return StreamingResponse(
        stream(),
        media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )
