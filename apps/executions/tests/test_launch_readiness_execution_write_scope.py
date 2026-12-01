import pytest
from django.urls import include, path
from rest_framework.test import APIClient

from apps.executions.models import (
    ExecutionBuild,
    ExecutionDataset,
    ExecutionNotificationSubscription,
    ExecutionPluginManifest,
    ExecutionProfile,
)
from apps.monitor.models import NotificationChannel
from apps.projects.models import Project, ProjectMember
from apps.users.models import User


urlpatterns = [path('api/executions/', include('apps.executions.urls'))]
pytestmark = pytest.mark.django_db


def client(user):
    value = APIClient()
    value.force_authenticate(user=user)
    return value


def test_viewer_cannot_mutate_execution_configuration_resources(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='launch-scope-owner')
    viewer = User.objects.create_user(username='launch-scope-viewer')
    project = Project.objects.create(name='Launch scope project', owner=owner)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    channel = NotificationChannel.objects.create(
        name='Launch scope channel', type='EMAIL', config={}, created_by=owner,
    )
    build = ExecutionBuild.objects.create(
        project=project, name='Existing build', build_number='1', created_by=owner,
    )
    profile = ExecutionProfile.objects.create(
        project=project, name='Existing profile', provider='generic', created_by=owner,
    )
    dataset = ExecutionDataset.objects.create(
        project=project, name='Existing dataset', created_by=owner,
    )
    subscription = ExecutionNotificationSubscription.objects.create(
        project=project, channel=channel, event_type='gate_failed', created_by=owner,
    )
    plugin = ExecutionPluginManifest.objects.create(
        project=project, name='Existing plugin', version='1.0.0', kind='executor',
    )

    viewer_client = client(viewer)
    owner_client = client(owner)
    requests = [
        ('builds', {'project': project.pk, 'name': 'Viewer build', 'build_number': 'viewer-1'}),
        ('profiles', {'project': project.pk, 'name': 'Viewer profile', 'provider': 'generic', 'source_type': 'manual'}),
        ('datasets', {'project': project.pk, 'name': 'Viewer dataset', 'data': []}),
        ('notification-subscriptions', {
            'project': project.pk, 'channel': channel.pk, 'event_type': 'integration_failed',
        }),
        ('plugins', {
            'project': project.pk, 'name': 'Viewer plugin', 'version': '1.0.0', 'kind': 'executor',
        }),
    ]
    created = {}
    for endpoint, payload in requests:
        response = viewer_client.post(f'/api/executions/{endpoint}/', payload, format='json')
        assert response.status_code == 403, (endpoint, response.data)
        owner_response = owner_client.post(f'/api/executions/{endpoint}/', payload, format='json')
        assert owner_response.status_code == 201, (endpoint, owner_response.data)
        created[endpoint] = owner_response.data['id']

    mutations = [
        ('builds', build.pk, {'branch': 'viewer-branch'}),
        ('profiles', profile.pk, {'description': 'viewer edit'}),
        ('datasets', dataset.pk, {'description': 'viewer edit'}),
        ('notification-subscriptions', subscription.pk, {'enabled': False}),
        ('plugins', plugin.pk, {'enabled': False}),
    ]
    for endpoint, object_id, payload in mutations:
        patch_response = viewer_client.patch(
            f'/api/executions/{endpoint}/{object_id}/', payload, format='json',
        )
        delete_response = viewer_client.delete(f'/api/executions/{endpoint}/{object_id}/')
        assert patch_response.status_code == 403, (endpoint, patch_response.data)
        expected_delete = 405 if endpoint == 'notification-subscriptions' else 403
        assert delete_response.status_code == expected_delete, (endpoint, delete_response.data)

    assert ExecutionBuild.objects.get(pk=build.pk).branch == ''
    assert ExecutionProfile.objects.get(pk=profile.pk).description == ''
    assert ExecutionDataset.objects.get(pk=dataset.pk).description == ''
    assert ExecutionNotificationSubscription.objects.get(pk=subscription.pk).enabled is True
    assert ExecutionPluginManifest.objects.get(pk=plugin.pk).enabled is True
