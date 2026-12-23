"""Two real connections; run in the dedicated CI MySQL job, not the portable PR suite."""
import threading

import pytest
from django.db import close_old_connections, connection, transaction

from apps.executions.models import ExecutionDataset, ExecutionFixture, ExecutionJob
from apps.executions.tests.test_dataset_lifecycle import client_for, isolated_urls, job_payload, lifecycle_users
from apps.users.models import User


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(not connection.features.has_select_for_update, reason='backend has no row-level SELECT FOR UPDATE')
@pytest.mark.parametrize('kind', ['jobs', 'fixtures'])
def test_registration_waits_for_real_dataset_row_lock(lifecycle_users, kind):
    owner, _viewer, _outsider, project, other_project = lifecycle_users
    dataset = ExecutionDataset.objects.create(project=project, name=f'locked {kind}', created_by=owner)
    lock_query_seen = threading.Event()
    request_finished = threading.Event()
    results = []
    errors = []

    def submit_registration():
        close_old_connections()
        try:
            def observe_lock_query(execute, sql, params, many, context):
                normalized = sql.upper()
                if 'EXECUTION_DATASETS' in normalized and 'FOR UPDATE' in normalized:
                    lock_query_seen.set()
                return execute(sql, params, many, context)

            with connection.execute_wrapper(observe_lock_query):
                worker = client_for(User.objects.get(pk=owner.pk))
                if kind == 'jobs':
                    response = worker.post(
                        '/api/executions/jobs/', job_payload(project, dataset), format='json',
                        HTTP_IDEMPOTENCY_KEY=f'real-lock-{kind}',
                    )
                else:
                    response = worker.post('/api/executions/fixtures/', {
                        'project': project.pk,
                        'dataset': dataset.pk,
                        'run_id': f'real-lock-{kind}',
                        'references': {'users': ['safe-id']},
                    }, format='json')
                results.append(response.status_code)
        except Exception as exc:  # surfaced in the main test thread
            errors.append(type(exc).__name__)
        finally:
            close_old_connections()
            request_finished.set()

    thread = threading.Thread(target=submit_registration, daemon=True)
    with transaction.atomic():
        locked = ExecutionDataset.objects.select_for_update().get(pk=dataset.pk)
        thread.start()
        reached_lock_query = lock_query_seen.wait(timeout=5)
        finished_while_locked = request_finished.wait(timeout=0.25)
        locked.project = other_project
        locked.save(update_fields=['project', 'updated_at'])
    thread.join(timeout=10)

    assert reached_lock_query
    assert not finished_while_locked
    assert not thread.is_alive()
    assert errors == []
    assert results == [403]
    assert not ExecutionJob.objects.filter(idempotency_key=f'real-lock-{kind}').exists()
    assert not ExecutionFixture.objects.filter(run_id=f'real-lock-{kind}').exists()
