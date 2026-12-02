from typing import Annotated
from datetime import date
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re

from app.config import DEFAULT_MATRIX_MODE, DEFAULT_PLACEHOLDER_PATTERN, DEFAULT_ROAD_FACTOR

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    plan_date: date
    # No default: a project stays reset (NULL) until an operator assigns its city;
    # the web UI always sends the city the project was created in.
    city_code: str | None = Field(default=None, min_length=2, max_length=40)
    timezone: str = "America/Toronto"
    distance_unit: Literal["km", "mi"] = "km"
    depot_lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    depot_lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    depot_address: str | None = Field(default=None, max_length=500)

    @field_validator("city_code")
    @classmethod
    def normalize_city_code(cls, value):
        return value.strip().lower() if value is not None else None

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


DriverAddressText = Annotated[str, Field(min_length=1, max_length=500)]


class DriverAddressLocationInput(StrictModel):
    city: str = Field(min_length=1, max_length=100, pattern=r'.*\S.*')
    name: str = Field(min_length=1, max_length=200, pattern=r'.*\S.*')
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)


class DriverAddressLocationEdit(DriverAddressLocationInput):
    addresses: list[DriverAddressText] = Field(min_length=1, max_length=500)
    version: int = Field(ge=0)


class DriverAddressBinding(StrictModel):
    addresses: list[DriverAddressText] = Field(min_length=1, max_length=500)
    location_id: int | None = Field(default=None, gt=0)
    new_location: DriverAddressLocationInput | None = None


class VisitPatch(StrictModel):
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    tw_start: int | None = Field(default=None, ge=0, le=1439)
    tw_end: int | None = Field(default=None, ge=0, le=1439)
    load: int = Field(default=0, ge=0, strict=True)
    duration_min: int = Field(default=10, gt=0, strict=True)


class VisitsBulkDelete(StrictModel):
    visit_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(min_length=1)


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
    driver_ids: list[int] = Field(default_factory=list)
    relax_shift: bool = False
    ignore_capacity: bool = False


class SolveRequest(StrictModel):
    options: SolveOptions = Field(default_factory=SolveOptions)


class Move(StrictModel):
    visit_id: int = Field(strict=True)
    driver_id: int | None
    position: int | None = Field(default=None, strict=True)


class StepsPatch(StrictModel):
    moves: list[Move] = Field(min_length=1)
    optimize: bool = Field(default=False, strict=True)


class RouteOptimize(StrictModel):
    driver_ids: list[Annotated[int, Field(strict=True)]]


class AssignOptimize(RouteOptimize):
    visit_ids: list[Annotated[int, Field(strict=True)]] = Field(min_length=1)


class BestInsert(AssignOptimize):
    driver_ids: list[Annotated[int, Field(strict=True)]] = Field(min_length=1, max_length=1)


class SwapRoute(StrictModel):
    driver_a: int
    driver_b: int


class DispatchPatch(StrictModel):
    status: Literal['WAITING_FOR_DISPATCH', 'DISPATCHED']


class Break(StrictModel):
    start: int = Field(ge=0, le=2879)
    end: int = Field(ge=0, le=2880)
    duration_min: int | None = Field(default=None, gt=0)


class DriverPatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    locked: bool | None = None
    capacity: int | None = Field(default=None, ge=0)
    shift_start: int | None = Field(default=None, ge=0, lt=1440)
    shift_end: int | None = Field(default=None, ge=0, lt=1440)
    breaks: list[Break] | None = None
    speed_kmh: float | None = Field(default=None, gt=0, le=150, allow_inf_nan=False)
    speed_factor: float | None = Field(default=None, ge=0.1, le=1.9, allow_inf_nan=False)
    start_address: str | None = None
    start_lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    start_lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    end_address: str | None = None
    end_lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    end_lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    phone: str | None = Field(default=None, max_length=100)
    plate: str | None = Field(default=None, max_length=80)
    types: str | None = Field(default=None, max_length=500)


class LockDrivers(StrictModel):
    locked: bool
    driver_ids: list[int] = Field(default_factory=list)


class ProjectSettings(StrictModel):
    optimization_preference: Literal['balanced', 'distance', 'time'] = 'balanced'
    auto_balance: bool = False
    avoid_tolls: bool = False
    use_traffic: bool = False
    tw_mode: Literal['soft', 'hard'] = 'soft'
    fixed_departure: bool = False
    strict_start: bool = False
    stop_lateness_penalty: float = Field(default=50, ge=0)
    driver_lateness_penalty: float = Field(default=50, ge=0)
    default_duration_min: int = Field(default=10, gt=0)
    default_load: int = Field(default=0, ge=0)
    distance_unit: Literal['km', 'mi'] = 'km'
    time_unit: Literal['min', 'h'] = 'min'
    map_provider: Literal['osm', 'custom'] = 'osm'
    plan_basemap: Literal['original', 'bright', 'positron', 'mtl'] = 'mtl'
    map_key: str = ''
    tile_url: str = ''
    tile_attribution: str = ''
    road_factor: float = Field(default=DEFAULT_ROAD_FACTOR, ge=1, le=4)
    matrix_mode: Literal['geometric', 'road'] = DEFAULT_MATRIX_MODE

    @field_validator('matrix_mode')
    @classmethod
    def use_road_matrix(cls, value):
        # Accept legacy settings payloads and normalize them to the current policy.
        return DEFAULT_MATRIX_MODE
    placeholder_driver_pattern: str = Field(default=DEFAULT_PLACEHOLDER_PATTERN, max_length=200)
    export_prefix: str = 'Routific'
    include_custom_columns: bool = True
    language: Literal['zh', 'en'] = 'zh'

    @field_validator('placeholder_driver_pattern')
    @classmethod
    def validate_placeholder_pattern(cls, value):
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError('占位司机正则无效') from exc
        return value
class CitySettings(StrictModel):
    version: int = Field(ge=0)
    depot_address: str = Field(default='', max_length=500)
    depot_lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    depot_lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    settings: ProjectSettings


class TacStart(StrictModel):
    driver_id: int = Field(gt=0, strict=True)
    instruction: str = Field(min_length=1, max_length=2000)
    solution_id: int | None = Field(default=None, gt=0, strict=True)
    conversation_id: str | None = Field(default=None, max_length=64)


class TacKeep(StrictModel):
    if_match: int = Field(ge=0, strict=True)
    reason: Literal['avoid_wait', 'less_distance', 'fewer_crossings', 'keep_order'] | None = None


class TacApply(TacKeep):
    candidate_id: str = Field(min_length=1, max_length=64)


class TacModelConfig(StrictModel):
    provider: str = Field(min_length=1, max_length=40)
    model_name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(default='', max_length=500)
    api_key: str | None = Field(default=None, max_length=4096, repr=False)


class DriverCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200, pattern=r".*\S.*")
    start_address: str = ''
    start_lat: float | None = Field(default=None, ge=-90, le=90)
    start_lng: float | None = Field(default=None, ge=-180, le=180)
    shift_start: int = Field(ge=0, lt=1440)
    shift_end: int = Field(ge=0, lt=1440)
    capacity: int = Field(ge=0)


class PlanningGeometry(StrictModel):
    type: Literal['Polygon'] = 'Polygon'
    coordinates: list[list[tuple[float, float]]]

    @field_validator('coordinates')
    @classmethod
    def valid_ring(cls, value):
        if len(value) != 1 or len(value[0]) < 4:
            raise ValueError('多边形必须包含一个至少三个顶点的闭合环')
        ring = value[0]
        if ring[0] != ring[-1]:
            raise ValueError('多边形首尾坐标必须相同')
        if len(set(ring)) < 3:
            raise ValueError('多边形至少需要三个不同顶点')
        for lng, lat in ring:
            if not -180 <= lng <= 180 or not -90 <= lat <= 90:
                raise ValueError('多边形坐标超出有效范围')
        return value


class PlanningRegionInput(StrictModel):
    route_no: int = Field(ge=0, strict=True)
    driver_name: str = Field(min_length=1, max_length=200, pattern=r'.*\S.*')
    plate: str = Field(default='', max_length=80)
    departure: str = Field(default='', max_length=5, pattern=r'^(?:\d{2}:\d{2})?$')
    estimated_stop_count: int = Field(default=0, ge=0, strict=True)
    estimated_load: int = Field(default=0, ge=0, strict=True)
    geometry: PlanningGeometry


class PlanningDocumentCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    plan_date: date | None = None
    trip: str = Field(default='', max_length=120)
    regions: list[PlanningRegionInput] = Field(default_factory=list)


class PlanningDocumentPatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    plan_date: date | None = None
    trip: str | None = Field(default=None, max_length=120)
    regions: list[PlanningRegionInput] | None = None
    actor: Literal['human', 'agent'] = 'human'


class PlanningAgentRequest(StrictModel):
    expected_version: int = Field(ge=0, strict=True)
    regions: list[PlanningRegionInput]
    actor: Literal['agent'] = 'agent'
