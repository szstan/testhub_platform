from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/llm-judge/', include('apps.llm_judge.urls')),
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
    for parent in node.get('allOf', []):
        properties.update(_properties(schema, parent))
    return properties


def _json_response(schema, operation, status_code='200'):
    return _resolve(
        schema,
        operation['responses'][status_code]['content']['application/json']['schema'],
    )


def test_logged_llm_judge_api_views_have_request_response_and_file_contracts(caplog):
    schema = _schema()
    assert 'unable to guess serializer' not in caplog.text.lower()

    judge = _path(schema, '/judge/single/')['post']
    request = _resolve(schema, judge['requestBody']['content']['application/json']['schema'])
    assert {'question', 'answer', 'ground_truth', 'auto_gt', 'rubric', 'context'} <= set(request['properties'])
    judge_result = _json_response(schema, judge)
    assert {
        'request_id', 'rule_report', 'verdict', 'dimension_scores', 'llm_score',
        'final_score', 'overall_label', 'gate_zone', 'meta', 'rule_score', 'vetoed',
        'veto_reasons', 'rule_findings', 'judge_model', 'latency_ms', 'cache_hit', 'record_id',
    } <= set(judge_result['properties'])
    assert {'400', '503'} <= set(judge['responses'])
    meta = _resolve(schema, judge_result['properties']['meta'])
    assert {'rule_weight', 'llm_weight', 'veto_reasons', 'latency_ms', 'cache_hit'} <= set(meta['properties'])

    dashboard = _path(schema, '/dashboard/stats/')['get']
    assert {'days', 'rubric'} <= {parameter['name'] for parameter in dashboard['parameters']}
    dashboard_result = _json_response(schema, dashboard)
    assert {
        'total', 'vetoed_count', 'veto_rate', 'pass_rate', 'zone_distribution',
        'label_distribution', 'veto_top5', 'daily_trend', 'cache_hit_rate',
        'avg_latency_ms', 'mean_score', 'days',
    } <= set(dashboard_result['properties'])
    assert '400' in dashboard['responses']

    config = _path(schema, '/config/service/')
    assert {'judge_model', 'judge_mock', 'n_runs', 'rule_llm_fallback', 'cache_timeout', 'has_api_key'} <= set(
        _json_response(schema, config['get'])['properties']
    )
    assert {'200', '503'} <= set(config['post']['responses'])

    upload = _path(schema, '/batch/upload/')['post']
    multipart = _resolve(schema, upload['requestBody']['content']['multipart/form-data']['schema'])
    assert multipart['properties']['file']['type'] == 'string'
    assert multipart['properties']['file']['format'] == 'binary'
    parsed = _json_response(schema, upload)
    assert {'filename', 'total_rows', 'valid_rows', 'errors', 'preview', 'cases'} == set(parsed['properties'])

    template = _path(schema, '/batch/template/')['get']
    assert {'tpl', 'format'} <= {parameter['name'] for parameter in template['parameters']}
    content = template['responses']['200']['content']
    assert {'text/csv', 'text/plain', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'} <= set(content)
    assert all(media['schema'].get('format') == 'binary' for media in content.values())
