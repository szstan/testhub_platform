from collections import Counter, defaultdict

from apps.requirement_analysis.ai_contracts import parse_generated_cases
from apps.requirement_analysis.models import (
    GeneratedCaseAdoption,
    GeneratedCaseLifecycleEvent,
    TestCaseGenerationTask,
)


MAX_LIFECYCLE_ITEMS = 200
MAX_LIFECYCLE_EVENTS_PER_CASE = 30
MAX_EXECUTIONS_PER_CASE = 30


def _case_signature(case):
    parts = [case.get('title'), case.get('preconditions'), case.get('expected_result')]
    steps = case.get('steps') or []
    parts.extend(steps if isinstance(steps, list) else [steps])
    return tuple(' '.join(str(part or '').casefold().split()) for part in parts)


def _metric(value, *, known=True, coverage='complete', basis='', reason=''):
    return {
        'value': value if known else None,
        'known': known,
        'coverage': coverage if known else 'unknown',
        'basis': basis,
        'reason': reason,
    }


def _normalized_ids(value):
    if not isinstance(value, list):
        return set()
    return {
        item.strip() for item in value
        if isinstance(item, str) and item.strip()
    }


def _iso_datetime(value):
    return value.isoformat() if value else None


def _has_execution(rows):
    return any(
        row.get('status') != 'untested' or row.get('executed_at') or row.get('executed_by_id')
        for row in rows
    )


def project_generation_quality(project):
    tasks = list(TestCaseGenerationTask.objects.filter(project=project).only(
        'id', 'task_id', 'status', 'final_test_cases', 'adopted_case_ids',
    ).order_by('id'))
    task_by_id = {task.pk: task for task in tasks}
    status_counts = Counter()
    signature_counts = Counter()
    generated_count = 0
    unreadable_completed_outputs = 0
    adopted_case_count = 0
    for task in tasks:
        status_counts[task.status] += 1
        if task.status != 'completed':
            continue
        cases = parse_generated_cases(task.final_test_cases)
        if cases:
            generated_count += len(cases)
            signature_counts.update(_case_signature(case) for case in cases)
        else:
            unreadable_completed_outputs += 1

    adoptions = list(GeneratedCaseAdoption.objects.filter(
        generation_task__project=project,
    ).select_related('generation_task', 'test_case').order_by('id'))
    adoption_ids_by_task = defaultdict(set)
    for adoption in adoptions:
        adoption_ids_by_task[adoption.generation_task_id].add(adoption.generated_case_id)

    unmapped_adoptions = 0
    for task in tasks:
        recorded_ids = _normalized_ids(task.adopted_case_ids)
        mapped_ids = adoption_ids_by_task.get(task.pk, set())
        adopted_case_count += len(recorded_ids | mapped_ids)
        unmapped_adoptions += len(recorded_ids - mapped_ids)

    adoption_pks = [adoption.pk for adoption in adoptions]
    events_by_adoption = defaultdict(list)
    for event in GeneratedCaseLifecycleEvent.objects.filter(adoption_id__in=adoption_pks).order_by('occurred_at', 'id'):
        events_by_adoption[event.adoption_id].append({
            'id': event.pk,
            'type': event.event_type,
            'occurred_at': event.occurred_at,
            'changed_fields': event.changed_fields if isinstance(event.changed_fields, list) else [],
            'evidence': event.evidence if isinstance(event.evidence, dict) else {},
        })

    case_ids = [
        adoption.test_case_id for adoption in adoptions
        if adoption.test_case_id and adoption.test_case.project_id == project.pk
    ]
    from apps.defects.models import Defect
    from apps.executions.models import TestCaseDefectLink, TestRunCase, TestRunCaseHistory

    current_runs_by_case = defaultdict(list)
    for row in TestRunCase.objects.filter(
        testcase_id__in=case_ids, test_run__project_id=project.pk,
    ).order_by('id').values(
        'id', 'testcase_id', 'test_run_id', 'status', 'executed_at', 'executed_by_id',
    ):
        row['executed_at'] = _iso_datetime(row['executed_at'])
        current_runs_by_case[row['testcase_id']].append(row)
    history_by_case = defaultdict(list)
    for row in TestRunCaseHistory.objects.filter(
        run_case__testcase_id__in=case_ids, run_case__test_run__project_id=project.pk,
    ).order_by('id').values(
        'id', 'run_case__testcase_id', 'run_case_id', 'status', 'executed_at', 'executed_by_id',
    ):
        case_id = row.pop('run_case__testcase_id')
        row['executed_at'] = _iso_datetime(row['executed_at'])
        history_by_case[case_id].append(row)

    defects_by_case = defaultdict(dict)
    for row in TestCaseDefectLink.objects.filter(
        test_case_id__in=case_ids, defect__project_id=project.pk,
    ).values(
        'test_case_id', 'defect_id', 'defect__code', 'defect__title', 'defect__status',
    ):
        defects_by_case[row['test_case_id']][row['defect_id']] = {
            'id': row['defect_id'], 'code': row['defect__code'],
            'title': row['defect__title'], 'status': row['defect__status'],
            'relation': ['test_case_link'],
        }
    for row in Defect.objects.filter(
        related_testcase_id__in=case_ids, project_id=project.pk,
    ).values(
        'related_testcase_id', 'id', 'code', 'title', 'status',
    ):
        item = defects_by_case[row['related_testcase_id']].setdefault(row['id'], {
            'id': row['id'], 'code': row['code'], 'title': row['title'], 'status': row['status'], 'relation': [],
        })
        item['relation'].append('defect_related_testcase')

    modified_count = 0
    executed_case_count = 0
    linked_defect_count = 0
    deleted_count = 0
    retained_count = 0
    moved_count = 0
    unknown_deleted_count = 0
    lifecycle_items = []
    for adoption in adoptions:
        events = events_by_adoption.get(adoption.pk, [])
        deleted_events = [event for event in events if event['type'] == 'deleted']
        saved_case = adoption.test_case
        deleted_project_id = (
            deleted_events[-1]['evidence'].get('project_id', adoption.last_project_id)
            if deleted_events and isinstance(deleted_events[-1]['evidence'], dict)
            else adoption.last_project_id
        )
        is_retained = saved_case is not None and saved_case.project_id == project.pk
        is_moved = (
            (saved_case is not None and saved_case.project_id != project.pk)
            or (saved_case is None and deleted_project_id not in (None, project.pk))
        )
        is_deleted = saved_case is None and (adoption.deleted_at is not None or bool(deleted_events))
        if is_retained:
            retained_count += 1
        elif is_moved:
            moved_count += 1
        elif is_deleted and deleted_project_id == project.pk:
            deleted_count += 1
        elif is_deleted or saved_case is None:
            unknown_deleted_count += 1

        case_modified = any(event['type'] == 'modified' for event in events)
        if saved_case is not None and saved_case.updated_at > adoption.adopted_at:
            case_modified = True
        if case_modified:
            modified_count += 1

        case_runs = list(current_runs_by_case.get(adoption.test_case_id, [])) if is_retained else []
        case_history = list(history_by_case.get(adoption.test_case_id, [])) if is_retained else []
        deleted_evidence = [event['evidence'] for event in deleted_events] if deleted_project_id == project.pk else []
        for evidence in deleted_evidence:
            execution = evidence.get('executions') if isinstance(evidence, dict) else None
            if not isinstance(execution, dict):
                continue
            case_runs.extend(execution.get('current', []) if isinstance(execution.get('current'), list) else [])
            case_history.extend(execution.get('history', []) if isinstance(execution.get('history'), list) else [])
        if _has_execution(case_runs) or _has_execution(case_history):
            executed_case_count += 1

        case_defects = dict(defects_by_case.get(adoption.test_case_id, {})) if is_retained else {}
        for evidence in deleted_evidence:
            for defect in evidence.get('linked_defects', []) if isinstance(evidence, dict) else []:
                if isinstance(defect, dict) and defect.get('id') is not None:
                    existing = case_defects.setdefault(defect['id'], defect)
                    if existing is not defect:
                        existing['relation'] = list(dict.fromkeys([
                            *(existing.get('relation') or []), *(defect.get('relation') or []),
                        ]))
        linked_defect_count += len(case_defects)

        retention_state = 'moved' if is_moved else (
            'deleted' if is_deleted and deleted_project_id == project.pk else (
                'retained' if is_retained else 'unknown'
            )
        )
        visible_events = [
            ({key: value for key, value in event.items() if key != 'evidence'} if is_moved else event)
            for event in events[-MAX_LIFECYCLE_EVENTS_PER_CASE:]
        ]
        lifecycle_items.append({
            'generation_task_id': task_by_id.get(adoption.generation_task_id).task_id
            if task_by_id.get(adoption.generation_task_id) else None,
            'generated_case_id': adoption.generated_case_id,
            'saved_test_case_id': adoption.saved_test_case_pk,
            'adopted_at': adoption.adopted_at,
            'retention_state': retention_state,
            'deleted_at': adoption.deleted_at if retention_state == 'deleted' else None,
            'saved_case': ({
                'id': saved_case.pk,
                'external_ref': saved_case.external_ref,
                'title': saved_case.title,
                'status': saved_case.status,
                'project_id': saved_case.project_id,
                'created_at': saved_case.created_at,
                'updated_at': saved_case.updated_at,
            } if is_retained else None),
            'modified_after_adoption': case_modified,
            'executions': [*case_runs, *case_history][:MAX_EXECUTIONS_PER_CASE],
            'execution_count': len(case_runs) + len(case_history),
            'linked_defects': list(case_defects.values()),
            'events': visible_events,
        })

    exact_duplicate_occurrences = sum(count - 1 for count in signature_counts.values() if count > 1)
    generation_coverage = 'partial' if unreadable_completed_outputs else 'complete'
    lifecycle_complete = unmapped_adoptions == 0 and unknown_deleted_count == 0
    lifecycle_reason = ''
    if unmapped_adoptions:
        lifecycle_reason = f'{unmapped_adoptions} legacy adopted case ID(s) have no stable TestCase mapping.'
    elif unknown_deleted_count:
        lifecycle_reason = f'{unknown_deleted_count} mapped TestCase relation(s) are missing without a recorded deletion event.'

    def lifecycle_metric(value, basis, *, require_no_moves=False):
        complete = lifecycle_complete and (not require_no_moves or moved_count == 0)
        reason = lifecycle_reason
        if require_no_moves and moved_count and not reason:
            reason = f'{moved_count} adopted case(s) moved to another project, so all execution and defect evidence is not available in this project scope.'
        return _metric(
            value,
            known=complete,
            coverage='complete' if complete else 'unknown',
            basis=basis,
            reason=reason,
        )

    lifecycle_items.sort(key=lambda item: (item['adopted_at'], item['generation_task_id'] or '', item['generated_case_id']), reverse=True)
    return {
        'project': {'id': project.pk, 'name': project.name},
        'scope': 'all recorded generation tasks currently associated with this project',
        'task_counts': {
            'total': sum(status_counts.values()),
            'completed': status_counts['completed'],
            'running': sum(status_counts[state] for state in ('pending', 'generating', 'reviewing', 'revising')),
            'failed': status_counts['failed'],
            'cancelled': status_counts['cancelled'],
        },
        'metrics': {
            'generated_cases': _metric(
                generated_count, coverage=generation_coverage,
                basis='Canonical cases parsed from completed generation task outputs.',
                reason=(f'{unreadable_completed_outputs} completed task output(s) could not be parsed.' if unreadable_completed_outputs else ''),
            ),
            'exact_duplicate_occurrences': _metric(
                exact_duplicate_occurrences, coverage=generation_coverage,
                basis='Repeated normalized title, precondition, steps, and expected-result signatures across parsed completed outputs; candidates only, not a claim that generation removed them.',
                reason=(f'{unreadable_completed_outputs} completed task output(s) could not be parsed.' if unreadable_completed_outputs else ''),
            ),
            'adopted_cases': _metric(
                adopted_case_count,
                basis='Distinct recorded generated case IDs per task, including stable adoption mappings created with saved TestCase rows.',
            ),
            'tracked_adoptions': _metric(
                len(adoptions),
                basis='Persisted generation-task and generated-case ID mappings to actual saved TestCase primary keys.',
            ),
            'unmapped_legacy_adoptions': _metric(
                unmapped_adoptions,
                basis='Recorded adopted case IDs that have no stable saved TestCase mapping; these records are not guessed by title.',
            ),
            'modified_after_adoption': lifecycle_metric(
                modified_count,
                'Mapped TestCase save events record changed fields and before/after digests; updated_at is also checked for later edits.',
            ),
            'risk_delta': _metric(
                None, known=False,
                basis='No baseline and post-generation risk assessment is stored for this project.',
                reason='Risk increase or reduction cannot be calculated from current records.',
            ),
            'executed_cases': lifecycle_metric(
                executed_case_count,
                'Count of mapped TestCase assets with recorded TestRunCase state or TestRunCaseHistory evidence.',
                require_no_moves=True,
            ),
            'linked_defects': lifecycle_metric(
                linked_defect_count,
                'Distinct defects with a stored TestCaseDefectLink or Defect.related_testcase relation to a mapped TestCase; this is association evidence only.',
                require_no_moves=True,
            ),
            'defects_found': _metric(
                None, known=False,
                basis='Stored defect associations do not prove that the generated case discovered the defect.',
                reason='Defect discovery is not attributed to generated cases.',
            ),
            'retained_adopted_cases': lifecycle_metric(
                retained_count,
                'Stable mappings whose actual TestCase row remains available.',
            ),
            'deleted_adopted_cases': lifecycle_metric(
                deleted_count,
                'Stable mappings with a recorded TestCase deletion event in this project; the mapping and deletion evidence remain stored.',
            ),
            'moved_adopted_cases': lifecycle_metric(
                moved_count,
                'Mapped TestCase assets whose latest recorded project is different from the generation project; cross-project details are withheld.',
            ),
            'long_term_retention': _metric(
                None, known=False,
                basis='Current existence and deletion are tracked, but no retention interval or long-term policy is defined.',
                reason='Long-term retention cannot be measured without an agreed time threshold.',
            ),
        },
        'lifecycle': {
            'total': len(lifecycle_items),
            'items': lifecycle_items[:MAX_LIFECYCLE_ITEMS],
            'truncated': len(lifecycle_items) > MAX_LIFECYCLE_ITEMS,
            'unmapped_legacy_count': unmapped_adoptions,
            'basis': 'Only stable mapping rows and stored execution, modification, and defect association evidence are shown. Legacy IDs without a mapping remain unknown.',
        },
    }
