"""Files are private to the project API, never served from a static directory."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from uuid import uuid4

from sqlalchemy import select

from app.errors import AppError
from app.models import AuditShot
from app.services.maintenance import database_path

MAX_SHOT = 2 * 1024 * 1024
TOTAL_BYTES = 200 * 1024 * 1024
RETENTION = timedelta(days=14)


def directory(engine):
    db_path = database_path(engine)
    if not db_path:
        raise AppError(503, 'E_SHOT_STORAGE', '截图需要文件数据库')
    return db_path.parent / 'shots'


def describe(shot):
    return {k: getattr(shot, k) for k in ('id', 'review_id', 'plan_edit_id', 'milestone', 'slot',
                                           'content_type', 'byte_size', 'created_at')}


def shot_index(db, pid):
    result = {}
    for row in db.scalars(select(AuditShot).where(AuditShot.project_id == pid).order_by(AuditShot.created_at, AuditShot.id)):
        for key in (('edit', row.plan_edit_id), ('review', row.review_id)):
            if key[1] is not None:
                result.setdefault(key, []).append(describe(row))
    return result


def path_for(folder, name):
    if not re.fullmatch(r'[a-f0-9]{32}\.(?:png|jpg)', name):
        raise AppError(404, 'E_NOT_FOUND', '截图不存在')
    path = folder / name
    if path.is_symlink():
        raise AppError(404, 'E_NOT_FOUND', '截图不存在')
    return path


def save(db, folder, pid, body, mime, *, review_id, plan_edit_id, milestone, slot):
    if len(body) > MAX_SHOT:
        raise AppError(413, 'E_SHOT_SIZE', '截图最多 2 MB')
    if mime == 'image/png' and body.startswith(b'\x89PNG\r\n\x1a\n'):
        suffix = 'png'
    elif mime == 'image/jpeg' and body.startswith(b'\xff\xd8\xff'):
        suffix = 'jpg'
    else:
        raise AppError(422, 'E_SHOT_FORMAT', '仅接受真实 PNG/JPEG 截图')
    folder.mkdir(parents=True, exist_ok=True)
    identity = uuid4().hex
    path = path_for(folder, f'{identity}.{suffix}')
    tmp = path.with_suffix('.tmp')
    try:
        with tmp.open('xb') as stream:
            stream.write(body)
        tmp.replace(path)
        shot = AuditShot(id=identity, project_id=pid, review_id=review_id, plan_edit_id=plan_edit_id,
                         milestone=milestone, slot=slot, content_type=mime, file_path=path.name, byte_size=len(body))
        db.add(shot)
        db.flush()
        result = describe(shot)
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    finally:
        tmp.unlink(missing_ok=True)
    return result


def cleanup(db, folder, *, now=None, quota=TOTAL_BYTES):
    cutoff = ((now or datetime.now(timezone.utc)) - RETENTION).isoformat()
    rows = list(db.scalars(select(AuditShot).order_by(AuditShot.created_at.desc(), AuditShot.id)))
    size, removed = 0, []
    for row in rows:
        if row.created_at < cutoff or size + row.byte_size > quota:
            removed.append(path_for(folder, row.file_path))
            db.delete(row)
        else:
            size += row.byte_size
    db.commit()
    for path in removed:
        path.unlink(missing_ok=True)
    # Project cascade and interrupted uploads can leave orphans. Avoid touching
    # an upload still in flight by limiting sweeps to files past the retention window.
    names = set(db.scalars(select(AuditShot.file_path)))
    age = datetime.fromisoformat(cutoff).timestamp()
    for path in folder.glob('*'):
        if (re.fullmatch(r'[a-f0-9]{32}\.(?:png|jpg|tmp)', path.name)
            and not path.is_symlink() and path.name not in names and path.stat().st_mtime < age):
            path.unlink(missing_ok=True)
