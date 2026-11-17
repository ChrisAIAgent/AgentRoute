"""Fixed ADR-008 metric: metres and conservative integer travel minutes."""
import hashlib
import json
import math
import threading
from collections import OrderedDict

_cache = OrderedDict()
_lock = threading.Lock()


def coordinate_ok(lat, lng):
    return (lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng)
            and -90 <= lat <= 90 and -180 <= lng <= 180 and lat != 0 and lng != 0)


def haversine_m(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371000 * 2 * math.asin(math.sqrt(min(1, max(0, h)))) * 1.3


def build_matrix(snapshot):
    project, visits, drivers = snapshot['project'], snapshot['visits'], snapshot['drivers']
    visit_hash = hashlib.sha1(json.dumps(sorted((v['id'],v['lat'],v['lng']) for v in visits), separators=(',',':')).encode()).hexdigest()
    depots = [(d['start_lat'] if d['start_lat'] is not None else project['depot_lat'],
               d['start_lng'] if d['start_lng'] is not None else project['depot_lng']) for d in drivers]
    # Version+visit-coordinate hash is mandated; project and ordered depots also
    # isolate projects/driver overrides and prevent collisions between matrices.
    key = (project['id'], project['version'], visit_hash, tuple(depots))
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    points = [(v['lat'],v['lng']) for v in visits] + depots
    metres, travel = [], []
    for a in points:
        row = [haversine_m(a,b) if coordinate_ok(*a) and coordinate_ok(*b) else 0.0 for b in points]
        metres.append(row)
        travel.append([math.ceil(m/1000/40*60) for m in row])
    result = {'metres':metres, 'travel':travel, 'key':key}
    with _lock:
        _cache[key] = result
        while len(_cache)>32:
            _cache.popitem(last=False)
    return result
