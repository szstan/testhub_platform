import json
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.urls import include, path
from rest_framework.test import APIClient

from apps.executions.failure_intelligence import analyze_job_failures, classify_failure
from apps.executions.models import (
    ExecutionAISuggestion,
    ExecutionAISuggestionAudit,
    ExecutionFailureReview,
    ExecutionFailureReviewAudit,
    ExecutionStepResult,
)
from apps.executions.result_import import import_results
from apps.projects.models import Project
from apps.requirement_analysis.models import AIModelConfig
from apps.testcases.models import TestCase
from apps.users.models import User


urlpatterns = [path('api/executions/', include('apps.executions.urls'))]


def test_failure_classification_is_deterministic():
    assert classify_failure('request timed out') == ('TIMEOUT', 'timeout')
    assert classify_failure('connection refused by upstream') == ('ENVIRONMENT', 'transport')
    assert classify_failure('AssertionError expected 200 actual 500') == ('PRODUCT', 'assertion')


def _failure_job(user, *, run_id='failure-review-run', message='AssertionError expected 200 actual 500'):
    project = Project.objects.create(name=f'Failure Project {run_id}', owner=user)
    imported = import_results(
        project=project,
        payload=(
            '<testsuite><testcase name="one"><properties><property name="external_ref" value="case.one"/></properties>'
            f'<failure message="{message}"/></testcase>'
            '<testcase name="two"><properties><property name="external_ref" value="case.two"/></properties>'
            f'<failure message="{message}"/></testcase></testsuite>'
        ).encode(),
        result_format='junit',
        external_run_id=run_id,
        requested_by=user,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return project, imported.job, client


def _suggestion_model(user):
    return AIModelConfig.objects.create(
        name='Offline failure reviewer',
        model_type='other',
        role='reviewer',
        api_key='offline-mock-key',
        base_url='https://example.invalid/v1',
        model_name='offline-mock',
        is_active=True,
        created_by=user,
    )


@pytest.mark.django_db
@override_settings(ROOT_URLCONF=__name__, EXECUTION_AI_SUGGESTIONS_ENABLED=False, QUALITY_AI_ENABLED=False)
def test_ai_disabled_keeps_rule_classification_without_fabricating_suggestion():
    user = User.objects.create_user(username='failure-disabled-owner', password='pass')
    _project, job, client = _failure_job(user, run_id='failure-disabled')
    analysis = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    assert analysis.status_code == 200
    assert analysis.data['clusters'][0]['category'] == 'PRODUCT'
    assert analysis.data['ai_available'] is False
    assert analysis.data['ai_suggestion_count'] == 0
    assert 'sample_message' not in analysis.data['clusters'][0]

    denied = client.post(
        f'/api/executions/jobs/{job.pk}/failure-suggestions/',
        {'signature': analysis.data['clusters'][0]['signature']},
        format='json',
    )
    assert denied.status_code == 409
    assert denied.data['reason'] == 'disabled'
    assert ExecutionAISuggestion.objects.filter(job=job, kind='failure_classification').count() == 0


@pytest.mark.django_db
@override_settings(ROOT_URLCONF=__name__, EXECUTION_AI_SUGGESTIONS_ENABLED=True, QUALITY_AI_ENABLED=True)
def test_no_reviewer_model_keeps_rule_path_without_model_result():
    user = User.objects.create_user(username='failure-no-model-owner', password='pass')
    _project, job, client = _failure_job(user, run_id='failure-no-model')
    analysis = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    assert analysis.status_code == 200
    assert analysis.data['ai_available'] is False
    assert analysis.data['ai_unavailable_reason'] == 'no_model'
    assert analysis.data['clusters'][0]['category'] == 'PRODUCT'
    denied = client.post(
        f'/api/executions/jobs/{job.pk}/failure-suggestions/',
        {'signature': analysis.data['clusters'][0]['signature']},
        format='json',
    )
    assert denied.status_code == 409
    assert denied.data['reason'] == 'no_model'
    assert ExecutionAISuggestion.objects.filter(job=job).count() == 0


@pytest.mark.django_db
@override_settings(ROOT_URLCONF=__name__, EXECUTION_AI_SUGGESTIONS_ENABLED=True, QUALITY_AI_ENABLED=True)
def test_failure_ai_suggestion_is_server_generated_redacted_and_human_correctable():
    user = User.objects.create_user(username='failure-ai-owner', password='pass')
    _project, job, client = _failure_job(
        user,
        run_id='failure-ai',
        message='AssertionError expected 200 actual 500 password=secret-token',
    )
    _suggestion_model(user)
    analysis = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    assert analysis.status_code == 200
    signature = analysis.data['clusters'][0]['signature']
    provider_response = {
        'choices': [{'message': {'content': json.dumps({
            'category': 'PRODUCT', 'confidence': 0.91, 'rationale': 'The assertion result differs from expected.'
        })}}],
        'usage': {'prompt_tokens': 34, 'completion_tokens': 12},
    }
    with patch('apps.executions.failure_intelligence.call_failure_classifier_provider', return_value=provider_response) as provider:
        response = client.post(
            f'/api/executions/jobs/{job.pk}/failure-suggestions/', {'signature': signature}, format='json',
        )
        replay = client.post(
            f'/api/executions/jobs/{job.pk}/failure-suggestions/', {'signature': signature}, format='json',
        )
    assert response.status_code == 200
    assert replay.status_code == 200
    assert replay.data['id'] == response.data['id']
    assert response.data['kind'] == 'failure_classification'
    assert response.data['output_redacted']['category'] == 'PRODUCT'
    assert response.data['input_redacted'] == {}
    assert provider.call_count == 1
    prompt = json.dumps(provider.call_args.args[1], ensure_ascii=False)
    assert 'secret-token' not in prompt
    assert '[REDACTED]' in prompt
    suggestion = ExecutionAISuggestion.objects.get(job=job, kind='failure_classification')
    assert suggestion.model_name == 'offline-mock'

    forged = client.post('/api/executions/ai-suggestions/', {
        'project': job.project_id,
        'job': job.pk,
        'kind': 'failure_classification',
        'output': {'category': 'PRODUCT'},
        'model_name': 'client-claimed-model',
    }, format='json')
    assert forged.status_code == 405
    assert ExecutionAISuggestion.objects.filter(job=job, kind='failure_classification').count() == 1
    advisory = client.post('/api/executions/ai-suggestions/', {
        'project': job.project_id, 'job': job.pk, 'kind': 'retry_policy',
        'output': {'recommendation': 'review'},
    }, format='json')
    assert advisory.status_code == 201
    assert advisory.data['kind'] == 'retry_policy'

    correction = client.post(
        f'/api/executions/jobs/{job.pk}/failure-review/',
        {'signature': signature, 'category': 'TEST', 'note': 'Human correction.'},
        format='json',
    )
    assert correction.status_code == 201
    assert ExecutionFailureReview.objects.filter(job=job, signature=signature, category='TEST').count() == 2
    assert ExecutionFailureReviewAudit.objects.filter(review__job=job, action='created').count() == 2
    suggestion.refresh_from_db()
    assert suggestion.status == 'rejected'
    audit = ExecutionAISuggestionAudit.objects.get(suggestion=suggestion, action='human_corrected')
    assert audit.metadata == {
        'signature': signature,
        'suggested_category': 'PRODUCT',
        'human_category': 'TEST',
    }

    metrics = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    assert metrics.data['review_coverage'] == 1
    assert metrics.data['cluster_review_coverage'] == 1
    assert metrics.data['ai_coverage'] == 1
    assert metrics.data['ai_agreement_rate'] == 0

    confirmed = client.post(
        f'/api/executions/jobs/{job.pk}/failure-review/',
        {'signature': signature, 'category': 'PRODUCT', 'note': 'Rechecked evidence.'},
        format='json',
    )
    assert confirmed.status_code == 200
    assert ExecutionFailureReviewAudit.objects.filter(review__job=job, action='updated').count() == 2
    metrics = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    assert metrics.data['ai_agreement_rate'] == 1
    assert metrics.data['ai_agreement_count'] == 1
    review = ExecutionFailureReview.objects.filter(job=job).order_by('pk').first()
    audit_rows = client.get('/api/executions/failure-review-audits/', {'review': review.pk})
    assert audit_rows.status_code == 200
    assert audit_rows.data['count'] == 2


@pytest.mark.django_db
@override_settings(ROOT_URLCONF=__name__)
def test_failure_review_rejects_foreign_signature_and_case_key():
    user = User.objects.create_user(username='failure-scope-owner', password='pass')
    _project, job, client = _failure_job(user, run_id='failure-scope')
    analysis = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    signature = analysis.data['clusters'][0]['signature']
    foreign_signature = client.post(
        f'/api/executions/jobs/{job.pk}/failure-review/',
        {'signature': 'not-a-job-signature', 'category': 'TEST'}, format='json',
    )
    foreign_case = client.post(
        f'/api/executions/jobs/{job.pk}/failure-review/',
        {'signature': signature, 'case_key': 'another-job.case', 'category': 'TEST'}, format='json',
    )
    foreign_cases = client.get(
        f'/api/executions/jobs/{job.pk}/failure-cases/', {'signature': 'not-a-job-signature'},
    )
    missing_signature = client.get(f'/api/executions/jobs/{job.pk}/failure-cases/')
    assert foreign_signature.status_code == 404
    assert foreign_case.status_code == 400
    assert foreign_cases.status_code == 404
    assert missing_signature.status_code == 400
    for invalid in (None, '', '  ', False, 0, []):
        response = client.post(
            f'/api/executions/jobs/{job.pk}/failure-review/',
            {'signature': signature, 'case_key': invalid, 'category': 'TEST'}, format='json',
        )
        assert response.status_code == 400
    assert ExecutionFailureReview.objects.filter(job=job).count() == 0


@pytest.mark.django_db
@override_settings(
    ROOT_URLCONF=__name__,
    EXECUTION_AI_SUGGESTIONS_ENABLED=False,
    QUALITY_AI_ENABLED=False,
    QUALITY_INTELLIGENCE_ENABLED=False,
)
def test_large_failure_cluster_allows_single_review_and_pages_case_keys():
    user = User.objects.create_user(username='failure-large-cluster-owner', password='pass')
    _project, job, client = _failure_job(user, run_id='failure-large-cluster')
    first = job.final_attempt.step_results.first()
    ExecutionStepResult.objects.bulk_create([
        ExecutionStepResult(
            attempt=job.final_attempt,
            case_key=f'unique.{index}',
            step_key='check',
            error_message=first.error_message,
            status='failed',
            error_type=first.error_type,
        )
        for index in range(4999)
    ], batch_size=250)

    analysis = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    assert analysis.status_code == 200
    cluster = analysis.data['clusters'][0]
    assert cluster['case_count'] == 5001
    signature = cluster['signature']
    first_page = client.get(f'/api/executions/jobs/{job.pk}/failure-cases/', {
        'signature': signature, 'page': 1, 'page_size': 2000,
    })
    last_page = client.get(f'/api/executions/jobs/{job.pk}/failure-cases/', {
        'signature': signature, 'page': 3, 'page_size': 2000,
    })
    assert first_page.status_code == last_page.status_code == 200
    assert first_page.data == {
        'count': 5001,
        'results': sorted(first_page.data['results']),
    }
    assert len(first_page.data['results']) == 2000
    assert len(last_page.data['results']) == 1001
    assert all(isinstance(case_key, str) for case_key in first_page.data['results'])

    batch = client.post(
        f'/api/executions/jobs/{job.pk}/failure-review/',
        {'signature': signature, 'category': 'TEST'}, format='json',
    )
    single = client.post(
        f'/api/executions/jobs/{job.pk}/failure-review/',
        {'signature': signature, 'case_key': 'case.one', 'category': 'TEST'}, format='json',
    )
    assert batch.status_code == 400
    assert single.status_code == 201
    assert single.data['saved_case_count'] == 1
    assert single.data['cluster_case_count'] == 5001
    review = ExecutionFailureReview.objects.get(job=job, signature=signature, case_key='case.one')
    audit = ExecutionFailureReviewAudit.objects.get(review=review, action='created')
    assert audit.metadata['cluster_case_count'] == 5001

    updated_analysis = client.get(f'/api/executions/jobs/{job.pk}/failure-analysis/')
    updated_cluster = updated_analysis.data['clusters'][0]
    assert updated_cluster['case_count'] == 5001
    assert updated_cluster['human_review']['reviewed_case_count'] == 1
    assert updated_cluster['human_review']['complete'] is False
    user = User.objects.create_user(username='failure-owner', password='pass')
    project = Project.objects.create(name='Failure Project', owner=user)
    TestCase.objects.create(project=project, external_ref='case.one', title='One', expected_result='ok', author=user)
    TestCase.objects.create(project=project, external_ref='case.two', title='Two', expected_result='ok', author=user)
    imported = import_results(
        project=project,
        payload=b'''<testsuite><testcase name="one"><properties><property name="external_ref" value="case.one"/></properties><failure message="expected 200 actual 500"/></testcase><testcase name="two"><properties><property name="external_ref" value="case.two"/></properties><failure message="expected 200 actual 500"/></testcase></testsuite>''',
        result_format='junit',
        external_run_id='failure-run',
        requested_by=user,
    )
    result = analyze_job_failures(imported.job)
    assert result['failure_count'] == 2
    assert result['clusters'][0]['category'] == 'PRODUCT'
    assert result['clusters'][0]['count'] == 2
