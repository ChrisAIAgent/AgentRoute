from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select

from app.db import get_db
from app.services.pagination import page
from app.models import Solution
from app.services.projects import get_project
from app.services import solutions

router=APIRouter(prefix='/api')

@router.get('/projects/{pid}/solutions')
def history(pid:int,limit:int=Query(50,ge=1,le=500),offset:int=Query(0,ge=0),db=Depends(get_db)):
    get_project(db,pid)
    return page(db,Solution,select(Solution).where(Solution.project_id==pid).order_by(Solution.version_no.desc()),solutions.summary,limit,offset)

@router.get('/solutions/{sid}')
def read(sid:int,db=Depends(get_db)):
    return solutions.read_solution(db,sid)

@router.post('/solutions/{sid}/activate')
def activate(sid:int,if_match:str|None=Header(None),db=Depends(get_db)):
    return solutions.activate(db,sid,if_match)
