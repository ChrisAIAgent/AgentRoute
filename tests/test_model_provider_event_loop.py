import asyncio

from app.services import model_provider


def test_provider_closes_client_on_the_same_event_loop(monkeypatch):
    loops = []

    class TrackedClient:
        def __init__(self):
            loops.append(asyncio.get_running_loop())

        async def close(self):
            loops.append(asyncio.get_running_loop())

    class FakeProvider:
        def __init__(self, **kwargs):
            self.client = TrackedClient()

    monkeypatch.setattr(model_provider, 'OpenAIProvider', FakeProvider)

    async def scenario():
        async with model_provider._provider('', 'test-only') as provider:
            assert provider.client is not None

    asyncio.run(scenario())
    assert len(loops) == 2
    assert loops[0] is loops[1]
