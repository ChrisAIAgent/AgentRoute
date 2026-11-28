"""Montréal grouping topology from the same OSM data set as the local OSRM graph."""

import logging
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from app.config import OSRM_PROFILE, OSRM_URL, ROOT
from app.services import road_matrix
from app.services.matrix import coordinate_ok


LOG = logging.getLogger(__name__)
BOUNDS = (-74.09, 45.32, -73.27, 45.84)


def inside(lat, lng):
    west, south, east, north = BOUNDS
    return coordinate_ok(lat, lng) and west <= lng <= east and south <= lat <= north


def point(stop):
    return stop.get("lng"), stop.get("lat")


@lru_cache(maxsize=4096)
def snap_nodes(url, profile, x, y, generation):
    data = road_matrix._get(f"{url}/nearest/v1/{profile}/{x:.6f},{y:.6f}?number=1")
    waypoint = data["waypoints"][0]
    pair = tuple(waypoint.get("nodes") or ())
    if len(pair) == 2 and min(pair) > 0 and waypoint.get("distance", float("inf")) <= 80:
        return tuple(sorted(pair))
    return None


def orientation(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def intersects(a, b, c, d):
    return (orientation(a,b,c)*orientation(a,b,d) < 0
            and orientation(c,d,a)*orientation(c,d,b) < 0)


class Topology:
    def __init__(self, ways, barriers):
        self.ways = ways
        self.barriers = barriers
        self._separation = {}

    def way_key(self, visit):
        return self.ways.get(point(visit))

    def separated(self, left, right):
        a, b = point(left), point(right)
        if not inside(a[1], a[0]) or not inside(b[1], b[0]) or a == b:
            return False
        key = tuple(sorted((a, b)))
        if key not in self._separation:
            min_x, max_x = sorted((a[0], b[0]))
            min_y, max_y = sorted((a[1], b[1]))
            self._separation[key] = any(
                max(c[0], d[0]) >= min_x and min(c[0], d[0]) <= max_x
                and max(c[1], d[1]) >= min_y and min(c[1], d[1]) <= max_y and intersects(a,b,c,d)
                for c, d in self.barriers
            )
        return self._separation[key]


def load_topology(project, visits=(), *, snap=True):
    del project  # The extract is spatially bounded, including projects with no city label.
    path = Path(os.getenv("CHRISDISPATCH_MONTREAL_TOPOLOGY", str(ROOT/"data/osrm/montreal-topology.sqlite")))
    points = sorted({point(v) for v in visits if inside(v.get("lat"), v.get("lng"))})
    if not points or not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            version, = db.execute("SELECT value FROM metadata WHERE key='schema'").fetchone()
            if version != "1":
                return None
            west, east = min(x for x, _ in points), max(x for x, _ in points)
            south, north = min(y for _, y in points), max(y for _, y in points)
            barriers = [((x1,y1),(x2,y2)) for x1,y1,x2,y2 in db.execute(
                "SELECT x1,y1,x2,y2 FROM barrier JOIN barrier_rtree USING(id)"
                " WHERE min_x<=? AND max_x>=? AND min_y<=? AND max_y>=?", (east,west,north,south))]
            ways = {}
            if snap and OSRM_URL:
                generation = path.stat().st_mtime_ns

                def lookup(p):
                    try:
                        with road_matrix._slots:
                            return snap_nodes(OSRM_URL, OSRM_PROFILE, *p, generation)
                    except (OSError, ValueError, KeyError, IndexError):
                        return None

                with ThreadPoolExecutor(max_workers=4) as pool:
                    for coord, pair in zip(points, pool.map(lookup, points)):
                        if pair is None:
                            continue
                        matches = db.execute("SELECT way,direction FROM way_segment WHERE a=? AND b=?", pair).fetchall()
                        # No guessing at overlapping ways or a two-way service entrance.
                        if len(matches) == 1 and matches[0][1]:
                            ways[coord] = matches[0]
        return Topology(ways, barriers)
    except (sqlite3.Error, OSError, TypeError):
        LOG.exception("Montréal topology could not be read")
        return None
