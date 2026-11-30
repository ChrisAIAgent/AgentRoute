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
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    return (math.isfinite(lat) and math.isfinite(lng)
            and -90 <= lat <= 90 and -180 <= lng <= 180 and lat != 0 and lng != 0)


def coordinate_pair(lat, lng):
    return (float(lat), float(lng)) if coordinate_ok(lat, lng) else (None, None)


def uses_project_depot(driver):
    return not coordinate_ok(driver.get('start_lat'), driver.get('start_lng'))


def driver_locations(driver, project):
    start = coordinate_pair(driver.get('start_lat'), driver.get('start_lng'))
    if start == (None, None):
        start = coordinate_pair(project.get('depot_lat'), project.get('depot_lng'))
    end = coordinate_pair(driver.get('end_lat'), driver.get('end_lng'))
    if end == (None, None):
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
                               project_depot_missing=not coordinate_ok(project.get('depot_lat'), project.get('depot_lng'))))
    if issues:
        first = issues[0]
        suffix = f'（共 {len(issues)} 位司机）' if len(issues) > 1 else ''
        raise AppError(422, 'E_DRIVER_LOCATION',
                       f"{first['name']} 的{'、'.join(first['endpoints'])}缺少有效坐标{suffix}，请在设置里填写项目仓库，或在司机页补齐坐标",
                       {'drivers': issues})
