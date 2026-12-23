import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.quality_intelligence.models import QualityQuarantine, QualityTestProfile
from apps.users.models import User

pytestmark = pytest.mark.django_db


def test_governance_counts_are_scoped_and_use_complete_filtered_totals():
    owner = User.objects.create_user(username='quality-total-owner')
    other = User.objects.create_user(username='quality-total-other')
    project = Project.objects.create(name='Quality totals', owner=owner)
    private = Project.objects.create(name='Hidden quality totals', owner=other)
    test_keys = [f'flaky-{index}' for index in range(201)]
    QualityTestProfile.objects.bulk_create([
        QualityTestProfile(source_type='API', project_type='PROJECT', project_id=str(project.pk), test_key=test_key, reliability_status='FLAKY')
        for test_key in test_keys
    ])
    profiles = {
        profile.test_key: profile
        for profile in QualityTestProfile.objects.filter(
            source_type='API', project_type='PROJECT', project_id=str(project.pk), test_key__in=test_keys,
        )
    }
    QualityQuarantine.objects.bulk_create([
        QualityQuarantine(profile=profiles[test_key], owner=owner, created_by=owner, reason='Synthetic', starts_at=timezone.now(), status='ACTIVE')
        for test_key in test_keys
    ])
    QualityQuarantine.objects.create(profile=profiles['flaky-0'], owner=owner, created_by=owner, reason='Released', starts_at=timezone.now(), status='RELEASED')
    ui_profile = QualityTestProfile.objects.create(source_type='UI', project_type='PROJECT', project_id=str(project.pk), test_key='ui-profile', reliability_status='FLAKY')
    QualityQuarantine.objects.create(profile=ui_profile, owner=owner, created_by=owner, reason='Other source', starts_at=timezone.now(), status='ACTIVE')
    hidden = QualityTestProfile.objects.create(source_type='API', project_type='PROJECT', project_id=str(private.pk), test_key='hidden', reliability_status='FLAKY')
    QualityQuarantine.objects.create(profile=hidden, owner=other, created_by=other, reason='Private', starts_at=timezone.now(), status='ACTIVE')
    client = APIClient()
    client.force_authenticate(owner)
    params = {'source_type': 'API', 'page_size': 1, 'reliability_status': 'FLAKY'}
    response = client.get('/api/quality-intelligence/profiles/', params)
    assert response.status_code == 200, response.data
    assert response.data['count'] == 201
    assert len(response.data['results']) == 1
    quarantines = client.get('/api/quality-intelligence/quarantines/', {'source_type': 'API', 'status': 'ACTIVE', 'page_size': 1})
    assert quarantines.status_code == 200, quarantines.data
    assert quarantines.data['count'] == 201
    assert len(quarantines.data['results']) == 1
    assert client.get('/api/quality-intelligence/quarantines/', {'status': 'invalid'}).status_code == 400
