"""Confirmed address bindings for future driver imports."""
from collections import defaultdict

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.errors import AppError
from app.models import DriverAddressAlias, DriverAddressLocation
from app.services.driver_locations import address_key, coordinate_ok


class ImportAddresses:
    def __init__(self, points):
        self.points = points
        self.pending = {}
        self.matched = 0

    def fill(self, row):
        start_key = address_key(row.get('start_address'))
        supplied_start = coordinate_ok(row.get('start_lat'), row.get('start_lng'))
        for side in ('start', 'end'):
            address = row.get(f'{side}_address')
            key = address_key(address)
            if not key or (side == 'start' and key == 'depot'):
                continue
            lat, lng = f'{side}_lat', f'{side}_lng'
            if row.get(lat) is not None or row.get(lng) is not None:
                continue
            if side == 'end' and key == start_key and coordinate_ok(row.get('start_lat'), row.get('start_lng')):
                if not supplied_start:
                    self.matched += 1
                continue
            if key in self.points:
                row[lat], row[lng] = self.points[key]
                self.matched += 1
            else:
                item = self.pending.setdefault(key, {'address': address, 'start': 0, 'end': 0})
                item[side] += 1

    def report(self):
        return {'matched': self.matched, 'pending': sorted(self.pending.values(), key=lambda item: address_key(item['address']))}


def for_import(db):
    pairs = db.execute(select(DriverAddressAlias.key, DriverAddressLocation.lat, DriverAddressLocation.lng)
                       .select_from(DriverAddressAlias)
                       .join(DriverAddressLocation, DriverAddressLocation.id == DriverAddressAlias.location_id))
    return ImportAddresses({key: (lat, lng) for key, lat, lng in pairs})


def locations(db):
    aliases = defaultdict(list)
    for row in db.scalars(select(DriverAddressAlias).order_by(DriverAddressAlias.key)):
        aliases[row.location_id].append(row.address)
    return [{'id': row.id, 'name': row.name, 'city': row.city, 'lat': row.lat, 'lng': row.lng, 'version': row.version,
             'addresses': aliases[row.id]}
            for row in db.scalars(select(DriverAddressLocation)
                                  .order_by(DriverAddressLocation.city, DriverAddressLocation.name, DriverAddressLocation.id))]


def _fields(data):
    if not coordinate_ok(data.lat, data.lng):
        raise AppError(422, 'E_VALIDATION', '请输入有效的地点经纬度')
    return {'city': data.city.strip(), 'name': data.name.strip(), 'lat': data.lat, 'lng': data.lng}


def _aliases(addresses):
    keys = {address_key(address): address.strip() for address in addresses}
    if '' in keys or 'depot' in keys:
        raise AppError(422, 'E_VALIDATION', '请填写完整地址，Depot 是项目仓库占位符')
    return keys


def _location(db, location_id):
    row = db.get(DriverAddressLocation, location_id)
    if row is None:
        raise AppError(404, 'E_NOT_FOUND', '该地址档案已失效，请刷新后重试')
    return row


def _store_aliases(db, row, addresses, *, replace):
    keys = _aliases(addresses)
    owned = {item.key: item for item in db.scalars(
        select(DriverAddressAlias).where(DriverAddressAlias.location_id == row.id))}
    conflicts = list(db.scalars(select(DriverAddressAlias.address).where(
        DriverAddressAlias.key.in_(keys), DriverAddressAlias.location_id != row.id)))
    if conflicts:
        raise AppError(409, 'E_DRIVER_ADDRESS_CONFLICT', '该地址已绑定到另一个地点，请核对地址档案',
                       {'addresses': conflicts})
    if replace:
        for key in owned.keys() - keys.keys():
            db.delete(owned[key])
    for key, address in keys.items():
        if key not in owned:
            db.add(DriverAddressAlias(key=key, address=address, location_id=row.id))
        elif replace:
            owned[key].address = address
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, 'E_DRIVER_ADDRESS_CONFLICT', '地址绑定已被其他窗口修改，请刷新后核对') from exc


def bind(db, addresses, *, location_id=None, new_location=None):
    if location_id is None:
        row = DriverAddressLocation(**_fields(new_location))
        db.add(row)
        db.flush()
    else:
        row = _location(db, location_id)
        db.execute(update(DriverAddressLocation).where(DriverAddressLocation.id == row.id)
                   .values(version=DriverAddressLocation.version + 1))
    _store_aliases(db, row, addresses, replace=False)


def edit(db, location_id, data):
    row = _location(db, location_id)
    result = db.execute(update(DriverAddressLocation)
                        .where(DriverAddressLocation.id == row.id, DriverAddressLocation.version == data.version)
                        .values(**_fields(data), version=DriverAddressLocation.version + 1))
    if result.rowcount != 1:
        raise AppError(409, 'VERSION_CONFLICT', '地址档案已更新，请刷新后编辑')
    _store_aliases(db, row, data.addresses, replace=True)
