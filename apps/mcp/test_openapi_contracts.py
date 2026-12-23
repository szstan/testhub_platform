from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/mcp/', include('apps.mcp.urls')),
    ]).get_schema(request=None, public=True)


def _path(schema, route):
    matches = [key for key in schema['paths'] if key.strip('/') == route.strip('/')]
    assert len(matches) == 1, f'expected one path for {route}; generated: {sorted(schema["paths"])}'
    return schema['paths'][matches[0]]


def _resolve(schema, node):
    while '$ref' in node:
        _, _, component, name = node['$ref'].split('/', 3)
        node = schema['components'][component][name]
    return node


def _assert_authenticated(schema, operation):
    assert operation.get('security') or schema.get('security')


def test_mcp_catalog_and_detail_schemas_cover_registry_payloads():
    schema = _schema()
    catalog = _path(schema, '/api/mcp/tools/')['get']
    catalog_response = _resolve(
        schema,
        catalog['responses']['200']['content']['application/json']['schema'],
    )
    assert {'summary', 'tools'} <= set(catalog_response['properties'])
    summary = _resolve(schema, catalog_response['properties']['summary'])
    assert {'total', 'by_category', 'calls_7d'} <= set(summary['properties'])
    tool = _resolve(schema, catalog_response['properties']['tools']['items'])
    assert {
        'name', 'title', 'category', 'domain', 'summary', 'annotations',
        'paired_with', 'input_schema', 'examples', 'stats',
    } <= set(tool['properties'])
    stats = _resolve(schema, tool['properties']['stats'])
    assert {'calls', 'success', 'success_rate', 'avg_duration_ms'} <= set(stats['properties'])
    _assert_authenticated(schema, catalog)

    detail = _path(schema, '/api/mcp/tools/{name}/')['get']
    detail_response = _resolve(
        schema,
        detail['responses']['200']['content']['application/json']['schema'],
    )
    assert 'description' in detail_response['properties']
    assert '404' in detail['responses']
    assert any(parameter['name'] == 'name' and parameter['schema']['type'] == 'string'
               for parameter in detail['parameters'])
    _assert_authenticated(schema, detail)


def test_mcp_config_and_pending_actions_document_auth_statuses_and_payloads():
    schema = _schema()
    config = _path(schema, '/api/mcp/config/')
    config = config['get']
    config_response = _resolve(
        schema,
        config['responses']['200']['content']['application/json']['schema'],
    )
    assert {'server_name', 'endpoint', 'tool_count', 'api_key', 'auth_headers'} <= set(
        config_response['properties']
    )
    assert '403' in config['responses']
    assert 'requestBody' not in config
    _assert_authenticated(schema, config)

    for action, status_value in (('approve', 'approved'), ('reject', 'rejected')):
        operation = _path(schema, f'/api/mcp/pending/{{id}}/{action}/')['post']
        assert 'requestBody' not in operation
        response = _resolve(
            schema,
            operation['responses']['200']['content']['application/json']['schema'],
        )
        status_schema = _resolve(schema, response['properties']['status'])
        assert status_schema['enum'] == [status_value]
        assert {'400', '403', '404'} <= set(operation['responses'])
        _assert_authenticated(schema, operation)
