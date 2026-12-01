"""Resource transfers require write access to both the old and new scopes."""
import pytest
from django.urls import include, path
from rest_framework.test import APIClient

from apps.defects.models import Defect
from apps.executions.models import (
    ExecutionBuild,
    ExecutionDataMatrix,
    ExecutionDataset,
    ExecutionDefectLink,
    ExecutionJob,
    ExecutionNotificationSubscription,
    ExecutionPluginManifest,
    ExecutionProfile,
    ExecutionRequirementLink,
    ExecutionRetryPolicy,
    RequirementTestCaseLink,
    TestCaseDefectLink as CaseDefectLink,
)
from apps.monitor.models import NotificationChannel
from apps.projects.models import Project, ProjectMember
from apps.requirement_analysis.models import (
    BusinessRequirement,
    RequirementAnalysis,
    RequirementDocument,
)
from apps.testcases.models import TestCase as CaseModel
from apps.users.models import User


urlpatterns = [path('api/executions/', include('apps.executions.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def scope_data(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='transfer-owner')
    actor = User.objects.create_user(username='transfer-actor')
    source = Project.objects.create(name='Transfer source', owner=owner)
    target = Project.objects.create(name='Transfer target', owner=owner)
    source_member = ProjectMember.objects.create(project=source, user=actor, role='tester')
    target_member = ProjectMember.objects.create(project=target, user=actor, role='tester')
    client = APIClient()
    client.force_authenticate(actor)
    return client, owner, actor, source, target, source_member, target_member


CONFIGURATION_ENDPOINTS = [
    'builds', 'profiles', 'datasets', 'data-matrices',
    'retry-policies', 'notification-subscriptions', 'plugins',
]
ROLE_CASES = [('viewer', 'tester', 403), ('tester', 'viewer', 403), ('tester', 'tester', 200)]


def configuration_resource(endpoint, source, target, owner, actor):
    payload = {'project': target.pk}
    if endpoint == 'builds':
        instance = ExecutionBuild.objects.create(project=source, name='Build', build_number='1')
    elif endpoint == 'profiles':
        instance = ExecutionProfile.objects.create(project=source, name='Profile', provider='generic')
    elif endpoint == 'datasets':
        instance = ExecutionDataset.objects.create(project=source, name='Dataset', created_by=owner)
    elif endpoint == 'data-matrices':
        dataset = ExecutionDataset.objects.create(project=source, name='Source dataset')
        target_dataset = ExecutionDataset.objects.create(project=target, name='Target dataset')
        instance = ExecutionDataMatrix.objects.create(dataset=dataset, name='Matrix')
        return instance, {'dataset': target_dataset.pk}, 'dataset_id', dataset.pk, target_dataset.pk
    elif endpoint == 'retry-policies':
        instance = ExecutionRetryPolicy.objects.create(project=source)
    elif endpoint == 'notification-subscriptions':
        channel = NotificationChannel.objects.create(
            name='Transfer channel', type='EMAIL', config={}, created_by=actor,
        )
        instance = ExecutionNotificationSubscription.objects.create(
            project=source, channel=channel, event_type='gate_failed', created_by=owner,
        )
    else:
        instance = ExecutionPluginManifest.objects.create(
            project=source, name='Project plugin', version='1.0', kind='executor',
        )
    return instance, payload, 'project_id', source.pk, target.pk


@pytest.mark.parametrize('endpoint', CONFIGURATION_ENDPOINTS)
@pytest.mark.parametrize('source_role,target_role,expected_status', ROLE_CASES)
def test_configuration_transfer_requires_both_project_write_permissions(
    scope_data, endpoint, source_role, target_role, expected_status,
):
    client, owner, actor, source, target, source_member, target_member = scope_data
    source_member.role = source_role
    source_member.save(update_fields=['role'])
    target_member.role = target_role
    target_member.save(update_fields=['role'])
    instance, payload, field, previous, destination = configuration_resource(
        endpoint, source, target, owner, actor,
    )

    response = client.patch(f'/api/executions/{endpoint}/{instance.pk}/', payload, format='json')

    assert response.status_code == expected_status, response.data
    instance.refresh_from_db()
    assert getattr(instance, field) == (destination if expected_status == 200 else previous)


def project_references(project, owner, suffix):
    document = RequirementDocument.objects.create(
        title=f'{suffix} document', document_type='txt', project=project,
        uploaded_by=owner, file_size=0,
    )
    analysis = RequirementAnalysis.objects.create(document=document, requirements_count=1)
    requirement = BusinessRequirement.objects.create(
        analysis=analysis, requirement_id=f'REQ-{suffix}', requirement_name=f'{suffix} requirement',
        requirement_type='functional', module='core', requirement_level='high',
        description='Transfer boundary', acceptance_criteria='Scoped writes only',
    )
    test_case = CaseModel.objects.create(
        project=project, title=f'{suffix} case', author=owner, expected_result='Scoped writes only',
    )
    defect = Defect.objects.create(project=project, title=f'{suffix} defect', reporter=owner)
    job = ExecutionJob.objects.create(project=project, source_type='manual', requested_by=owner)
    return {'requirement': requirement, 'test_case': test_case, 'defect': defect, 'job': job}


LINKS = [
    ('requirement-testcase-links', RequirementTestCaseLink, ('requirement', 'test_case')),
    ('testcase-defect-links', CaseDefectLink, ('test_case', 'defect')),
    ('execution-requirement-links', ExecutionRequirementLink, ('job', 'requirement')),
    ('execution-defect-links', ExecutionDefectLink, ('job', 'defect')),
]


@pytest.mark.parametrize('endpoint,model,fields', LINKS)
@pytest.mark.parametrize('source_role,target_role,expected_status', ROLE_CASES)
def test_link_transfer_requires_both_project_write_permissions(
    scope_data, endpoint, model, fields, source_role, target_role, expected_status,
):
    client, owner, _actor, source, target, source_member, target_member = scope_data
    source_member.role = source_role
    source_member.save(update_fields=['role'])
    target_member.role = target_role
    target_member.save(update_fields=['role'])
    before = project_references(source, owner, 'source')
    after = project_references(target, owner, 'target')
    instance = model.objects.create(**{field: before[field] for field in fields})
    payload = {field: after[field].pk for field in fields}

    response = client.patch(f'/api/executions/{endpoint}/{instance.pk}/', payload, format='json')

    assert response.status_code == expected_status, response.data
    instance.refresh_from_db()
    for field in fields:
        expected = after[field] if expected_status == 200 else before[field]
        assert getattr(instance, f'{field}_id') == expected.pk


@pytest.mark.parametrize('administrator,expected_status', [(False, 403), (True, 200)])
def test_global_plugin_cannot_be_taken_over_by_reparenting(scope_data, administrator, expected_status):
    client, _owner, actor, _source, target, _source_member, _target_member = scope_data
    actor.is_staff = administrator
    actor.save(update_fields=['is_staff'])
    plugin = ExecutionPluginManifest.objects.create(
        project=None, name='Global plugin', version='1.0', kind='executor',
    )

    response = client.patch(
        f'/api/executions/plugins/{plugin.pk}/', {'project': target.pk}, format='json',
    )

    assert response.status_code == expected_status, response.data
    plugin.refresh_from_db()
    assert plugin.project_id == (target.pk if administrator else None)
