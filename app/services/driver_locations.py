"""Resolve each driver's routing endpoints from the same inputs everywhere."""
import math
import re
from unicodedata import normalize

from app.errors import AppError


LOCATION_FIELDS = ('start_address', 'start_lat', 'start_lng', 'end_address', 'end_lat', 'end_lng')


def address_key(address):
    compact = ' '.join(normalize('NFC', address or '').split()).casefold()
    return re.sub(r'\s*,\s*', ',', compact)


def coordinate_ok(lat, lng):
    return (lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng)
            and -90 <= lat <= 90 and -180 <= lng <= 180 and lat != 0 and lng != 0)


def uses_project_depot(driver):
    address = address_key(driver.get('start_address'))
    # Legacy imports can contain the literal "depot" in lieu of an address.
    return address in ('', 'depot') and (
        driver.get('start_lat') is None and driver.get('start_lng') is None)


def driver_locations(driver, project):
    start_address = address_key(driver.get('start_address'))
    end_address = address_key(driver.get('end_address'))
    start = (driver.get('start_lat'), driver.get('start_lng'))
    end = (driver.get('end_lat'), driver.get('end_lng'))
    if uses_project_depot(driver):
        start = (project.get('depot_lat'), project.get('depot_lng'))
    if end == (None, None) and end_address in ('', start_address):
        end = start
    return start, end


def missing_endpoints(driver, project):
    return [label for label, point in zip(('发车点', '回仓点'), driver_locations(driver, project))
            if not coordinate_ok(*point)]


def location_changed(saved, saved_project, driver, project):
    if driver_locations(saved, saved_project) != driver_locations(driver, project):
        return True
    # Early snapshots could store coordinates without address fields.
    return any(field in saved and (saved[field] or '').strip() != (driver.get(field) or '').strip()
               for field in ('start_address', 'end_address'))


def require_driver_locations(drivers, project):
    issues = []
    for driver in drivers:
        missing = missing_endpoints(driver, project)
        if missing:
            issues.append(dict(driver_id=driver['id'], name=driver.get('name') or f"司机 {driver['id']}", endpoints=missing,
                               project_depot_missing='发车点' in missing and uses_project_depot(driver)))
    if issues:
        first = issues[0]
        suffix = f'（共 {len(issues)} 位司机）' if len(issues) > 1 else ''
        hint = ('请补齐司机发车坐标，或在设置里填写项目仓库'
                if first['project_depot_missing'] else '请在司机页补齐')
        raise AppError(422, 'E_DRIVER_LOCATION',
                       f"{first['name']} 的{'、'.join(first['endpoints'])}缺少有效坐标{suffix}，{hint}",
                       {'drivers': issues})
