from typing import Literal
from urllib.parse import quote
from fastapi import APIRouter,Depends,Response
from app.db import get_db
from app.services import exporter

router = APIRouter(prefix='/api/projects')


@router.get('/{pid}/export/preview')
def preview(pid:int,db=Depends(get_db)):
    return exporter.preview(db,pid)


@router.get('/{pid}/export/{kind}')
def download(pid:int,kind:Literal['solution','summary','all'],db=Depends(get_db)):
    name,content,media = exporter.download(db,pid,kind)
    return Response(content,media_type=media,headers={'Content-Disposition':f"attachment; filename*=UTF-8''{quote(name)}"})
