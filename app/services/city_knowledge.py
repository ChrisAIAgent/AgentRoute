import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from app.config import TAC_KNOWLEDGE_DIR
from app.errors import AppError


@dataclass(frozen=True)
class CityKnowledge:
    city: str
    version: str
    sha256: str
    source: str
    text: str


def project_city(project):
    code = str(getattr(project, 'city_code', None) or '').strip().lower()
    if code:
        return code
    # Legacy rows created before city_code existed; keep the old inference
    # only until they are backfilled.
    settings = json.loads(project.settings or '{}')
    explicit = str(settings.get('city') or '').strip().lower()
    if explicit:
        return explicit
    name = f"{project.name} {project.plan_date}".lower()
    if any(token in name for token in ('montreal', 'montréal', '蒙特利尔', 'mtl')):
        return 'montreal'
    return ''


def load_city_knowledge(project):
    city = project_city(project)
    if not city:
        raise AppError(422, 'E_CITY_RULES_MISSING', '项目未设置城市，无法加载调度规则', {'setting': 'city'})
    if not re.fullmatch(r'[a-z0-9_-]{2,40}', city):
        raise AppError(422, 'E_CITY_RULES_MISSING', '城市标识无效', {'city': city})
    path = TAC_KNOWLEDGE_DIR / city / '分单知识库.md'
    if not path.is_file():
        raise AppError(503, 'E_CITY_RULES_MISSING', f'未找到 {city} 的私有调度知识库', {'path': str(path)})
    try:
        raw = path.read_bytes()
        text = raw.decode('utf-8')
    except (OSError, UnicodeError) as exc:
        raise AppError(503, 'E_CITY_RULES_UNREADABLE', '私有调度知识库无法读取', {'path': str(path)}) from exc
    digest = hashlib.sha256(raw).hexdigest()
    return CityKnowledge(city=city, version=digest[:12], sha256=digest, source=str(path), text=text)


def knowledge_excerpt(knowledge, limit=12000):
    text = knowledge.text
    if len(text) <= limit:
        return text
    return text[:limit] + '\n\n[知识库内容已截断，完整版本由服务端哈希记录]'
