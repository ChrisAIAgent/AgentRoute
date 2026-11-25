import json
from contextlib import contextmanager

from sqlalchemy import delete, select, update

from app.errors import AppError
from app.models import PlanningDocument, PlanningRegion, timestamp


@contextmanager
def transaction(db):
    if db.in_transaction():
        db.rollback()
    with db.begin():
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
        yield


def expected_version(header):
    if header is None:
        raise AppError(428, 'VERSION_REQUIRED', '缺少 If-Match，请刷新后重试')
    try:
        return int(header.strip('"'))
    except ValueError:
        raise AppError(422, 'E_VALIDATION', 'If-Match 必须为规划文档版本整数')


def claim_version(db, document_id, header):
    document, _ = get_document(db, document_id, serialized=False)
    expected = expected_version(header)
    if document.version != expected:
        raise AppError(409, 'VERSION_CONFLICT', '规划文档已被其他窗口修改，请刷新')
    result = db.execute(update(PlanningDocument)
                        .where(PlanningDocument.id == document_id, PlanningDocument.version == expected)
                        .values(version=PlanningDocument.version + 1, updated_at=timestamp()))
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, 'VERSION_CONFLICT', '规划文档已被其他窗口修改，请刷新')
    return document


def serialize(document, regions):
    result = {column.name: getattr(document, column.name) for column in document.__table__.columns}
    result['regions'] = [
        {
            'route_no': region.route_no,
            'driver_name': region.driver_name,
            'plate': region.plate,
            'departure': region.departure,
            'estimated_stop_count': region.estimated_stop_count,
            'estimated_load': region.estimated_load,
            'geometry': json.loads(region.geometry),
        }
        for region in regions
    ]
    return result


def get_document(db, document_id, *, serialized=True):
    document = db.get(PlanningDocument, document_id)
    if document is None:
        raise AppError(404, 'E_NOT_FOUND', '规划文档不存在')
    regions = list(db.scalars(select(PlanningRegion)
                              .where(PlanningRegion.document_id == document_id)
                              .order_by(PlanningRegion.seq, PlanningRegion.id)))
    return serialize(document, regions) if serialized else (document, regions)


def list_documents(db):
    documents = list(db.scalars(select(PlanningDocument).order_by(PlanningDocument.updated_at.desc())))
    return [{column.name: getattr(document, column.name) for column in document.__table__.columns}
            for document in documents]


def validate_regions(regions):
    route_numbers = [region.route_no for region in regions]
    if len(route_numbers) != len(set(route_numbers)):
        raise AppError(422, 'E_VALIDATION', '区域路线号不能重复')


def replace_regions(db, document_id, regions):
    db.execute(delete(PlanningRegion).where(PlanningRegion.document_id == document_id))
    for seq, region in enumerate(regions):
        db.add(PlanningRegion(
            document_id=document_id,
            route_no=region.route_no,
            driver_name=region.driver_name,
            plate=region.plate,
            departure=region.departure,
            estimated_stop_count=region.estimated_stop_count,
            estimated_load=region.estimated_load,
            geometry=json.dumps(region.geometry.model_dump(mode='json'), ensure_ascii=False, separators=(',', ':')),
            seq=seq,
        ))


def create_document(db, data, actor='human'):
    with transaction(db):
        document = PlanningDocument(
            name=data.name,
            plan_date=data.plan_date.isoformat() if data.plan_date else None,
            trip=data.trip,
            created_by=actor,
            updated_by=actor,
        )
        db.add(document)
        db.flush()
        validate_regions(data.regions)
        replace_regions(db, document.id, data.regions)
        db.flush()
        return serialize(document, list(db.scalars(select(PlanningRegion)
                                                   .where(PlanningRegion.document_id == document.id)
                                                   .order_by(PlanningRegion.seq, PlanningRegion.id))))


def update_document(db, document_id, data, header, actor='human', *, confirm=False):
    with transaction(db):
        document = claim_version(db, document_id, header)
        if data.name is not None:
            document.name = data.name
        if data.plan_date is not None:
            document.plan_date = data.plan_date.isoformat()
        if data.trip is not None:
            document.trip = data.trip
        if data.regions is not None:
            validate_regions(data.regions)
            replace_regions(db, document_id, data.regions)
        document.updated_by = actor
        document.updated_at = timestamp()
        if confirm:
            document.status = 'confirmed'
        elif data.regions is not None or data.name is not None or data.plan_date is not None or data.trip is not None:
            document.status = 'draft'
        db.flush()
        regions = list(db.scalars(select(PlanningRegion)
                                  .where(PlanningRegion.document_id == document_id)
                                  .order_by(PlanningRegion.seq, PlanningRegion.id)))
        return serialize(document, regions)


def confirm_document(db, document_id, header, actor='human'):
    with transaction(db):
        document = claim_version(db, document_id, header)
        document.status = 'confirmed'
        document.updated_by = actor
        document.updated_at = timestamp()
        db.flush()
        regions = list(db.scalars(select(PlanningRegion)
                                  .where(PlanningRegion.document_id == document_id)
                                  .order_by(PlanningRegion.seq, PlanningRegion.id)))
        return serialize(document, regions)


def delete_document(db, document_id, header):
    with transaction(db):
        claim_version(db, document_id, header)
        db.delete(db.get(PlanningDocument, document_id))


def preview_document(db, document_id, data):
    current = get_document(db, document_id)
    if current['version'] != data.expected_version:
        raise AppError(409, 'VERSION_CONFLICT', '预览基于旧版本，请刷新后重试')
    validate_regions(data.regions)
    before = {region['route_no']: region for region in current['regions']}
    after = {region.route_no: region.model_dump(mode='json') for region in data.regions}
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(route_no for route_no in set(before) & set(after) if before[route_no] != after[route_no])
    warnings = []
    if not after:
        warnings.append('规划文档还没有区域')
    return {
        'base_version': current['version'],
        'proposed_version': current['version'] + 1,
        'changes': {'added': added, 'removed': removed, 'changed': changed},
        'warnings': warnings,
        'document': {**current, 'version': current['version'] + 1, 'regions': list(after.values())},
    }
