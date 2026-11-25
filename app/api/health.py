from fastapi import APIRouter

router = APIRouter(prefix="/api")

@router.get("/health")
def health():
    import ortools
    return {"status": "ok", "solver": "ortools", "solver_version":ortools.__version__}
