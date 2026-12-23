import logging

from django.urls import path
from drf_spectacular.generators import SchemaGenerator
from rest_framework.generics import GenericAPIView
from rest_framework.response import Response

from apps.api_testing.case_serializers import ApiTestCaseSerializer
from apps.api_testing.serializers import (
    ApiCollectionSerializer,
    TestSuiteSerializer as ApiTestSuiteSerializer,
)
from apps.app_automation.serializers import AppProjectSerializer, AppTestSuiteSerializer
from apps.app_automation.views.scene_data_views import AppDataSetSerializer
from apps.ui_automation.serializers import (
    ElementEnhancedSerializer,
    ElementGroupSerializer,
    PageObjectSerializer,
    TestCaseExecutionSerializer as UiCaseExecutionSerializer,
    TestExecutionSerializer as UiTestExecutionSerializer,
    TestSuiteSerializer as UiTestSuiteSerializer,
    UiNotificationLogSerializer,
    UiScheduledTaskSerializer,
)


_SERIALIZERS = {
    'ui-groups': ElementGroupSerializer,
    'ui-elements': ElementEnhancedSerializer,
    'ui-pages': PageObjectSerializer,
    'ui-suite': UiTestSuiteSerializer,
    'ui-execution': UiTestExecutionSerializer,
    'ui-case-execution': UiCaseExecutionSerializer,
    'ui-notifications': UiNotificationLogSerializer,
    'ui-scheduled': UiScheduledTaskSerializer,
    'app-projects': AppProjectSerializer,
    'app-suites': AppTestSuiteSerializer,
    'app-datasets': AppDataSetSerializer,
    'api-collections': ApiCollectionSerializer,
    'api-suites': ApiTestSuiteSerializer,
    'api-cases': ApiTestCaseSerializer,
}


def _serializer_view(name, serializer_class):
    def get(self, request, *args, **kwargs):
        return Response()

    view_class = type(name, (GenericAPIView,), {
        '__module__': __name__,
        'serializer_class': serializer_class,
        'authentication_classes': (),
        'permission_classes': (),
        'get': get,
    })
    return view_class.as_view()


urlpatterns = [
    path(f'probe/{name}/', _serializer_view(f'{name.title().replace("-", "")}Probe', serializer))
    for name, serializer in _SERIALIZERS.items()
]


_TARGET_METHODS = {
    'get_elements_count', 'get_children', 'get_parent_element', 'get_children_elements',
    'get_all_locators', 'get_usage_scripts', 'get_test_case', 'get_test_cases_data',
    'get_test_case_count', 'get_test_suite_name', 'get_executed_by_name', 'get_pass_rate',
    'get_rerun_of', 'get_created_by_name', 'get_recipient_names', 'get_retry_status',
    'get_task_type_display', 'get_actual_notification_type_display',
    'get_notification_type_display', 'get_member_count', 'get_test_suite_count',
    'get_row_count', 'get_suite_cases', 'get_execution_fingerprint',
}


def _resolve(schema, node):
    while '$ref' in node:
        node = schema['components']['schemas'][node['$ref'].rsplit('/', 1)[1]]
    return node


def _object_shape(schema, node):
    if '$ref' in node:
        return _resolve(schema, node)
    if 'allOf' in node:
        return _object_shape(schema, node['allOf'][0])
    return node


def _response_node(schema, name):
    return schema['paths'][f'/probe/{name}/']['get']['responses']['200']['content']['application/json']['schema']


def _properties(schema, name):
    return _resolve(schema, _response_node(schema, name)).get('properties', {})


def test_serializer_method_wire_types_are_resolved_and_recursive_contracts_hold(caplog):
    with caplog.at_level(logging.WARNING, logger='drf_spectacular'):
        schema = SchemaGenerator(patterns=urlpatterns).get_schema(request=None, public=True)

    unresolved = [
        record.getMessage() for record in caplog.records
        if 'unable to resolve type hint for function' in record.getMessage()
    ]
    assert not [message for message in unresolved if any(f'"{method}"' in message for method in _TARGET_METHODS)]

    for path_name in ('ui-groups', 'api-collections'):
        response = _response_node(schema, path_name)
        root_ref = response['$ref']
        root = _resolve(schema, response)
        children = root['properties']['children']
        assert children['type'] == 'array'
        assert children['items']['$ref'] == root_ref

    element_fields = _properties(schema, 'ui-elements')
    parent = element_fields['parent_element']
    assert parent.get('nullable') is True, parent
    assert _object_shape(schema, parent)['type'] == 'object'
    assert set(_resolve(schema, element_fields['children_elements']['items'])['properties']) == {
        'id', 'name', 'element_type',
    }
    assert set(_resolve(schema, element_fields['all_locators']['items'])['properties']) == {
        'strategy', 'value', 'is_primary',
    }

    page_elements = _properties(schema, 'ui-pages')['elements']
    assert page_elements['type'] == 'array'
    assert set(_resolve(schema, page_elements['items'])['properties']) == {
        'id', 'element_id', 'element_name', 'method_name', 'is_property', 'order',
    }
    suite_cases = _properties(schema, 'api-suites')['suite_cases']
    assert suite_cases['type'] == 'array'
    assert set(_resolve(schema, suite_cases['items'])['properties']) == {
        'id', 'test_case', 'order', 'enabled',
    }
    assert _resolve(schema, suite_cases['items'])['properties']['test_case']['type'] == 'object'

    assert _properties(schema, 'app-projects')['member_count']['type'] == 'integer'
    assert _properties(schema, 'app-suites')['test_case_count']['type'] == 'integer'
    assert _properties(schema, 'app-datasets')['row_count']['type'] == 'integer'
    assert _properties(schema, 'api-cases')['execution_fingerprint']['type'] == 'string'
    assert _properties(schema, 'ui-notifications')['recipient_names']['type'] == 'string'
    assert _properties(schema, 'ui-scheduled')['notification_type_display']['type'] == 'string'
