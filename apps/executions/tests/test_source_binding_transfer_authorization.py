import pytest
from rest_framework.test import APIClient

from apps.api_testing.models import ApiProject, TestSuite as ApiSuite
from apps.executions.models import ExecutionSourceBinding
from apps.projects.models import Project, ProjectMember
from apps.users.models import User

pytestmark = pytest.mark.django_db


def test_readonly_source_binding_cannot_move_to_a_writable_project():
    owner = User.objects.create_user(username='binding-owner')
    viewer = User.objects.create_user(username='binding-viewer')
    source = Project.objects.create(name='Binding source', owner=owner)
    target = Project.objects.create(name='Binding destination', owner=viewer)
    ProjectMember.objects.create(project=source, user=viewer, role='viewer')
    native = ApiProject.objects.create(name='Native source project', owner=viewer)
    suite = ApiSuite.objects.create(project=native, name='Native suite', created_by=viewer)
    binding = ExecutionSourceBinding.objects.create(
        project=source, source_type='api', source_id=f'api:suite:{suite.pk}',
        source_project_id=str(native.pk), created_by=owner,
    )
    client = APIClient()
    client.force_authenticate(viewer)

    detail = client.get(f'/api/executions/source-bindings/{binding.pk}/')
    assert detail.status_code == 200, detail.data
    assert detail.data['can_write'] is False
    response = client.patch(
        f'/api/executions/source-bindings/{binding.pk}/', {'project': target.pk}, format='json',
    )
    assert response.status_code == 403, response.data
    binding.refresh_from_db()
    assert binding.project_id == source.pk


def test_source_binding_owner_can_move_to_another_writable_project():
    owner = User.objects.create_user(username='binding-transfer-owner')
    source = Project.objects.create(name='Writable source', owner=owner)
    target = Project.objects.create(name='Writable destination', owner=owner)
    native = ApiProject.objects.create(name='Native owner source', owner=owner)
    suite = ApiSuite.objects.create(project=native, name='Owner suite', created_by=owner)
    binding = ExecutionSourceBinding.objects.create(
        project=source, source_type='api', source_id=f'api:suite:{suite.pk}',
        source_project_id=str(native.pk), created_by=owner,
    )
    client = APIClient()
    client.force_authenticate(owner)
    response = client.patch(
        f'/api/executions/source-bindings/{binding.pk}/', {'project': target.pk}, format='json',
    )
    assert response.status_code == 200, response.data
    binding.refresh_from_db()
    assert binding.project_id == target.pk
