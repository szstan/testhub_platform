from django.urls import path
from drf_spectacular.generators import SchemaGenerator

from apps.api_testing.views import ApiDashboardViewSet, TestSuiteViewSet as ApiSuiteViewSet


urlpatterns = [
    path(
        'api/api-testing/dashboard/stats/',
        ApiDashboardViewSet.as_view({'get': 'stats'}, detail=False),
    ),
    path(
        'api/api-testing/test-suites/<int:pk>/add-requests/',
        ApiSuiteViewSet.as_view({'post': 'add_requests'}, detail=True),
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


def _operation(schema, route, method):
    route = route.replace('{pk}', '{id}')
    paths = sorted(schema['paths'])
    assert route in schema['paths'], f'{route} not in {paths}'
    return schema['paths'][route][method]


def _request(schema, operation):
    return _resolve(schema, operation['requestBody']['content']['application/json']['schema'])


def _response(schema, operation, code='200'):
    return _resolve(schema, operation['responses'][code]['content']['application/json']['schema'])


def test_api_dashboard_and_suite_add_requests_contracts_match_views():
    schema = _schema()
    dashboard = _operation(schema, '/api/api-testing/dashboard/stats/', 'get')
    assert set(_properties(schema, _response(schema, dashboard))) == {
        'project_count', 'interface_count', 'suite_count', 'case_count', 'history_count',
    }
    assert 'requestBody' not in dashboard

    add_requests = _operation(
        schema, '/api/api-testing/test-suites/{pk}/add-requests/', 'post',
    )
    request = _request(schema, add_requests)
    request_fields = _properties(schema, request)
    assert set(request_fields) == {'request_ids'}
    assert request.get('required', []) == []
    assert _resolve(schema, request_fields['request_ids'])['items']['type'] == 'integer'
    assert set(_properties(schema, _response(schema, add_requests))) == {'message'}
    assert {'400', '404', '409'} <= set(add_requests['responses'])
    assert 'error' in _properties(schema, _response(schema, add_requests, '400'))
    assert 'detail' in _properties(schema, _response(schema, add_requests, '409'))
