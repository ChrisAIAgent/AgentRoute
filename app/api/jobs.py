from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router=APIRouter(prefix='/api/jobs')

@router.get('/{key}')
def read(key:str,request:Request):
    job=request.app.state.jobs.get(key)
    if job['state']=='failed':
        error=job['error']
        return JSONResponse(status_code=error['status'],content={**job,**error})
    return job


@router.delete('/{key}')
def cancel(key:str,request:Request):
    return request.app.state.jobs.cancel(key)
