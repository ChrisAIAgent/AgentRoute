from datetime import datetime, timezone

from sqlalchemy import Column, Integer, Float, Text, ForeignKey, CheckConstraint, UniqueConstraint, Boolean, Index
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class PlanEdit(Base):
    __tablename__ = 'plan_edit'
    __table_args__ = (
        Index('ix_plan_edit_project_id_id', 'project_id', 'id'),
        Index('ix_plan_edit_project_created', 'project_id', 'created_at'),
        {'sqlite_autoincrement': True},
    )

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey('project.id', ondelete='CASCADE'), nullable=False)
    version = Column(Integer, nullable=False)
    account = Column(Text, nullable=False)
    before_solution = Column(Integer)
    after_solution = Column(Integer)
    resources = Column(Text, nullable=False)
    delta = Column(Text)
    state = Column(Text)
    transition_version = Column(Integer)
    created_at = Column(Text, nullable=False, default=lambda: timestamp(), server_default='')
    kind = Column(Text, nullable=False, default='move', server_default='move')
    orphaned_at = Column(Text)
    journal = Column(Boolean, nullable=False, default=False, server_default='0')


class EngineReview(Base):
    __tablename__ = "engine_review"

    id = Column(Text, primary_key=True)
    project_id = Column(Integer, nullable=False)
    snapshot = Column(Text, nullable=False)
    submission = Column(Text)
    submitted_at = Column(Text)
    created_at = Column(Text, nullable=False, default=lambda: timestamp(), server_default='')


class AuditShot(Base):
    __tablename__ = 'audit_shot'
    __table_args__ = (Index('ix_audit_shot_project_created', 'project_id', 'created_at'),)
    id = Column(Text, primary_key=True)
    project_id = Column(Integer, ForeignKey('project.id', ondelete='CASCADE'), nullable=False)
    review_id = Column(Text)
    plan_edit_id = Column(Integer)
    milestone = Column(Text, nullable=False)
    slot = Column(Text, nullable=False)
    content_type = Column(Text, nullable=False)
    file_path = Column(Text, nullable=False)
    byte_size = Column(Integer, nullable=False)
    created_at = Column(Text, nullable=False, default=lambda: timestamp())


class DriverAddressLocation(Base):
    __tablename__ = 'driver_address_location'

    id = Column(Integer, primary_key=True)
    city = Column(Text, nullable=False)
    name = Column(Text, nullable=False)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    version = Column(Integer, nullable=False, default=0)


class DriverAddressAlias(Base):
    __tablename__ = 'driver_address_alias'

    key = Column(Text, primary_key=True)
    address = Column(Text, nullable=False)
    location_id = Column(Integer, ForeignKey('driver_address_location.id', ondelete='CASCADE'),
                         nullable=False, index=True)


def timestamp():
    # Audit timestamps only; business times are minute integers.
    return datetime.now(timezone.utc).isoformat()


class Project(Base):
    __tablename__ = "project"
    __table_args__ = (CheckConstraint("distance_unit IN ('km','mi')"),)
    id = Column(Integer, primary_key=True)
    name = Column(Text, nullable=False)
    plan_date = Column(Text, nullable=False)
    city_code = Column(Text)
    timezone = Column(Text, nullable=False, default="America/Toronto")
    distance_unit = Column(Text, nullable=False, default="km")
    export_prefix = Column(Text, nullable=False, default="Routific")
    options = Column(Text, nullable=False, default="{}")
    settings = Column(Text, nullable=False, default="{}")
    version = Column(Integer, nullable=False, default=0)
    depot_lat = Column(Float)
    depot_lng = Column(Float)
    depot_address = Column(Text)
    active_solution_id = Column(Integer)
    created_at = Column(Text, nullable=False, default=timestamp)
    updated_at = Column(Text, nullable=False, default=timestamp)


class CityDefaults(Base):
    __tablename__ = 'city_defaults'

    city_code = Column(Text, primary_key=True)
    version = Column(Integer, nullable=False)
    payload = Column(Text, nullable=False)


class Driver(Base):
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
    # 司机速度倍率：NULL = 100%（正常速度）。仅作为行车时间的除数，永不从 speed_kmh 反推。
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


class TacRouteSnapshot(Base):
    __tablename__ = "tac_route_snapshot"
    project_id = Column(Integer, ForeignKey("project.id", ondelete="CASCADE"), primary_key=True)
    plan_date = Column(Text, primary_key=True)
    driver_id = Column(Integer, primary_key=True)
    initial_json = Column(Text, nullable=False)
    download_version = Column(Integer)
    final_json = Column(Text)
    reason = Column(Text)


class TacExportObservation(Base):
    __tablename__ = "tac_export_observation"
    project_id = Column(Integer, ForeignKey("project.id", ondelete="CASCADE"), primary_key=True)
    plan_date = Column(Text, primary_key=True, index=True)
    download_version = Column(Integer, primary_key=True)
    driver_id = Column(Integer, primary_key=True)
    status = Column(Text, nullable=False)
    final_json = Column(Text, nullable=False)
    reason = Column(Text)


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


class PlanningDocument(Base):
    __tablename__ = 'planning_document'
    __table_args__ = (CheckConstraint("status IN ('draft','confirmed')"),)
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey('project.id', ondelete='SET NULL'), index=True)
    name = Column(Text, nullable=False)
    plan_date = Column(Text)
    trip = Column(Text, nullable=False, default='')
    version = Column(Integer, nullable=False, default=0)
    status = Column(Text, nullable=False, default='draft')
    created_by = Column(Text, nullable=False, default='human')
    updated_by = Column(Text, nullable=False, default='human')
    created_at = Column(Text, nullable=False, default=timestamp)
    updated_at = Column(Text, nullable=False, default=timestamp)


class PlanningRegion(Base):
    __tablename__ = 'planning_region'
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey('planning_document.id', ondelete='CASCADE'), nullable=False, index=True)
    driver_id = Column(Integer, ForeignKey('driver.id', ondelete='SET NULL'))
    route_no = Column(Integer, nullable=False)
    driver_name = Column(Text, nullable=False)
    plate = Column(Text, nullable=False, default='')
    departure = Column(Text, nullable=False, default='')
    estimated_stop_count = Column(Integer, nullable=False, default=0)
    estimated_load = Column(Integer, nullable=False, default=0)
    geometry = Column(Text, nullable=False)
    seq = Column(Integer, nullable=False)
    created_at = Column(Text, nullable=False, default=timestamp)
    updated_at = Column(Text, nullable=False, default=timestamp)


class TacConversation(Base):
    __tablename__ = 'tac_conversation'
    id = Column(Text, primary_key=True)
    project_id = Column(Integer, ForeignKey('project.id', ondelete='CASCADE'), nullable=False, index=True)
    user_key = Column(Text, nullable=False, default='local')
    driver_id = Column(Integer, ForeignKey('driver.id', ondelete='SET NULL'))
    created_at = Column(Text, nullable=False, default=timestamp)
    updated_at = Column(Text, nullable=False, default=timestamp)


class TacMessage(Base):
    __tablename__ = 'tac_message'
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Text, ForeignKey('tac_conversation.id', ondelete='CASCADE'), nullable=False, index=True)
    role = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    metadata_json = Column(Text, nullable=False, default='{}')
    created_at = Column(Text, nullable=False, default=timestamp)


class TacRun(Base):
    __tablename__ = 'tac_run'
    __table_args__ = (CheckConstraint("state IN ('queued','running','succeeded','failed','cancelled','taken_over')"),)
    id = Column(Text, primary_key=True)
    project_id = Column(Integer, ForeignKey('project.id', ondelete='CASCADE'), nullable=False, index=True)
    conversation_id = Column(Text, ForeignKey('tac_conversation.id', ondelete='CASCADE'), nullable=False, index=True)
    driver_id = Column(Integer, ForeignKey('driver.id', ondelete='SET NULL'), nullable=False)
    solution_id = Column(Integer, ForeignKey('solution.id', ondelete='SET NULL'), nullable=True)
    project_version = Column(Integer, nullable=False)
    instruction = Column(Text, nullable=False)
    intent = Column(Text, nullable=False, default='analyze')
    state = Column(Text, nullable=False, default='queued')
    phase = Column(Text, nullable=False, default='accepted')
    model_provider = Column(Text, nullable=False, default='')
    model_name = Column(Text, nullable=False, default='')
    model_config_id = Column(Text, nullable=False, default='')
    knowledge_version = Column(Text, nullable=False, default='')
    knowledge_hash = Column(Text, nullable=False, default='')
    candidate_json = Column(Text, nullable=False, default='{}')
    result_json = Column(Text, nullable=False, default='{}')
    error_json = Column(Text)
    takeover_requested = Column(Integer, nullable=False, default=0)
    created_at = Column(Text, nullable=False, default=timestamp)
    updated_at = Column(Text, nullable=False, default=timestamp)


class TacEvent(Base):
    __tablename__ = 'tac_event'
    __table_args__ = (UniqueConstraint('run_id', 'seq'),)
    id = Column(Integer, primary_key=True)
    run_id = Column(Text, ForeignKey('tac_run.id', ondelete='CASCADE'), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    phase = Column(Text, nullable=False)
    payload_json = Column(Text, nullable=False, default='{}')
    created_at = Column(Text, nullable=False, default=timestamp)


class TacRouteChoice(Base):
    __tablename__ = 'tac_route_choice'

    run_id = Column(Text, primary_key=True)
    user_key = Column(Text, nullable=False)
    city = Column(Text, nullable=False)
    project_id = Column(Integer, nullable=False)
    payload_json = Column(Text, nullable=False)
    created_at = Column(Text, nullable=False, default=timestamp)
