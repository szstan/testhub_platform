import pytest
from django.core.cache import cache
from django.urls import include, path
from rest_framework.test import APIClient

from apps.data_factory.models import DataFactoryRecord
from apps.users.models import User

urlpatterns = [path('api/data-factory/', include('apps.data_factory.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def client(settings):
    settings.ROOT_URLCONF = __name__
    settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'prelaunch-history'}}
    cache.clear()
    actor = User.objects.create_user(username='factory-history-owner')
    client = APIClient()
    client.force_authenticate(actor)
    yield client
    cache.clear()


def generate(client):
    response = client.post('/api/data-factory/', {
        'tool_name': 'random_int', 'tool_category': 'random', 'tool_scenario': 'test_data',
        'input_data': {'min_val': 1, 'max_val': 9, 'count': 2}, 'is_saved': True,
    }, format='json')
    assert response.status_code == 200, response.data
    return response.data['record_id']


def test_saved_generated_record_appears_in_already_cached_history(client):
    assert client.get('/api/data-factory/').data['results'] == []
    record_id = generate(client)
    history = client.get('/api/data-factory/')
    assert [str(row['id']) for row in history.data['results']] == [record_id]


def test_deleted_record_disappears_from_already_cached_history(client):
    record_id = generate(client)
    assert client.get('/api/data-factory/').data['count'] == 1
    assert client.delete(f'/api/data-factory/{record_id}/').status_code == 200
    assert client.get('/api/data-factory/').data['count'] == 0


def test_record_edits_refresh_all_cached_filter_and_page_variants(client):
    record_id = generate(client)
    url = '/api/data-factory/?tool_category=random&page_size=1'
    assert client.get(url).data['results'][0]['tags'] is None
    response = client.patch(f'/api/data-factory/{record_id}/', {'tags': ['saved-tag']}, format='json')
    assert response.status_code == 200, response.data
    assert client.get(url).data['results'][0]['tags'] == ['saved-tag']


def test_foreign_and_missing_deletes_return_404_without_removing_owned_data(client):
    record_id = generate(client)
    other = User.objects.create_user(username='factory-other')
    client.force_authenticate(other)
    assert client.delete(f'/api/data-factory/{record_id}/').status_code == 404
    assert client.delete('/api/data-factory/999999999/').status_code == 404
    assert DataFactoryRecord.objects.filter(pk=record_id).exists()


def test_invalid_history_page_retains_pagination_404(client):
    assert client.get('/api/data-factory/?page=999').status_code == 404
