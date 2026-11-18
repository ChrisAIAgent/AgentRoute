import csv
import io
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from openpyxl import load_workbook
from sqlalchemy import select, func

from app.config import COLUMN_ALIASES
from app.errors import AppError
from app.models import Driver, Visit
from app.services.projects import claim_version, get_project
from app.services.validator import text, validate

ALIASES = COLUMN_ALIASES


class ImportStore:
    """Ephemeral previews, scoped to a project; committed data always goes through services."""
    def __init__(self):
        self.jobs = {}
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="import")

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def get(self, pid, key):
        job = self.jobs.get(key)
        if not job or job["project_id"] != pid or time.monotonic() - job["created"] > 3600:
            raise AppError(404, "IMPORT_EXPIRED", "导入预览不存在或已过期，请重新上传")
        return job

    def start(self, pid, kind, filename, content, mapping=None, existing=(), existing_trips=(), defaults=None):
        if kind not in ("drivers", "visits"):
            raise AppError(422, "E_VALIDATION", "类型必须为 drivers 或 visits")
        if not filename.lower().endswith((".xlsx", ".csv")):
            raise AppError(422, "E_VALIDATION", "请选择 XLSX 或 CSV 文件")
        if mapping is not None and not isinstance(mapping, dict):
            raise AppError(422, "E_VALIDATION", "列映射必须为对象")
        with self.lock:
            for key in list(self.jobs):
                if time.monotonic() - self.jobs[key]["created"] > 3600:
                    del self.jobs[key]
            if len(self.jobs) >= 30:
                raise AppError(429, "IMPORT_BUSY", "预览数量已达上限，请稍后重试或重启服务清理预览")
            key = uuid.uuid4().hex
            job = dict(import_id=key, project_id=pid, kind=kind, state="parsing", done=0, total=None,
                       created=time.monotonic(), columns=[], mapping={}, rows=[], issues=[], encoding=None, defaults=defaults or {})
            self.jobs[key] = job
        self.pool.submit(self._parse, job, filename, content, mapping, existing, existing_trips)
        return key

    def _parse(self, job, filename, content, mapping, existing, existing_trips):
        try:
            if filename.lower().endswith(".xlsx"):
                workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
                try:
                    raw = self._read_rows(job, workbook.active.values)
                finally:
                    workbook.close()
            else:
                decoded = None
                for encoding in ("utf-8-sig", "gbk"):
                    try:
                        decoded = content.decode(encoding)
                        job["encoding"] = encoding
                        break
                    except UnicodeDecodeError:
                        pass
                if decoded is None:
                    raise ValueError("无法识别 CSV 编码，请另存为 UTF-8 或 GBK")
                raw = self._read_rows(job, csv.reader(io.StringIO(decoded, newline="")))
            targets = ALIASES[job["kind"]]
            if job['kind']=='visits' and job['defaults']:
                for field,key in [('duration_min','default_duration_min'),('load','default_load')]:
                    if key not in job['defaults']:
                        continue
                    source=next((col for alias in targets[field] for col in job['columns'] if col.casefold()==alias.casefold()),targets[field][0])
                    if source not in job['columns']:
                        job['columns'].append(source)
                    for _,values in raw:
                        if not text(values.get(source)):
                            values[source]=job['defaults'][key]
            automatic = {}
            for field, names in targets.items():
                source = next((col for name in names for col in job["columns"]
                               if col.casefold() == name.casefold()), None)
                if source is not None:
                    automatic[field] = source
            mapping = automatic if mapping is None else mapping
            if any(k not in targets or v not in job["columns"] for k, v in mapping.items()):
                raise ValueError("列映射含未知字段或源列，请重新选择")
            job["mapping"], job["raw"] = mapping, raw
            job["state"], job["done"], job["total"] = "validating", 0, len(raw)
            rows, issues = validate(job["kind"], raw, mapping, lambda done: job.update(done=done), existing, existing_trips)
            job.update(rows=rows, issues=issues, state="ready")
        except Exception as exc:
            job.update(state="failed", error=f"文件解析失败：{exc}；请检查格式后重新上传")

    def _read_rows(self, job, values):
        values = iter(values)
        columns = [text(x) for x in next(values)]
        if not any(columns) or len({x for x in columns if x}) != len([x for x in columns if x]):
            raise ValueError("表头为空或重复，请使用唯一列名")
        job["columns"] = [x for x in columns if x]
        raw = []
        for line, values in enumerate(values, 2):
            if not any(text(v) for v in values):
                continue
            raw.append((line, dict(zip(columns, values))))
            job["done"] = len(raw)
        if not raw:
            raise ValueError("文件没有数据行")
        return raw

    def snapshot(self, pid, key):
        with self.lock:
            job = self.get(pid, key)
            out = {k: v for k, v in job.items() if k not in ("created", "raw", "rows")}
            out["blockers"] = sum(i["level"] == "blocker" for i in job["issues"])
            out["warnings"] = sum(i["level"] == "warning" for i in job["issues"])
            out["fields"] = list(ALIASES[job["kind"]])
            return out


def start_preview(db, store, pid, kind, filename, content, mapping):
    project=get_project(db, pid)
    model = Driver if kind == "drivers" else Visit
    existing = list(db.scalars(select(model.name).where(model.project_id == pid)))
    trips = [dict(name=d.name, person_key=d.person_key, shift_start=d.shift_start, shift_end=d.shift_end)
             for d in db.scalars(select(Driver).where(Driver.project_id == pid))] if kind == "drivers" else []
    return store.start(pid, kind, filename, content, mapping, existing, trips, json.loads(project.settings))


def commit(db, store, pid, key, header):
    try:
        return _commit(db,store,pid,key,header)
    except Exception:
        db.rollback()
        raise


def _commit(db, store, pid, key, header):
    with store.lock:
        job = store.get(pid, key)
        if job["state"] != "ready":
            raise AppError(409, "IMPORT_NOT_READY", "预览尚未就绪或已提交，请重新预览")
        claim_version(db, pid, header)
        model = Driver if job["kind"] == "drivers" else Visit
        existing = list(db.scalars(select(model.name).where(model.project_id == pid)))
        existing_trips = [dict(name=d.name, person_key=d.person_key, shift_start=d.shift_start, shift_end=d.shift_end)
                          for d in db.scalars(select(Driver).where(Driver.project_id == pid))] if model is Driver else []
        rows, issues = validate(job["kind"], job["raw"], job["mapping"], existing=existing, existing_trips=existing_trips)
        if any(i["level"] == "blocker" for i in issues):
            db.rollback()
            raise AppError(422, "E_VALIDATION", "存在阻断项，请修正源表或列映射后重试", {"issues": issues})
        seq = db.scalar(select(func.max(Driver.seq)).where(Driver.project_id == pid)) or 0
        for index, row in enumerate(rows, 1):
            values = dict(row, project_id=pid)
            if model is Driver:
                values["seq"] = seq + index
            else:
                values["custom_notes"] = json.dumps(values["custom_notes"], ensure_ascii=False)
            db.add(model(**values))
        result={"imported":len(rows),"blockers":0,"warnings":sum(i["level"]=="warning" for i in issues),
                "version":get_project(db,pid).version}
        from app.services.idempotency import persist_response
        persist_response(db,result)
        db.commit()
        job["state"] = "committed"
        return result
