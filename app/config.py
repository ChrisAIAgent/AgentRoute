import os
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("CHRISDISPATCH_DATABASE_URL", f"sqlite:///{(ROOT / 'data/app.db').as_posix()}")
WEB_DIST = ROOT / "web/dist"
COLUMN_ALIASES = json.loads((ROOT / "app/config/column_aliases.json").read_text(encoding="utf-8"))
