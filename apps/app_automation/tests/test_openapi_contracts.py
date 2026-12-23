from django.urls import path
from drf_spectacular.generators import SchemaGenerator

from apps.app_automation.views.appium_views import (
    AppiumOperationStatusView,
    AppiumSessionCloseView,
    AppiumSessionOperationView,
    AppiumSessionStartView,
)
from apps.app_automation.views.config_views import AppConfigViewSet
from apps.app_automation.views.dashboard_views import AppDashboardViewSet
from apps.app_automation.views.recorder_lease_views import RecorderLeaseView
from apps.app_automation.views.recorder_views import RecordInteractionView


urlpatterns = [
    path(
        'api/app-automation/devices/<int:device_id>/appium/sessions/',
        AppiumSessionStartView.as_view(),
    ),
    path(
        'api/app-automation/appium/sessions/<uuid:session_id>/operations/',
        AppiumSessionOperationView.as_view(),
    ),
    path(
        'api/app-automation/appium/sessions/<uuid:session_id>/close/',
        AppiumSessionCloseView.as_view(),
    ),
    path(
        'api/app-automation/appium/operations/<uuid:operation_id>/',
        AppiumOperationStatusView.as_view(),
    ),
    path(
        'api/app-automation/devices/<int:device_id>/record-interaction/',
        RecordInteractionView.as_view(),
    ),
    path(
        'api/app-automation/devices/<int:device_id>/recorder-lease/',
        RecorderLeaseView.as_view(),
    ),
    path(
        'api/app-automation/config/current/',
        AppConfigViewSet.as_view({'get': 'current'}, detail=False),
    ),
    path(
        'api/app-automation/config/save/',
        AppConfigViewSet.as_view({'post': 'save'}, detail=False),
    ),
    path(
        'api/app-automation/dashboard/statistics/',
        AppDashboardViewSet.as_view({'get': 'statistics'}, detail=False),
    ),
]


def _schema():
    return SchemaGenerator(patterns=urlpatterns).get_schema(request=None, public=True)


def _operation(schema, route, method='get'):
    assert route in schema['paths']
    return schema['paths'][route][method]


def _resolve(schema, node):
    while '$ref' in node:
        node = schema['components']['schemas'][node['$ref'].rsplit('/', 1)[1]]
    return node


def _properties(schema, node):
    return _resolve(schema, node).get('properties', {})


def _enum_values(schema, node):
    resolved = _resolve(schema, node)
    if 'enum' in resolved:
        return set(resolved['enum'])
    for part in resolved.get('allOf', []):
        values = _enum_values(schema, part)
        if values:
            return values
    raise AssertionError(f'No enum in schema node: {resolved!r}')


def _request(schema, operation):
    return _resolve(schema, operation['requestBody']['content']['application/json']['schema'])


def _response(schema, operation, code='200'):
    return _resolve(schema, operation['responses'][code]['content']['application/json']['schema'])


def test_appium_session_requests_and_statuses_match_worker_payloads():
    schema = _schema()
    start = _operation(schema, '/api/app-automation/devices/{device_id}/appium/sessions/', 'post')
    assert set(_properties(schema, _request(schema, start))) == {
        'expected_user_id', 'lease_token', 'idempotency_key', 'project_id', 'app_package_id',
    }
    assert set(_properties(schema, _response(schema, start, '202'))) == {
        'session_id', 'operation_id', 'status',
    }
    assert {'400', '403', '404', '409', '503'} <= set(start['responses'])

    operation = _operation(
        schema, '/api/app-automation/appium/sessions/{session_id}/operations/', 'post',
    )
    operation_request = _request(schema, operation)
    branches = [_resolve(schema, branch) for branch in operation_request['oneOf']]
    assert len(branches) == 5
    assert all('expected_user_id' in branch['properties'] for branch in branches)
    actions = {
        next(iter(_enum_values(schema, branch['properties']['action'])))
        for branch in branches
    }
    assert actions == {'screenshot', 'tree', 'locate', 'click'}

    close = _operation(schema, '/api/app-automation/appium/sessions/{session_id}/close/', 'post')
    assert set(_properties(schema, _request(schema, close))) == {
        'expected_user_id', 'lease_token', 'idempotency_key',
    }
    assert set(_properties(schema, _response(schema, close, '202'))) == {
        'session_id', 'operation_id', 'status',
    }

    poll = _operation(schema, '/api/app-automation/appium/operations/{operation_id}/')
    assert {'200', '202', '404'} <= set(poll['responses'])
    completed = _response(schema, poll)
    assert len(completed['oneOf']) == 8
    pending = _response(schema, poll, '202')
    assert set(pending['properties']) == {'operation_id', 'status'}


def test_app_recorder_and_dashboard_contracts_are_typed():
    schema = _schema()
    interaction = _operation(
        schema, '/api/app-automation/devices/{device_id}/record-interaction/', 'post',
    )
    request = _request(schema, interaction)
    assert len(request['oneOf']) == 3
    action_names = {
        next(iter(_enum_values(schema, _resolve(schema, branch)['properties']['action'])))
        for branch in request['oneOf']
    }
    assert action_names == {'tap', 'swipe', 'key'}
    assert set(_properties(schema, _response(schema, interaction))) == {
        'action_outcome', 'recovery_required', 'success', 'detail',
    }
    assert {'400', '403', '404', '409', '500', '502', '503', '504'} <= set(interaction['responses'])

    lease = _operation(schema, '/api/app-automation/devices/{device_id}/recorder-lease/', 'post')
    assert set(_properties(schema, _request(schema, lease))) == {'expected_user_id'}
    lease_fields = _properties(schema, _response(schema, lease, '201'))
    assert set(lease_fields) == {'device', 'lease_token', 'lease_seconds'}
    assert 'device_id' in _properties(schema, lease_fields['device'])

    release = _operation(schema, '/api/app-automation/devices/{device_id}/recorder-lease/', 'delete')
    assert set(_properties(schema, _request(schema, release))) == {'expected_user_id', 'lease_token'}
    assert set(_properties(schema, _response(schema, release))) == {'device'}

    config = _operation(schema, '/api/app-automation/config/current/')
    assert set(_properties(schema, _properties(schema, _response(schema, config))['data'])) == {
        'id', 'adb_path', 'created_at', 'updated_at',
    }

    config = _operation(schema, '/api/app-automation/config/save/', 'post')
    assert set(_properties(schema, _request(schema, config))) == {'adb_path'}
    assert set(_properties(schema, _response(schema, config))) == {'success', 'message', 'data'}

    dashboard = _operation(schema, '/api/app-automation/dashboard/statistics/')
    dashboard_data = _properties(schema, _response(schema, dashboard))['data']
    dashboard_fields = _properties(schema, dashboard_data)
    assert set(dashboard_fields) == {
        'devices', 'test_cases', 'executions', 'recent_executions',
    }
    assert set(_properties(schema, dashboard_fields['devices'])) == {
        'total', 'online', 'locked', 'available',
    }
