from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/monitor/', include('apps.monitor.urls')),
    ]).get_schema(request=None, public=True)


def _path(schema, suffix):
    matches = [route for route in schema['paths'] if route.endswith(suffix)]
    assert len(matches) == 1, f'expected one path ending in {suffix}; got {sorted(schema["paths"])}'
    return schema['paths'][matches[0]]


def _resolve(schema, node):
    while '$ref' in node:
        node = schema['components']['schemas'][node['$ref'].split('/')[-1]]
    return node


def _properties(schema, node):
    node = _resolve(schema, node)
    properties = dict(node.get('properties', {}))
    variants = node.get('allOf', []) or node.get('oneOf', [])
    for parent in variants:
        properties.update(_properties(schema, parent))
    return properties


def test_monitor_dashboard_and_scheduler_have_concrete_read_contracts(caplog):
    schema = _schema()
    assert 'unable to guess serializer' not in caplog.text.lower()
    dashboard = _path(schema, '/dashboard/')['get']
    body_schema = dashboard['responses']['200']['content']['application/json']['schema']
    body = _properties(schema, body_schema)
    assert {'summary', 'by_type', 'trend', 'recent_failures'} <= set(body)

    summary = _resolve(schema, body['summary'])
    assert {
        'total', 'enabled', 'disabled', 'up', 'down', 'unknown', 'availability', 'active_alerts',
    } <= set(summary['properties'])
    point = _resolve(schema, body['trend']['items'])
    assert {'ts', 'up', 'down', 'availability'} <= set(point['properties'])
    failure = _resolve(schema, body['recent_failures']['items'])
    assert {'target_id', 'name', 'type', 'checked_at', 'latency_ms', 'message'} <= set(failure['properties'])

    scheduler = _path(schema, '/dashboard/scheduler/')['get']
    status_schema = _resolve(schema, scheduler['responses']['200']['content']['application/json']['schema'])
    assert set(status_schema['properties']) == {'status'}
    status_field = _resolve(schema, status_schema['properties']['status'])
    assert status_field['enum'] == ['online', 'offline', 'unknown']
