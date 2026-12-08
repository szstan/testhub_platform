import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.defects.models import Defect
from apps.projects.models import Project, ProjectMember
from apps.quality_intelligence.models import (
    QualityComparison, QualityFailure, QualityFailureCluster, QualityFailureClusterAudit,
    QualityFailureReviewAudit, QualityQuarantine, QualityQuarantineAudit, QualityRun,
    QualityRunItem, QualityTestProfile,
)
from apps.users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def scope():
    owner = User.objects.create_user(username='governance-owner')
    viewer = User.objects.create_user(username='governance-viewer')
    writer = User.objects.create_user(username='governance-writer')
    admin = User.objects.create_user(username='governance-admin', is_staff=True)
    project = Project.objects.create(name='Governed project', owner=owner)
    target = Project.objects.create(name='Viewer-owned target', owner=viewer)
    ProjectMember.objects.create(project=target, user=writer, role='developer')
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    ProjectMember.objects.create(project=project, user=writer, role='tester')
    run = QualityRun.objects.create(source_type='API', source_scope='SUITE', source_execution_id='governance-test', project_type='PROJECT', project_id=str(project.pk))
    item = QualityRunItem.objects.create(run=run, source_item_type='CASE', test_key='governed.case', name='Case', outcome='FAIL')
    failure = QualityFailure.objects.create(run=run, item=item, dedupe_key='governed-failure', taxonomy_code='PRODUCT', initial_taxonomy_code='PRODUCT', signature='governed')
    profile = QualityTestProfile.objects.create(source_type='API', project_type='PROJECT', project_id=str(project.pk), test_key='governed.case')
    cluster = QualityFailureCluster.objects.create(cluster_key='governed-cluster', source_type='API', project_type='PROJECT', project_id=str(project.pk), signature='governed', taxonomy_code='PRODUCT')
    quarantine = QualityQuarantine.objects.create(profile=profile, reason='Synthetic', owner=viewer, created_by=owner, approval_status='PENDING', starts_at=timezone.now())
    defect = Defect.objects.create(title='Existing project defect', project=project, reporter=owner, module='test', defect_type='functional')
    return locals()


def action(data, name):
    return {
        'recompute': ('post', f"runs/{data['run'].pk}/recompute/", {}, 200),
        'review': ('patch', f"failures/{data['failure'].pk}/review/", {'taxonomy_code': 'TEST'}, 200),
        'owner': ('post', f"failure-clusters/{data['cluster'].pk}/owner/", {'owner_id': data['writer'].pk}, 200),
        'map': ('post', f"failure-clusters/{data['cluster'].pk}/map-project/", {'project_id': data['target'].pk}, 200),
        'link': ('post', f"failure-clusters/{data['cluster'].pk}/link-defect/", {'defect_id': data['defect'].pk}, 200),
        'create': ('post', f"failure-clusters/{data['cluster'].pk}/create-defect/", {'title': 'Human confirmed defect'}, 201),
        'external': ('post', f"failure-clusters/{data['cluster'].pk}/link-external/", {'provider': 'fixture', 'key': 'F-1', 'url': ''}, 200),
        'quarantine': ('post', f"profiles/{data['profile'].pk}/quarantine/", {'reason': 'Synthetic reason'}, 201),
        'release': ('post', f"quarantines/{data['quarantine'].pk}/release/", {'reason': 'Synthetic reason'}, 200),
        'approve': ('post', f"quarantines/{data['quarantine'].pk}/approve/", {'note': 'Review'}, 200),
        'reject': ('post', f"quarantines/{data['quarantine'].pk}/reject/", {'note': 'Review'}, 200),
    }[name]


def counts():
    return [model.objects.count() for model in [Defect, QualityComparison, QualityFailureClusterAudit, QualityFailureReviewAudit, QualityQuarantine, QualityQuarantineAudit]]


@pytest.mark.parametrize('name', ['recompute', 'review', 'owner', 'map', 'link', 'create', 'external', 'quarantine', 'release', 'approve', 'reject'])
def test_viewer_can_read_but_cannot_mutate_quality_governance(scope, name):
    client = APIClient()
    client.force_authenticate(scope['viewer'])
    method, path, payload, _ = action(scope, name)
    assert client.get('/api/quality-intelligence/' + '/'.join(path.split('/')[:2]) + '/').status_code == 200
    before = counts()
    result = getattr(client, method)('/api/quality-intelligence/' + path, payload, format='json')
    assert result.status_code == 403, result.data
    assert counts() == before
    scope['failure'].refresh_from_db()
    scope['cluster'].refresh_from_db()
    scope['quarantine'].refresh_from_db()
    assert scope['failure'].taxonomy_code == 'PRODUCT'
    assert scope['cluster'].defect_id is None
    assert scope['cluster'].mapped_project_id is None
    assert scope['quarantine'].approval_status == 'PENDING'
    assert scope['quarantine'].status == 'ACTIVE'


@pytest.mark.parametrize('role', ['writer', 'admin'])
@pytest.mark.parametrize('name', ['recompute', 'review', 'owner', 'map', 'link', 'create', 'external', 'quarantine', 'release'])
def test_writer_and_admin_retain_quality_governance_actions(scope, role, name):
    actor = scope[role]
    scope['quarantine'].owner = actor
    scope['quarantine'].save(update_fields=['owner'])
    client = APIClient()
    client.force_authenticate(actor)
    method, path, payload, expected = action(scope, name)
    response = getattr(client, method)('/api/quality-intelligence/' + path, payload, format='json')
    assert response.status_code == expected, response.data


@pytest.mark.parametrize('name', ['approve', 'reject'])
def test_quarantine_decision_still_requires_independent_privileged_reviewer(scope, name):
    client = APIClient()
    method, path, payload, expected = action(scope, name)
    client.force_authenticate(scope['writer'])
    assert getattr(client, method)('/api/quality-intelligence/' + path, payload, format='json').status_code == 409
    client.force_authenticate(scope['admin'])
    response = getattr(client, method)('/api/quality-intelligence/' + path, payload, format='json')
    assert response.status_code == expected, response.data


def test_mapping_requires_write_access_to_both_source_and_destination(scope):
    scope['target'].projectmember_set.filter(user=scope['writer']).update(role='viewer')
    client = APIClient()
    client.force_authenticate(scope['writer'])
    method, path, payload, _ = action(scope, 'map')
    response = getattr(client, method)('/api/quality-intelligence/' + path, payload, format='json')
    assert response.status_code in {403, 404}, response.data
    scope['cluster'].refresh_from_db()
    assert scope['cluster'].mapped_project_id is None


@pytest.mark.parametrize('source_type', ['API', 'EXECUTION'])
def test_cluster_defect_creation_checks_mapped_project_write_and_preserves_unified_source(scope, source_type):
    cluster = scope['cluster']
    cluster.source_type = source_type
    cluster.mapped_project = scope['target']
    cluster.save(update_fields=['source_type', 'mapped_project'])
    scope['target'].projectmember_set.filter(user=scope['writer']).update(role='viewer')
    client = APIClient()
    client.force_authenticate(scope['writer'])
    path = f'/api/quality-intelligence/failure-clusters/{cluster.pk}/create-defect/'
    denied = client.post(path, {'title': 'Forbidden mapped project'}, format='json')
    assert denied.status_code == 403, denied.data
    scope['target'].projectmember_set.filter(user=scope['writer']).update(role='tester')
    created = client.post(path, {'title': 'Writable mapped project'}, format='json')
    assert created.status_code == 201, created.data
    assert Defect.objects.get(pk=created.data['defect']).project_id == scope['target'].pk
