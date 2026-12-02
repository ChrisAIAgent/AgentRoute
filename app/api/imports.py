import json

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile

from app.db import get_db
from app.services import audit
from app.errors import AppError
from app.schemas import DriverAddressBinding, DriverAddressLocationEdit, ImportCommit
from app.services import driver_address_book, importer
from app.services.projects import get_project
from app.api.events import publish_project
from app.services.validator import coordinate, integer, text

router = APIRouter(prefix="/api/projects/{pid}/imports")
lab_router = APIRouter(prefix="/api/lab/planning")
address_router = APIRouter(prefix="/api/driver-addresses")


@address_router.get("")
def address_locations(db=Depends(get_db)):
    return driver_address_book.locations(db)


@address_router.put("/{location_id}", status_code=204)
def edit_address_location(location_id: int, data: DriverAddressLocationEdit, db=Depends(get_db)):
    driver_address_book.edit(db, location_id, data)


def read_planning_sheet(file, kind, fields):
    filename = file.filename or ""
    if not filename.lower().endswith((".xlsx", ".csv")):
        raise AppError(422, "E_VALIDATION", "请选择 XLSX 或 CSV 文件")
    content = file.file.read(20 * 1024 * 1024 + 1)
    if len(content) > 20 * 1024 * 1024:
        raise AppError(413, "FILE_TOO_LARGE", "文件超过 20 MB")
    metadata = {}
    try:
        rows = importer.ImportStore.read_file(metadata, filename, content)
    except Exception as exc:
        raise AppError(422, "E_VALIDATION", "无法读取表格，请检查文件格式和表头") from exc

    headers = {column.casefold(): column for column in metadata["columns"]}
    aliases = importer.ALIASES[kind]
    columns = {field: next((headers[name.casefold()] for name in aliases[field]
                            if name.casefold() in headers), None)
               for field in fields}
    return rows, columns


@lab_router.post("/preview-drivers")
def preview_planning_drivers(file: UploadFile = File(...)):
    rows, columns = read_planning_sheet(file, "drivers", ("name", "plate"))
    if columns["name"] is None:
        raise AppError(422, "E_VALIDATION", "司机表需要司机名列")
    drivers = {}
    for _, row in rows:
        name = text(row.get(columns["name"]))
        plate = text(row.get(columns["plate"]))
        if name:
            drivers[(name.casefold(), plate.casefold())] = dict(name=name, plate=plate)
    if not drivers:
        raise AppError(422, "E_VALIDATION", "表格没有可用的司机姓名")
    return {"drivers": list(drivers.values())}


@lab_router.post("/preview-stops")
def preview_planning_stops(file: UploadFile = File(...)):
    rows, columns = read_planning_sheet(file, "visits", ("lat", "lng", "load", "name"))
    if not columns["lat"] or not columns["lng"]:
        raise AppError(422, "E_VALIDATION", "停点表需要纬度和经度列")

    stops = []
    missing_coordinates = missing_load = 0
    for line, row in rows:
        try:
            lat = coordinate(row.get(columns["lat"]), 90)
            lng = coordinate(row.get(columns["lng"]), 180)
        except (TypeError, ValueError):
            missing_coordinates += 1
            continue
        try:
            load = integer(row.get(columns["load"]))
        except (TypeError, ValueError):
            load = None
            missing_load += 1
        stops.append(dict(id=line, lat=lat, lng=lng, name=text(row.get(columns["name"])), load=load))
    return dict(stops=stops, missing_coordinates=missing_coordinates, missing_load=missing_load)

@router.post("/preview", status_code=202)
async def preview(pid: int, request: Request, kind: str = Form(...), file: UploadFile = File(...),
                  mapping: str | None = Form(None), db=Depends(get_db)):
    get_project(db, pid)
    try:
        mapping_data = json.loads(mapping) if mapping is not None else None
    except ValueError:
        raise AppError(422, "E_VALIDATION", "列映射不是合法 JSON")
    content = await file.read(20 * 1024 * 1024 + 1)
    await file.close()
    if len(content) > 20 * 1024 * 1024:
        raise AppError(413, "FILE_TOO_LARGE", "文件超过 20 MB，请拆分后上传")
    store = request.app.state.imports
    key = importer.start_preview(db, store, pid, kind, file.filename or "", content, mapping_data)
    return {"import_id": key}

@router.get("/{key}")
def status(pid: int, key: str, request: Request, db=Depends(get_db)):
    return request.app.state.imports.snapshot(db, get_project(db, pid), key)


@router.post("/{key}/addresses")
def bind_driver_addresses(pid: int, key: str, data: DriverAddressBinding, request: Request, db=Depends(get_db)):
    return importer.bind_addresses(db, request.app.state.imports, get_project(db, pid), key, data)

@router.post("/commit")
def commit(pid: int, data: ImportCommit, request: Request, if_match: str | None = Header(None),
           idempotency_key: str | None = Header(None), db=Depends(get_db)):
    result = request.app.state.idempotency.execute(idempotency_key,f'{pid}:imports/commit',
        {'body':data.model_dump(mode='json'),'if_match':if_match},200,
        lambda: importer.commit(db, request.app.state.imports, pid, data.import_id, if_match, actor=audit.actor_name(request)))
    publish_project(request, pid)
    return result
