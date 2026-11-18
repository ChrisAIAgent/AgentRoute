from datetime import date
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    plan_date: date
    timezone: str = "America/Toronto"
    distance_unit: Literal["km", "mi"] = "km"
    depot_lat: float = Field(default=45.40021, ge=-90, le=90, allow_inf_nan=False)
    depot_lng: float = Field(default=-73.51757, ge=-180, le=180, allow_inf_nan=False)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError:
            raise ValueError("未知时区")
        return value


class ProjectPatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    plan_date: date | None = None
    distance_unit: Literal["km", "mi"] | None = None
    depot_lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    depot_lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)


class Duplicate(StrictModel):
    name: str = Field(min_length=1, max_length=200)


class ImportCommit(StrictModel):
    import_id: str


class VisitPatch(StrictModel):
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    tw_start: int | None = Field(default=None, ge=0, le=1439)
    tw_end: int | None = Field(default=None, ge=0, le=1439)
    load: int = Field(default=0, ge=0, strict=True)
    duration_min: int = Field(default=10, gt=0, strict=True)


class SolveWeights(StrictModel):
    unserved: float = Field(default=1000, ge=0, allow_inf_nan=False)
    late: float = Field(default=50, ge=0, allow_inf_nan=False)
    overtime: float = Field(default=50, ge=0, allow_inf_nan=False)
    vehicles: float = Field(default=10, ge=0, allow_inf_nan=False)
    distance: float = Field(default=1, ge=0, allow_inf_nan=False)
    time: float = Field(default=0.5, ge=0, allow_inf_nan=False)


class SolveOptions(StrictModel):
    time_limit_s: float = Field(default=30, gt=0, le=30, allow_inf_nan=False)
    first_solution_s: float = Field(default=5, gt=0, le=30, allow_inf_nan=False)
    seed: int = Field(default=0, ge=0, le=2147483647, strict=True)
    tw_mode: Literal['soft','hard'] = 'soft'
    allow_unserved: bool = True
    weights: SolveWeights = Field(default_factory=SolveWeights)


class SolveRequest(StrictModel):
    options: SolveOptions = Field(default_factory=SolveOptions)


class Move(StrictModel):
    visit_id: int = Field(strict=True)
    driver_id: int | None
    position: int | None = Field(default=None, strict=True)


class StepsPatch(StrictModel):
    moves: list[Move] = Field(min_length=1)
