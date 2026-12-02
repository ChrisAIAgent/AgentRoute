from app.services import osrm_endpoint


def test_city_in_mapped_province_uses_province_url(monkeypatch):
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://127.0.0.1:5000')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {'on': 'http://127.0.0.1:5001'})
    assert osrm_endpoint.endpoint_for_city('ottawa') == 'http://127.0.0.1:5001'
    assert osrm_endpoint.endpoint_for_city('toronto') == 'http://127.0.0.1:5001'


def test_unmapped_province_city_and_unknown_fall_back(monkeypatch):
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://127.0.0.1:5000')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {'on': 'http://127.0.0.1:5001'})
    assert osrm_endpoint.endpoint_for_city('montreal') == 'http://127.0.0.1:5000'
    assert osrm_endpoint.endpoint_for_city(None) == 'http://127.0.0.1:5000'
    assert osrm_endpoint.endpoint_for_city('chicago') == 'http://127.0.0.1:5000'


def test_mapped_province_also_wins_over_default(monkeypatch):
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {'qc': 'http://127.0.0.1:5050'})
    assert osrm_endpoint.endpoint_for_city('montreal') == 'http://127.0.0.1:5050'
    assert osrm_endpoint.endpoint_for_city('ottawa') == ''


def test_city_key_overrides_province_for_cross_border_metro(monkeypatch):
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://127.0.0.1:5000')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {
        'on': 'http://127.0.0.1:5001', 'qc': 'http://127.0.0.1:5000',
        'ottawa': 'http://127.0.0.1:5002',
    })
    assert osrm_endpoint.endpoint_for_city('ottawa') == 'http://127.0.0.1:5002'
    assert osrm_endpoint.endpoint_for_city('toronto') == 'http://127.0.0.1:5001'
    assert osrm_endpoint.endpoint_for_city('montreal') == 'http://127.0.0.1:5000'
