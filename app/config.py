import os
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROAD_FACTOR = 1.50
# ADR-008 time estimation is independent of the reported distance calibration.
TRAVEL_TIME_FACTOR = 1.30
DEFAULT_PLACEHOLDER_PATTERN = ""
# ADR-021: 挂单号 is a regular vehicle. Old projects may still save the retired default pattern,
# so the name itself is guarded everywhere instead of trusting the stored setting.
RETIRED_PLACEHOLDER_PATTERN = "挂单号"


def retired_placeholder_name(name):
    return RETIRED_PLACEHOLDER_PATTERN in (name or "")
DATABASE_URL = os.getenv("CHRISDISPATCH_DATABASE_URL", f"sqlite:///{(ROOT / 'data/app.db').as_posix()}")
WEB_DIST = ROOT / "web/dist"
COLUMN_ALIASES = json.loads((ROOT / "app/config/column_aliases.json").read_text(encoding="utf-8"))
