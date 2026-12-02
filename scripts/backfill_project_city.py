"""Assign city_code to an audited list of legacy projects.

Only the explicitly listed project IDs are touched; every other project
keeps its current value (legacy rows normally stay reset/NULL). Run once per
database after an ID-list audit, e.g.:

    python scripts/backfill_project_city.py --city montreal --ids 10,11,12,...
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import cities
from app.config import DATABASE_URL
from app.db import make_engine, migrate
from app.models import Project


def backfill(engine, ids, city_code):
    city = cities.require_city(city_code)["code"]
    session = sessionmaker(bind=engine)
    with session() as db:
        rows = db.scalars(select(Project).where(Project.id.in_(ids))).all()
        for row in rows:
            row.city_code = city
        db.commit()
        updated = sorted(row.id for row in rows)
    return {"city": city, "updated": updated, "missing": sorted(set(ids) - set(updated))}


def main():
    parser = argparse.ArgumentParser(description='Backfill city_code for audited project IDs')
    parser.add_argument('--ids', required=True, help='comma separated project ids')
    parser.add_argument('--city', required=True, help='registered city code')
    parser.add_argument('--database', default=DATABASE_URL)
    args = parser.parse_args()
    ids = [int(part) for part in args.ids.split(',') if part.strip()]
    engine = make_engine(args.database)
    migrate(engine)
    print(json.dumps(backfill(engine, ids, args.city), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
