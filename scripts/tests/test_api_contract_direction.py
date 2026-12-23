from scripts.api_contract_check import find_breaking_changes


def _document(schema, *, request=False):
    body = {'content': {'application/json': {'schema': schema}}}
    operation = {'requestBody': body} if request else {'responses': {'200': body}}
    return {'paths': {'/items/': {'post': operation}}}


def test_response_must_keep_required_fields_and_bounds():
    bounded = _document({'required': ['items'], 'properties': {'items': {
        'type': 'array', 'maxItems': 10, 'items': {'type': 'integer', 'minimum': 1},
    }}})
    relaxed = _document({'properties': {'items': {'type': 'array', 'items': {'type': 'integer'}}}})
    changes = find_breaking_changes(bounded, relaxed)
    assert changes == [
        'required response field made optional: POST /items/ response 200 application/json.items',
        'validation constraint widened: POST /items/ response 200 application/json.items.maxItems 10->unbounded',
        'validation constraint widened: POST /items/ response 200 application/json.items[].minimum 1->unbounded',
    ]
    assert not find_breaking_changes(relaxed, bounded)


def test_newly_writable_required_field_was_not_in_previous_request():
    old = _document({'required': ['id'], 'properties': {'id': {'readOnly': True}}}, request=True)
    new = _document({'required': ['id'], 'properties': {'id': {'type': 'integer'}}}, request=True)
    assert find_breaking_changes(old, new) == [
        'required field added: POST /items/ request body application/json.id',
    ]
