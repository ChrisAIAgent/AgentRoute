import asyncio
import json
import os
import time
import tempfile
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx

from pydantic import BaseModel, Field
from pydantic_ai import Agent, PromptedOutput, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.config import TAC_MODEL_API_KEY_ENV, TAC_MODEL_BASE_URL, TAC_MODEL_CONFIG_FILE, TAC_MODEL_NAME, TAC_MODEL_PROVIDER
from app.errors import AppError
from app.services.city_knowledge import knowledge_excerpt


class TacDecision(BaseModel):
    action: Literal['analyze', 'sequence', 'clarify'] = 'analyze'
    reply: str = Field(min_length=1, max_length=4000)
    candidate_id: str | None = Field(default=None, max_length=64)


class TacDeps:
    def __init__(self, analysis, knowledge):
        self.analysis = analysis
        self.knowledge = knowledge


def _stored_configuration():
    path = Path(TAC_MODEL_CONFIG_FILE)
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}


def configuration():
    config, _ = _configuration_with_key()
    return config


def _configuration_with_key():
    stored = _stored_configuration()
    provider = stored.get('provider') or TAC_MODEL_PROVIDER
    model_name = stored.get('model_name', TAC_MODEL_NAME)
    base_url = stored.get('base_url', TAC_MODEL_BASE_URL)
    api_key_env = TAC_MODEL_API_KEY_ENV
    key = stored.get('api_key') or ''
    if not key and base_url.rstrip('/') == TAC_MODEL_BASE_URL.rstrip('/'):
        key = os.environ.get(api_key_env, '')
    return {
        'configured': bool(model_name and key),
        'provider': provider,
        'model_name': model_name,
        'config_id': f'{provider}:{model_name}',
        'base_url': base_url,
        'api_key_env': api_key_env,
        'has_api_key': bool(key),
    }, key


def save_configuration(data):
    provider = str(data.get('provider') or '').strip()
    model_name = str(data.get('model_name') or '').strip()
    base_url = str(data.get('base_url') or '').strip()
    stored = _stored_configuration()
    api_key = (data.get('api_key') or '').strip()
    if not api_key:
        saved_url = stored.get('base_url', TAC_MODEL_BASE_URL)
        if base_url.rstrip('/') != saved_url.rstrip('/'):
            raise AppError(422, 'E_VALIDATION', '更改 Base URL 时，请输入该服务的 API Key')
        api_key = stored.get('api_key') or ''
    if provider != 'openai':
        raise AppError(422, 'E_VALIDATION', '当前仅支持 OpenAI 兼容 Provider', {'provider': provider})
    if not model_name:
        raise AppError(422, 'E_VALIDATION', '模型名称不能为空')
    return _write_configuration({'provider': provider, 'model_name': model_name, 'base_url': base_url, **({'api_key': api_key} if api_key else {})})


def clear_configuration():
    return _write_configuration({'model_name': '', 'base_url': ''})


def _write_configuration(values):
    path = Path(TAC_MODEL_CONFIG_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        json.dump(values, file, ensure_ascii=False)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return configuration()


class AgnesTransport(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        response = await super().handle_async_request(request)
        if not response.is_success or not request.url.path.endswith('/chat/completions'):
            return response
        if 'application/json' not in response.headers.get('content-type', ''):
            return response
        await response.aread()
        payload = response.json()
        metadata = payload.get('metadata')
        if not isinstance(metadata, dict) or not isinstance(metadata.get('weight_versions'), list):
            return response
        # Agnes adds this array as version metadata. OpenAI metadata values must be strings.
        metadata['weight_versions'] = json.dumps(metadata['weight_versions'])
        headers = {k: v for k, v in response.headers.items() if k not in ('content-length', 'content-encoding', 'transfer-encoding')}
        return httpx.Response(response.status_code, json=payload, headers=headers, request=request)


def _provider(base_url, key):
    options = {}
    if urlsplit(base_url).hostname == 'apihub.agnes-ai.com':
        options['http_client'] = httpx.AsyncClient(transport=AgnesTransport())
    return OpenAIProvider(base_url=base_url or None, api_key=key, **options)


def connection_test():
    config, key = _configuration_with_key()
    if not config['configured']:
        raise AppError(503, 'E_MODEL_NOT_CONFIGURED', '调度助手模型尚未配置', {'required_env': config['api_key_env']})
    provider = _provider(config['base_url'], key)
    model = OpenAIChatModel(config['model_name'], provider=provider)
    agent = Agent(model=model, output_type=str, instructions='只回复 OK。', retries=0,
                  model_settings={'timeout': 15, 'max_tokens': 20})
    started = time.monotonic()
    try:
        result = agent.run_sync('连接测试')
    except Exception as exc:
        raise AppError(502, 'E_MODEL_FAILED', '调度助手模型连接测试失败', {'type': type(exc).__name__}) from exc
    return {'ok': True, 'model': {k: config[k] for k in ('provider', 'model_name', 'config_id')},
            'latency_ms': round((time.monotonic() - started) * 1000), 'reply': result.output[:200]}


def _candidate(deps: TacDeps, candidate_id: str):
    for candidate in deps.analysis['candidates']:
        if candidate['candidate_id'] == candidate_id:
            return {key: candidate[key] for key in ('candidate_id', 'distance_km', 'late_min', 'late_count',
                    'overtime_min', 'duration_min', 'returned_min', 'load', 'capacity_ok',
                    'group_violations', 'bank_transitions', 'order')}
    raise ValueError(f'未知候选 {candidate_id}')


def route_context(ctx: RunContext[TacDeps]) -> dict:
    """读取当前目标司机、基线站序、指标、规则发现和私有知识库摘要。"""
    analysis = ctx.deps.analysis
    baseline = analysis['baseline']
    return {
        'driver_id': analysis['driver_id'], 'driver_name': analysis['driver_name'],
        'solution_id': analysis['solution_id'], 'project_version': analysis['project_version'],
        'baseline': {key: baseline[key] for key in ('order', 'distance_km', 'late_min', 'late_count',
                    'overtime_min', 'duration_min', 'returned_min', 'load', 'capacity_ok',
                    'group_violations', 'bank_transitions')},
        'findings': analysis['findings'], 'detour_segments': analysis['detour_segments'],
        'measurement': analysis['measurement'], 'recommendation': analysis['recommendation'],
        'knowledge_version': ctx.deps.knowledge.version,
        'knowledge_excerpt': knowledge_excerpt(ctx.deps.knowledge, 6000),
    }


def list_candidates(ctx: RunContext[TacDeps]) -> list[dict]:
    """列出服务端已生成并评估的候选，不接受模型自造站序。"""
    return [_candidate(ctx.deps, item['candidate_id']) for item in ctx.deps.analysis['candidates']]


def evaluate_candidate(ctx: RunContext[TacDeps], candidate_id: str) -> dict:
    """读取一个服务端候选的完整指标与站序。"""
    return _candidate(ctx.deps, candidate_id)


def decide(instruction: str, analysis, knowledge):
    config, key = _configuration_with_key()
    if not config['configured']:
        raise AppError(503, 'E_MODEL_NOT_CONFIGURED', '调度助手模型尚未配置', {
            'provider': config['provider'], 'model_name': config['model_name'],
            'required_env': config['api_key_env'],
        })
    provider = _provider(config['base_url'], key)
    model = OpenAIChatModel(config['model_name'], provider=provider)
    agnes = urlsplit(config['base_url']).hostname == 'apihub.agnes-ai.com'
    if agnes:
        context = {
            'baseline': analysis['baseline'],
            'measurement': analysis['measurement'],
            'findings': analysis['findings'],
            'detour_segments': analysis['detour_segments'],
            'candidates': [_candidate(TacDeps(analysis, knowledge), item['candidate_id']) for item in analysis['candidates']],
            'rules': knowledge_excerpt(knowledge, 6000),
        }
        instruction += '\n以下是服务端已计算的只读数据。只依据这些数据判断，候选编号必须来自候选列表。\n' + json.dumps(context, ensure_ascii=False)
    agent = Agent(
        model=model,
        output_type=PromptedOutput(TacDecision) if agnes else TacDecision,
        deps_type=TacDeps,
        tools=[] if agnes else [route_context, list_candidates, evaluate_candidate],
        instructions=(
            '你是 ChrisDispatch 的 TAC 调度助手。依据提供的只读数据或工具判断，不得编造司机、停点、候选或指标。'
            '先读取当前路线与私有规则，再判断用户是要分析还是要顺路。分析指令不得写方案。'
            '顺路指令只能选择已提供的 candidate_id，并核对候选指标。'
            '若没有更合适候选，明确说明保留原站序及原因。用中文给出可核对的结果。'
        ),
        retries=1,
        model_settings={'timeout': 45, 'max_tokens': 1800},
    )
    try:
        result = agent.run_sync(instruction, deps=TacDeps(analysis, knowledge))
    except Exception as exc:
        raise AppError(502, 'E_MODEL_FAILED', '调度助手模型调用失败', {'type': type(exc).__name__}) from exc
    decision = result.output
    if decision.candidate_id and decision.candidate_id not in {item['candidate_id'] for item in analysis['candidates']}:
        decision.candidate_id = analysis['best_candidate_id']
    return decision.model_dump(), config
