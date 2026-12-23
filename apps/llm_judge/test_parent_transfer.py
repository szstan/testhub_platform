import pytest
from rest_framework.exceptions import ValidationError

from apps.llm_judge.kb_service import import_parsed_kb
from apps.llm_judge.models import KBMetricValue
from apps.llm_judge.serializers import KBMetricValueSerializer
from apps.llm_judge.test_comprehensive_kb_value_scope import context, payload

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize('kind,endpoint', [('company', 'companies'), ('period', 'periods'), ('metric', 'metrics')])
def test_only_referenced_parents_are_blocked_from_moving(context, kind, endpoint):
    client, (a, b) = context
    value = KBMetricValue.objects.create(company=a['company'], period=a['period'], metric=a['metric'], value=2)
    url = f"/api/llm-judge/kb/{endpoint}/{a[kind].pk}/"
    rejected = client.patch(url, {'kb': b['kb'].pk, 'name': 'must roll back'}, format='json')
    assert rejected.status_code == 400 and 'kb' in rejected.data
    value.refresh_from_db()
    assert value.company.kb_id == value.metric.kb_id == value.period.kb_id == a['kb'].pk
    assert getattr(value, kind).name == a[kind].name
    renamed = client.patch(url, {'kb': a['kb'].pk, 'name': 'new name'}, format='json')
    assert renamed.status_code == 200
    if kind == 'company':
        assert renamed.data['metric_count'] == 1
    value.delete()
    moved = client.patch(url, {'kb': b['kb'].pk}, format='json')
    assert moved.status_code == 200 and moved.data['kb'] == b['kb'].pk


def test_value_save_rechecks_parents_changed_after_validation(context):
    client, (a, b) = context
    serializer = KBMetricValueSerializer(data={**payload(a), 'value': 2})
    serializer.is_valid(raise_exception=True)
    assert client.patch(f"/api/llm-judge/kb/metrics/{a['metric'].pk}/", {'kb': b['kb'].pk}, format='json').status_code == 200
    with pytest.raises(ValidationError):
        serializer.save()
    assert not KBMetricValue.objects.exists()


def test_stale_partial_edit_cannot_undo_coherent_value_transfer(context):
    client, (a, b) = context
    value = KBMetricValue.objects.create(company=a['company'], period=a['period'], metric=a['metric'], value=2)
    stale = KBMetricValueSerializer(value, data={'value': 99}, partial=True)
    stale.is_valid(raise_exception=True)
    response = client.patch(f'/api/llm-judge/kb/values/{value.pk}/', payload(b), format='json')
    assert response.status_code == 200
    with pytest.raises(ValidationError):
        stale.save()
    value.refresh_from_db()
    assert value.value == 2 and value.company_id == b['company'].pk


def test_import_still_updates_values_using_locked_references(context, settings, tmp_path):
    settings.JUDGE_KB_DIR = tmp_path
    _, (a, _) = context
    row = {key: a[key].name for key in ('company', 'period', 'metric')}
    for number, operation in [(3, 'value_created'), (7, 'value_updated')]:
        result = import_parsed_kb(a['kb'], {'values': [{**row, 'value': number}]})
        assert result['errors'] == [] and result[operation] == 1
        assert KBMetricValue.objects.get().value == number
        assert (tmp_path / 'financial_kb.json').is_file()
