import pytest
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.quality_intelligence.models import QualityQuarantine, QualityTestProfile
from apps.users.models import User

urlpatterns = [path('api/quality-intelligence/', include('apps.quality_intelligence.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def client(settings):
    settings.ROOT_URLCONF = __name__
    settings.QUALITY_INTELLIGENCE_ENABLED = True
    owner = User.objects.create_user(username='comprehensive-dates-owner')
    project = Project.objects.create(name='Comprehensive dates', owner=owner)
    profile = QualityTestProfile.objects.create(source_type='API', project_type='PROJECT', project_id=str(project.pk), test_key='owned')
    QualityQuarantine.objects.create(profile=profile, owner=owner, created_by=owner, reason='Synthetic', starts_at=timezone.now())
    client = APIClient()
    client.force_authenticate(owner)
    return client


@pytest.mark.parametrize('field,value', [
    ('created_before', 'not-a-date'),
    ('created_before', '2026-02-30'),
    ('created_after', '2026-12-20T25:00:00'),
    ('created_after', '2026-13-01'),
    ('created_before', '9999-12-31'),
])
@pytest.mark.parametrize('endpoint', ['quarantines', 'profiles', 'runs', 'summary', 'trend'])
def test_malformed_quality_dates_are_client_errors_not_server_errors(client, endpoint, field, value):
    response = client.get(f'/api/quality-intelligence/{endpoint}/', {field: value})
    assert response.status_code == 400, response.data
    assert field in response.data


def test_quality_same_day_and_explicit_datetime_filters_keep_their_contract(client):
    today = timezone.localdate()
    day_params = {'created_after': today.isoformat(), 'created_before': today.isoformat()}
    response = client.get('/api/quality-intelligence/quarantines/', day_params)
    assert response.status_code == 200, response.data
    assert response.data['count'] == 1
    midnight = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()), timezone.get_current_timezone())
    response = client.get('/api/quality-intelligence/quarantines/', {'created_before': midnight.isoformat()})
    assert response.status_code == 200, response.data
    assert response.data['count'] == 0, 'an explicit timestamp remains an exact upper bound'
