"""Deterministic failure classification and auditable, human-reviewed AI advice."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Mapping

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db.models import Q

from .control_plane import final_step_results
from .models import ExecutionAISuggestion, ExecutionFailureReview, ExecutionJob
from .result_events import redact_result_payload, redact_result_text


_QI_SOURCE_TYPES = {'api': 'API', 'ui': 'UI', 'app': 'APP', 'performance': 'PERF'}
_FAILURE_CATEGORIES = {
    'PRODUCT', 'TEST', 'ENVIRONMENT', 'INFRASTRUCTURE', 'DATA', 'PERFORMANCE', 'TIMEOUT', 'UNKNOWN',
}
_FAILURE_PROMPT_VERSION = 'failure-classification-v1'
_MAX_REVIEW_CASES = 5000


class FailureAIUnavailable(ValueError):
    """AI advice is disabled or no authorized model configuration is available."""


class FailureClusterNotFound(ValueError):
    """The requested signature is not present in this job's current evidence."""


def classify_failure(message: str, error_type: str = '') -> tuple[str, str]:
    text = f'{error_type} {message}'.lower()
    if any(token in text for token in ('timeout', 'timed out', 'deadline exceeded')):
        return 'TIMEOUT', 'timeout'
    if any(token in text for token in ('connection refused', 'connection reset', 'dns', '502', '503', 'service unavailable')):
        return 'ENVIRONMENT', 'transport'
    if any(token in text for token in ('fixture', 'seed data', 'test data', 'data setup')):
        return 'DATA', 'fixture'
    if any(token in text for token in ('selenium', 'playwright', 'locator', 'element not found', 'selector')):
        return 'TEST', 'automation'
    if any(token in text for token in ('assertion', 'expected', 'actual', 'status code')):
        return 'PRODUCT', 'assertion'
    return 'UNKNOWN', 'unclassified'


def _signature(category: str, subtype: str, message: str) -> str:
    normalized = re.sub(r'\b[0-9a-f]{8,}\b', '<id>', str(message or '').lower())
    normalized = re.sub(r'\s+', ' ', normalized).strip()[:500]
    return hashlib.sha256(f'{category}|{subtype}|{normalized}'.encode()).hexdigest()[:32]


def _quality_environment(job: ExecutionJob) -> str:
    snapshot = getattr(job, 'environment_snapshot', {}) or {}
    if isinstance(snapshot, Mapping):
        return str(snapshot.get('environment_fingerprint') or snapshot.get('name') or 'unknown')[:128]
    return 'unknown'


def _collect_failure_clusters(job: ExecutionJob) -> list[dict]:
    rows = final_step_results(project_id=job.project_id, job_id=job.pk).filter(
        status__in={'failed', 'blocked'},
    )
    clusters = {}
    for row in rows.order_by('case_key', 'step_key').values(
        'case_key', 'error_message', 'error_type',
    ).iterator(chunk_size=1000):
        message = str(row['error_message'] or '')
        category, subtype = classify_failure(message, row['error_type'])
        signature = _signature(category, subtype, message)
        cluster = clusters.setdefault(signature, {
            'signature': signature,
            'category': category,
            'subtype': subtype,
            'count': 0,
            '_case_keys': set(),
            '_samples': [],
        })
        cluster['count'] += 1
        cluster['_case_keys'].add(str(row['case_key'] or 'default'))
        if len(cluster['_samples']) < 3:
            cluster['_samples'].append({
                'error_type': redact_result_text(row['error_type'] or '')[:64],
                'message': redact_result_text(message)[:500],
            })
    return sorted(clusters.values(), key=lambda item: (-item['count'], item['signature']))


def _safe_cluster(cluster: dict) -> dict:
    case_keys = sorted(cluster['_case_keys'])
    return {
        'signature': cluster['signature'],
        'category': cluster['category'],
        'subtype': cluster['subtype'],
        'count': cluster['count'],
        'case_count': len(case_keys),
        'cases': case_keys[:20],
        'evidence_digest': hashlib.sha256(
            f"{cluster['signature']}:{cluster['count']}:{len(case_keys)}".encode()
        ).hexdigest(),
    }


def _failure_model_config(user=None):
    if not (
        getattr(settings, 'EXECUTION_AI_SUGGESTIONS_ENABLED', False)
        and getattr(settings, 'QUALITY_AI_ENABLED', False)
    ):
        return None, 'disabled'

    from apps.requirement_analysis.models import AIModelConfig

    configs = AIModelConfig.objects.filter(is_active=True, role='reviewer')
    if user is None or not getattr(user, 'is_authenticated', False):
        configs = configs.filter(Q(created_by__is_staff=True) | Q(created_by__is_superuser=True))
    elif not (user.is_staff or user.is_superuser):
        configs = configs.filter(
            Q(created_by=user) | Q(created_by__is_staff=True) | Q(created_by__is_superuser=True)
        )
    config = configs.order_by('-updated_at', '-pk').first()
    if config is None:
        return None, 'no_model'
    if not str(config.api_key or '').strip():
        return None, 'model_unconfigured'
    return config, 'ready'


def failure_ai_availability(user=None) -> dict:
    config, reason = _failure_model_config(user)
    return {
        'ai_enabled': reason != 'disabled',
        'ai_available': config is not None,
        'ai_unavailable_reason': '' if config is not None else reason,
    }


def _suggestion_projection(suggestion: ExecutionAISuggestion | None) -> dict | None:
    if suggestion is None:
        return None
    output = suggestion.output_redacted if isinstance(suggestion.output_redacted, dict) else {}
    category = str(output.get('category') or '').upper()
    if category not in _FAILURE_CATEGORIES:
        category = ''
    try:
        confidence = float(output.get('confidence'))
    except (TypeError, ValueError):
        confidence = None
    if confidence is not None and not 0 <= confidence <= 1:
        confidence = None
    return {
        'id': suggestion.pk,
        'status': suggestion.status,
        'category': category,
        'confidence': confidence,
        'rationale': redact_result_text(output.get('rationale') or '')[:1000],
        'model_provider': suggestion.model_provider,
        'model_name': suggestion.model_name,
        'created_at': suggestion.created_at,
        'reviewed_at': suggestion.reviewed_at,
        'review_note': redact_result_text(suggestion.review_note or '')[:1000],
    }


def _cluster_ai_input(cluster: dict) -> dict:
    return redact_result_payload({
        'signature': cluster['signature'],
        'rule_category': cluster['category'],
        'rule_subtype': cluster['subtype'],
        'failure_count': cluster['count'],
        'case_count': len(cluster['_case_keys']),
        'redacted_evidence': cluster['_samples'],
    })


def _source_fingerprint(safe_input: dict) -> str:
    return hashlib.sha256(
        json.dumps(safe_input, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()


def analyze_job_failures(job: ExecutionJob, user=None) -> dict:
    clusters = _collect_failure_clusters(job)
    # Keep rule-only callers on the original contract. AI availability and
    # human feedback are projected only for a caller with an actor context.
    base = {
        'job_id': job.pk,
        'failure_count': sum(item['count'] for item in clusters),
        'flaky_cases': _flaky_cases(job),
        'classified': bool(clusters),
    }
    if user is None:
        return redact_result_payload({**base, 'clusters': [_safe_cluster(cluster) for cluster in clusters]})
    signatures = [cluster['signature'] for cluster in clusters]
    cluster_by_signature = {cluster['signature']: cluster for cluster in clusters}
    signature_set = set(signatures)
    suggestion_by_signature = {}
    if signatures:
        for suggestion in ExecutionAISuggestion.objects.filter(
            project_id=job.project_id,
            job=job,
            kind='failure_classification',
        ).order_by('-created_at', '-pk'):
            cluster = cluster_by_signature.get(suggestion.target_key)
            if cluster is None or suggestion.source_fingerprint != _source_fingerprint(_cluster_ai_input(cluster)):
                continue
            suggestion_by_signature.setdefault(suggestion.target_key, suggestion)

    review_by_signature = defaultdict(dict)
    if signatures:
        for review in ExecutionFailureReview.objects.filter(job=job).order_by('-updated_at', '-pk'):
            if review.signature in signature_set:
                review_by_signature[review.signature].setdefault(review.case_key, review)

    safe_clusters = []
    total_case_memberships = 0
    reviewed_case_memberships = 0
    fully_reviewed_clusters = 0
    ai_suggestion_count = 0
    ai_reviewed_cluster_count = 0
    ai_agreement_count = 0
    for cluster in clusters:
        safe = _safe_cluster(cluster)
        case_keys = cluster['_case_keys']
        reviews = review_by_signature.get(cluster['signature'], {})
        matching_reviews = [reviews[key] for key in case_keys if key in reviews]
        reviewed_count = len(matching_reviews)
        total_case_memberships += len(case_keys)
        reviewed_case_memberships += reviewed_count
        complete = bool(case_keys) and reviewed_count == len(case_keys)
        category_set = {review.category for review in matching_reviews}
        human_category = next(iter(category_set)) if complete and len(category_set) == 1 else ''
        if complete:
            fully_reviewed_clusters += 1
        suggestion = suggestion_by_signature.get(cluster['signature'])
        projection = _suggestion_projection(suggestion)
        if projection and projection['category']:
            ai_suggestion_count += 1
            if complete:
                ai_reviewed_cluster_count += 1
                if human_category == projection['category']:
                    ai_agreement_count += 1
        safe['human_review'] = {
            'reviewed_case_count': reviewed_count,
            'case_count': len(case_keys),
            'complete': complete,
            'category': human_category,
        }
        safe['ai_suggestion'] = projection
        safe_clusters.append(safe)

    total_clusters = len(clusters)
    availability = failure_ai_availability(user)
    return redact_result_payload({
        **base,
        'failure_case_count': total_case_memberships,
        'reviewed_case_count': reviewed_case_memberships,
        'review_coverage': round(reviewed_case_memberships / total_case_memberships, 4) if total_case_memberships else 0,
        'cluster_count': total_clusters,
        'fully_reviewed_cluster_count': fully_reviewed_clusters,
        'cluster_review_coverage': round(fully_reviewed_clusters / total_clusters, 4) if total_clusters else 0,
        'ai_suggestion_count': ai_suggestion_count,
        'ai_coverage': round(ai_suggestion_count / total_clusters, 4) if total_clusters else 0,
        'ai_reviewed_cluster_count': ai_reviewed_cluster_count,
        'ai_agreement_count': ai_agreement_count,
        'ai_agreement_rate': round(ai_agreement_count / ai_reviewed_cluster_count, 4) if ai_reviewed_cluster_count else None,
        'clusters': safe_clusters,
        **availability,
        'evidence_policy': 'redacted_summary_only',
    })


def _flaky_cases(job: ExecutionJob) -> list[str]:
    rows = final_step_results(project_id=job.project_id, job_id=job.pk).filter(
        status__in={'failed', 'blocked'},
    )
    try:
        from apps.quality_intelligence.models import QualityTestProfile

        source_type = _QI_SOURCE_TYPES.get(str(getattr(job, 'source_type', '') or '').lower())
        if source_type:
            case_keys = rows.order_by().values('case_key').distinct()
            return sorted(QualityTestProfile.objects.filter(
                source_type=source_type,
                project_type='PROJECT',
                project_id=str(job.project_id),
                environment_fingerprint=_quality_environment(job),
                test_key__in=case_keys,
                reliability_status='FLAKY',
            ).values_list('test_key', flat=True))
    except Exception:
        return []
    return []


def failure_cluster_case_keys(job: ExecutionJob, signature: str, *, allow_large: bool = False) -> list[str]:
    cluster = next((item for item in _collect_failure_clusters(job) if item['signature'] == signature), None)
    if cluster is None:
        raise FailureClusterNotFound('Failure signature does not belong to this job')
    keys = sorted(cluster['_case_keys'])
    if len(keys) > _MAX_REVIEW_CASES and not allow_large:
        raise ValueError(f'Failure cluster exceeds the {_MAX_REVIEW_CASES} case review limit')
    return keys


def call_failure_classifier_provider(config, messages):
    """Call the existing OpenAI-compatible model wrapper; tests replace this seam."""
    from apps.requirement_analysis.models import AIModelService

    async def call():
        return await asyncio.wait_for(
            AIModelService.call_openai_compatible_api(config, messages),
            timeout=60,
        )

    return async_to_sync(call)()


def _bounded_token_count(value) -> int:
    if isinstance(value, bool):
        return 0
    try:
        count = int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    return min(2_147_483_647, max(0, count))


def _parse_provider_result(response) -> tuple[dict, int, int]:
    choices = response.get('choices') if isinstance(response, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError('AI provider returned no classification result')
    message = choices[0].get('message') or {}
    content = message.get('content') if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ValueError('AI provider returned an invalid classification result')
    content = content.strip()
    if len(content) > 8192:
        raise ValueError('AI provider returned an oversized classification result')
    if content.startswith('```'):
        content = re.sub(r'^```(?:json)?\s*|\s*```$', '', content, flags=re.I).strip()
    try:
        parsed = json.loads(content)
    except (TypeError, ValueError) as exc:
        raise ValueError('AI provider returned invalid JSON') from exc
    if not isinstance(parsed, dict):
        raise ValueError('AI provider returned an invalid classification object')
    category = str(parsed.get('category') or '').upper()
    if category not in _FAILURE_CATEGORIES:
        raise ValueError('AI provider returned an unsupported failure category')
    try:
        confidence = float(parsed.get('confidence'))
    except (TypeError, ValueError) as exc:
        raise ValueError('AI provider returned an invalid confidence score') from exc
    if not 0 <= confidence <= 1:
        raise ValueError('AI provider returned an invalid confidence score')
    rationale = redact_result_text(parsed.get('rationale') or '').strip()[:1000]
    usage = response.get('usage') if isinstance(response.get('usage'), dict) else {}
    return {
        'category': category,
        'confidence': confidence,
        'rationale': rationale,
    }, _bounded_token_count(usage.get('prompt_tokens')), _bounded_token_count(usage.get('completion_tokens'))


def suggest_failure_classification(job: ExecutionJob, signature: str, requested_by) -> ExecutionAISuggestion:
    config, reason = _failure_model_config(requested_by)
    if config is None:
        raise FailureAIUnavailable(reason)
    cluster = next((item for item in _collect_failure_clusters(job) if item['signature'] == signature), None)
    if cluster is None:
        raise FailureClusterNotFound('Failure signature does not belong to this job')

    safe_input = _cluster_ai_input(cluster)
    source_fingerprint = _source_fingerprint(safe_input)
    existing = ExecutionAISuggestion.objects.filter(
        project_id=job.project_id,
        job=job,
        kind='failure_classification',
        target_key=signature,
        source_fingerprint=source_fingerprint,
        prompt_version=_FAILURE_PROMPT_VERSION,
        model_provider=config.model_type,
        model_name=config.model_name,
    ).order_by('-created_at', '-pk').first()
    if existing is not None:
        return existing

    messages = [
        {
            'role': 'system',
            'content': (
                'Classify the supplied redacted execution evidence. Return only one JSON object with '
                'category, confidence (0 to 1), and a short rationale. category must be one of '
                'PRODUCT, TEST, ENVIRONMENT, INFRASTRUCTURE, DATA, PERFORMANCE, TIMEOUT, UNKNOWN. '
                'Do not infer missing evidence and do not repeat the evidence verbatim.'
            ),
        },
        {'role': 'user', 'content': json.dumps(safe_input, ensure_ascii=False, sort_keys=True)},
    ]
    response = call_failure_classifier_provider(config, messages)
    output, input_tokens, output_tokens = _parse_provider_result(response)
    from .policies import record_ai_suggestion

    return record_ai_suggestion(
        project=job.project,
        job=job,
        kind='failure_classification',
        target_type='ExecutionFailureCluster',
        target_key=signature,
        source_fingerprint=source_fingerprint,
        prompt_version=_FAILURE_PROMPT_VERSION,
        model_provider=config.model_type,
        model_name=config.model_name,
        input_payload=safe_input,
        output_payload=output,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        requested_by=requested_by,
    )


__all__ = [
    'FailureAIUnavailable',
    'FailureClusterNotFound',
    'analyze_job_failures',
    'call_failure_classifier_provider',
    'classify_failure',
    'failure_ai_availability',
    'failure_cluster_case_keys',
    'suggest_failure_classification',
]
