"""Directed OSRM /table base matrix (B2 road mode): chunked, cached, concurrency-bounded.

Returns (distances_m, durations_s) as N×N directed lists; a None cell means OSRM
reports the pair unreachable. Transient failures raise RoadMatrixUnavailable so
the caller can degrade visibly to the geometric estimate.
"""
import json
import threading
import urllib.request
import urllib.error
from collections import OrderedDict

from app.config import OSRM_URL, OSRM_PROFILE, OSRM_TIMEOUT_S, OSRM_MAX_CONCURRENCY, OSRM_TABLE_CHUNK, OSRM_MAX_SNAP_M

_cache = OrderedDict()
_lock = threading.Lock()
_slots = threading.Semaphore(OSRM_MAX_CONCURRENCY)
MAX_CACHE = 8


class RoadMatrixUnavailable(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def chunk_ranges(n, size):
    return [list(range(start, min(n, start + size))) for start in range(0, n, size)]


def _key(points, url):
    return (url, OSRM_PROFILE, tuple((round(lat, 6), round(lng, 6)) for lat, lng in points))


def _get(url):
    request = urllib.request.Request(url, headers={'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=OSRM_TIMEOUT_S) as response:
        return json.loads(response.read().decode('utf-8'))


def _table_url(points, sources, destinations, url):
    path = ';'.join(f'{lng:.6f},{lat:.6f}' for lat, lng in points)
    src = 'all' if sources is None else ';'.join(map(str, sources))
    dst = 'all' if destinations is None else ';'.join(map(str, destinations))
    return (f'{url}/table/v1/{OSRM_PROFILE}/{path}'
            f'?sources={src}&destinations={dst}&annotations=distance,duration')


def table_matrix(points, url=None):
    """points: ordered [(lat, lng)], all coordinate_ok. Directed (distance, duration) matrices.

    url selects the province's OSRM instance; None keeps the default OSRM_URL.
    """
    url = url or OSRM_URL
    key = _key(points, url)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    n = len(points)
    if not n:
        return [], []
    distances = [[None] * n for _ in range(n)]
    durations = [[None] * n for _ in range(n)]
    # A rectangular /table request still includes all coordinates in its URL.
    # Split both dimensions and send only the union used by that request.
    blocks = chunk_ranges(n, max(1, OSRM_TABLE_CHUNK // 2)) if n > OSRM_TABLE_CHUNK else [list(range(n))]
    try:
        for source_block in blocks:
            for dest_block in blocks:
                whole = len(blocks) == 1
                used = sorted(set(source_block) | set(dest_block))
                local = {global_index: i for i, global_index in enumerate(used)}
                with _slots:
                    body = _get(_table_url([points[i] for i in used],
                                           None if whole else [local[i] for i in source_block],
                                           None if whole else [local[i] for i in dest_block], url))
                if body.get('code') != 'Ok':
                    raise RoadMatrixUnavailable(f'OSRM table 错误：{body.get("code")}')
                far_sources = {i for i, point in enumerate(body.get('sources', []))
                               if point and point.get('distance', 0) > OSRM_MAX_SNAP_M}
                far_destinations = {i for i, point in enumerate(body.get('destinations', []))
                                    if point and point.get('distance', 0) > OSRM_MAX_SNAP_M}
                for ri, row in enumerate(body['durations']):
                    for ci, value in enumerate(row):
                        if ri not in far_sources and ci not in far_destinations:
                            distances[source_block[ri]][dest_block[ci]] = body['distances'][ri][ci]
                            durations[source_block[ri]][dest_block[ci]] = value
    except RoadMatrixUnavailable:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RoadMatrixUnavailable(f'OSRM 不可达：{exc}')
    except (ValueError, KeyError) as exc:
        raise RoadMatrixUnavailable(f'OSRM 响应无效：{exc}')
    result = (distances, durations)
    with _lock:
        _cache[key] = result
        while len(_cache) > MAX_CACHE:
            _cache.popitem(last=False)
    return result
