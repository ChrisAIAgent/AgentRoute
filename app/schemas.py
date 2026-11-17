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
