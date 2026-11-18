"""ADR-021: retire name-based placeholder flags for 挂单号 without rewriting saved history."""
import json

import sqlalchemy as sa

from app.config import RETIRED_PLACEHOLDER_PATTERN
from app.models import Driver, Project


def retire_legacy_flags(db):
    """Idempotent: unflag retired-name drivers and clear the retired default pattern.

    Accepts a Session or a plain Connection (alembic). Explicit patterns for other names stay.
    """
    driver = Driver.__table__
    db.execute(sa.update(driver).where(driver.c.is_placeholder == 1,
                                       driver.c.name.like(f'%{RETIRED_PLACEHOLDER_PATTERN}%'))
               .values(is_placeholder=0))
    project = Project.__table__
    for pid, settings in db.execute(sa.select(project.c.id, project.c.settings)).all():
        stored = json.loads(settings or '{}')
        if stored.get('placeholder_driver_pattern') == RETIRED_PLACEHOLDER_PATTERN:
            stored['placeholder_driver_pattern'] = ''
            db.execute(sa.update(project).where(project.c.id == pid)
                       .values(settings=json.dumps(stored, ensure_ascii=False)))
    flush = getattr(db, 'flush', None)
    if flush is not None:
        flush()