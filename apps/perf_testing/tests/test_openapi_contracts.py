from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/perf-testing/', include('apps.perf_testing.urls')),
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


def _json_response(schema, operation, status_code='200'):
    return _resolve(
        schema,
        operation['responses'][status_code]['content']['application/json']['schema'],
    )


def test_engine_status_and_comparison_report_viewset_have_real_contracts(caplog):
    schema = _schema()
    assert 'unable to guess serializer' not in caplog.text.lower()
    engine = _path(schema, '/engines/status/')['get']
    engine_body = _resolve(schema, engine['responses']['200']['content']['application/json']['schema'])
    assert {'engines', 'websocket', 'limits'} <= set(engine_body['properties'])
    engine_item = _resolve(schema, engine_body['properties']['engines']['items'])
    assert {'name', 'label', 'available', 'version', 'description'} <= set(engine_item['properties'])
    limits = _resolve(schema, engine_body['properties']['limits'])
    assert {
        'max_concurrency', 'max_target_rps', 'max_duration', 'max_concurrent_executions',
    } <= set(limits['properties'])

    regression = _path(schema, '/regression-windows/')['get']
    regression_body = _json_response(schema, regression)
    assert {
        'has_baseline', 'baseline_execution_no', 'environment', 'evaluation_status',
        'sample_total', 'thresholds', 'unavailable_metrics', 'windows',
    } <= set(regression_body['properties'])
    window = _resolve(schema, regression_body['properties']['windows']['items'])
    assert {
        'metric', 'baseline_value', 'tolerance_pct', 'direction', 'worst_value',
        'worst_change_pct', 'start_offset', 'end_offset', 'start_at', 'end_at',
        'copy_text', 'sample_count', 'sample_interval_seconds', 'monitor_samples',
        'monitor_samples_truncated', 'continuity',
    } <= set(window['properties'])

    collection = _path(schema, '/comparison-reports/')
    listing = collection['get']
    listing_schema = listing['responses']['200']['content']['application/json']['schema']
    listing_body = _properties(schema, listing_schema)
    assert {'items', 'total'} <= set(listing_body)
    brief = _resolve(schema, listing_body['items']['items'])
    assert {
        'id', 'title', 'project_id', 'execution_ids', 'reference_execution_id',
        'has_ai_analysis', 'created_by', 'created_at',
    } <= set(brief['properties'])
    assert 'project' in {parameter['name'] for parameter in listing['parameters']}

    create = collection['post']
    request = _resolve(schema, create['requestBody']['content']['application/json']['schema'])
    assert {'execution_ids', 'project_id', 'reference_execution_id', 'title', 'ai_analyze'} <= set(request['properties'])
    assert {'201', '400', '404'} <= set(create['responses'])
    detail_path = next(route for route in schema['paths'] if route.endswith('/comparison-reports/{id}/'))
    detail = schema['paths'][detail_path]
    detail_body = _json_response(schema, detail['get'])
    detail_properties = _properties(schema, detail_body)
    assert {'snapshot', 'ai_analysis'} <= set(detail_properties)
    snapshot = _resolve(schema, detail_properties['snapshot'])
    assert {'baseline_execution_no', 'reference_execution_id', 'metric_keys', 'executions', 'step_comparison'} <= set(
        snapshot['properties']
    )
    create_error = _json_response(schema, create, '400')
    error_value = _resolve(schema, create_error['properties']['error'])
    assert {'oneOf'} <= set(error_value)
    assert {'204', '404'} <= set(detail['delete']['responses'])


def test_performance_ai_analysis_documents_json_cache_and_sse_stream(caplog):
    schema = _schema()
    assert 'unable to guess serializer' not in caplog.text.lower()
    operation = _path(schema, '/ai-analysis/')['get']
    content = operation['responses']['200']['content']
    assert {'application/json', 'text/event-stream'} <= set(content)
    cached = _resolve(schema, content['application/json']['schema'])
    assert set(cached['properties']) == {'analysis'}
    stream = content['text/event-stream']['schema']
    assert stream['type'] == 'string'
    assert {'400', '404'} <= set(operation['responses'])
