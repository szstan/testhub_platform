import pytest
from django.urls import include, path
from rest_framework.test import APIClient

from apps.llm_judge.models import KnowledgeBase, KBCompany, KBReportPeriod, KBMetric, KBMetricValue
from apps.users.models import User

urlpatterns = [path('api/llm-judge/', include('apps.llm_judge.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def context(settings):
    settings.ROOT_URLCONF = __name__
    admin = User.objects.create_user(username='comprehensive-kb-editor', is_staff=True)
    references = []
    for label in ['Alpha', 'Beta']:
        kb = KnowledgeBase.objects.create(name='Comprehensive ' + label, updated_by=admin)
        company = KBCompany.objects.create(kb=kb, name=label + ' company')
        period = KBReportPeriod.objects.create(kb=kb, name=label + ' period')
        metric = KBMetric.objects.create(kb=kb, name=label + ' metric')
        references.append({'kb': kb, 'company': company, 'period': period, 'metric': metric})
    client = APIClient()
    client.force_authenticate(admin)
    return client, references


def payload(references):
    return {field: references[field].pk for field in ['company', 'period', 'metric']}


@pytest.mark.parametrize('foreign', ['company', 'period', 'metric'])
def test_create_metric_value_rejects_cross_kb_foreign_keys(context, foreign):
    client, (alpha, beta) = context
    data = {**payload(alpha), foreign: beta[foreign].pk, 'value': 123}
    response = client.post('/api/llm-judge/kb/values/', data, format='json')
    assert response.status_code == 400, response.data
    assert not KBMetricValue.objects.exists()


@pytest.mark.parametrize('foreign', ['company', 'period', 'metric'])
def test_partial_metric_value_update_validates_retained_foreign_keys(context, foreign):
    client, (alpha, beta) = context
    value = KBMetricValue.objects.create(company=alpha['company'], period=alpha['period'], metric=alpha['metric'], value=10)
    response = client.patch(f'/api/llm-judge/kb/values/{value.pk}/', {foreign: beta[foreign].pk, 'value': 999}, format='json')
    assert response.status_code == 400, response.data
    value.refresh_from_db()
    assert value.value == 10
    assert {value.company.kb_id, value.period.kb_id, value.metric.kb_id} == {alpha['kb'].pk}


def test_same_kb_create_and_atomic_relation_transfer_are_allowed(context):
    client, (alpha, beta) = context
    response = client.post('/api/llm-judge/kb/values/', {**payload(alpha), 'value': 10}, format='json')
    assert response.status_code == 201, response.data
    value_id = response.data['id']
    updated = client.patch(f'/api/llm-judge/kb/values/{value_id}/', {'value': 12}, format='json')
    assert updated.status_code == 200, updated.data
    moved = client.patch(f'/api/llm-judge/kb/values/{value_id}/', {**payload(beta), 'value': 14}, format='json')
    assert moved.status_code == 200, moved.data
    saved = KBMetricValue.objects.get(pk=value_id)
    assert saved.value == 14
    assert {saved.company.kb_id, saved.period.kb_id, saved.metric.kb_id} == {beta['kb'].pk}
