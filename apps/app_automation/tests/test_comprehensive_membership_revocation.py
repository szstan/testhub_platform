from unittest.mock import patch

import pytest
from django.urls import include, path, resolve
from rest_framework.test import APIClient

from apps.app_automation.models import AppDevice, AppProject, AppTestCase, AppTestExecution
from apps.users.models import User

urlpatterns = [path('api/app-automation/', include('apps.app_automation.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def context(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='comprehensive-app-owner')
    member = User.objects.create_user(username='comprehensive-app-author')
    admin = User.objects.create_user(username='comprehensive-app-admin', is_staff=True)
    project = AppProject.objects.create(name='Revocable project', owner=owner)
    project.members.add(member)
    case = AppTestCase.objects.create(name='Project author case', project=project, created_by=member)
    personal = AppTestCase.objects.create(name='Personal author case', created_by=member)
    device = AppDevice.objects.create(device_id='comprehensive-no-device-actions', status='online')
    client = APIClient()
    client.force_authenticate(member)
    return locals()


def test_revoked_app_creator_loses_project_case_access_but_keeps_personal_cases(context):
    data = context
    project_url = f"/api/app-automation/test-cases/{data['case'].pk}/"
    assert data['client'].get(project_url).status_code == 200
    data['project'].members.remove(data['member'])
    assert data['client'].get(project_url).status_code == 404
    assert data['client'].patch(project_url, {'description': 'Forbidden'}, format='json').status_code == 404
    assert data['client'].delete(project_url).status_code == 404
    assert AppTestCase.objects.filter(pk=data['case'].pk).exists()
    assert data['client'].get(f"/api/app-automation/test-cases/{data['personal'].pk}/").status_code == 200
    for role in ['owner', 'admin']:
        data['client'].force_authenticate(data[role])
        assert data['client'].get(project_url).status_code == 200


@pytest.mark.parametrize('action', ['execute', 'run-step', 'execute-dataset', 'batch-execute'])
def test_revocation_denies_execution_before_device_admission_or_queueing(context, action):
    data = context
    data['project'].members.remove(data['member'])
    base = '/api/app-automation/test-cases/'
    url = base + ('batch-execute/' if action == 'batch-execute' else f"{data['case'].pk}/{action}/")
    assert resolve(url).func.actions['post'] == action.replace('-', '_')
    payload = {'expected_user_id': data['member'].pk, 'case_ids': [data['case'].pk], 'device_id': data['device'].device_id, 'auto_lock': False}
    with patch('apps.app_automation.views.test_case_views.prepare_execution_device', side_effect=PermissionError('Synthetic admission fence')) as admission, \
         patch('apps.app_automation.views.test_case_views.enqueue_app_task', side_effect=AssertionError('No queue operation allowed')) as enqueue:
        response = data['client'].post(url, payload, format='json')
    assert response.status_code == (403 if action == 'batch-execute' else 404), response.data
    admission.assert_not_called()
    enqueue.assert_not_called()
    assert not AppTestExecution.objects.exists()


def test_rejoining_project_restores_author_access(context):
    data = context
    url = f"/api/app-automation/test-cases/{data['case'].pk}/"
    data['project'].members.remove(data['member'])
    assert data['client'].get(url).status_code == 404
    data['project'].members.add(data['member'])
    assert data['client'].get(url).status_code == 200
