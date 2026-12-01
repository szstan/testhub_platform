import pytest
from rest_framework.test import APIClient

from apps.executions.models import TestPlan as ManualTestPlan
from apps.projects.models import Project
from apps.users.models import User


@pytest.mark.django_db
def test_test_plan_description_survives_create_update_close_and_reopen():
    owner = User.objects.create_user(username='plan-description-owner', password='pass')
    project = Project.objects.create(name='Plan description project', owner=owner)
    client = APIClient()
    client.force_authenticate(user=owner)

    created = client.post('/api/executions/plans/', {
        'name': 'Release plan',
        'description': 'Initial acceptance scope',
        'projects': [project.pk],
        'testcases': [],
    }, format='json')
    assert created.status_code == 201, created.data
    plan = ManualTestPlan.objects.get(pk=created.data['id'])
    assert plan.description == 'Initial acceptance scope'
    assert created.data['description'] == plan.description

    updated = client.patch(
        f'/api/executions/plans/{plan.pk}/',
        {'description': 'Updated acceptance scope'},
        format='json',
    )
    assert updated.status_code == 200, updated.data
    assert updated.data['description'] == 'Updated acceptance scope'

    closed = client.patch(
        f'/api/executions/plans/{plan.pk}/', {'is_active': False}, format='json',
    )
    assert closed.status_code == 200, closed.data
    assert closed.data['is_active'] is False

    reopened = client.patch(
        f'/api/executions/plans/{plan.pk}/',
        {'description': 'Updated acceptance scope', 'is_active': True},
        format='json',
    )
    assert reopened.status_code == 200, reopened.data
    assert reopened.data['description'] == 'Updated acceptance scope'
    assert reopened.data['is_active'] is True
    plan.refresh_from_db()
    assert plan.description == 'Updated acceptance scope'
    assert plan.is_active is True
