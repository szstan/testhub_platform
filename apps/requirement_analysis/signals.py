import hashlib
import json

from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone

from apps.testcases.models import TestCase


TRACKED_CASE_FIELDS = (
    'external_ref', 'title', 'description', 'preconditions', 'steps',
    'expected_result', 'priority', 'status', 'test_type', 'tags', 'project_id',
)


def _case_snapshot(case_id):
    return TestCase.objects.filter(pk=case_id).values(*TRACKED_CASE_FIELDS).first()


def _value_evidence(value):
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return {
        'sha256': hashlib.sha256(serialized.encode('utf-8')).hexdigest(),
        'preview': serialized[:240],
    }


def _adoptions_for_case(case_id):
    from apps.requirement_analysis.models import GeneratedCaseAdoption

    return GeneratedCaseAdoption.objects.filter(test_case_id=case_id).order_by('pk')


def _record_case_event(case_id, event_type, *, changed_fields=None, evidence=None, occurred_at=None):
    from apps.requirement_analysis.models import GeneratedCaseLifecycleEvent

    adoptions = list(_adoptions_for_case(case_id))
    if not adoptions:
        return
    GeneratedCaseLifecycleEvent.objects.bulk_create([
        GeneratedCaseLifecycleEvent(
            adoption=adoption,
            event_type=event_type,
            occurred_at=occurred_at or timezone.now(),
            changed_fields=changed_fields or [],
            evidence=evidence or {},
        )
        for adoption in adoptions
    ])


@receiver(pre_save, sender=TestCase, dispatch_uid='requirement_adoption_capture_testcase_before')
def capture_testcase_before_save(sender, instance, **kwargs):
    instance._requirement_adoption_before_snapshot = (
        _case_snapshot(instance.pk) if instance.pk else None
    )


@receiver(post_save, sender=TestCase, dispatch_uid='requirement_adoption_record_testcase_change')
def record_testcase_change(sender, instance, created, update_fields=None, **kwargs):
    before = getattr(instance, '_requirement_adoption_before_snapshot', None)
    instance._requirement_adoption_before_snapshot = None
    if created or before is None:
        return

    after = _case_snapshot(instance.pk)
    if after is None:
        return
    _adoptions_for_case(instance.pk).update(last_project_id=after.get('project_id'))
    allowed_fields = set(TRACKED_CASE_FIELDS)
    if update_fields is not None:
        updated = {'project_id' if field_name == 'project' else field_name for field_name in update_fields}
        allowed_fields.intersection_update(updated)
    changed = [field_name for field_name in TRACKED_CASE_FIELDS
               if field_name in allowed_fields and before.get(field_name) != after.get(field_name)]
    if not changed:
        return
    evidence = {
        field_name: {
            'before': _value_evidence(before.get(field_name)),
            'after': _value_evidence(after.get(field_name)),
        }
        for field_name in changed
    }
    _record_case_event(instance.pk, 'modified', changed_fields=changed, evidence=evidence)


def _execution_evidence(case_id, project_id):
    from apps.executions.models import TestRunCase, TestRunCaseHistory

    current = list(TestRunCase.objects.filter(
        testcase_id=case_id, test_run__project_id=project_id,
    ).order_by('pk').values(
        'id', 'test_run_id', 'status', 'executed_at', 'executed_by_id',
    ))
    history = list(TestRunCaseHistory.objects.filter(
        run_case__testcase_id=case_id, run_case__test_run__project_id=project_id,
    ).order_by('pk').values(
        'id', 'run_case_id', 'status', 'executed_at', 'executed_by_id',
    ))
    for row in [*current, *history]:
        if row.get('executed_at'):
            row['executed_at'] = row['executed_at'].isoformat()
    return {'current': current, 'history': history}


def _defect_evidence(case_id, project_id):
    from apps.defects.models import Defect
    from apps.executions.models import TestCaseDefectLink

    linked = {}
    for row in TestCaseDefectLink.objects.filter(
        test_case_id=case_id, defect__project_id=project_id,
    ).values(
        'defect_id', 'defect__code', 'defect__title', 'defect__status',
    ):
        linked[row['defect_id']] = {
            'id': row['defect_id'], 'code': row['defect__code'],
            'title': row['defect__title'], 'status': row['defect__status'],
            'relation': ['test_case_link'],
        }
    for row in Defect.objects.filter(
        related_testcase_id=case_id, project_id=project_id,
    ).values('id', 'code', 'title', 'status'):
        item = linked.setdefault(row['id'], {
            'id': row['id'], 'code': row['code'], 'title': row['title'], 'status': row['status'], 'relation': [],
        })
        item['relation'].append('defect_related_testcase')
    return list(linked.values())


@receiver(pre_delete, sender=TestCase, dispatch_uid='requirement_adoption_record_testcase_delete')
def record_testcase_delete(sender, instance, **kwargs):
    now = timezone.now()
    _record_case_event(
        instance.pk,
        'deleted',
        changed_fields=['deleted'],
        evidence={
            'saved_test_case_pk': instance.pk,
            'project_id': instance.project_id,
            'external_ref': instance.external_ref,
            'title': instance.title,
            'executions': _execution_evidence(instance.pk, instance.project_id),
            'linked_defects': _defect_evidence(instance.pk, instance.project_id),
        },
        occurred_at=now,
    )
    from apps.requirement_analysis.models import GeneratedCaseAdoption

    GeneratedCaseAdoption.objects.filter(test_case_id=instance.pk, deleted_at__isnull=True).update(
        deleted_at=now,
        last_project_id=instance.project_id,
    )


def _record_defect_link_event(instance, event_type):
    _record_case_event(
        instance.test_case_id,
        event_type,
        changed_fields=['defect_link'],
        evidence={'defect_id': instance.defect_id, 'test_case_defect_link_id': instance.pk},
    )


def _record_defect_relation_event(case_id, defect_id, event_type):
    if case_id is None:
        return
    _record_case_event(
        case_id,
        event_type,
        changed_fields=['defect_related_testcase'],
        evidence={'defect_id': defect_id, 'relation': 'Defect.related_testcase'},
    )


def _capture_defect_relation_before_save(sender, instance, **kwargs):
    if instance.pk:
        instance._requirement_adoption_related_case_before = sender.objects.filter(
            pk=instance.pk,
        ).values_list('related_testcase_id', flat=True).first()
    else:
        instance._requirement_adoption_related_case_before = None


def _record_defect_relation_after_save(sender, instance, created, **kwargs):
    before = getattr(instance, '_requirement_adoption_related_case_before', None)
    instance._requirement_adoption_related_case_before = None
    after = instance.related_testcase_id
    if created:
        _record_defect_relation_event(after, instance.pk, 'defect_linked')
    elif before != after:
        _record_defect_relation_event(before, instance.pk, 'defect_unlinked')
        _record_defect_relation_event(after, instance.pk, 'defect_linked')


def _record_defect_relation_delete(sender, instance, **kwargs):
    _record_defect_relation_event(instance.related_testcase_id, instance.pk, 'defect_unlinked')


def connect_defect_link_signals():
    from apps.defects.models import Defect
    from apps.executions.models import TestCaseDefectLink

    post_save.connect(
        _record_created_defect_link,
        sender=TestCaseDefectLink,
        dispatch_uid='requirement_adoption_record_defect_link_create',
        weak=False,
    )
    pre_delete.connect(
        _record_deleted_defect_link,
        sender=TestCaseDefectLink,
        dispatch_uid='requirement_adoption_record_defect_link_delete',
        weak=False,
    )
    pre_save.connect(
        _capture_defect_relation_before_save,
        sender=Defect,
        dispatch_uid='requirement_adoption_capture_defect_relation',
        weak=False,
    )
    post_save.connect(
        _record_defect_relation_after_save,
        sender=Defect,
        dispatch_uid='requirement_adoption_record_defect_relation',
        weak=False,
    )
    pre_delete.connect(
        _record_defect_relation_delete,
        sender=Defect,
        dispatch_uid='requirement_adoption_record_defect_relation_delete',
        weak=False,
    )


def _record_created_defect_link(sender, instance, created, **kwargs):
    if created:
        _record_defect_link_event(instance, 'defect_linked')


def _record_deleted_defect_link(sender, instance, **kwargs):
    _record_defect_link_event(instance, 'defect_unlinked')


connect_defect_link_signals()
