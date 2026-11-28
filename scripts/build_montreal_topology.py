"""Build the Montréal topology index from the OSRM graph's OSM PBF.

Offline build dependencies: osmium and shapely. Neither is needed by the API.
"""

import argparse
import hashlib
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import osmium
from shapely import from_wkb, make_valid
from shapely.errors import GEOSException
from shapely.geometry import LineString, box

from app.services.road_topology import BOUNDS


SOUTH = box(*BOUNDS)
WKB = osmium.geom.WKBFactory()


def named_river(tags):
    name = str(tags.get("name", "")).casefold()
    return any(part in name for part in ("saint-laurent", "st. lawrence", "des prairies"))


def highway(tags):
    raw = str(tags.get("ref", "")).upper()
    return bool(re.search(r"(?<!\d)(?:A[- ]?)?(?:15|20|40)(?!\d)", raw)) and tags.get("highway") == "motorway"


def direction(tags):
    value = tags.get("oneway", "")
    if value in ("yes", "1", "true"):
        return 1
    if value == "-1":
        return -1
    if value not in ("no", "0", "false") and (tags.get("junction") == "roundabout" or tags.get("highway") == "motorway"):
        return 1
    return 0


def lines(geometry):
    match geometry.geom_type:
        case "Polygon":
            yield geometry.exterior
        case "LineString" | "LinearRing":
            yield geometry
        case "MultiPolygon" | "MultiLineString" | "GeometryCollection":
            for child in geometry.geoms:
                yield from lines(child)


class Extract:
    def __init__(self, db):
        self.db = db
        self.barriers = Counter()

    def save_barrier(self, geometry, kind):
        for line in lines(geometry.intersection(SOUTH)):
            coords = list(line.coords)
            for (x1,y1),(x2,y2) in zip(coords, coords[1:]):
                cursor = self.db.execute("INSERT INTO barrier(kind,x1,y1,x2,y2) VALUES (?,?,?,?,?)", (kind,x1,y1,x2,y2))
                self.db.execute("INSERT INTO barrier_rtree VALUES(?,?,?,?,?)",
                                (cursor.lastrowid,min(x1,x2),max(x1,x2),min(y1,y2),max(y1,y2)))
                self.barriers[kind] += 1

    def way(self, way):
        tags = way.tags
        road = tags.get("highway")
        river = tags.get("waterway") == "river" and named_river(tags)
        rail = tags.get("railway") == "rail" and not tags.get("service") and tags.get("tunnel") not in ("yes", "true")
        motorway = highway(tags)
        if not (road or river or rail):
            return
        west,south,east,north = BOUNDS
        nodes = [(node.ref,node.lon,node.lat) for node in way.nodes if node.location.valid()]
        local = [west <= x <= east and south <= y <= north for _,x,y in nodes]
        if not any(local):
            return
        if road:
            # Every original OSM edge is recorded. The nearest response supplies exact node IDs.
            self.db.executemany("INSERT OR IGNORE INTO way_segment VALUES (?,?,?,?)", (
                (min(a[0],b[0]), max(a[0],b[0]), way.id, direction(tags))
                for i, (a,b) in enumerate(zip(nodes,nodes[1:]))
                if a[0] != b[0] and (local[i] or local[i+1])
            ))
        if len(nodes) > 1:
            line = LineString([(x,y) for _,x,y in nodes])
            if motorway:
                self.save_barrier(line.buffer(.00016), "motorway")
            if rail:
                self.save_barrier(line.buffer(.00009), "railway")
            if river:
                self.save_barrier(line, "river_axis")

    def area(self, area):
        tags = area.tags
        if tags.get("water") == "river" or tags.get("waterway") == "riverbank" or (
            tags.get("natural") == "water" and named_river(tags)
        ):
            try:
                geometry = from_wkb(bytes.fromhex(WKB.create_multipolygon(area)))
                self.save_barrier(geometry if geometry.is_valid else make_valid(geometry), "water_polygon")
            except (RuntimeError, ValueError, GEOSException):
                # A malformed source multipolygon is not a validated barrier.
                self.barriers["invalid_water_geometry"] += 1


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("pbf", type=Path)
    args.add_argument("output", type=Path)
    args = args.parse_args()
    raw = args.pbf.resolve(strict=True)
    out = args.output.resolve()
    assert out != raw and not out.exists(), "use a new output path"
    out.parent.mkdir(exist_ok=True)
    temp = out.with_suffix(".building")
    if temp.exists():
        raise FileExistsError(temp)
    with raw.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with closing(sqlite3.connect(temp)) as db:
        db.executescript("""
        CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE way_segment(a INTEGER,b INTEGER,way INTEGER,direction INTEGER,
                                 PRIMARY KEY(a,b,way)) WITHOUT ROWID;
        CREATE TABLE barrier(id INTEGER PRIMARY KEY,kind TEXT,x1 REAL,y1 REAL,x2 REAL,y2 REAL);
        CREATE VIRTUAL TABLE barrier_rtree USING rtree(id,min_x,max_x,min_y,max_y);
        """)
        builder = Extract(db)
        processor = osmium.FileProcessor(raw).with_locations().with_areas(
            osmium.filter.KeyFilter("natural", "water", "waterway")
        ).with_filter(osmium.filter.EntityFilter(osmium.osm.WAY | osmium.osm.AREA))
        for obj in processor:
            if obj.is_way():
                builder.way(obj)
            elif obj.is_area():
                builder.area(obj)
        db.executemany("INSERT INTO metadata VALUES(?,?)", (
            ("schema","1"),("pbf_sha256",digest),("source",raw.name),
            ("attribution","© OpenStreetMap contributors"),
        ))
        db.commit()
        print(f'{db.execute("SELECT count(*) FROM way_segment").fetchone()[0]} road edges, {dict(builder.barriers)}')
    os.replace(temp,out)


if __name__ == "__main__":
    main()
