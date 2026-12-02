"""Optional OSRM road geometry for a saved stop order. Offline-safe, cached, concurrency-bounded.

A-stage scope: read-only display of one driver's road polyline + road km + base drive minutes.
It never feeds the solver; footer metrics and CSV follow the matrix mode (B2), not this layer.
"""
import json
import threading
import urllib.request
import urllib.error
from collections import OrderedDict

from app.config import OSRM_URL, OSRM_PROFILE, OSRM_TIMEOUT_S, OSRM_MAX_CONCURRENCY, OSRM_MAX_SNAP_M

_cache = OrderedDict()
_lock = threading.Lock()
_slots = threading.Semaphore(OSRM_MAX_CONCURRENCY)
MAX_CACHE = 128


def _key(coordinates, url):
    return (url, OSRM_PROFILE, tuple((round(lat, 6), round(lng, 6)) for lat, lng in coordinates))


def _get(url):
    request = urllib.request.Request(url, headers={'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=OSRM_TIMEOUT_S) as response:
        return json.loads(response.read().decode('utf-8'))


def _route_url(coordinates, url):
    path = ';'.join(f'{lng:.6f},{lat:.6f}' for lat, lng in coordinates)
    # Explicit false: this OSRM build defaults continue_straight to true when omitted, which
    # forces via-point detours (+6% vs the /table matrix on the B2 sample).
    return (f'{url}/route/v1/{OSRM_PROFILE}/{path}'
            '?overview=full&geometries=geojson&annotations=distance,duration&steps=false&continue_straight=false')


def _offline(reason):
    return {'status': 'offline', 'source': 'offline', 'reason': reason,
            'geometry': None, 'road_km': None, 'base_drive_min': None, 'legs': [], 'waypoints': []}


def _ok(body, coordinates):
    route = body['routes'][0]
    legs = [{'distance_m': leg.get('distance', 0.0), 'duration_s': leg.get('duration', 0.0)}
            for leg in route.get('legs', [])]
    waypoints = [{'location': w.get('location'), 'snapped_m': w.get('distance', 0.0), 'name': w.get('name', '')}
                 for w in body.get('waypoints', [])]
    return {'status': 'ok', 'source': 'osrm', 'reason': None,
            'geometry': route.get('geometry'), 'road_km': route.get('distance', 0.0) / 1000,
            'base_drive_min': route.get('duration', 0.0) / 60, 'legs': legs, 'waypoints': waypoints}


def _first_broken_leg(coordinates, url):
    """Locate the first consecutive pair OSRM cannot route, so the UI can point at a segment."""
    for index in range(len(coordinates) - 1):
        pair = coordinates[index:index + 2]
        if pair[0] == pair[1]:
            continue
        try:
            body = _get(_route_url(pair, url))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return {'from_index': index, 'to_index': index + 1, 'from': pair[0], 'to': pair[1], 'cause': 'offline'}
        if body.get('code') != 'Ok':
            return {'from_index': index, 'to_index': index + 1, 'from': pair[0], 'to': pair[1], 'cause': body.get('code')}
    return None


def road_route(coordinates, url=None):
    """coordinates: ordered [(lat, lng), ...] depot -> stops -> depot. Returns a display payload.

    url selects the province's OSRM instance; None keeps the default OSRM_URL.
    """
    url = url or OSRM_URL
    coordinates = [(lat, lng) for lat, lng in coordinates if lat is not None and lng is not None]
    if not url:
        return _offline('OSRM_URL 未配置')
    if len(coordinates) < 2:
        return {'status': 'ok', 'source': 'osrm', 'reason': 'single-point', 'geometry': None,
                'road_km': 0.0, 'base_drive_min': 0.0, 'legs': [], 'waypoints': []}
    key = _key(coordinates, url)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    with _slots:
        try:
            body = _get(_route_url(coordinates, url))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return _offline(f'OSRM 不可达：{exc}')
        except ValueError as exc:
            return _offline(f'OSRM 响应无效：{exc}')
    code = body.get('code')
    if code == 'Ok' and body.get('routes'):
        result = _ok(body, coordinates)
        if any(point['snapped_m'] > OSRM_MAX_SNAP_M for point in result['waypoints']):
            result = {
                **_offline('部分坐标超出当前 OSRM 路网覆盖，显示示意线'),
                'status': 'unreachable', 'source': 'osrm',
                'out_of_coverage': [
                    {'index': index, 'lat': coordinates[index][0], 'lng': coordinates[index][1],
                     'snapped_m': point['snapped_m'], 'name': point['name']}
                    for index, point in enumerate(result['waypoints'])
                    if point['snapped_m'] > OSRM_MAX_SNAP_M
                ],
            }
    elif code == 'NoRoute':
        result = {'status': 'unreachable', 'source': 'osrm', 'reason': 'OSRM 无法连通这些停点',
                  'geometry': None, 'road_km': None, 'base_drive_min': None, 'legs': [], 'waypoints': [],
                  'failed_leg': _first_broken_leg(coordinates, url)}
    else:
        result = {'status': 'error', 'source': 'osrm', 'reason': body.get('message') or code or 'OSRM 错误',
                  'geometry': None, 'road_km': None, 'base_drive_min': None, 'legs': [], 'waypoints': []}
    # Cache only deterministic road results; a transient outage must not stick after OSRM recovers.
    if result['status'] in ('ok', 'unreachable'):
        with _lock:
            _cache[key] = result
            while len(_cache) > MAX_CACHE:
                _cache.popitem(last=False)
    return result
