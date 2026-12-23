import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.api_testing.models import AIServiceConfig


@pytest.mark.django_db
def test_ai_service_config_write_only_key_can_be_retained_or_rotated_by_owner():
    owner = get_user_model().objects.create_user(username='ai-config-key-owner', password='pass')
    client = APIClient()
    client.force_authenticate(user=owner)
    endpoint = '/api/api-testing/ai-service-configs/'
    base_payload = {
        'name': 'Synthetic config',
        'service_type': 'openai',
        'role': 'description',
        'base_url': 'https://api.example.test/v1',
        'model_name': 'synthetic-model',
        'max_tokens': 4096,
        'temperature': 0.7,
        'is_active': True,
    }

    missing_key = client.post(endpoint, base_payload, format='json')
    assert missing_key.status_code == 400
    blank_key = client.post(endpoint, {**base_payload, 'api_key': ''}, format='json')
    assert blank_key.status_code == 400

    created = client.post(endpoint, {**base_payload, 'api_key': 'synthetic-original-key'}, format='json')
    assert created.status_code == 201
    assert 'api_key' not in created.data
    config = AIServiceConfig.objects.get(pk=created.data['id'])
    assert (config.api_key == 'synthetic-original-key') is True

    config_url = f'{endpoint}{config.pk}/'
    retained = client.put(config_url, base_payload, format='json')
    assert retained.status_code == 200
    assert 'api_key' not in retained.data
    config.refresh_from_db()
    assert (config.api_key == 'synthetic-original-key') is True

    rotated = client.put(
        config_url,
        {**base_payload, 'api_key': 'synthetic-rotated-key'},
        format='json',
    )
    assert rotated.status_code == 200
    assert 'api_key' not in rotated.data
    config.refresh_from_db()
    assert (config.api_key == 'synthetic-rotated-key') is True

    read_back = client.get(config_url)
    assert read_back.status_code == 200
    assert 'api_key' not in read_back.data

    outsider = get_user_model().objects.create_user(username='ai-config-key-outsider', password='pass')
    outsider_client = APIClient()
    outsider_client.force_authenticate(user=outsider)
    assert outsider.is_staff is False
    assert outsider_client.get(config_url).status_code == 404
    denied_update = outsider_client.put(
        config_url,
        {**base_payload, 'api_key': 'synthetic-unauthorized-key'},
        format='json',
    )
    assert denied_update.status_code == 404
    config.refresh_from_db()
    assert (config.api_key == 'synthetic-rotated-key') is True


@pytest.mark.django_db
def test_ai_service_config_patch_preserves_or_rotates_key_and_rejects_empty_replacements():
    owner = get_user_model().objects.create_user(username='ai-config-patch-owner', password='pass')
    config = AIServiceConfig.objects.create(
        name='Patch config', service_type='openai', role='description',
        base_url='https://api.example.test/v1', model_name='synthetic-model',
        api_key='synthetic-patch-original', created_by=owner,
    )
    client = APIClient()
    client.force_authenticate(user=owner)
    endpoint = f'/api/api-testing/ai-service-configs/{config.pk}/'

    retained = client.patch(endpoint, {'name': 'Renamed config'}, format='json')
    assert retained.status_code == 200
    assert 'api_key' not in retained.data
    config.refresh_from_db()
    assert config.name == 'Renamed config'
    assert (config.api_key == 'synthetic-patch-original') is True

    for empty in ('', '   ', None):
        denied = client.patch(endpoint, {'api_key': empty}, format='json')
        assert denied.status_code == 400
        config.refresh_from_db()
        assert (config.api_key == 'synthetic-patch-original') is True

    rotated = client.patch(endpoint, {'api_key': 'synthetic-patch-rotated'}, format='json')
    assert rotated.status_code == 200
    assert 'api_key' not in rotated.data
    config.refresh_from_db()
    assert (config.api_key == 'synthetic-patch-rotated') is True


@pytest.mark.django_db
def test_ai_service_config_schema_requires_api_key_for_create_only():
    from django.urls import path
    from drf_spectacular.generators import SchemaGenerator

    from apps.api_testing.views import AIServiceConfigViewSet

    schema = SchemaGenerator(patterns=[
        path('api/api-testing/ai-service-configs/', AIServiceConfigViewSet.as_view({'post': 'create'})),
        path('api/api-testing/ai-service-configs/<int:pk>/', AIServiceConfigViewSet.as_view({
            'put': 'update', 'patch': 'partial_update',
        })),
    ]).get_schema(request=None, public=True)

    def resolve(value):
        while '$ref' in value:
            current = schema
            for part in value['$ref'].split('/')[1:]:
                current = current[part]
            value = current
        return value

    operations = {
        method: operation
        for item in schema['paths'].values()
        for method, operation in item.items()
        if method in {'post', 'put', 'patch'}
    }
    assert set(operations) == {'post', 'put', 'patch'}
    for method, operation in operations.items():
        request_schema = resolve(operation['requestBody']['content']['application/json']['schema'])
        assert ('api_key' in request_schema.get('required', [])) is (method == 'post')
        key_schema = request_schema['properties']['api_key']
        assert key_schema['writeOnly'] is True
        assert key_schema['maxLength'] == 500
        assert key_schema.get('nullable', False) is False

    create_response = resolve(operations['post']['responses']['201']['content']['application/json']['schema'])
    update_response = resolve(operations['put']['responses']['200']['content']['application/json']['schema'])
    assert create_response == update_response
