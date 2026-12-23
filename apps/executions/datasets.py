"""Deterministic data-matrix expansion and safe fixture lifecycle helpers."""

from __future__ import annotations

import itertools
import os
from typing import Any, Callable, Mapping

from django.utils import timezone

from .models import ExecutionDataset, ExecutionFixture, ExecutionFixtureAudit
from .result_events import redact_result_payload


class DatasetError(ValueError):
    pass


class DatasetConflict(DatasetError):
    pass


class DatasetPermissionError(DatasetError):
    pass


def expand_dataset(dataset: ExecutionDataset | Mapping[str, Any], *, max_variants: int = 10000) -> list[dict[str, Any]]:
    """Return deterministic variants with a hard expansion budget."""
    if not isinstance(max_variants, int) or max_variants < 1:
        raise DatasetError('max_variants must be a positive integer')
    if isinstance(dataset, ExecutionDataset):
        data = dataset.data or []
        matrix = dataset.matrix or {}
    else:
        data = dataset.get('data') or []
        matrix = dataset.get('matrix') or {}
    if data and matrix:
        raise DatasetError('dataset cannot contain both data and matrix')
    if data:
        if not isinstance(data, list) or not all(isinstance(item, Mapping) for item in data):
            raise DatasetError('dataset.data must be a list of objects')
        if len(data) > max_variants:
            raise DatasetError(f'dataset.data exceeds {max_variants} variants')
        return [dict(item) for item in data]
    if not matrix:
        return [{}]
    if not isinstance(matrix, Mapping) or not all(isinstance(value, list) for value in matrix.values()):
        raise DatasetError('dataset.matrix must map column names to lists')
    columns = sorted(matrix)
    if len(columns) > 50 or any(len(matrix[column]) > 1000 for column in columns):
        raise DatasetError('dataset.matrix exceeds column/row limits')
    if any(not matrix[column] for column in columns):
        raise DatasetError('dataset.matrix columns cannot be empty')
    variant_count = 1
    for column in columns:
        variant_count *= len(matrix[column])
        if variant_count > max_variants:
            raise DatasetError(f'dataset.matrix expansion exceeds {max_variants} variants')
    return [dict(zip(columns, values)) for values in itertools.product(*(matrix[column] for column in columns))]


def redact_dataset(dataset: Mapping[str, Any]) -> dict[str, Any]:
    return redact_result_payload(dict(dataset))


def secret_reference_name(reference: str) -> str:
    """Validate a secret reference without returning the secret value."""
    reference = str(reference or '').strip()
    if not reference or not reference.replace('_', 'a').isalnum() or reference[0].isdigit():
        raise DatasetError('secret reference must be an environment variable name')
    return reference


def resolve_secret_reference(reference: str) -> str:
    """Resolve only for an execution adapter; callers must never serialize it."""
    return os.environ.get(secret_reference_name(reference), '')


def ensure_dataset_available_for_new_use(dataset: ExecutionDataset, *, now=None) -> None:
    """Reject a dataset that is disabled or expired for a newly created use."""
    now = now or timezone.now()
    if not dataset.enabled:
        raise DatasetError('dataset is disabled')
    if dataset.expires_at is not None and dataset.expires_at <= now:
        raise DatasetError('dataset has expired')


def _normalise_fixture_references(references) -> dict[str, list[str]]:
    if not isinstance(references, Mapping):
        raise DatasetError('fixture references must be an object')
    if len(references) > 100:
        raise DatasetError('fixture references exceed 100 object types')
    result = {}
    seen_types = set()
    total = 0
    for raw_type, raw_ids in references.items():
        entity_type = str(raw_type or '').strip()
        if not entity_type or len(entity_type) > 64 or entity_type == '*':
            raise DatasetError('fixture object type must be an explicit name')
        if entity_type in seen_types:
            raise DatasetError(f'duplicate fixture object type {entity_type}')
        seen_types.add(entity_type)
        if not isinstance(raw_ids, list):
            raise DatasetError(f'fixture references for {entity_type} must be a list')
        values = []
        seen = set()
        for raw_id in raw_ids:
            if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
                raise DatasetError(f'fixture references for {entity_type} must use explicit string or integer IDs')
            object_id = str(raw_id).strip()
            if not object_id or object_id == '*' or len(object_id) > 255:
                raise DatasetError(f'fixture references for {entity_type} must use explicit non-empty IDs')
            if object_id in seen:
                raise DatasetError(f'duplicate fixture reference for {entity_type}')
            seen.add(object_id)
            values.append(object_id)
            total += 1
        if values:
            result[entity_type] = values
    if total > 1000:
        raise DatasetError('fixture references exceed 1000 objects')
    return result


def _safe_fixture_references(references) -> dict[str, list[str]]:
    normalized = _normalise_fixture_references(references)
    safe = redact_dataset(normalized)
    if safe != normalized:
        raise DatasetError('fixture references must contain object IDs, not secret values')
    return safe


def register_fixture(project, run_id: str, *, dataset=None, references=None, created_by=None, return_created=False):
    from django.db import transaction
    from apps.projects.access import user_can_write_project
    from apps.projects.models import Project

    run_id = str(run_id or '').strip()
    if not run_id or len(run_id) > 128:
        raise DatasetError('run_id must contain 1 to 128 characters')
    safe_references = _safe_fixture_references({} if references is None else references)
    with transaction.atomic():
        if dataset is not None:
            try:
                dataset = ExecutionDataset.objects.select_for_update().get(pk=dataset.pk)
            except ExecutionDataset.DoesNotExist as exc:
                raise DatasetError('fixture dataset is no longer available') from exc
        current_project = Project.objects.filter(pk=project.pk).first()
        if current_project is None:
            raise DatasetError('fixture project is no longer available')
        if created_by is not None and not user_can_write_project(created_by, current_project):
            raise DatasetPermissionError('没有权限准备该项目的执行 fixture')
        if dataset is not None:
            if created_by is not None and not user_can_write_project(created_by, dataset.project):
                raise DatasetPermissionError('没有权限访问该数据集项目')
            if dataset.project_id != current_project.pk:
                raise DatasetError('fixture dataset must belong to the fixture project')

        fixture, created = ExecutionFixture.objects.get_or_create(
            project=current_project,
            run_id=run_id,
            defaults={
                'dataset': dataset,
                'references': safe_references,
                'created_by': created_by,
                'cleanup_required': bool(safe_references),
            },
        )
        if not created and (fixture.dataset_id != getattr(dataset, 'pk', None) or fixture.references != safe_references):
            raise DatasetConflict('run_id is already associated with different fixture objects')
        if created:
            if dataset is not None:
                ensure_dataset_available_for_new_use(dataset)
            ExecutionFixtureAudit.objects.create(
                fixture=fixture,
                action='prepared',
                references=safe_references,
                actor=created_by,
            )
    return (fixture, created) if return_created else fixture


def confirm_fixture_cleanup(
    fixture: ExecutionFixture,
    references,
    *,
    confirmed: bool,
    actor=None,
    note='',
):
    """Record an operator's exact-object cleanup confirmation without external calls."""
    from django.db import transaction

    if confirmed is not True:
        raise DatasetError('explicit cleanup confirmation is required')
    safe_references = _safe_fixture_references(references)
    if not safe_references:
        raise DatasetError('cleanup confirmation requires explicit object IDs')
    note = redact_result_payload(str(note or ''))[:4000]

    with transaction.atomic():
        current = ExecutionFixture.objects.select_for_update().get(pk=fixture.pk)
        if current.references != safe_references:
            raise DatasetConflict('confirmed object IDs must exactly match the fixture references')
        if current.status == 'confirmed':
            return {
                'status': 'confirmed',
                'already_confirmed': True,
                'count': sum(len(items) for items in safe_references.values()),
                'external_action_performed': False,
            }
        if current.status == 'cleaned':
            return {
                'status': 'cleaned',
                'already_confirmed': True,
                'count': sum(len(items) for items in safe_references.values()),
                'external_action_performed': False,
            }
        if not current.cleanup_required or current.status not in {'created', 'skipped'}:
            raise DatasetConflict('fixture is not awaiting cleanup confirmation')
        current.status = 'confirmed'
        current.cleanup_required = False
        current.cleanup_confirmed_at = timezone.now()
        current.cleanup_error = ''
        current.save(update_fields=[
            'status', 'cleanup_required', 'cleanup_confirmed_at', 'cleanup_error',
        ])
        ExecutionFixtureAudit.objects.get_or_create(
            fixture=current,
            action='cleanup_confirmed',
            defaults={
                'references': safe_references,
                'note': note,
                'external_action_performed': False,
                'actor': actor,
            },
        )
    return {
        'status': 'confirmed',
        'already_confirmed': False,
        'count': sum(len(items) for items in safe_references.values()),
        'external_action_performed': False,
    }


def cleanup_fixture(fixture: ExecutionFixture, cleaner: Callable[[str, Any], Any] | None = None):
    """Clean only explicit references; without a cleaner, never claim external cleanup."""
    from django.db import transaction

    with transaction.atomic():
        current = ExecutionFixture.objects.select_for_update().get(pk=fixture.pk)
        if current.status in {'cleaned', 'confirmed'}:
            return {'status': current.status, 'count': 0, 'already_processed': True, 'external_action_performed': False}
        if not current.cleanup_required or not current.references:
            current.status = 'skipped'
            current.cleanup_required = False
            current.cleaned_at = timezone.now()
            current.save(update_fields=['status', 'cleanup_required', 'cleaned_at'])
            fixture.refresh_from_db()
            return {'status': 'skipped', 'count': 0, 'external_action_performed': False}
        if cleaner is None:
            current.status = 'skipped'
            current.cleanup_error = 'No cleanup handler was supplied; no external action was attempted.'
            current.save(update_fields=['status', 'cleanup_error'])
            fixture.refresh_from_db()
            return {
                'status': 'skipped', 'count': 0,
                'external_action_performed': False,
                'reason': current.cleanup_error,
            }
        if current.status == 'cleaning':
            return {'status': 'cleaning', 'count': 0, 'already_processed': True, 'external_action_performed': False}
        if current.status == 'failed':
            return {
                'status': 'failed', 'count': 0, 'retry_blocked': True,
                'external_action_performed': False,
                'reason': current.cleanup_error or 'Previous cleanup may have partially completed; reconcile manually.',
            }
        try:
            references = _normalise_fixture_references(current.references)
        except DatasetError as exc:
            current.status = 'failed'
            current.cleanup_error = str(exc)[:4000]
            current.save(update_fields=['status', 'cleanup_error'])
            raise
        current.status = 'cleaning'
        current.save(update_fields=['status'])
        fixture_id = current.pk

    try:
        count = 0
        for entity_type, entity_ids in references.items():
            for entity_id in entity_ids:
                cleaner(entity_type, entity_id)
                count += 1
    except Exception as exc:  # noqa: BLE001
        safe_error = str(redact_result_payload(str(exc)))[:4000]
        ExecutionFixture.objects.filter(pk=fixture_id, status='cleaning').update(
            status='failed', cleanup_error=safe_error,
        )
        fixture.refresh_from_db()
        raise

    now = timezone.now()
    ExecutionFixture.objects.filter(pk=fixture_id, status='cleaning').update(
        status='cleaned', cleanup_required=False, cleaned_at=now, cleanup_error='',
    )
    fixture.refresh_from_db()
    return {'status': 'cleaned', 'count': count}
