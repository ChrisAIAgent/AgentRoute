import os
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# ADR-025: offline/geometric fallback calibration only; matrix_mode=road measures via OSRM /table.
DEFAULT_ROAD_FACTOR = 1.50
DEFAULT_MATRIX_MODE = "road"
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
# Road routing is an optional internal OSRM service. Empty URL = offline straight-line fallback.
OSRM_URL = os.getenv("CHRISDISPATCH_OSRM_URL", "http://127.0.0.1:5000").rstrip("/")
# One OSRM instance per province (transport never crosses province borders) plus
# optional cross-border metro overrides: JSON map of province code ("qc", "on")
# or city code ("ottawa") to base URL. A city key wins over its province key;
# cities in an unmapped province fall back to OSRM_URL.
OSRM_URLS = {key.strip().lower(): value.strip().rstrip("/") for key, value in
             json.loads(os.getenv("CHRISDISPATCH_OSRM_URLS", "{}") or "{}").items()
             if value.strip()}
OSRM_PROFILE = os.getenv("CHRISDISPATCH_OSRM_PROFILE", "driving")
OSRM_DATASET = os.getenv("CHRISDISPATCH_OSRM_DATASET", "")
OSRM_DATA_VERSION = os.getenv("CHRISDISPATCH_OSRM_DATA_VERSION", "")
OSRM_PROBE = os.getenv("CHRISDISPATCH_OSRM_PROBE", "")
# Reject road matches far from the input point, usually outside the loaded extract.
OSRM_MAX_SNAP_M = 5_000
OSRM_TIMEOUT_S = float(os.getenv("CHRISDISPATCH_OSRM_TIMEOUT_S", "8"))
OSRM_MAX_CONCURRENCY = int(os.getenv("CHRISDISPATCH_OSRM_MAX_CONCURRENCY", "4"))
# OSRM /table per-request location cap (server max-table-size); larger matrices are chunked.
OSRM_TABLE_CHUNK = int(os.getenv("CHRISDISPATCH_OSRM_TABLE_CHUNK", "100"))
TAC_KNOWLEDGE_DIR = Path(os.getenv("CHRISDISPATCH_TAC_KNOWLEDGE_DIR", str(ROOT / "agent" / "cities")))
TAC_MODEL_PROVIDER = os.getenv("CHRISDISPATCH_TAC_MODEL_PROVIDER", "openai")
TAC_MODEL_NAME = os.getenv("CHRISDISPATCH_TAC_MODEL_NAME", "")
TAC_MODEL_BASE_URL = os.getenv("CHRISDISPATCH_TAC_MODEL_BASE_URL", "")
TAC_MODEL_API_KEY_ENV = os.getenv("CHRISDISPATCH_TAC_MODEL_API_KEY_ENV", "OPENAI_API_KEY")
TAC_MODEL_CONFIG_FILE = os.getenv("CHRISDISPATCH_TAC_MODEL_CONFIG_FILE", str(ROOT / "data" / "tac_model.json"))
COLUMN_ALIASES = json.loads((ROOT / "app/config/column_aliases.json").read_text(encoding="utf-8"))

READONLY_TOKENS_ENV = 'CHRISDISPATCH_READONLY_TOKENS'
