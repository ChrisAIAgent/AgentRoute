import csv
import io
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from openpyxl import load_workbook
from sqlalchemy import select, func

from app.config import COLUMN_ALIASES, DEFAULT_PLACEHOLDER_PATTERN
from app.errors import AppError
from app.services import audit
from app.models import Driver, Visit
from app.services.projects import claim_version, get_project
from app.services.validator import text, validate
from app.services.driver_locations import LOCATION_FIELDS, coordinate_ok
from app.services import driver_address_book


def visit_defaults(settings):
    return {field: settings[key] for field, key in (('duration_min', 'default_duration_min'), ('load', 'default_load'))
            if key in settings}

ALIASES = COLUMN_ALIASES


def import_fields(job):
    fields = ALIASES[job['kind']]
    if job['defaults'].get('use_city_warehouse'):
        return {field: names for field, names in fields.items() if field not in LOCATION_FIELDS}
    return fields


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

    def start(self, pid, kind, filename, content, mapping=None, existing=(), defaults=None):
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
        self.pool.submit(self._parse, job, filename, content, mapping, existing)
        return key

    def _parse(self, job, filename, content, mapping, existing):
        try:
            raw = self.read_file(job, filename, content)
            targets = import_fields(job)
            automatic = {}
            for field, names in targets.items():
                source = next((col for name in names for col in job["columns"]
                               if col.casefold() == name.casefold()), None)
                if source is not None:
                    automatic[field] = source
            mapping = automatic if mapping is None else mapping
            if job['defaults'].get('use_city_warehouse'):
                mapping = {field: column for field, column in mapping.items() if field not in LOCATION_FIELDS}
            if any(k not in targets or v not in job["columns"] for k, v in mapping.items()):
                raise ValueError("列映射含未知字段或源列，请重新选择")
            job["mapping"], job["raw"] = mapping, raw
            job["state"], job["done"], job["total"] = "validating", 0, len(raw)
            pattern = job["defaults"].get("placeholder_driver_pattern", DEFAULT_PLACEHOLDER_PATTERN)
            rows, issues = validate(job["kind"], raw, mapping, lambda done: job.update(done=done), existing, pattern,
                                    project_depot_configured=job['defaults'].get('project_depot_configured', True),
                                    visit_defaults=visit_defaults(job['defaults']) if job['kind'] == 'visits' else None)
            job.update(rows=rows, issues=issues, state="ready")
        except Exception as exc:
            job.update(state="failed", error=f"文件解析失败：{exc}；请检查格式后重新上传")

    @staticmethod
    def read_file(job, filename, content):
        if filename.lower().endswith(".xlsx"):
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                raw = ImportStore._read_rows(job, workbook.active.values)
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
            raw = ImportStore._read_rows(job, csv.reader(io.StringIO(decoded, newline="")))
        return raw

    @staticmethod
    def _read_rows(job, values):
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

    def snapshot(self, db, project, key):
        with self.lock:
            job = self.get(project.id, key)
            if job['kind'] == 'drivers' and job['state'] == 'ready':
                _, issues, address_report = validate_import(db, project, job)
                job.update(issues=issues, address_report=address_report)
            out = {k: v for k, v in job.items() if k not in ("created", "raw", "rows")}
            out["blockers"] = sum(i["level"] == "blocker" for i in job["issues"])
            out["warnings"] = sum(i["level"] == "warning" for i in job["issues"])
            out["fields"] = list(import_fields(job))
            return out


def start_preview(db, store, pid, kind, filename, content, mapping):
    project=get_project(db, pid)
    model = Driver if kind == "drivers" else Visit
    existing = list(db.scalars(select(model.name).where(model.project_id == pid)))
    defaults = json.loads(project.settings)
    defaults['project_depot_configured'] = coordinate_ok(project.depot_lat, project.depot_lng)
    defaults['use_city_warehouse'] = kind == 'drivers' and bool(project.city_code)
    return store.start(pid, kind, filename, content, mapping, existing, defaults)


def validate_import(db, project, job):
    is_drivers = job['kind'] == 'drivers'
    model = Driver if is_drivers else Visit
    existing = list(db.scalars(select(model.name).where(model.project_id == project.id)))
    settings = json.loads(project.settings)
    pattern = settings.get('placeholder_driver_pattern', DEFAULT_PLACEHOLDER_PATTERN)
    addresses = None
    if is_drivers and not project.city_code:
        addresses = driver_address_book.for_import(db)
    rows, issues = validate(job['kind'], job['raw'], job['mapping'], existing=existing, placeholder_pattern=pattern,
                            project_depot_configured=coordinate_ok(project.depot_lat, project.depot_lng),
                            driver_addresses=addresses, visit_defaults=None if is_drivers else visit_defaults(settings))
    if is_drivers and project.city_code:
        from app import cities

        depot_address = project.depot_address
        if not depot_address and (project.depot_lat, project.depot_lng) == cities.default_depot(project.city_code):
            depot_address = cities.require_city(project.city_code).get('depot_address')
        for row in rows:
            row.update(start_address=depot_address or '', end_address=depot_address)
    return rows, issues, addresses.report() if addresses else None


def bind_addresses(db, store, project, key, data):
    if project.city_code:
        raise AppError(422, 'E_VALIDATION', '城市项目的司机表统一使用项目仓库发车和回仓')
    if (data.location_id is None) == (data.new_location is None):
        raise AppError(422, 'E_VALIDATION', '请选择现有地点或填写一个新地点')
    with store.lock:
        job = store.get(project.id, key)
        if job['kind'] != 'drivers' or job['state'] != 'ready':
            raise AppError(409, 'IMPORT_NOT_READY', '请在待入库的司机表预览中绑定地址')
        _, _, report = validate_import(db, project, job)
        pending = {driver_address_book.address_key(item['address']): item['address'] for item in report['pending']}
        selected = {driver_address_book.address_key(address) for address in data.addresses}
        if not selected <= pending.keys():
            raise AppError(409, 'E_DRIVER_ADDRESS_CONFLICT', '选中地址已变化，请刷新预览后核对')
        driver_address_book.bind(db, [pending[key] for key in sorted(selected)],
                                 location_id=data.location_id, new_location=data.new_location)
        return store.snapshot(db, project, key)


def commit(db, store, pid, key, header, *, actor="local"):
    try:
        return _commit(db,store,pid,key,header,actor)
    except Exception:
        db.rollback()
        raise


def _commit(db, store, pid, key, header, actor):
    with store.lock:
        job = store.get(pid, key)
        if job["state"] != "ready":
            raise AppError(409, "IMPORT_NOT_READY", "预览尚未就绪或已提交，请重新预览")
        project = get_project(db, pid)
        before = audit.capture(db, project)
        claim_version(db, pid, header)
        model = Driver if job["kind"] == "drivers" else Visit
        rows, issues, _ = validate_import(db, project, job)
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
        if rows:
            from app.services.solution_edits import refresh_import
            refresh_import(db, get_project(db, pid), is_visits=model is Visit)
        result={"imported":len(rows),"blockers":0,"warnings":sum(i["level"]=="warning" for i in issues),
                "version":get_project(db,pid).version}
        from app.services.idempotency import persist_response
        audit.record_input(db, project, actor, 'import_commit', before,
                           import_kind=job["kind"], count=len(rows))
        persist_response(db,result)
        db.commit()
        job["state"] = "committed"
        return result
