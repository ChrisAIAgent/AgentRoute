from fastapi import APIRouter, Response

from app import engine_versions
from app.config import OSRM_URL

router = APIRouter(prefix="/api")

@router.get("/health")
def health():
    import ortools
    return {"status": "ok", "solver": "ortools", "solver_version":ortools.__version__}


@router.get("/engines")
def engines(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {
        "local": engine_versions.local_engine_identity(engine_versions.LOCAL_ENGINE_VERSION),
        "releases": [
            {"version": version, "summary": summary}
            for version, summary in engine_versions.LOCAL_ENGINE_RELEASES.items()
        ],
        "global": {"name": "OR-Tools", "version": health()["solver_version"]},
        "road": {"name": "OSRM", "configured": bool(OSRM_URL)},
    }
