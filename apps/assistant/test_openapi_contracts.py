from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/assistant/', include('apps.assistant.urls')),
    ]).get_schema(request=None, public=True)


def _path(schema, suffix):
    matches = [route for route in schema['paths'] if route.endswith(suffix)]
    assert len(matches) == 1, f'expected one path ending in {suffix}; got {sorted(schema["paths"])}'
    return schema['paths'][matches[0]]


def _resolve(schema, node):
    while '$ref' in node:
        node = schema['components']['schemas'][node['$ref'].split('/')[-1]]
    return node


def test_chat_viewset_documents_actual_message_request_and_all_response_branches(caplog):
    schema = _schema()
    assert 'unable to guess serializer' not in caplog.text.lower()
    operation = _path(schema, '/chat/send_message/')['post']
    request = _resolve(schema, operation['requestBody']['content']['application/json']['schema'])
    assert {'session_id', 'message'} <= set(request['properties'])

    response = _resolve(schema, operation['responses']['200']['content']['application/json']['schema'])
    assert {'user_message', 'assistant_message', 'conversation_id'} <= set(response['properties'])
    user_message = _resolve(schema, response['properties']['user_message'])
    assert {
        'id', 'role', 'content', 'conversation_id', 'message_id',
        'delivery_status', 'delivery_error', 'created_at',
    } <= set(user_message['properties'])
    assert {'400', '404', '408', '429', '502'} <= set(operation['responses'])
