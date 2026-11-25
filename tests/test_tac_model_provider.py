import json

from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.services import model_provider
from app.services.city_knowledge import CityKnowledge
from app.services.route_analysis import analyze_driver
from tests.test_tac_route_analysis import solution


def knowledge():
    return CityKnowledge(city='montreal', version='test', sha256='0' * 64, source='test', text='同地址整组，不跨河。')


def test_decide_uses_readonly_tools_and_returns_structured_decision(monkeypatch, tmp_path):
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(tmp_path / 'tac.json'))
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    model_provider.save_configuration({'provider': 'openai', 'model_name': 'fake', 'base_url': ''})
    analysis = analyze_driver(solution(), 1)
    calls = []

    def fake_model(messages, agent_info):
        calls.append([part.tool_name for response in messages if isinstance(response, ModelResponse) for part in response.parts if isinstance(part, ToolCallPart)])
        if len(calls) == 1:
            return ModelResponse(parts=[
                ToolCallPart(tool_name='route_context', args={}),
                ToolCallPart(tool_name='list_candidates', args={}),
                ToolCallPart(tool_name='evaluate_candidate', args={'candidate_id': analysis['best_candidate_id']}),
            ])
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
