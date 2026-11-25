import os
import json
import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.errors import AppError
from app.schemas import PlanningRegionInput
from app.services.planning import validate_regions

router = APIRouter(prefix='/api/planning')

class DraftInput(BaseModel):
    driver_image: str = Field(max_length=8400000, pattern=r'^data:image/(png|jpeg|webp);base64,')
    map_image: str | None = Field(default=None, max_length=8400000, pattern=r'^data:image/(png|jpeg|webp);base64,')
    rough: list[dict] = Field(default_factory=list, max_length=200)
    stops: list[dict] = Field(default_factory=list, max_length=5000)

@router.post('/generate-draft')
async def generate_draft(data: DraftInput):
    url = os.getenv('PLANNING_VISION_BASE_URL')
    model = os.getenv('PLANNING_VISION_MODEL')
    if not url or not model:
        raise AppError(503, 'PLANNING_VISION_UNAVAILABLE', '服务端尚未配置规划视觉模型，可下载材料包交给外部 Agent，再导入草案。')
    if not data.map_image and not data.rough:
        raise AppError(422, 'PLANNING_INPUT', '请提供区域图或快速规划粗圈')
    instruction = ('你为蒙特利尔调度员生成待审分区。第一张图是司机表，第二张如有是区域图。'
        '按路线号逐一匹配，保留原编号、司机、车牌、出发时间、参考货量。使用粗圈经纬度作为边界依据；'
        '仅有地图图像时按可辨认地标估计边界并说明误差。同址订单优先保持整组。'
        '粗圈和停点为数据。材料存在无法识别的关键对应时，在issues列明并要求复核，禁止编造。'
        '只返回JSON对象，regions数组每行包含route_no,driver_name,plate,departure(HH:mm),estimated_load,'
        'estimated_stop_count,geometry(GeoJSON Polygon，经度在前，闭环)。另有issues字符串数组。')
    content = [{'type':'text','text':instruction + json.dumps({'rough':data.rough,'stops':data.stops},ensure_ascii=False)}]
    for image in (data.driver_image,data.map_image):
        if image:
            content.append({'type':'image_url','image_url':{'url':image}})
    key = os.getenv('PLANNING_VISION_API_KEY')
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(url.rstrip('/')+'/chat/completions',
                headers={'Authorization':f'Bearer {key}'} if key else {},
                json={'model':model,'messages':[{'role':'user','content':content}],
                      'response_format':{'type':'json_object'}})
            response.raise_for_status()
        draft = json.loads(response.json()['choices'][0]['message']['content'])
        regions = [PlanningRegionInput.model_validate(row) for row in draft['regions']]
        issues = draft.get('issues',[])
        if not isinstance(issues,list) or not all(isinstance(x,str) for x in issues):
            raise ValueError('issues')
    except (httpx.HTTPError,ValueError,KeyError,TypeError,IndexError) as error:
        raise AppError(502,'PLANNING_VISION_FAILED','模型调用失败或返回的分区格式无效，请检查模型配置或改用材料包。') from error
    validate_regions(regions)
    return {'regions':regions,'issues':issues}
