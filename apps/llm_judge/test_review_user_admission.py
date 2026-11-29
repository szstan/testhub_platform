from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.db import connection
from django.db.models.query import QuerySet
from rest_framework.test import APIClient

from apps.llm_judge.models import JudgeBatch
from apps.users.models import User


def _post_batch(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client.post(
        '/api/llm-judge/batches/',
        {'cases': [{'question': 'q', 'answer': 'a'}]},
        format='json',
    )



@pytest.mark.django_db(transaction=True)
def test_batch_admission_locks_and_counts_only_the_current_actor_even_for_staff():
    staff = User.objects.create_user(username='review-judge-staff', password='pass', is_staff=True)
    other = User.objects.create_user(username='review-judge-other', password='pass')
    for index in range(2):
        JudgeBatch.objects.create(
            cases_data=[], total=1, status='running', created_by=other,
            celery_task_id=f'other-{index}',
        )
    JudgeBatch.objects.create(
        cases_data=[], total=1, status='running', created_by=staff,
        celery_task_id='staff-existing',
    )

    lock_flags = []
    original = QuerySet.select_for_update

    def track_user_lock(queryset, *args, **kwargs):
        locked = original(queryset, *args, **kwargs)
        if queryset.model is User:
            lock_flags.append(locked.query.select_for_update)
        return locked

    with patch.object(QuerySet, 'select_for_update', track_user_lock), patch(
        'apps.llm_judge.views._dispatch_batch_after_commit',
    ) as dispatch:
        admitted = _post_batch(staff)
        rejected = _post_batch(staff)

    assert admitted.status_code == 201
    assert rejected.status_code == 429
    assert JudgeBatch.objects.filter(created_by=staff, status__in=('pending', 'running', 'paused')).count() == 2
    assert JudgeBatch.objects.filter(created_by=other).count() == 2
    assert lock_flags == [True, True]
    dispatch.assert_called_once()


@pytest.mark.django_db(transaction=True)
def test_batch_celery_publish_runs_after_commit_with_persisted_reservation():
    user = User.objects.create_user(username='review-judge-publish', password='pass')
    observed = []

    def publish(args, **kwargs):
        batch_id = args[0]
        assert not connection.in_atomic_block
        assert JudgeBatch.objects.filter(
            pk=batch_id, celery_task_id=kwargs['task_id'],
        ).exists()
        observed.append(batch_id)
        return SimpleNamespace(id=kwargs['task_id'])

    with (
        patch('apps.llm_judge.views._judge_batch_broker_reachable', return_value=True),
        patch('apps.llm_judge.tasks.score_batch_task.apply_async', side_effect=publish),
        patch('apps.llm_judge.tasks._mark_dispatch_acknowledged') as acknowledge,
    ):
        response = _post_batch(user)

    assert response.status_code == 201
    assert observed == [response.data['id']]
    acknowledge.assert_called_once()


@pytest.mark.django_db(transaction=True)
def test_batch_publish_failure_starts_fallback_only_after_commit():
    user = User.objects.create_user(username='review-judge-fallback', password='pass')
    started = []

    class DeferredThread:
        def __init__(self, target, **_kwargs):
            self.target = target

        def start(self):
            batch = JudgeBatch.objects.latest('pk')
            started.append((connection.in_atomic_block, batch.celery_task_id))

    with (
        patch('apps.llm_judge.views._judge_batch_broker_reachable', return_value=True),
        patch('apps.llm_judge.tasks.score_batch_task.apply_async', side_effect=RuntimeError('broker publish failed')),
        patch('threading.Thread', DeferredThread),
    ):
        response = _post_batch(user)

    batch = JudgeBatch.objects.get(pk=response.data['id'])
    assert response.status_code == 201
    assert started == [(False, batch.celery_task_id)]
    assert batch.error_message.startswith('Celery 投递失败')


@pytest.mark.django_db(transaction=True)
def test_unreachable_probe_uses_fallback_without_network_or_publish():
    user = User.objects.create_user(username='review-judge-unreachable', password='pass')
    started = []

    class DeferredThread:
        def __init__(self, target, **_kwargs):
            self.target = target

        def start(self):
            batch = JudgeBatch.objects.latest('pk')
            started.append((connection.in_atomic_block, batch.celery_task_id))

    with (
        patch('apps.llm_judge.views._judge_batch_broker_reachable', return_value=False) as probe,
        patch('apps.llm_judge.tasks.score_batch_task.apply_async') as publish,
        patch('threading.Thread', DeferredThread),
    ):
        response = _post_batch(user)

    batch = JudgeBatch.objects.get(pk=response.data['id'])
    assert response.status_code == 201, response.data
    assert probe.call_count == 1
    publish.assert_not_called()
    assert started == [(False, batch.celery_task_id)]
    assert batch.error_message == 'Celery broker 不可达，已切换后台执行'
