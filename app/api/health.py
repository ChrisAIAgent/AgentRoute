from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from app import engine_versions
from app.config import OSRM_URL
from app.services.road_health import road_status

router = APIRouter(prefix="/api")

@router.get("/health")
def health():
    import ortools
    return {"status": "ok", "solver": "ortools", "solver_version":ortools.__version__}


@router.get("/health/road")
def road_health():
    result = road_status()
    return JSONResponse(result, status_code=200 if result["status"] == "ok" else 503,
                        headers={"Cache-Control": "no-store"})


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
