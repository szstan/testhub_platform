import pytest
from django.urls import include, path
from rest_framework.test import APIClient

from apps.api_testing.models import ApiProject, Environment, TestSuite as ApiSuite
from apps.users.models import User

urlpatterns = [path('api/executions/', include('apps.executions.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    settings.ROOT_URLCONF = __name__
    user = User.objects.create_user(username='exact-catalog-owner')
    client = APIClient()
    client.force_authenticate(user)
    return user, client


def native_project(user, name):
    return ApiProject.objects.create(name=name, owner=user, project_type='HTTP', status='IN_PROGRESS')


def test_exact_source_lookup_resolves_native_environment_beyond_first_page_and_enforces_acl(actor):
    user, client = actor
    project = native_project(user, 'Own native source')
    environment = Environment.objects.create(name='Authoritative native environment', scope='LOCAL', project=project, created_by=user)
    suite = ApiSuite.objects.create(name='Z bound suite', project=project, environment=environment, created_by=user)
    ApiSuite.objects.bulk_create([ApiSuite(name=f'A first page {index}', project=project, created_by=user) for index in range(5)])
    params = {'source_type': 'api', 'source_project_id': project.pk, 'limit': 1}
    listed = client.get('/api/executions/source-bindings/catalog/', params)
    assert listed.status_code == 200
    assert listed.data['has_more_sources'] is True
    assert all(row['id'] != f'api:suite:{suite.pk}' for row in listed.data['sources'])

    resolved = client.get('/api/executions/source-bindings/catalog/', {
        **params, 'source_id': f'api:suite:{suite.pk}', 'search': 'A first page',
    })
    assert resolved.status_code == 200, resolved.data
    assert resolved.data['source']['id'] == f'api:suite:{suite.pk}'
    assert resolved.data['source']['environment'] == {'id': environment.pk, 'name': environment.name}
    assert resolved.data['has_more_sources'] is False

    other = User.objects.create_user(username='catalog-outsider')
    client.force_authenticate(other)
    denied = client.get('/api/executions/source-bindings/catalog/', {**params, 'source_id': f'api:suite:{suite.pk}'})
    assert denied.status_code == 404
    assert environment.name not in str(denied.data)


def test_project_catalog_search_can_find_a_later_project_without_exposing_private_projects(actor):
    user, client = actor
    ApiProject.objects.bulk_create([ApiProject(name=f'A first {index}', owner=user, project_type='HTTP', status='IN_PROGRESS') for index in range(5)])
    target = native_project(user, 'Z Late target')
    other = User.objects.create_user(username='private-catalog-owner')
    native_project(other, 'Z Late private target')
    listed = client.get('/api/executions/source-bindings/catalog/', {'source_type': 'api', 'limit': 1})
    assert listed.status_code == 200
    assert listed.data['has_more_projects'] is True
    assert listed.data['projects'][0]['id'] != target.pk
    filtered = client.get('/api/executions/source-bindings/catalog/', {'source_type': 'api', 'search': 'Late', 'limit': 1})
    assert filtered.status_code == 200
    assert filtered.data['projects'] == [{'id': target.pk, 'name': target.name}]
    assert filtered.data['has_more_projects'] is False
