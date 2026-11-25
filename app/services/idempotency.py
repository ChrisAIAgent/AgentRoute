"""Persist original responses; serialize matching writes within this local server."""
import hashlib
import json
import threading
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete
from fastapi.responses import JSONResponse
from app.errors import AppError
from app.models import IdempotencyKey


_pending_response = ContextVar('idempotency_response',default=None)


def persist_response(db,content):
    """Join the response to the business transaction, closing the crash gap."""
    pending=_pending_response.get()
    if pending:
        db.add(IdempotencyKey(**pending,response_json=canonical(content)))


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)


class IdempotencyStore:
    def __init__(self,sessions):
        self.sessions=sessions
        self.lock=threading.RLock()
        with sessions() as db:
            db.execute(delete(IdempotencyKey).where(IdempotencyKey.expires_at<=datetime.now(timezone.utc).isoformat()))
            db.commit()

    def execute(self,key,scope,payload,status,operation):
        if not key:
            return operation()
        if len(key)>255:
            raise AppError(422,'E_VALIDATION','Idempotency-Key 不能超过 255 字符')
        identity=canonical([scope,key])
        digest=hashlib.sha256(canonical(payload).encode()).hexdigest()
        with self.lock:
            with self.sessions() as db:
                now=datetime.now(timezone.utc)
                record=db.get(IdempotencyKey,identity)
                if record and record.expires_at>now.isoformat():
                    if record.request_hash!=digest:
                        raise AppError(409,'E_IDEMPOTENCY_MISMATCH','同一幂等键对应不同请求',{'scope':scope})
                    return JSONResponse(status_code=record.status_code,content=json.loads(record.response_json),headers={'Idempotent-Replay':'true'})
                if record:
                    db.delete(record)
                    db.commit()
                pending={'key':identity,'scope':scope,'request_hash':digest,'status_code':status,
                         'created_at':now.isoformat(),'expires_at':(now+timedelta(hours=24)).isoformat()}
                token=_pending_response.set(pending)
                try:
                    content=operation()
                    actual_status=status
                except AppError as exc:
                    content={'code':exc.code,'message':exc.message,'detail':exc.detail}
                    actual_status=exc.status
                finally:
                    _pending_response.reset(token)
                db.expire_all()
                if db.get(IdempotencyKey,identity) is None:
                    db.add(IdempotencyKey(**{**pending,'status_code':actual_status},response_json=canonical(content)))
                    db.commit()
                return JSONResponse(status_code=actual_status,content=content)
