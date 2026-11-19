"""Calibrated geometric distance estimate and conservative integer travel minutes."""
import hashlib
import json
import math
import threading
from collections import OrderedDict
from app.config import DEFAULT_ROAD_FACTOR, TRAVEL_TIME_FACTOR

_cache = OrderedDict()
_lock = threading.Lock()


def coordinate_ok(lat, lng):
    return (lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng)
            and -90 <= lat <= 90 and -180 <= lng <= 180 and lat != 0 and lng != 0)


def haversine_m(a, b, factor=DEFAULT_ROAD_FACTOR):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371000 * 2 * math.asin(math.sqrt(min(1, max(0, h)))) * factor


def build_matrix(snapshot):
    project, visits, drivers = snapshot['project'], snapshot['visits'], snapshot['drivers']
    visit_hash = hashlib.sha1(json.dumps(sorted((v['id'],v['lat'],v['lng']) for v in visits), separators=(',',':')).encode()).hexdigest()
    depots = [(d['start_lat'] if d['start_lat'] is not None else project['depot_lat'],
               d['start_lng'] if d['start_lng'] is not None else project['depot_lng']) for d in drivers]
    # Version+visit-coordinate hash is mandated; project and ordered depots also
    # isolate projects/driver overrides and prevent collisions between matrices.
    settings = project.get('settings', {})
    settings = json.loads(settings) if isinstance(settings, str) else settings
    factor = settings.get('road_factor', DEFAULT_ROAD_FACTOR)
    ends = [(d.get('end_lat') if d.get('end_lat') is not None else depots[i][0],
             d.get('end_lng') if d.get('end_lng') is not None else depots[i][1]) for i,d in enumerate(drivers)]
    separate_ends = ends != depots
    key = (project['id'], project['version'], visit_hash, tuple(depots), tuple(ends), factor,
           tuple(d.get('speed_kmh') for d in drivers), tuple(d.get('speed_factor') for d in drivers))
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    points = [(v['lat'],v['lng']) for v in visits] + depots + (ends if separate_ends else [])
    metres, travel, travel_metres = [], [], []
    for a in points:
        geodesic = [haversine_m(a,b,1) if coordinate_ok(*a) and coordinate_ok(*b) else 0.0 for b in points]
        metres.append([m*factor for m in geodesic])
        time_basis = [m*TRAVEL_TIME_FACTOR for m in geodesic]
        travel_metres.append(time_basis)
        travel.append([math.ceil(m/1000/40*60) for m in time_basis])
    # Both speeds set: absolute km/h wins (legacy behavior preserved); the factor only applies alone.
    vehicle_travel = {}
    for d in drivers:
        kmh, ratio = d.get('speed_kmh'), d.get('speed_factor')
        if kmh is not None and kmh != 40:
            vehicle_travel[d['id']] = [[math.ceil(m/1000/kmh*60) for m in row] for row in travel_metres]
        elif kmh is None and ratio not in (None, 1):
            vehicle_travel[d['id']] = [[math.ceil(m/1000/40*60/ratio) for m in row] for row in travel_metres]
    result = {'metres':metres, 'travel':travel, 'key':key,
              'ends':{d['id']:len(visits)+(len(drivers) if separate_ends else 0)+i for i,d in enumerate(drivers)},
              'vehicle_travel':vehicle_travel}
    with _lock:
        _cache[key] = result
        while len(_cache)>32:
            _cache.popitem(last=False)
    return result
