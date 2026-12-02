"""City defaults copied into new projects."""
import json

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert

from app import cities
from app.errors import AppError
from app.models import CityDefaults
from app.schemas import ProjectSettings
from app.services.driver_locations import address_key, coordinate_ok


def read(db, code):
    city = cities.require_city(code)
    row = db.get(CityDefaults, city['code'])
    if row:
        payload = json.loads(row.payload)
        payload.pop('driver_addresses', None)  # Earlier local drafts included alternate addresses.
        return {'version': row.version, **payload}
    return {'version': 0, 'depot_address': city.get('depot_address', ''),
            'depot_lat': city.get('depot_lat'), 'depot_lng': city.get('depot_lng'),
            'settings': ProjectSettings().model_dump()}


def save(db, code, data):
    code = cities.require_city(code)['code']
    payload = data.model_dump(exclude={'version'})
    payload['depot_address'] = data.depot_address.strip()
    depot = (data.depot_lat, data.depot_lng)
    if (depot != (None, None) or payload['depot_address']) and not (
            coordinate_ok(*depot) and address_key(payload['depot_address']) not in ('', 'depot')):
        raise AppError(422, 'E_VALIDATION', '请填写仓库地址和有效经纬度，或将三项同时留空')
    values = {'version': data.version + 1, 'payload': json.dumps(payload, ensure_ascii=False)}
    if data.version == 0:
        result = db.execute(insert(CityDefaults).values(city_code=code, **values).on_conflict_do_nothing())
    else:
        result = db.execute(update(CityDefaults).where(CityDefaults.city_code == code,
                                                       CityDefaults.version == data.version).values(**values))
    if result.rowcount != 1:
        raise AppError(409, 'E_VERSION_CONFLICT', '城市设置已被其他窗口修改，请刷新后重试')
    db.commit()
    return {'version': values['version'], **payload}
