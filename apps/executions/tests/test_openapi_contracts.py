"""Critical cross-module OpenAPI contracts and schema generation side effects."""
import sys
from unittest.mock import patch

import pytest
from django.apps import apps
from drf_spectacular.generators import SchemaGenerator


@pytest.fixture(scope='module')
def document():
    return SchemaGenerator().get_schema(request=None, public=True)


def test_operation_names_keep_published_api_prefix_on_every_platform(document):
    paths = document['paths']
    listing = paths['/api/api-testing/ai-service-configs/']['get']
    assert listing['operationId'] == 'api_api_testing_ai_service_configs_list'
    assert listing['tags'] == ['api']
    assert paths['/api/executions/import-results/']['post']['operationId'] == 'api_executions_import_results_create'


def test_published_operation_ids_keep_collection_and_detail_separate(document):
    paths = document['paths']
    ids = [op['operationId'] for methods in paths.values() for op in methods.values()
           if isinstance(op, dict) and 'operationId' in op]
    assert len(ids) == len(set(ids))
    for resource in ('attempts', 'artifacts', 'step-results'):
        base = f'/api/executions/{resource}/'
        name = f"api_executions_{resource.replace('-', '_')}_retrieve"
        assert paths[base]['get']['operationId'] == name
        assert paths[base + '{id}/']['get']['operationId'] == name + '_2'
    assert paths['/api/api-testing/test-suites/{id}/add-requests/']['post']['operationId'] == (
        'api_api_testing_test_suites_add_requests_create'
    )
    assert 'post' not in paths['/api/api-testing/test-suite-requests/']
    schemas = document['components']['schemas']
    assert schemas['TestCaseStepActionTypeEnum'] == schemas['UiTestCaseStepActionTypeEnum']
    assert schemas['TestSuiteWithScriptsExecutionStatusEnum'] == schemas['ExecutionStatusA61Enum']


def test_result_import_and_webhook_contracts(document):
    post = document['paths']['/api/executions/import-results/']['post']
    assert {'ciTokenAuth': []} in post['security']
    body = post['requestBody']
    assert body['required'] and set(body['content']) == {'multipart/form-data'}
    upload = document['components']['schemas'][body['content']['multipart/form-data']['schema']['$ref'].split('/')[-1]]
    assert set(upload['required']) == {'file', 'project_id', 'format', 'external_run_id'}
    assert upload['properties']['file']['format'] == 'binary'
    assert {'200', '201', '400', '403', '404'} <= post['responses'].keys()
    hook = document['paths']['/api/executions/webhooks/{provider}/']['post']
    headers = {p['name']: p for p in hook['parameters'] if p['in'] == 'header'}
    assert headers['X-TestHub-Profile']['required']
    assert {'X-TestHub-Event', 'X-TestHub-Signature', 'X-TestHub-Timestamp'} <= headers.keys()
    assert {'200', '202', '401', '404'} <= hook['responses'].keys()


def test_scoped_auth_and_evidence_paging(document):
    explorer = document['paths']['/api/executions/evidence-explorer/']['get']
    assert {'ciTokenAuth': []} not in explorer['security']
    params = {p['name']: p['schema'] for p in explorer['parameters']}
    assert params['artifact_page_size']['maximum'] == params['quality_page_size']['maximum'] == 200
    assert {'case_key', 'media_type', 'availability', 'evidence_type'} <= params.keys()
    share = document['components']['securitySchemes']['perfShareAuth']
    assert (share['type'], share['in'], share['name']) == ('apiKey', 'query', 'token')
    assert {'perfShareAuth': []} not in explorer['security']
    assert {'perfShareAuth': []} in document['paths']['/api/perf-testing/executions/{id}/report/']['get']['security']
    ingest = document['paths']['/api/quality-intelligence/ingest/']['post']
    assert {'200', '201', '404', '409'} <= ingest['responses'].keys()
    assert {'ingestion', 'run'} == set(document['components']['schemas']['IngestionResponse']['properties'])


def test_published_enum_names_survive_choice_deduplication(document):
    schemas = document['components']['schemas']
    for model, field, alias, canonical in (
        ('ExecutionJob', 'final_status', 'FinalStatusEnum', 'StatusAfaEnum'),
        ('TestCaseGenerationTask', 'output_mode', 'OutputModeEnum', 'DefaultOutputModeEnum'),
        ('AppiumRecordedStep', 'type', 'TypeDe0Enum', 'ActionDe0Enum'),
        ('PerfRegressionWindowAnalysisResponse', 'unavailable_metrics', 'UnavailableMetricsEnum', 'MetricEnum'),
    ):
        prop = schemas[model]['properties'][field]
        node = prop.get('items', prop)
        assert node.get('allOf', [node])[0]['$ref'] == f'#/components/schemas/{alias}'
        assert schemas[alias] == schemas[canonical]
    # An integer also matches number, so oneOf(integer, number) rejects 0% and 100%.
    assert schemas['UiTestExecution']['properties']['pass_rate']['type'] == 'number'


def test_enum_aliases_never_overwrite_a_conflicting_or_changed_schema():
    from backend.openapi import preserve_enum_aliases

    ref = {'$ref': '#/components/schemas/ActionDe0Enum'}
    schemas = {
        'AppiumRecordedStep': {'properties': {'type': ref}},
        'ActionDe0Enum': {'enum': ['click']}, 'TypeDe0Enum': {'enum': ['other']},
    }
    document = {'components': {'schemas': schemas}}
    with pytest.raises(ValueError, match='TypeDe0Enum'):
        preserve_enum_aliases(document)
    ref['$ref'] = '#/components/schemas/AnotherEnum'
    preserve_enum_aliases(document)
    assert ref['$ref'] == '#/components/schemas/AnotherEnum'
    assert schemas['TypeDe0Enum']['enum'] == ['other']


def test_perf_stop_describes_the_action_not_the_execution_model(document):
    action = document['paths']['/api/perf-testing/executions/{id}/stop/']['post']
    schemas = document['components']['schemas']
    request = action['requestBody']
    assert not request.get('required')
    for media in request['content'].values():
        fields = schemas[media['schema']['$ref'].split('/')[-1]]['properties']
        assert set(fields) == {'graceful'}
        assert fields['graceful']['type'] == 'boolean' and fields['graceful']['default'] is True
    response = action['responses']['200']['content']['application/json']['schema']
    assert set(schemas[response['$ref'].split('/')[-1]]['properties']) == {'success', 'message'}


def test_fake_views_do_not_expire_mcp_confirmations_or_read_logs():
    from apps.mcp.views import McpPendingListView, McpCallLogListView
    for view in (McpPendingListView(), McpCallLogListView()):
        view.swagger_fake_view = True
        assert list(view.get_queryset()) == []  # no pytest DB access permitted


def test_schema_command_does_not_reap_executions(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['manage.py', 'spectacular', '--file', 'contract.yaml'])
    monkeypatch.delenv('RUN_MAIN', raising=False)
    with patch('apps.perf_testing.services.cleanup.reap_stale_executions') as reap:
        apps.get_app_config('perf_testing').ready()
        reap.assert_not_called()
        monkeypatch.setattr(sys, 'argv', ['manage.py', 'runserver'])
        apps.get_app_config('perf_testing').ready()
        reap.assert_called_once_with(startup=True)
