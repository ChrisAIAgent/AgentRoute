from fastapi import APIRouter, Depends, Header
from sqlalchemy import select

from app.db import get_db
from app.models import Solution
from app.services.projects import get_project
from app.services import solutions

router=APIRouter(prefix='/api')

@router.get('/projects/{pid}/solutions')
def history(pid:int,db=Depends(get_db)):
    get_project(db,pid)
    return [solutions.summary(s) for s in db.scalars(select(Solution).where(Solution.project_id==pid).order_by(Solution.version_no.desc()))]

@router.get('/solutions/{sid}')
def read(sid:int,db=Depends(get_db)):
    return solutions.read_solution(db,sid)

@router.post('/solutions/{sid}/activate')
def activate(sid:int,if_match:str|None=Header(None),db=Depends(get_db)):
    return solutions.activate(db,sid,if_match)
