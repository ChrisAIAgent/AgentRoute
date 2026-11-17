from fastapi import APIRouter, Request
from app.schemas import SolveRequest

router=APIRouter(prefix='/api/projects')

@router.post('/{pid}/solve',status_code=202)
def solve(pid:int,data:SolveRequest,request:Request):
    return request.app.state.jobs.start(pid,data.options.model_dump(exclude_unset=True))
