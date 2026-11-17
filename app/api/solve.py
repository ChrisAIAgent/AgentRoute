from fastapi import APIRouter, Request, Header
from app.schemas import SolveRequest

router=APIRouter(prefix='/api/projects')

@router.post('/{pid}/solve',status_code=202)
def solve(pid:int,data:SolveRequest,request:Request,idempotency_key:str|None=Header(None)):
    return request.app.state.idempotency.execute(idempotency_key,f'{pid}:solve',data.model_dump(mode='json'),202,
        lambda: request.app.state.jobs.start(pid,data.options.model_dump(exclude_unset=True)))
