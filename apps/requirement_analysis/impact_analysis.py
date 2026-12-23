import difflib
import re

from django.db.models import Q
from django.db.models.functions import Length, Trim

from apps.projects.models import Project
from apps.requirement_analysis.models import BusinessRequirement, RequirementDocument
from apps.testcases.models import TestCase


MAX_DOCUMENT_TEXT_CHARS = 100_000
MAX_CHANGE_LINES = 100
MAX_LINKED_CASES = 200
MAX_CANDIDATE_CASES = 20
CANDIDATE_MIN_SCORE = 0.10


class ImpactAnalysisError(ValueError):
    """A user-correctable input problem for a read-only impact analysis."""


def visible_project_for_user(user, project_id):
    projects = Project.objects.filter(pk=project_id)
    if not (user.is_staff or user.is_superuser):
        projects = projects.filter(Q(owner_id=user.pk) | Q(members__pk=user.pk))
    return projects.distinct().first()


def list_impact_sources(user, project_id):
    project = visible_project_for_user(user, project_id)
    if project is None:
        return None, []

    documents = RequirementDocument.objects.filter(project=project).only(
        'id', 'title', 'status', 'created_at',
    ).annotate(text_length=Length('extracted_text'), content_length=Length(Trim('extracted_text'))).order_by('-created_at', '-id')
    return project, [{
        'id': document.id,
        'title': document.title,
        'status': document.status,
        'has_text': bool(document.content_length),
        'text_length': document.text_length,
        'created_at': document.created_at,
    } for document in documents]


def _tokens(text):
    tokens = set()
    for word in re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]+', (text or '').casefold()):
        if re.fullmatch(r'[\u4e00-\u9fff]+', word):
            tokens.update(word[index:index + 2] for index in range(max(1, len(word) - 1)))
            if len(word) == 1:
                tokens.add(word)
        else:
            tokens.add(word)
    return tokens


def _candidate_score(changed_tokens, case_tokens):
    if not changed_tokens or not case_tokens:
        return 0.0
    common = len(changed_tokens & case_tokens)
    return common / (len(changed_tokens) + len(case_tokens) - common)


def _text_difference(before_text, after_text):
    before_lines = before_text.splitlines()
    after_lines = after_text.splitlines()
    added = []
    removed = []
    for operation, before_start, before_end, after_start, after_end in difflib.SequenceMatcher(
        a=before_lines, b=after_lines, autojunk=True,
    ).get_opcodes():
        if operation in {'delete', 'replace'}:
            removed.extend(line for line in before_lines[before_start:before_end] if line.strip())
        if operation in {'insert', 'replace'}:
            added.extend(line for line in after_lines[after_start:after_end] if line.strip())
    return {
        'added_count': len(added),
        'removed_count': len(removed),
        'added': added[:MAX_CHANGE_LINES],
        'removed': removed[:MAX_CHANGE_LINES],
        'truncated': len(added) > MAX_CHANGE_LINES or len(removed) > MAX_CHANGE_LINES,
    }


def _linked_cases(documents):
    rows = []
    requirements = BusinessRequirement.objects.filter(
        analysis__document_id__in=[document.pk for document in documents],
    ).select_related('analysis__document').prefetch_related('test_cases').order_by('id')
    for requirement in requirements:
        for case in requirement.test_cases.all():
            rows.append({
                'id': case.pk,
                'case_id': case.case_id,
                'title': case.title,
                'status': case.status,
                'document_id': requirement.analysis.document_id,
                'document_title': requirement.analysis.document.title,
                'requirement_id': requirement.requirement_id,
                'requirement_name': requirement.requirement_name,
            })
    return rows


def _candidate_cases(project, difference):
    changed = [*difference['removed'], *difference['added']]
    if not changed:
        return [], 0, 0, False

    case_queryset = TestCase.objects.filter(project=project)
    source_case_count = case_queryset.count()
    cases = case_queryset.only(
        'id', 'external_ref', 'title', 'description', 'preconditions', 'steps', 'expected_result', 'status',
    ).order_by('id')[:5000]
    candidates = []
    total_candidates = 0
    changed_tokens = [(line, _tokens(line)) for line in changed]
    for case in cases.iterator(chunk_size=100):
        case_tokens = _tokens('\n'.join((case.title, case.description, case.preconditions, case.steps, case.expected_result)))
        matches = []
        best_score = 0.0
        for line, tokens in changed_tokens:
            score = _candidate_score(tokens, case_tokens)
            if score >= CANDIDATE_MIN_SCORE:
                matches.append(line)
                best_score = max(best_score, score)
        if matches:
            total_candidates += 1
            candidates.append({
                'id': case.pk,
                'external_ref': case.external_ref,
                'title': case.title,
                'status': case.status,
                'match_percent': round(best_score * 100),
                'matched_change_lines': matches[:3],
                'classification': 'heuristic_candidate',
            })
    candidates.sort(key=lambda case: (-case['match_percent'], case['id']))
    source_truncated = source_case_count > 5000
    return candidates[:MAX_CANDIDATE_CASES], total_candidates, min(source_case_count, 5000), source_truncated


def _review_suggestions(difference):
    changes = [*difference['removed'], *difference['added']]
    suggestions = []
    rules = [
        (
            'boundary',
            re.compile(r'边界|最大|最小|上限|下限|为空|空值|null|长度|范围|阈值|有效期|超时|重试|锁定|limit|minimum|maximum|empty|boundary|timeout|retry|threshold', re.I),
            'Review boundary values, empty inputs, and values immediately around any stated limit.',
        ),
        (
            'compatibility',
            re.compile(r'兼容|旧版|版本|浏览器|设备|客户端|协议|迁移|字段|兼容性|backward|compatib|legacy|version|browser|client|device|migration', re.I),
            'Review compatibility with existing clients, versions, data shapes, and supported environments.',
        ),
    ]
    for key, pattern, recommendation in rules:
        evidence = [line for line in changes if pattern.search(line)][:3]
        if evidence:
            suggestions.append({
                'kind': key,
                'recommendation': recommendation,
                'evidence': evidence,
                'classification': 'rule_based_suggestion',
                'needs_confirmation': True,
            })
    return suggestions


def analyze_document_impact(user, project_id, before_document_id, after_document_id):
    project = visible_project_for_user(user, project_id)
    if project is None:
        return None

    documents = list(RequirementDocument.objects.filter(
        project=project,
        pk__in=[before_document_id, after_document_id],
    ).only('id', 'title', 'extracted_text'))
    documents_by_id = {document.pk: document for document in documents}
    before = documents_by_id.get(before_document_id)
    after = documents_by_id.get(after_document_id)
    if before is None or after is None:
        return None

    before_text = before.extracted_text or ''
    after_text = after.extracted_text or ''
    if not before_text.strip() or not after_text.strip():
        raise ImpactAnalysisError('Both selected documents must have extracted text.')
    if len(before_text) > MAX_DOCUMENT_TEXT_CHARS or len(after_text) > MAX_DOCUMENT_TEXT_CHARS:
        raise ImpactAnalysisError('A selected document exceeds the local impact-analysis text limit.')

    difference = _text_difference(before_text, after_text)
    linked = _linked_cases([before, after])
    # Recorded trace links are facts about the document, not a prediction that
    # every changed line invalidates every linked case or execution.
    from apps.executions.models import ExecutionJob
    source_ids = [before.pk, after.pk]
    manual = TestCase.objects.filter(
        project=project, requirement_links__requirement__analysis__document_id__in=source_ids,
    ).distinct().order_by('pk')
    jobs = ExecutionJob.objects.filter(
        project=project, requirement_links__requirement__analysis__document_id__in=source_ids,
    ).distinct().order_by('-pk')
    candidates, candidate_total, candidate_scan_count, candidate_source_truncated = _candidate_cases(project, difference)
    suggestions = _review_suggestions(difference)
    changes = [
        *({'kind': 'removed', 'text': line} for line in difference['removed']),
        *({'kind': 'added', 'text': line} for line in difference['added']),
    ]
    candidate_ids_by_change = {case['id']: case['matched_change_lines'] for case in candidates}
    review_draft = {
        'status': 'needs_human_review',
        'summary': f"{difference['added_count']} added and {difference['removed_count']} removed non-empty lines.",
        'change_items': [{
            **change,
            'candidate_case_ids': [
                case_id for case_id, evidence in candidate_ids_by_change.items()
                if change['text'] in evidence
            ],
            'needs_confirmation': True,
        } for change in changes],
        'regression_plan': {
            'explicitly_linked_generated_case_ids': list(dict.fromkeys(
                case['case_id'] for case in linked
            )),
            'candidate_project_case_ids': [case['id'] for case in candidates],
            'steps': [
                'Review each added and removed requirement line.',
                'Confirm which explicit links and heuristic candidate cases still apply.',
                'Add or revise regression coverage only after a reviewer confirms the scope.',
            ],
        },
        'automatic_asset_changes': False,
    }

    return {
        'project': {'id': project.pk, 'name': project.name},
        'documents': {
            'before': {'id': before.pk, 'title': before.title},
            'after': {'id': after.pk, 'title': after.title},
        },
        'difference': difference,
        'manual_links': {'total': manual.count(), 'items': list(manual.values('id', 'title')[:MAX_LINKED_CASES])},
        'execution_links': {'total': jobs.count(), 'items': list(jobs.values('id', 'source_type', 'status')[:MAX_LINKED_CASES])},
        'explicitly_linked_cases': {
            'items': linked[:MAX_LINKED_CASES],
            'total': len(linked),
            'truncated': len(linked) > MAX_LINKED_CASES,
            'basis': 'GeneratedTestCase.requirement is a stored foreign-key relation to a requirement in one of the selected documents.',
        },
        'candidate_cases': {
            'items': candidates,
            'total': candidate_total,
            'total_is_lower_bound': candidate_source_truncated,
            'scanned_project_cases': candidate_scan_count,
            'truncated': candidate_total > len(candidates) or candidate_source_truncated,
            'basis': 'Heuristic token overlap with changed lines; this is not a stored requirement-to-case link.',
        },
        'suggestions': suggestions,
        'review_draft': review_draft,
    }
