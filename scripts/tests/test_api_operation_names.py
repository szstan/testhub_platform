"""The SDK contract is keyed by HTTP method and path, not just the set of names."""
from unittest.mock import patch

from scripts.api_contract_check import _generate_schema, find_breaking_changes


def test_operation_name_cannot_move_from_collection_to_detail():
    before = {'paths': {'/items/': {'get': {'operationId': 'fetch'}},
                        '/items/{id}/': {'get': {'operationId': 'fetch_2'}}}}
    after = {'paths': {'/items/': {'get': {'operationId': 'list'}},
                       '/items/{id}/': {'get': {'operationId': 'fetch'}}}}
    assert find_breaking_changes(before, after) == [
        'operation ID changed: GET /items/ fetch->list',
        'operation ID changed: GET /items/{id}/ fetch_2->fetch',
    ]
    assert find_breaking_changes(after, after) == []


def test_removed_operation_name_breaks_but_new_one_is_additive():
    with_name = {'paths': {'/example/': {'post': {'operationId': 'submit'}}}}
    anonymous = {'paths': {'/example/': {'post': {}}}}
    assert find_breaking_changes(with_name, anonymous) == [
        'operation ID changed: POST /example/ submit-><missing>',
    ]
    assert find_breaking_changes(anonymous, with_name) == []


def test_generator_requires_a_valid_warning_free_schema(tmp_path):
    with patch('scripts.api_contract_check.subprocess.run') as run:
        run.return_value.returncode = 1
        assert _generate_schema(tmp_path / 'current.yaml') == 1
    assert {'--validate', '--fail-on-warn'} <= set(run.call_args.args[0])
