from datetime import datetime, timezone

from sqlalchemy import Column, Integer, Float, Text, ForeignKey, CheckConstraint
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def timestamp():
    # Audit timestamps only; business times are minute integers.
    return datetime.now(timezone.utc).isoformat()


class Project(Base):
    __tablename__ = "project"
    __table_args__ = (CheckConstraint("distance_unit IN ('km','mi')"),)
    id = Column(Integer, primary_key=True)
    name = Column(Text, nullable=False)
    plan_date = Column(Text, nullable=False)
    timezone = Column(Text, nullable=False, default="America/Toronto")
    distance_unit = Column(Text, nullable=False, default="km")
    export_prefix = Column(Text, nullable=False, default="Routific")
    options = Column(Text, nullable=False, default="{}")
    settings = Column(Text, nullable=False, default="{}")
    version = Column(Integer, nullable=False, default=0)
    depot_lat = Column(Float, nullable=False, default=45.40021)
    depot_lng = Column(Float, nullable=False, default=-73.51757)
    active_solution_id = Column(Integer)
    created_at = Column(Text, nullable=False, default=timestamp)
    updated_at = Column(Text, nullable=False, default=timestamp)


class Driver(Base):
    archived = Column(Integer, nullable=False, default=0, server_default="0")
    __tablename__ = "driver"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    name = Column(Text, nullable=False)
    phone = Column(Text)
    person_key = Column(Text, nullable=False)
    trip_seq = Column(Integer, nullable=False, default=1)
    plate = Column(Text)
    capacity = Column(Integer, nullable=False, default=0)
    types = Column(Text)
    shift_start = Column(Integer, nullable=False)
    shift_end = Column(Integer, nullable=False)
    start_address = Column(Text, nullable=False)
    start_lat = Column(Float)
    start_lng = Column(Float)
    locked = Column(Integer, nullable=False, default=0)
    breaks = Column(Text, nullable=False, default='[]')
    speed_kmh = Column(Float)
    # Routific legacy Driving Speed: NULL = 100% = Normal. Never derived from speed_kmh (docs/16 §5).
    speed_factor = Column(Float)
    end_address = Column(Text)
    end_lat = Column(Float)
    end_lng = Column(Float)
    dispatch_status = Column(Text, nullable=False, default='WAITING_FOR_DISPATCH')
    dispatch_updated_at = Column(Text)
    is_placeholder = Column(Integer, nullable=False, default=0, server_default='0')


class Visit(Base):
    __tablename__ = "visit"
    id = Column(Integer, primary_key=True)
    archived = Column(Integer, nullable=False, default=0)
    project_id = Column(Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(Text, nullable=False)
    address = Column(Text)
    location_name = Column(Text)
    street = Column(Text)
    city = Column(Text)
    state = Column(Text)
    zip = Column(Text)
    lat = Column(Float)
    lng = Column(Float)
    tw_start = Column(Integer)
    tw_end = Column(Integer)
    duration_min = Column(Integer, nullable=False, default=10)
    load = Column(Integer, nullable=False, default=0)
    types = Column(Text)
    notes = Column(Text)
    notes2 = Column(Text)
    phone = Column(Text)
    email = Column(Text)
    photo_url = Column(Text)
    custom_notes = Column(Text, nullable=False, default="{}")
    geocode_state = Column(Text, nullable=False, default="pending")


class Solution(Base):
    __tablename__ = "solution"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False)
    version_no = Column(Integer, nullable=False)
    status = Column(Text, nullable=False)
    solver = Column(Text)
    metrics = Column(Text, nullable=False, default="{}")
    options = Column(Text, nullable=False, default="{}")
    unserved = Column(Text, nullable=False, default="[]")
    fingerprint = Column(Text, nullable=False, default="")
    created_at = Column(Text, nullable=False, default=timestamp)


class Step(Base):
    __tablename__ = "step"
    id = Column(Integer, primary_key=True)
    solution_id = Column(Integer, ForeignKey("solution.id", ondelete="CASCADE"), nullable=False)
    driver_id = Column(Integer, ForeignKey("driver.id"), nullable=False)
    visit_id = Column(Integer, ForeignKey("visit.id"))
    stop_number = Column(Integer, nullable=False)
    seq = Column(Integer, nullable=False)
    arrival_min = Column(Integer, nullable=False)
    start_min = Column(Integer)
    finish_min = Column(Integer)
    idle_min = Column(Integer, nullable=False, default=0)
    distance_m = Column(Float)  # NULL preserves the ADR-003 uncomputed-distance state.
    load = Column(Integer)


class ColumnConfig(Base):
    __tablename__ = "column_config"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False)
    kind = Column(Text, nullable=False)
    key = Column(Text, nullable=False)
    label = Column(Text, nullable=False)
    seq = Column(Integer, nullable=False)
    enabled = Column(Integer, nullable=False, default=1)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_key"
    key = Column(Text, primary_key=True)
    scope = Column(Text, nullable=False, index=True)
    request_hash = Column(Text, nullable=False)
    status_code = Column(Integer, nullable=False)
    response_json = Column(Text, nullable=False)
    created_at = Column(Text, nullable=False)
    expires_at = Column(Text, nullable=False, index=True)


class Job(Base):
    __tablename__ = 'job'
    __table_args__ = (CheckConstraint("state IN ('queued','running','cancelling','cancelled','succeeded','failed')"),)
    id = Column(Text, primary_key=True)
    project_id = Column(Integer, ForeignKey('project.id', ondelete='CASCADE'), nullable=False)
    kind = Column(Text, nullable=False)
    state = Column(Text, nullable=False)
    phase = Column(Text, nullable=False)
    done = Column(Integer, nullable=False, default=0)
    total = Column(Integer, nullable=False, default=5)
    input_version = Column(Integer, nullable=False)
    result_solution_id = Column(Integer, ForeignKey('solution.id', ondelete='SET NULL'))
    error_json = Column(Text)
    cancel_requested = Column(Integer, nullable=False, default=0)
    created_at = Column(Text, nullable=False, default=timestamp)
    updated_at = Column(Text, nullable=False, default=timestamp)
