from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/requirement-analysis/', include('apps.requirement_analysis.urls')),
    ]).get_schema(request=None, public=True)


def _path(schema, suffix):
    matches = [route for route in schema['paths'] if route.endswith(suffix)]
    assert len(matches) == 1, f'expected one path ending in {suffix}; got {sorted(schema["paths"])}'
    return schema['paths'][matches[0]]


def _resolve(schema, node):
    while '$ref' in node:
        node = schema['components']['schemas'][node['$ref'].split('/')[-1]]
    return node


def test_logged_requirement_views_include_multipart_text_and_config_contracts(caplog):
    schema = _schema()
    assert 'unable to guess serializer' not in caplog.text.lower()

    upload = _path(schema, '/upload-and-analyze/')['post']
    multipart = _resolve(schema, upload['requestBody']['content']['multipart/form-data']['schema'])
    assert {'title', 'file', 'project'} <= set(multipart['properties'])
    assert multipart['properties']['file']['type'] == 'string'
    assert multipart['properties']['file']['format'] == 'binary'
    submitted = _resolve(schema, upload['responses']['202']['content']['application/json']['schema'])
    assert {'message', 'document_id', 'task_id', 'analysis_task_id'} <= set(submitted['properties'])
    assert {'400', '403', '500'} <= set(upload['responses'])

    analyze = _path(schema, '/analyze-text/')['post']
    request = _resolve(schema, analyze['requestBody']['content']['application/json']['schema'])
    assert {'title', 'description', 'project'} <= set(request['properties'])
    assert '202' in analyze['responses']

    check = _path(schema, '/config/check/')['get']
    config = _resolve(schema, check['responses']['200']['content']['application/json']['schema'])
    assert {
        'overall_status', 'message', 'writer_model', 'writer_prompt',
        'reviewer_model', 'reviewer_prompt', 'generation_config',
    } <= set(config['properties'])
    assert '500' in check['responses']


def test_requirement_generation_progress_is_documented_as_sse_and_error_json(caplog):
    schema = _schema()
    assert 'unable to guess serializer' not in caplog.text.lower()
    operation = _path(schema, '/stream_progress/')['get']
    content = operation['responses']['200']['content']
    assert 'text/event-stream' in content
    assert content['text/event-stream']['schema']['type'] == 'string'
    assert 'ticket' in {parameter['name'] for parameter in operation['parameters']}
    assert {'401', '403', '404', '500'} <= set(operation['responses'])
