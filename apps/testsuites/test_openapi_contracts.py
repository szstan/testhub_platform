from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/testsuites/', include('apps.testsuites.urls')),
    ]).get_schema(request=None, public=True)


def _path(schema, route):
    matches = [key for key in schema['paths'] if key.strip('/') == route.strip('/')]
    assert len(matches) == 1, f'expected one path for {route}; generated: {sorted(schema["paths"])}'
    return schema['paths'][matches[0]]


def _resolve(schema, node):
    while '$ref' in node:
        _, _, component, name = node['$ref'].split('/', 3)
        node = schema['components'][component][name]
    return node


def _assert_authenticated(schema, operation):
    assert operation.get('security') or schema.get('security')


def test_testsuite_case_operations_document_inputs_outputs_and_authentication():
    schema = _schema()
    canonical_list = _path(schema, '/api/testsuites/{id}/testcases/')
    alias_list = _path(schema, '/api/testsuites/{id}/test_cases/')
    for operation in (canonical_list['get'], alias_list['get']):
        output = _resolve(
            schema,
            operation['responses']['200']['content']['application/json']['schema'],
        )
        assert output['type'] == 'array'
        _assert_authenticated(schema, operation)

    for path_key in (
        '/api/testsuites/{id}/testcases/',
        '/api/testsuites/{id}/add_test_case/',
    ):
        operation = _path(schema, path_key)['post']
        body = _resolve(
            schema,
            operation['requestBody']['content']['application/json']['schema'],
        )
        assert {'test_case_id', 'testcase_id', 'order'} <= set(body['properties'])
        id_variants = body['properties']['test_case_id']['oneOf']
        assert any(variant.get('type') == 'object' for variant in id_variants)
        object_variant = next(variant for variant in id_variants if variant.get('type') == 'object')
        assert object_variant['required'] == ['id']
        assert '201' in operation['responses']
        _assert_authenticated(schema, operation)

    add_many = _path(schema, '/api/testsuites/{id}/add_test_cases/')['post']
    add_many_body = _resolve(
        schema,
        add_many['requestBody']['content']['application/json']['schema'],
    )
    assert {'test_case_ids', 'testcase_ids', 'testcases'} <= set(add_many_body['properties'])
    batch_variants = add_many_body['properties']['test_case_ids']['oneOf']
    batch_single = next(variant for variant in batch_variants if variant.get('oneOf'))
    batch_object = next(
        variant for variant in batch_single['oneOf'] if variant.get('type') == 'object'
    )
    assert batch_object['anyOf'] == [
        {'required': ['id']},
        {'required': ['test_case_id']},
        {'required': ['testcase_id']},
    ]
    add_many_output = _resolve(
        schema,
        add_many['responses']['201']['content']['application/json']['schema'],
    )
    assert {'success', 'added', 'testcases'} <= set(add_many_output['properties'])
    _assert_authenticated(schema, add_many)


def test_testsuite_remove_and_reorder_document_accepted_aliases_and_statuses():
    schema = _schema()
    remove = _path(schema, '/api/testsuites/{id}/remove_test_case/')
    for method in ('post', 'delete'):
        operation = remove[method]
        if method == 'post':
            body = _resolve(
                schema,
                operation['requestBody']['content']['application/json']['schema'],
            )
            assert {'test_case_id', 'testcase_id'} <= set(body['properties'])
        else:
            assert 'test_case_id' in operation['description']
            assert 'testcase_id' in operation['description']
        assert '200' in operation['responses']
        _assert_authenticated(schema, operation)

    route_delete = _path(schema, '/api/testsuites/{id}/testcases/{testcase_id}/')['delete']
    assert 'requestBody' not in route_delete
    assert any(parameter['name'] == 'testcase_id' for parameter in route_delete['parameters'])
    assert '200' in route_delete['responses']
    _assert_authenticated(schema, route_delete)

    for route in (
        '/api/testsuites/{id}/update_test_case_order/',
        '/api/testsuites/{id}/reorder_testcases/',
    ):
        operation = _path(schema, route)['post']
        body = _resolve(
            schema,
            operation['requestBody']['content']['application/json']['schema'],
        )
        assert {'test_case_orders', 'testcase_orders'} <= set(body['properties'])
        order_schema = _resolve(schema, body['properties']['test_case_orders']['items'])
        id_schema = order_schema['properties']['test_case_id']
        assert all(variant.get('type') != 'object' for variant in id_schema['oneOf'])
        assert {'test_case_id', 'testcase_id', 'order'} <= set(order_schema['properties'])
        assert '200' in operation['responses']
        _assert_authenticated(schema, operation)
