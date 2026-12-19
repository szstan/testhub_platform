import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.quality_intelligence.models import QualityQuarantine, QualityTestProfile
from apps.users.models import User

pytestmark = pytest.mark.django_db


def test_date_only_quality_end_filter_includes_the_whole_selected_day():
    owner = User.objects.create_user(username='quality-date-owner')
    project = Project.objects.create(name='Quality date project', owner=owner)
    profile = QualityTestProfile.objects.create(source_type='API', project_type='PROJECT', project_id=str(project.pk), test_key='same-day')
    quarantine = QualityQuarantine.objects.create(profile=profile, owner=owner, created_by=owner, reason='Same day', starts_at=timezone.now())
    now = timezone.now()
    QualityQuarantine.objects.filter(pk=quarantine.pk).update(created_at=now)

    client = APIClient()
    client.force_authenticate(owner)
    response = client.get('/api/quality-intelligence/quarantines/', {
        'created_before': timezone.localdate(now).isoformat(),
    })
    assert response.status_code == 200, response.data
    assert response.data['count'] == 1
