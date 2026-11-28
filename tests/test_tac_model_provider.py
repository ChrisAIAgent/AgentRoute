import asyncio
import json

import httpx
import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from app.errors import AppError
from app.services import model_provider
from app.services.city_knowledge import CityKnowledge
from app.services.route_analysis import analyze_driver
from tests.test_tac_route_analysis import solution, sixty_stop_snapshot


def knowledge():
    return CityKnowledge(city='montreal', version='test', sha256='0' * 64, source='test', text='同地址整组，不跨河。')


def test_decide_uses_readonly_tools_and_returns_structured_decision(monkeypatch, tmp_path):
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(tmp_path / 'tac.json'))
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    model_provider.save_configuration({'provider': 'openai', 'model_name': 'fake', 'base_url': ''})
    analysis = analyze_driver(solution(sixty_stop_snapshot()), 1)
    analysis.pop('explanation_facts')  # Exercise legacy tool turns as well as the new explanation path.
    calls = []

    def fake_model(messages, agent_info):
        calls.append([part.tool_name for response in messages if isinstance(response, ModelResponse) for part in response.parts if isinstance(part, ToolCallPart)])
        if len(calls) == 1:
            return ModelResponse(parts=[
                ToolCallPart(tool_name='route_context', args={}),
                ToolCallPart(tool_name='list_candidates', args={}),
                ToolCallPart(tool_name='evaluate_candidate', args={'candidate_id': analysis['best_candidate_id']}),
            ])
        returned = [part for message in messages for part in message.parts
                    if isinstance(part, ToolReturnPart)]
        listed = next(part.content for part in returned if part.tool_name == 'list_candidates')
        assert len(listed) == len(analysis['candidates'])
        assert 1 <= len(listed) <= 20
        assert all('steps' not in candidate and 'timing' not in candidate for candidate in listed)
        return ModelResponse(parts=[ToolCallPart(tool_name=agent_info.output_tools[0].name, args={
            'action': 'sequence', 'reply': '已核对候选，建议写回。', 'candidate_id': analysis['best_candidate_id'],
        })])

    monkeypatch.setattr(model_provider, 'OpenAIProvider', lambda **kwargs: None)
    monkeypatch.setattr(model_provider, 'OpenAIChatModel', lambda name, provider: FunctionModel(fake_model))
    decision, config = model_provider.decide('顺一下这车', analysis, knowledge())
    assert decision['action'] == 'sequence'
    assert decision['candidate_id'] == analysis['best_candidate_id']
    assert config['model_name'] == 'fake'
    assert calls[1] == ['route_context', 'list_candidates', 'evaluate_candidate']


def test_configuration_hot_switch_without_secret_leak(monkeypatch, tmp_path):
    path = tmp_path / 'tac.json'
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(path))
    monkeypatch.setenv('OPENAI_API_KEY', 'secret-value')
    assert model_provider.configuration()['configured'] is False
    model_provider.save_configuration({'provider': 'openai', 'model_name': 'gpt-test', 'base_url': ''})
    config = model_provider.configuration()
    assert config['configured'] is True
    assert config['model_name'] == 'gpt-test'
    assert 'secret-value' not in json.dumps(config)
    assert 'secret-value' not in path.read_text(encoding='utf-8')
    model_provider.save_configuration({'provider': 'openai', 'model_name': 'gpt-next', 'base_url': ''})
    assert model_provider.configuration()['model_name'] == 'gpt-next'
def test_legacy_environment_binding_is_deployment_only(monkeypatch, tmp_path):
    path = tmp_path / 'tac.json'
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(path))
    monkeypatch.setenv('OPENAI_API_KEY', 'deployment-key')
    monkeypatch.setenv('OTHER_SECRET', 'other-key')
    path.write_text(json.dumps({'model_name': 'legacy', 'api_key_env': 'OTHER_SECRET',
                                'base_url': 'https://example.invalid/v1'}))
    assert not model_provider.configuration()['has_api_key']
    path.write_text(json.dumps({'model_name': 'legacy', 'api_key_env': 'OTHER_SECRET'}))
    assert model_provider._configuration_with_key()[1] == 'deployment-key'


def test_model_api_rejects_environment_selector(client):
    response = client.put('/api/tac/model', json={'provider': 'openai', 'model_name': 'test',
                          'api_key_env': 'OTHER_SECRET', 'base_url': 'https://example.invalid/v1'})
    assert response.status_code == 422


@pytest.mark.parametrize('proposed,source', [('current', 'provider'), ('different', 'engine_fallback')])
def test_explanation_renders_only_server_facts(monkeypatch, proposed, source):
    baseline = {'candidate_id': 'current', 'duration_min': 405, 'distance_km': 94.10,
                'risk': {'avoidable_late_min': 0, 'red_count': 0, 'new_red': [], 'unavoidable': []}}
    analysis = {'baseline': baseline, 'candidates': [baseline], 'best_candidate_id': 'current',
                'explanation_facts': {'rejected_red': {'name': 'S12', 'position': 16,
                                                      'before': 72, 'after': 10, 'drop': 62, 'faster_min': 16}}}

    def provider_reply(messages, agent_info):
        prompt = str(messages)
        assert 'S12' not in prompt and 'private order' not in prompt
        return ModelResponse(parts=[ToolCallPart(
            tool_name=agent_info.output_tools[0].name, args={'candidate_id': proposed, 'emphasis': 'risk_first'},
        )])

    monkeypatch.setattr(model_provider, 'OpenAIProvider', lambda **kwargs: None)
    monkeypatch.setattr(model_provider, 'OpenAIChatModel', lambda name, provider: FunctionModel(provider_reply))
    result = model_provider.explain(analysis, {'base_url': '', 'model_name': 'fake'}, 'test-key')
    assert result['explanation']['source'] == source
    assert result['action'] == 'analyze' and result['candidate_id'] == 'current'
    assert result['reply'].count('。') == 2
    assert '「S12」排到第 16 站，关窗余量从 72 降到 10 分钟，减少 62 分钟' in result['reply']

def test_saved_key_stays_bound_to_its_service(monkeypatch, tmp_path):
    import pytest
    from app.errors import AppError

    path = tmp_path / 'tac.json'
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(path))
    settings = {'provider': 'openai', 'model_name': 'test', 'base_url': 'https://service.invalid/v1'}
    model_provider.save_configuration({**settings, 'api_key': 'test-only'})
    model_provider.save_configuration({**settings, 'model_name': 'updated'})
    assert model_provider._configuration_with_key()[1] == 'test-only'
    with pytest.raises(AppError):
        model_provider.save_configuration({**settings, 'base_url': 'https://different.invalid/v1'})
    assert model_provider.configuration()['base_url'] == settings['base_url']


@pytest.mark.parametrize('base_url', [
    'ftp://example.invalid/v1',
    'file:///tmp/model',
    'example.invalid/v1',
    'https:///v1',
    'http://[invalid',
    'https://example.invalid:bad/v1',
    'https://exa mple.invalid/v1',
    'https://user@/v1',
])
def test_configuration_rejects_invalid_base_url(monkeypatch, tmp_path, base_url):
    path = tmp_path / 'tac.json'
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(path))
    with pytest.raises(AppError) as error:
        model_provider.save_configuration({
            'provider': 'openai', 'model_name': 'test', 'base_url': base_url, 'api_key': 'test-only',
        })
    assert error.value.status == 422
    assert error.value.code == 'E_VALIDATION'
    assert not path.exists()


@pytest.mark.parametrize('base_url', ['', 'http://localhost:8080/v1', 'https://example.invalid/v1'])
def test_configuration_accepts_valid_base_url(monkeypatch, tmp_path, base_url):
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(tmp_path / 'tac.json'))
    model_provider.save_configuration({
        'provider': 'openai', 'model_name': 'test', 'base_url': base_url, 'api_key': 'test-only',
    })
    assert model_provider.configuration()['base_url'] == base_url


def test_unknown_candidate_degrades_to_analyze(monkeypatch, tmp_path):
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(tmp_path / 'tac.json'))
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    model_provider.save_configuration({'provider': 'openai', 'model_name': 'fake', 'base_url': ''})
    analysis = {'candidates': [{'candidate_id': 'known'}], 'best_candidate_id': 'known'}

    def fake_model(messages, agent_info):
        return ModelResponse(parts=[ToolCallPart(tool_name=agent_info.output_tools[0].name, args={
            'action': 'sequence', 'reply': '建议写回。', 'candidate_id': 'invented',
        })])

    monkeypatch.setattr(model_provider, 'OpenAIProvider', lambda **kwargs: None)
    monkeypatch.setattr(model_provider, 'OpenAIChatModel', lambda name, provider: FunctionModel(fake_model))
    decision, _ = model_provider.decide('顺一下这车', analysis, knowledge())
    assert decision == {'action': 'analyze', 'reply': '建议写回。', 'candidate_id': None}


@pytest.mark.parametrize('base_url', ['', 'https://apihub.agnes-ai.com/v1'])
def test_provider_closes_client_on_exit_and_repeated_use(monkeypatch, base_url):
    real_client = httpx.AsyncClient
    clients = []
    loops = []

    class TrackedAsyncClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs['transport'] = httpx.MockTransport(lambda request: httpx.Response(200))
            super().__init__(*args, **kwargs)
            clients.append(self)
            loops.append(asyncio.get_running_loop())

        async def aclose(self):
            loops.append(asyncio.get_running_loop())
            await super().aclose()

    monkeypatch.setattr(model_provider.httpx, 'AsyncClient', TrackedAsyncClient)

    async def scenario():
        for _ in range(2):
            async with model_provider._provider(base_url, 'test-only') as provider:
                assert provider.client is not None
                assert not clients[-1].is_closed
            assert clients[-1].is_closed

    asyncio.run(scenario())
    assert len(clients) == 2
    assert clients[0] is not clients[1]
    assert all(client.is_closed for client in clients)
    assert loops[0] is loops[1]
    assert loops[2] is loops[3]


def test_provider_closes_client_when_model_call_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(tmp_path / 'tac.json'))
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    model_provider.save_configuration({'provider': 'openai', 'model_name': 'fake', 'base_url': ''})
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(500)))

    class FakeOpenAIClient:
        async def close(self):
            await client.aclose()

    class FakeProvider:
        def __init__(self, **kwargs):
            self.client = FakeOpenAIClient()

    def failing_model(messages, agent_info):
        raise RuntimeError('model failed')

    monkeypatch.setattr(model_provider, 'OpenAIProvider', FakeProvider)
    monkeypatch.setattr(model_provider, 'OpenAIChatModel', lambda name, provider: FunctionModel(failing_model))
    with pytest.raises(AppError) as error:
        model_provider.decide('分析这车', {'candidates': [], 'best_candidate_id': None}, knowledge())
    assert error.value.status == 502
    assert error.value.code == 'E_MODEL_FAILED'
    assert client.is_closed
