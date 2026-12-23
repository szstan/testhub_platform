import pytest

from scripts.testhub_self_smoke import validate_fixture


def valid():
    return {'base_url': 'http://127.0.0.1:18001', 'scope': 'disposable-testhub-fixture',
            'project_id': 1, 'marker': 'testhub-smoke-owned', 'seeded_cases': 200}


@pytest.mark.parametrize('url', [
    'https://example.com', 'http://localhost:18001', 'http://169.254.169.254:80',
    'http://127.0.0.1:18001/unexpected', 'http://user@127.0.0.1:18001',
    'http://127.0.0.1:18001/?target=example.com',
])
def test_workload_refuses_non_disposable_origins(url):
    fixture = valid()
    fixture['base_url'] = url
    with pytest.raises(ValueError):
        validate_fixture(fixture)


def test_workload_needs_synthetic_project_and_sufficient_seed():
    fixture = valid()
    assert validate_fixture(fixture) == 'http://127.0.0.1:18001'
    fixture['seeded_cases'] = 1
    with pytest.raises(ValueError):
        validate_fixture(fixture)
