import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event
from unittest.mock import patch

import pytest
from django.db import close_old_connections, connection
from django.db.migrations.loader import MigrationLoader
from django.test import override_settings
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.llm_judge.judge_engine import gt_provider
from apps.llm_judge.kb_service import export_kb_to_json
from apps.llm_judge.models import (
    JudgeBatch,
    JudgeBatchCaseResult,
    JudgeRecord,
    KBCompany,
    KBMetric,
    KBMetricValue,
    KBReportPeriod,
    KnowledgeBase,
    Rubric,
)
from apps.llm_judge.tasks import score_batch_task
from apps.llm_judge.test_batch_regressions import _record_fields, _run_batch, _valid_batch_score
from apps.users.models import User


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _run_batch_in_thread(batch_id, task_id):
    close_old_connections()
    try:
        return _run_batch(batch_id, task_id)
    finally:
        close_old_connections()


@pytest.mark.django_db
@pytest.mark.parametrize(('is_staff', 'is_default'), [(False, True), (True, False)])
def test_single_score_uses_authenticated_user_without_anonymous_symbol(is_staff, is_default):
    user = User.objects.create_user(
        username=f'single-score-{is_staff}-{is_default}', is_staff=is_staff,
    )
    rubric = Rubric.objects.create(
        name=f'Single score rubric {is_staff}-{is_default}', is_default=is_default,
    )
    expected = {'final_score': 91.0}

    with patch('apps.llm_judge.service.JudgeService') as judge_service:
        judge_service.return_value.score_single.return_value = expected
        response = _client(user).post('/api/llm-judge/judge/single/', {
            'question': 'question', 'answer': 'answer', 'rubric': rubric.pk,
        }, format='json')

    assert response.status_code == 200, response.data
    assert response.data == expected
    judge_service.return_value.score_single.assert_called_once()
    assert judge_service.return_value.score_single.call_args.kwargs['created_by'] == user


@pytest.mark.django_db(transaction=True)
def test_cancelling_paused_batch_releases_quota_and_keeps_cancelled_history():
    user = User.objects.create_user(username='cancel-quota-owner')
    rubric = Rubric.objects.create(name='Cancel quota rubric', is_default=True)
    batches = [
        JudgeBatch.objects.create(
            rubric=rubric, cases_data=[{'question': 'q', 'answer': 'a'}], total=1,
            status='paused', is_paused=True, celery_task_id=f'paused-{index}',
            worker_attempt_token=f'token-{index}', created_by=user,
        )
        for index in range(2)
    ]
    client = _client(user)

    def revoke_after_commit(**_kwargs):
        assert not connection.in_atomic_block

    with patch.object(score_batch_task, 'AsyncResult') as async_result:
        async_result.return_value.revoke.side_effect = revoke_after_commit
        cancelled = client.post(f'/api/llm-judge/batches/{batches[0].pk}/cancel/', format='json')
    async_result.assert_called_once_with('paused-0')
    async_result.return_value.revoke.assert_called_once_with(terminate=False)
    assert cancelled.status_code == 200, cancelled.data
    assert cancelled.data['status'] == 'cancelled'
    assert cancelled.data['is_paused'] is False
    batches[0].refresh_from_db()
    assert batches[0].worker_attempt_token == ''
    assert batches[0].celery_task_id == ''
    assert batches[0].worker_lease_expires_at is None
    assert batches[0].completed_at is not None

    with patch('apps.llm_judge.views._dispatch_batch_after_commit') as dispatch:
        admitted = client.post('/api/llm-judge/batches/', {
            'cases': [{'question': 'new question', 'answer': 'new answer'}],
        }, format='json')
    assert admitted.status_code == 201, admitted.data
    assert admitted.data['status'] == 'running'
    assert JudgeBatch.objects.filter(
        created_by=user, status__in=('pending', 'running', 'paused'),
    ).count() == 2
    assert JudgeBatch.objects.get(pk=batches[0].pk).status == 'cancelled'
    dispatch.assert_called_once()


@pytest.mark.django_db(transaction=True)
def test_cancellation_fences_an_inflight_worker_and_rejects_stale_delivery():
    user = User.objects.create_user(username='cancel-fence-owner')
    rubric = Rubric.objects.create(name='Cancel fence rubric', is_default=True)
    batch = JudgeBatch.objects.create(
        rubric=rubric,
        cases_data=[{'question': 'in-flight question', 'answer': 'answer'}],
        total=1,
        status='running',
        celery_task_id='cancel-inflight-worker',
        created_by=user,
    )
    client = _client(user)
    scoring_started = Event()
    release_score = Event()

    class JudgeService:
        def __init__(self, rubric_id=None):
            self.rubric_id = rubric_id

        def score_single(self, case, batch, created_by, request_id, checkpoint_callback):
            scoring_started.set()
            if not release_score.wait(timeout=10):
                raise TimeoutError('test did not release the in-flight score')
            fields = _record_fields(case, batch, request_id)
            checkpoint_callback(fields, _valid_batch_score(fields, {}))

        def summarize_batch(self, _results):
            return {
                'mean_score': 90.0, 'std_dev': 0.0, 'safety_pass_rate': 1.0,
                'critical_success_rate': 1.0, 'gate_zone': 'green', 'blocked': False,
            }

    with patch('apps.llm_judge.service.JudgeService', JudgeService):
        with ThreadPoolExecutor(max_workers=1) as pool:
            worker = pool.submit(_run_batch_in_thread, batch.pk, 'cancel-inflight-worker')
            try:
                assert scoring_started.wait(timeout=5)
                batch.refresh_from_db()
                assert batch.worker_attempt_token

                with patch.object(score_batch_task, 'AsyncResult'):
                    cancelled = client.post(
                        f'/api/llm-judge/batches/{batch.pk}/cancel/', format='json',
                    )
                assert cancelled.status_code == 200
                assert cancelled.data['status'] == 'cancelled'

                stale_delivery = _run_batch(batch.pk, 'cancel-inflight-worker')
                assert stale_delivery['status'] == 'cancelled'
                release_score.set()
                worker_result = worker.result(timeout=10)
            finally:
                release_score.set()

    batch.refresh_from_db()
    assert worker_result['status'] == 'superseded'
    assert batch.status == 'cancelled'
    assert batch.worker_attempt_token == ''
    assert batch.scored == 0
    assert not JudgeBatchCaseResult.objects.filter(batch=batch).exists()
    assert not JudgeRecord.objects.filter(batch=batch).exists()


@pytest.mark.django_db
def test_kb_export_invalidates_same_process_cache_used_by_auto_match(tmp_path, monkeypatch):
    monkeypatch.setattr(gt_provider, '_kb_cache', None)
    monkeypatch.setattr(gt_provider, '_kb_cache_key', None)
    kb_dir = tmp_path / 'judge-kb'
    kb_dir.mkdir()
    user = User.objects.create_user(username='kb-cache-owner')
    kb = KnowledgeBase.objects.create(
        name='LR AI cache KB', domain='finance', is_default=True, updated_by=user,
    )
    company = KBCompany.objects.create(kb=kb, name='Acme', aliases=[])
    period = KBReportPeriod.objects.create(kb=kb, name='2024', aliases=['FY24'])
    metric = KBMetric.objects.create(
        kb=kb, name='Revenue', aliases=['sales'], default_unit='m',
    )
    value = KBMetricValue.objects.create(
        company=company, period=period, metric=metric, value=1.0, unit='m',
        updated_by=user,
    )
    target = kb_dir / 'financial_kb.json'
    target.write_text(json.dumps({
        'companies': {'Acme': {'aliases': [], '2024': {'Revenue': {'value': 1, 'unit': 'm'}}}},
        'report_periods': {'2024': ['FY24']},
        'metrics_aliases': {'Revenue': ['sales']},
    }), encoding='utf-8')

    with override_settings(JUDGE_KB_DIR=str(kb_dir)):
        first = gt_provider.auto_match('Acme FY24 Revenue')
        assert first.values[0]['value'] == 1
        value.value = 2.0
        value.save(update_fields=['value'])
        exported = export_kb_to_json(kb.pk)
        second = gt_provider.auto_match('Acme FY24 Revenue')

    assert exported == target
    assert second.values[0]['value'] == 2.0
    assert gt_provider._kb_cache['companies']['Acme']['2024']['Revenue']['value'] == 2.0


@pytest.mark.django_db
def test_history_export_applies_filters_owner_scope_and_excel_string_safety(monkeypatch):
    owner = User.objects.create_user(username='export-history-owner')
    other = User.objects.create_user(username='export-history-other')
    rubric = Rubric.objects.create(name='Export history rubric', is_default=True)
    JudgeRecord.objects.create(
        request_id='export-owned', rubric=rubric, question='owned keyword', answer='answer',
        created_by=owner, overall_label='excellent', final_score=90,
    )
    JudgeRecord.objects.create(
        request_id='export-formula', rubric=rubric, question='=2+2', answer='formula',
        created_by=owner, overall_label='excellent', final_score=80,
    )
    JudgeRecord.objects.create(
        request_id='export-owned-second', rubric=rubric,
        question='owned keyword second', answer='answer', created_by=owner,
        overall_label='excellent', final_score=85,
    )
    JudgeRecord.objects.create(
        request_id='export-foreign', rubric=rubric, question='owned keyword foreign', answer='answer',
        created_by=other, overall_label='excellent', final_score=100,
    )

    response = _client(owner).get('/api/llm-judge/records/export/', {
        'search': 'owned keyword', 'overall_label': 'excellent',
    })
    assert response.status_code == 200
    assert response['Content-Type'].startswith(
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    workbook = load_workbook(BytesIO(response.content), read_only=True, data_only=False)
    rows = list(workbook.active.values)
    workbook.close()
    assert len(rows) == 3
    assert {row[1] for row in rows[1:]} == {'export-owned', 'export-owned-second'}
    assert all(row[1] != 'export-foreign' for row in rows[1:])

    formula_export = _client(owner).get('/api/llm-judge/records/export/', {'search': 'export-formula'})
    formula_book = load_workbook(BytesIO(formula_export.content), read_only=True, data_only=False)
    formula_row = list(formula_book.active.values)[1]
    formula_cell = formula_book.active['C2']
    assert formula_row[2] == '=2+2'
    assert formula_cell.data_type == 's'
    formula_book.close()

    monkeypatch.setattr('apps.llm_judge.views.MAX_JUDGE_EXPORT_ROWS', 1)
    bounded = _client(owner).get('/api/llm-judge/records/export/')
    assert bounded.status_code == 400
    assert '最多支持 1 条' in bounded.data['error']


@pytest.mark.django_db
def test_batch_export_uses_batch_owner_scope():
    owner = User.objects.create_user(username='export-batch-owner')
    other = User.objects.create_user(username='export-batch-other')
    rubric = Rubric.objects.create(name='Export batch rubric', is_default=True)
    own_batch = JudgeBatch.objects.create(
        cases_data=[], total=1, status='completed', created_by=owner,
    )
    foreign_batch = JudgeBatch.objects.create(
        cases_data=[], total=1, status='completed', created_by=other,
    )
    JudgeRecord.objects.create(
        request_id='batch-owned-record', rubric=rubric, batch=own_batch,
        question='owned batch result', answer='answer', created_by=owner,
    )
    JudgeRecord.objects.create(
        request_id='batch-foreign-record', rubric=rubric, batch=foreign_batch,
        question='foreign batch result', answer='answer', created_by=other,
    )

    response = _client(owner).get(
        f'/api/llm-judge/batches/{own_batch.pk}/export-results/',
    )
    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.content), read_only=True)
    rows = list(workbook.active.values)
    workbook.close()
    assert len(rows) == 2
    assert rows[1][1] == 'batch-owned-record'
    hidden = _client(owner).get(
        f'/api/llm-judge/batches/{foreign_batch.pk}/export-results/',
    )
    assert hidden.status_code == 404


@override_settings(MIGRATION_MODULES={})
def test_ai_migrations_follow_the_current_app_graph():
    loader = MigrationLoader(None, ignore_no_migrations=True)
    assistant_node = ('assistant', '0003_chatmessage_delivery_error_and_more')
    judge_node = ('llm_judge', '0005_alter_judgebatch_status')
    assert assistant_node in loader.graph.nodes
    assert judge_node in loader.graph.nodes
    assert loader.disk_migrations[assistant_node].dependencies == [('assistant', '0002_initial')]
    assert loader.disk_migrations[judge_node].dependencies == [
        ('llm_judge', '0004_judgebatch_worker_heartbeat_at_and_more'),
    ]
    assistant_latest = ('assistant', '0005_assistantsession_unique_key')
    assert loader.graph.leaf_nodes('assistant') == [assistant_latest]
    assert loader.disk_migrations[('assistant', '0004_assistantsession_delivery_claim')].dependencies == [assistant_node]
    assert loader.disk_migrations[assistant_latest].dependencies == [
        ('assistant', '0004_assistantsession_delivery_claim'),
    ]
    assert assistant_node in loader.graph.forwards_plan(assistant_latest)
    assert loader.graph.leaf_nodes('llm_judge') == [judge_node]
