import pytest
from django.conf import settings
from drf_spectacular.generators import SchemaGenerator


@pytest.fixture(scope='module')
def api_schema():
    return SchemaGenerator().get_schema(public=True)


def _operation(schema, path, method):
    assert path in schema['paths']
    return schema['paths'][path][method.lower()]


def _resolve(schema, node):
    while '$ref' in node:
        reference = node['$ref']
        assert reference.startswith('#/components/schemas/')
        node = schema['components']['schemas'][reference.rsplit('/', 1)[1]]
    return node


def _properties(schema, node):
    resolved = _resolve(schema, node)
    properties = dict(resolved.get('properties', {}))
    for part in resolved.get('allOf', []):
        properties.update(_properties(schema, part))
    assert properties
    return properties


def _response_schema(operation, status_code='200'):
    return operation['responses'][status_code]['content']['application/json']['schema']


def _request_schema(operation):
    return operation['requestBody']['content']['application/json']['schema']


def _enum_values(schema, node):
    resolved = _resolve(schema, node)
    if 'enum' in resolved:
        return set(resolved['enum'])
    for part in resolved.get('allOf', []):
        values = _enum_values(schema, part)
        if values:
            return values
    raise AssertionError(f'No enum found in schema node: {resolved!r}')


def _assert_ci_auth_scope(operation):
    assert all(
        'ciTokenAuth' not in requirement
        for requirement in operation.get('security', [])
    )


def _schema_value(schema, node, key):
    resolved = _resolve(schema, node)
    if key in resolved:
        return resolved[key]
    for part in resolved.get('allOf', []):
        try:
            return _schema_value(schema, part, key)
        except AssertionError:
            continue
    raise AssertionError(f'No {key!r} found in schema node: {resolved!r}')


def test_user_auth_profile_refresh_and_ticket_openapi_match_the_views(api_schema):
    ci_auth = api_schema['components']['securitySchemes']['ciTokenAuth']
    assert ci_auth == {
        'type': 'http',
        'scheme': 'bearer',
        'bearerFormat': 'TestHub CI token',
    }

    login = _operation(api_schema, '/api/auth/login/', 'post')
    login_request = _properties(api_schema, _request_schema(login))
    assert set(login_request) == {'username', 'password'}
    assert login['requestBody']['required'] is True
    assert 'security' not in login or not login['security']

    login_response = _properties(api_schema, _response_schema(login))
    assert set(login_response) == {'user', 'access', 'message'}
    user_fields = _properties(api_schema, login_response['user'])
    assert {
        'id', 'username', 'email', 'first_name', 'last_name', 'avatar',
        'phone', 'department', 'position', 'is_active', 'date_joined',
        'created_at', 'updated_at', 'is_admin',
    } <= set(user_fields)
    assert 'is_staff' not in user_fields
    assert 'HttpOnly testhub_refresh cookie' in login['responses']['200']['description']

    refresh = _operation(api_schema, '/api/auth/token/refresh/', 'post')
    refresh_request = _properties(api_schema, _request_schema(refresh))
    assert set(refresh_request) == {'refresh'}
    assert 'refresh' not in refresh['requestBody'].get('required', [])
    assert set(_properties(api_schema, _response_schema(refresh))) == {'access'}
    assert 'security' not in refresh or not refresh['security']

    profile_get = _operation(api_schema, '/api/auth/profile/', 'get')
    assert set(_properties(api_schema, _response_schema(profile_get))) == set(user_fields)
    assert profile_get.get('security')
    _assert_ci_auth_scope(profile_get)

    profile_patch = _operation(api_schema, '/api/auth/profile/', 'patch')
    patch_fields = _properties(api_schema, _request_schema(profile_patch))
    assert set(patch_fields) == {
        'email', 'first_name', 'last_name', 'avatar', 'department', 'position',
    }
    assert not _request_schema(profile_patch).get('required', [])
    assert set(_properties(api_schema, _response_schema(profile_patch))) == set(user_fields)

    ticket = _operation(api_schema, '/api/auth/websocket-ticket/', 'post')
    ticket_request = _properties(api_schema, _request_schema(ticket))
    assert _enum_values(api_schema, ticket_request['channel']) == {
        'app-automation', 'perf-testing',
    }
    assert _schema_value(api_schema, ticket_request['execution_id'], 'pattern') == r'^\d{1,19}$'
    assert set(_properties(api_schema, _response_schema(ticket))) == {
        'ticket', 'expires_in_seconds', 'path',
    }
    assert ticket.get('security')
    _assert_ci_auth_scope(ticket)


def test_project_member_read_write_and_version_list_openapi_match_real_dtos(api_schema):
    member_path = '/api/projects/{project_id}/members/'
    members_get = _operation(api_schema, member_path, 'get')
    member_array = _resolve(api_schema, _response_schema(members_get))
    assert member_array['type'] == 'array'
    member_fields = _properties(api_schema, member_array['items'])
    assert set(member_fields) == {
        'id', 'username', 'email', 'first_name', 'last_name', 'role',
    }
    assert _enum_values(api_schema, member_fields['role']) == {
        'owner', 'admin', 'developer', 'tester', 'viewer',
    }
    assert members_get.get('security')
    _assert_ci_auth_scope(members_get)

    members_post = _operation(api_schema, '/api/projects/{project_id}/members/add/', 'post')
    add_fields = _properties(api_schema, _request_schema(members_post))
    assert set(add_fields) == {'user_id', 'username', 'role'}
    assert _enum_values(api_schema, add_fields['role']) == {
        'admin', 'developer', 'tester', 'viewer',
    }
    assert members_post['responses']['201']['content']['application/json']
    created_member = _properties(api_schema, _response_schema(members_post, '201'))
    assert set(created_member) == {
        'id', 'user', 'user_id', 'username', 'role', 'joined_at',
    }
    assert created_member['user_id'].get('writeOnly') is True
    assert created_member['username'].get('writeOnly') is True
    assert members_post.get('security')
    _assert_ci_auth_scope(members_post)

    member_delete = _operation(
        api_schema, '/api/projects/{project_id}/members/{member_id}/', 'delete',
    )
    assert set(_properties(api_schema, _response_schema(member_delete))) == {'message'}
    assert member_delete.get('security')
    _assert_ci_auth_scope(member_delete)

    project_options = _operation(api_schema, '/api/projects/all/', 'get')
    option_array = _resolve(api_schema, _response_schema(project_options))
    option_fields = _properties(api_schema, option_array['items'])
    assert set(option_fields) == {'id', 'name', 'description', 'status', 'can_write'}
    assert _enum_values(api_schema, option_fields['status']) == {
        'active', 'paused', 'completed', 'archived',
    }

    versions = _operation(api_schema, '/api/versions/projects/{project_id}/versions/', 'get')
    versions_array = _resolve(api_schema, _response_schema(versions))
    version_fields = _properties(api_schema, versions_array['items'])
    assert {
        'id', 'name', 'description', 'is_baseline', 'projects', 'created_by',
        'created_at', 'testcases_count', 'can_write',
    } <= set(version_fields)
    assert _resolve(api_schema, version_fields['testcases_count'])['type'] == 'integer'
    assert _resolve(api_schema, version_fields['can_write'])['type'] == 'boolean'
    assert versions.get('security')
    _assert_ci_auth_scope(versions)


def test_analytics_ingest_openapi_describes_each_supported_request_shape(api_schema):
    if not settings.ANALYTICS_ENABLED:
        assert '/api/analytics/events/' not in api_schema['paths']
        return
    ingest = _operation(api_schema, '/api/analytics/events/', 'post')
    request_schema = _resolve(api_schema, _request_schema(ingest))
    assert len(request_schema['oneOf']) == 3

    branches = [_resolve(api_schema, branch) for branch in request_schema['oneOf']]
    event_object = next(branch for branch in branches if branch.get('type') == 'object' and 'event_name' in branch.get('properties', {}))
    assert {
        'event_name', 'event_type', 'module', 'page_path', 'route_name',
        'referrer_path', 'target_path', 'success', 'duration_ms', 'session_id',
        'metadata',
    } <= set(event_object['properties'])

    event_array = next(branch for branch in branches if branch.get('type') == 'array')
    assert 'event_name' in _properties(api_schema, event_array['items'])

    batch_object = next(branch for branch in branches if branch.get('type') == 'object' and 'events' in branch.get('properties', {}))
    batch_events = _resolve(api_schema, batch_object['properties']['events'])
    assert batch_events['type'] == 'array'
    assert 'event_name' in _properties(api_schema, batch_events['items'])

    assert _resolve(api_schema, _response_schema(ingest, '201'))['properties']['created']['type'] == 'integer'
    assert 'security' not in ingest or not ingest['security']


def test_remaining_user_contracts_are_present_and_use_real_fields(api_schema):
    register = _operation(api_schema, '/api/auth/register/', 'post')
    registration_fields = _properties(api_schema, _request_schema(register))
    assert {
        'username', 'email', 'password', 'password_confirm', 'first_name',
        'last_name', 'phone', 'department', 'position', 'verify_code',
        'verify_code_token',
    } == set(registration_fields)
    assert set(_properties(api_schema, _response_schema(register, '201'))) == {'user'}
    assert '/api/users/login/' in api_schema['paths']

    current_user = _operation(api_schema, '/api/auth/me/', 'get')
    assert set(_properties(api_schema, _response_schema(current_user))) >= {
        'id', 'username', 'is_admin',
    }
    assert current_user.get('security')

    password_change = _operation(api_schema, '/api/auth/change-password/', 'post')
    assert set(_properties(api_schema, _request_schema(password_change))) == {
        'current_password', 'new_password', 'new_password_confirm',
    }
    assert set(_properties(api_schema, _response_schema(password_change))) == {'detail'}
    assert password_change.get('security')

    captcha = _operation(api_schema, '/api/auth/captcha/', 'get')
    assert set(_properties(api_schema, _response_schema(captcha))) == {'token', 'image'}
    assert 'security' not in captcha or not captcha['security']

    send_code = _operation(api_schema, '/api/auth/send-register-code/', 'post')
    send_code_fields = _properties(api_schema, _request_schema(send_code))
    assert set(send_code_fields) == {'phone', 'captcha_token', 'captcha_code', 'mode'}
    assert _enum_values(api_schema, send_code_fields['mode']) == {'register', 'login'}
    assert {'200', '400', '429', '503'} <= set(send_code['responses'])

    sms_login = _operation(api_schema, '/api/auth/sms-login/', 'post')
    assert set(_properties(api_schema, _request_schema(sms_login))) == {
        'phone', 'verify_code', 'verify_code_token',
    }
    assert set(_properties(api_schema, _response_schema(sms_login))) == {
        'user', 'access', 'message',
    }

    logout = _operation(api_schema, '/api/auth/logout/', 'post')
    logout_fields = _properties(api_schema, _request_schema(logout))
    assert set(logout_fields) == {'refresh'}
    assert 'refresh' not in logout['requestBody'].get('required', [])
    assert set(_properties(api_schema, _response_schema(logout))) == {'message'}

    exchange = _operation(api_schema, '/api/auth/exchange-token/', 'post')
    exchange_request_fields = _properties(api_schema, _request_schema(exchange))
    assert set(exchange_request_fields) == {'action', 'code'}
    assert _enum_values(api_schema, exchange_request_fields['action']) == {'create', 'redeem'}
    exchange_responses = _resolve(api_schema, _response_schema(exchange))
    assert len(exchange_responses['oneOf']) == 2

    project_list = _operation(api_schema, '/api/projects/list/', 'get')
    result_array = _resolve(
        api_schema,
        _properties(api_schema, _response_schema(project_list))['results'],
    )
    assert result_array['type'] == 'array'
    result_fields = _properties(api_schema, result_array['items'])
    assert set(result_fields) == {'id', 'name', 'status'}
    assert project_list.get('security')
