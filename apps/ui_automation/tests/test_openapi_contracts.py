from django.urls import path
from drf_spectacular.generators import SchemaGenerator

from apps.ui_automation.views import TestScriptViewSet as UiScriptViewSet, UiDashboardViewSet
from apps.ui_automation.views_config import EnvironmentConfigViewSet


urlpatterns = [
    path(
        'api/ui-automation/config/environment/check_environment/',
        EnvironmentConfigViewSet.as_view({'get': 'check_environment'}, detail=False),
    ),
    path(
        'api/ui-automation/config/environment/install_driver/',
        EnvironmentConfigViewSet.as_view({'post': 'install_driver'}, detail=False),
    ),
    path(
        'api/ui-automation/dashboard/stats/',
        UiDashboardViewSet.as_view({'get': 'stats'}, detail=False),
    ),
    path(
        'api/ui-automation/dashboard/recent-executions/',
        UiDashboardViewSet.as_view({'get': 'recent_executions'}, detail=False),
    ),
    path(
        'api/ui-automation/test-scripts/<int:pk>/revisions/',
        UiScriptViewSet.as_view({'get': 'revisions'}, detail=True),
    ),
    path(
        'api/ui-automation/test-scripts/<int:pk>/rollback/',
        UiScriptViewSet.as_view({'post': 'rollback'}, detail=True),
    ),
]


def _schema():
    return SchemaGenerator(patterns=urlpatterns).get_schema(request=None, public=True)


def _resolve(schema, node):
    while '$ref' in node:
        node = schema['components']['schemas'][node['$ref'].rsplit('/', 1)[1]]
    return node


def _properties(schema, node):
    return _resolve(schema, node).get('properties', {})


def _operation(schema, route, method='get'):
    route = route.replace('{pk}', '{id}')
    paths = sorted(schema['paths'])
    assert route in schema['paths'], f'{route} not in {paths}'
    return schema['paths'][route][method]


def _request(schema, operation):
    return _resolve(schema, operation['requestBody']['content']['application/json']['schema'])


def _response(schema, operation, code='200'):
    return _resolve(schema, operation['responses'][code]['content']['application/json']['schema'])


def test_environment_and_dashboard_contracts_match_returned_payloads():
    schema = _schema()
    environment = _operation(
        schema, '/api/ui-automation/config/environment/check_environment/',
    )
    environment_fields = _properties(schema, _response(schema, environment))
    assert set(environment_fields) == {'os', 'system_browsers', 'playwright_browsers'}
    browser_fields = _properties(schema, _resolve(schema, environment_fields['system_browsers'])['items'])
    assert set(browser_fields) == {'name', 'installed', 'version', 'install_cmd'}

    install = _operation(
        schema, '/api/ui-automation/config/environment/install_driver/', 'post',
    )
    request_fields = _properties(schema, _request(schema, install))
    assert set(request_fields) == {'browser'}
    assert set(_resolve(schema, request_fields['browser'])['enum']) == {'chromium', 'firefox', 'webkit'}
    assert 'error' in _properties(schema, _response(schema, install, '400'))

    stats = _operation(schema, '/api/ui-automation/dashboard/stats/')
    assert set(_properties(schema, _response(schema, stats))) == {
        'project_count', 'test_case_count', 'suite_count', 'suite_entity_count', 'execution_count',
    }
    assert any(parameter['name'] == 'project' for parameter in stats['parameters'])

    recent = _operation(schema, '/api/ui-automation/dashboard/recent-executions/')
    recent_fields = _properties(schema, _response(schema, recent))
    result_fields = _properties(schema, _resolve(schema, recent_fields['results'])['items'])
    assert set(result_fields) == {
        'id', 'kind', 'name', 'status', 'created_at', 'failure_message', 'failed_step_number',
    }
    status_parameter = next(parameter for parameter in recent['parameters'] if parameter['name'] == 'status')
    assert set(status_parameter['schema']['enum']) == {
        'pending', 'running', 'passed', 'failed', 'error', 'aborted',
    }


def test_script_revision_list_and_rollback_schema_include_history_identity_and_fence():
    schema = _schema()
    revisions = _operation(schema, '/api/ui-automation/test-scripts/{pk}/revisions/')
    page = _properties(schema, _response(schema, revisions))
    assert set(page) == {'count', 'next', 'previous', 'results'}
    revision_fields = _properties(schema, _resolve(schema, page['results'])['items'])
    assert set(revision_fields) == {
        'id', 'script_id', 'revision', 'previous_revision', 'action', 'changed_by_name',
        'created_at', 'changed_fields',
    }
    assert not {'before_snapshot', 'after_snapshot'} & set(revision_fields)
    changed_fields_items = _resolve(schema, _resolve(schema, revision_fields['changed_fields'])['items'])
    assert set(changed_fields_items['enum']) == {
        'name', 'description', 'script_type', 'content', 'language', 'framework',
    }
    assert 'detail' in _properties(schema, _response(schema, revisions, '404'))

    rollback = _operation(schema, '/api/ui-automation/test-scripts/{pk}/rollback/', 'post')
    rollback_request = _request(schema, rollback)
    rollback_fields = _properties(schema, rollback_request)
    assert set(rollback_fields) == {'history_id', 'target_revision', 'expected_revision'}
    assert set(rollback_request['required']) == {'history_id', 'target_revision', 'expected_revision'}
    assert _resolve(schema, rollback_fields['history_id'])['maximum'] == 2**63 - 1
    assert _resolve(schema, rollback_fields['target_revision'])['maximum'] == 2**31 - 1
    assert set(_properties(schema, _response(schema, rollback))) == {
        'id', 'revision', 'target_revision', 'action',
    }
    assert {'400', '404', '409'} <= set(rollback['responses'])
    assert 'error' in _properties(schema, _response(schema, rollback, '400'))
    conflict = _resolve(schema, rollback['responses']['409']['content']['application/json']['schema'])
    assert {'error', 'current_revision'} <= set(conflict['properties'])
