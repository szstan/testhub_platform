"""Atomic ordered suite membership regression; isolated DB, no execution dispatch."""
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
import pytest
from rest_framework.test import APIClient

from apps.ui_automation.models import (
    TestCase as UiCase,
    TestExecution as UiExecution,
    TestSuite as UiSuite,
    TestSuiteTestCase as Membership,
    UiProject,
)
from apps.ui_automation.serializers import TestSuiteUpdateSerializer as SuiteUpdateSerializer

pytestmark = pytest.mark.django_db

@pytest.fixture
def scope():
    users = get_user_model()
    owner = users.objects.create_user(username='atomic-suite-owner')
    member = users.objects.create_user(username='atomic-suite-member')
    outsider = users.objects.create_user(username='atomic-suite-outsider')
    project = UiProject.objects.create(name='Owned UI project', owner=owner)
    project.members.add(member)
    foreign = UiProject.objects.create(name='Foreign UI project', owner=outsider)
    first = UiCase.objects.create(project=project, name='First', created_by=owner)
    second = UiCase.objects.create(project=project, name='Second', created_by=owner)
    other = UiCase.objects.create(project=foreign, name='Other', created_by=outsider)
    suite = UiSuite.objects.create(project=project, name='Original suite', description='Original description')
    Membership.objects.create(test_suite=suite, test_case=first, order=0)
    client = APIClient()
    client.force_authenticate(owner)
    return SimpleNamespace(owner=owner, member=member, outsider=outsider, project=project,
                           first=first, second=second, other=other, suite=suite, client=client,
                           url=f'/api/ui-automation/test-suites/{suite.pk}/')

def member_ids(suite):
    return list(Membership.objects.filter(test_suite=suite).order_by('order', 'pk').values_list('test_case_id', flat=True))

def test_suite_create_saves_metadata_and_ordered_members_in_one_request(scope):
    response = scope.client.post('/api/ui-automation/test-suites/', {
        'project': scope.project.pk, 'name': 'Created suite', 'description': 'Saved description',
        'test_case_ids': [scope.second.pk, scope.first.pk],
    }, format='json')
    assert response.status_code == 201, response.data
    created = UiSuite.objects.get(pk=response.data['id'])
    assert created.description == 'Saved description'
    assert member_ids(created) == [scope.second.pk, scope.first.pk]

def test_suite_update_can_remove_the_last_case(scope):
    response = scope.client.patch(scope.url, {'test_case_ids': []}, format='json')
    assert response.status_code == 200, response.data
    assert member_ids(scope.suite) == []

@pytest.mark.parametrize('invalid', ['foreign', 'duplicate', 'missing'])
def test_invalid_replacement_keeps_metadata_and_prior_membership(scope, invalid):
    ids = {'foreign': [scope.other.pk], 'duplicate': [scope.second.pk, scope.second.pk], 'missing': [999999]}[invalid]
    response = scope.client.patch(scope.url, {'name': 'Must not save', 'test_case_ids': ids}, format='json')
    assert response.status_code == 400, response.data
    scope.suite.refresh_from_db()
    assert scope.suite.name == 'Original suite'
    assert member_ids(scope.suite) == [scope.first.pk]

@pytest.mark.parametrize('status', ['PENDING', 'RUNNING'])
def test_active_execution_rejects_membership_changes(scope, status):
    UiExecution.objects.create(project=scope.project, test_suite=scope.suite, status=status, executed_by=scope.owner)
    response = scope.client.patch(scope.url, {'test_case_ids': [scope.second.pk]}, format='json')
    assert response.status_code == 400, response.data
    assert member_ids(scope.suite) == [scope.first.pk]

def test_membership_replacement_retains_native_member_and_outsider_boundaries(scope):
    scope.client.force_authenticate(scope.outsider)
    denied = scope.client.patch(scope.url, {'test_case_ids': []}, format='json')
    assert denied.status_code == 404
    scope.client.force_authenticate(scope.member)
    allowed = scope.client.patch(scope.url, {'test_case_ids': [scope.second.pk, scope.first.pk]}, format='json')
    assert allowed.status_code == 200, allowed.data
    assert member_ids(scope.suite) == [scope.second.pk, scope.first.pk]

def test_membership_write_failure_rolls_back_metadata_and_membership(scope):
    serializer = SuiteUpdateSerializer(scope.suite, data={
        'name': 'Must roll back', 'test_case_ids': [scope.second.pk],
    }, partial=True, context={'request': SimpleNamespace(user=scope.owner)})
    assert serializer.is_valid(), serializer.errors
    with patch.object(Membership.objects, 'bulk_create', side_effect=IntegrityError('offline write fault')):
        with pytest.raises(IntegrityError, match='offline write fault'):
            serializer.save()
    scope.suite.refresh_from_db()
    assert scope.suite.name == 'Original suite'
    assert member_ids(scope.suite) == [scope.first.pk]

def test_legacy_metadata_only_updates_preserve_existing_members(scope):
    response = scope.client.patch(scope.url, {'description': 'Updated description'}, format='json')
    assert response.status_code == 200, response.data
    scope.suite.refresh_from_db()
    assert scope.suite.description == 'Updated description'
    assert member_ids(scope.suite) == [scope.first.pk]
