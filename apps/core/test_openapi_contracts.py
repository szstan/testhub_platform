from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator(patterns=[
        path('api/core/', include('apps.core.urls')),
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


def test_docs_views_document_real_list_content_and_error_shapes():
    schema = _schema()
    listing = _path(schema, '/api/core/docs/')['get']
    listing_response = _resolve(
        schema,
        listing['responses']['200']['content']['application/json']['schema'],
    )
    assert {'items', 'total'} <= set(listing_response['properties'])
    item = _resolve(schema, listing_response['properties']['items']['items'])
    assert {'name', 'title', 'size', 'updated_at'} <= set(item['properties'])
    assert listing.get('security') or schema.get('security')

    content = _path(schema, '/api/core/docs/content/')
    content = content['get']
    name = next(parameter for parameter in content['parameters'] if parameter['name'] == 'name')
    assert name['in'] == 'query'
    assert name['required'] is True
    content_response = _resolve(
        schema,
        content['responses']['200']['content']['application/json']['schema'],
    )
    assert {'name', 'title', 'content'} <= set(content_response['properties'])
    assert {'400', '404', '500'} <= set(content['responses'])
    assert content.get('security') or schema.get('security')
