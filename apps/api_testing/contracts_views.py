import hashlib
import json
from itertools import islice

from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.db import models, transaction
from django.utils import timezone

from apps.projects.models import Project
from apps.testcases.models import TestCase
from apps.executions.models import ExecutionJob
from apps.executions.result_events import ResultEventError, ResultEventIngestor

from .contract_runner import (
    MAX_CONTRACT_CASES,
    MAX_CONTRACT_TIMEOUT_SECONDS,
    execute_prepared_contract_run,
    prepare_contract_run,
)
from .contracts import (
    CASE_KINDS,
    materialized_contract_case_ref,
    contract_operations,
    coverage_for_spec,
    diff_contracts,
    generate_contract_cases,
    parse_bounded_limit,
)
from .models import OpenApiContractSpec


def _accessible_contract_projects(user):
    if user is None or not getattr(user, 'is_authenticated', False):
        return Project.objects.none()
    if user.is_staff or user.is_superuser:
        return Project.objects.all()
    return Project.objects.filter(models.Q(owner=user) | models.Q(members=user)).distinct()


class OpenApiContractSpecSerializer(serializers.ModelSerializer):
    created_by = serializers.StringRelatedField(read_only=True)
    document_hash = serializers.CharField(read_only=True)

    class Meta:
        model = OpenApiContractSpec
        fields = '__all__'
        read_only_fields = ('id', 'created_by', 'document_hash', 'created_at', 'updated_at')

    def validate_project(self, value):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not _accessible_contract_projects(user).filter(pk=value.pk).exists():
            raise serializers.ValidationError('项目不存在或无权限')
        return value

    def validate_document(self, value):
        if not isinstance(value, dict) or not isinstance(value.get('paths'), dict):
            raise serializers.ValidationError('document 必须包含 paths 对象')
        try:
            contract_operations(value)
        except ValueError as exc:
            raise serializers.ValidationError({'document': str(exc)}) from exc
        return value


def _contract_result_summary(expected_cases, rows):
    expected_keys = {case['contract_key'] for case in expected_cases}
    rows_by_key = {row['contract_key']: row for row in rows}
    missing_keys = expected_keys - set(rows_by_key)
    skipped = sum(row.get('status') == 'skipped' for row in rows_by_key.values())
    failed = sum(row.get('status') in {'failed', 'blocked'} for row in rows_by_key.values())
    complete = bool(expected_keys) and not missing_keys and skipped == 0
    final_status = 'failed' if failed else 'passed' if complete else 'blocked'
    return {
        'total': len(expected_keys),
        'observed': len(rows_by_key),
        'failed': failed,
        'unmatched': 0,
        'missing': len(missing_keys),
        'skipped': skipped,
        'complete': complete and failed == 0,
    }, final_status


def _reserve_contract_attempt(job_id, spec_id):
    with transaction.atomic():
        job = ExecutionJob.objects.select_for_update().filter(pk=job_id).first()
        if (
            job is None
            or job.status != 'pending'
            or job.final_attempt_id
            or job.attempts.exists()
        ):
            return None
        attempt, created = job.create_attempt(
            attempt_number=1,
            idempotency_key=f'contract-runner-attempt:{spec_id}:{job.pk}',
            dispatch_reserved_at=timezone.now(),
        )
        if not created:
            return None
        ResultEventIngestor.ingest(
            job,
            'run_started',
            {'attempt': attempt.attempt_number},
            idempotency_key=f'contract-runner-start:{spec_id}:{job.pk}',
        )
        return attempt


class OpenApiContractSpecViewSet(viewsets.ModelViewSet):
    serializer_class = OpenApiContractSpecSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        projects = _accessible_contract_projects(self.request.user)
        return OpenApiContractSpec.objects.filter(project__in=projects).select_related('project', 'created_by')

    def perform_create(self, serializer):
        document = serializer.validated_data['document']
        instance = serializer.save(
            created_by=self.request.user,
            document_hash=hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        )
        return instance

    def perform_update(self, serializer):
        document = serializer.validated_data.get('document', serializer.instance.document)
        serializer.save(
            project=serializer.instance.project,
            document_hash=hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        )

    @action(detail=True, methods=['post'])
    def diff(self, request, pk=None):
        current = self.get_object()
        baseline_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(request.data.get('baseline_id'))
        baseline = self.get_queryset().filter(pk=baseline_id, project=current.project).first()
        if baseline is None:
            return Response({'detail': 'baseline_id 不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
        diff = diff_contracts(current, baseline)
        # Only materialized refs pin the owning spec. Legacy operation names
        # alone may match another contract in the same project.
        affected = [(kind, key) for kind in ('removed', 'changed', 'added') for key in diff[kind]]
        refs = {}
        for change, key in affected[:100]:
            for spec in (baseline, current):
                if (spec == baseline and change == 'added') or (spec == current and change == 'removed'):
                    continue
                for kind in CASE_KINDS:
                    refs[materialized_contract_case_ref(spec, key, kind)] = {
                        'change': change, 'operation': key, 'kind': kind, 'spec_id': spec.pk,
                    }
        linked = TestCase.objects.filter(project=current.project, external_ref__in=refs).order_by('pk')
        diff['impact'] = {
            'operation_count': len(affected), 'truncated': len(affected) > 100,
            'cases': [dict(refs[ref], id=pk) for pk, ref in linked.values_list('pk', 'external_ref') if ref in refs],
        }
        return Response(diff)

    @action(detail=True, methods=['get'])
    def coverage(self, request, pk=None):
        return Response(coverage_for_spec(self.get_object()))

    @action(detail=True, methods=['post'], url_path='materialize-cases')
    def materialize_cases(self, request, pk=None):
        spec = self.get_object()
        try:
            limit = parse_bounded_limit(
                request.data.get('limit', 500), default=500, maximum=500,
            )
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        selected_kinds = request.data.get('kinds')
        if selected_kinds and not isinstance(selected_kinds, list):
            return Response({'detail': 'kinds 必须是数组'}, status=status.HTTP_400_BAD_REQUEST)
        cases = generate_contract_cases(spec)
        if selected_kinds:
            cases = [case for case in cases if case.get('kind') in selected_kinds]
        cases = cases[:limit]
        created = []
        updated = []
        for case in cases:
            external_ref = case['external_ref']
            values = {
                'title': f"{case['method']} {case['path']} [{case['kind']}]"[:500],
                'description': json.dumps({
                    'operation_id': case.get('operation_id'),
                    'summary': case.get('summary'),
                    'strategy': case.get('strategy', 'schema-driven'),
                    'source_spec': spec.pk,
                    'spec_version': spec.version,
                    'contract_key': case.get('contract_key'),
                    'case_kind': case.get('case_kind', case.get('kind')),
                }, ensure_ascii=False),
                'preconditions': 'OpenAPI contract generated case',
                'steps': f"{case['method']} {case['path']}",
                'expected_result': '响应符合 OpenAPI contract 且满足测试场景',
                'priority': 'high' if case['kind'] == 'security' else 'medium',
                'test_type': 'security' if case['kind'] == 'security' else 'api',
                'status': 'draft',
                'author': request.user,
            }
            testcase, was_created = TestCase.objects.get_or_create(
                project=spec.project,
                external_ref=external_ref,
                defaults=values,
            )
            if not was_created:
                for key, value in values.items():
                    if key not in {'author'}:
                        setattr(testcase, key, value)
                testcase.save(update_fields=[key for key in values if key != 'author'] + ['updated_at'])
                updated.append({'id': testcase.id, 'external_ref': external_ref})
            else:
                created.append({'id': testcase.id, 'external_ref': external_ref})
        return Response({
            'spec_id': spec.pk,
            'created': created,
            'updated': updated,
            'total': len(created) + len(updated),
            'next_step': '使用这些 TestCase.external_ref 组织测试套件并通过 CI/ExecutionJob 执行',
        })

    @action(detail=True, methods=['post'], url_path='execute')
    def execute_contract(self, request, pk=None):
        spec = self.get_object()
        job = ExecutionJob.objects.filter(pk=request.data.get('job_id'), project=spec.project).first()
        if job is None:
            return Response({'detail': 'job_id 不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
        try:
            selected_kinds = request.data.get('kinds')
            if not isinstance(selected_kinds, list):
                selected_kinds = None
            limit = parse_bounded_limit(
                request.data.get('limit', MAX_CONTRACT_CASES),
                default=MAX_CONTRACT_CASES,
                maximum=MAX_CONTRACT_CASES,
            )
            timeout = request.data.get('timeout', MAX_CONTRACT_TIMEOUT_SECONDS)
            operations = contract_operations(spec.document)
            case_definitions = generate_contract_cases(spec, operations=operations)
            prepared = prepare_contract_run(
                spec,
                base_url=str(request.data.get('base_url') or ''),
                headers=request.data.get('headers') or {},
                kinds=selected_kinds,
                limit=limit,
                timeout=timeout,
                case_definitions=case_definitions,
            )
        except (TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            attempt = _reserve_contract_attempt(job.pk, spec.pk)
        except ResultEventError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if attempt is None:
            return Response(
                {'detail': 'job must be pending and have no existing execution attempts'},
                status=status.HTTP_409_CONFLICT,
            )

        results = execute_prepared_contract_run(prepared)
        try:
            for row in results:
                ResultEventIngestor.ingest(
                    job,
                    'step_finished',
                    {
                        'attempt': attempt.attempt_number,
                        'case_key': row['contract_key'],
                        'step_key': f"contract:{row['case_kind']}",
                        'step_idempotency_key': f"contract-runner-step:{spec.pk}:{job.pk}:{row['contract_key']}",
                        'status': row['status'],
                        'result': row.get('result') or {},
                        'error_message': row.get('error_message', ''),
                        'duration_ms': row.get('duration_ms'),
                    },
                    idempotency_key=f"contract-runner-event:{spec.pk}:{job.pk}:{row['contract_key']}",
                )
            summary, final_status = _contract_result_summary(prepared.cases, results)
            ResultEventIngestor.ingest(
                job,
                'run_finished',
                {
                    'attempt': attempt.attempt_number,
                    'status': final_status,
                    'result': {
                        'contract_spec_id': spec.pk,
                        'contract_version': spec.version,
                        **summary,
                    },
                },
                idempotency_key=f'contract-runner-finish:{spec.pk}:{job.pk}',
            )
        except (TypeError, ValueError, ResultEventError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'spec_id': spec.pk,
            'job_id': job.pk,
            'status': final_status,
            **summary,
            'results': results,
            'coverage': coverage_for_spec(spec, operations=operations, case_definitions=case_definitions),
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='record-results')
    def record_results(self, request, pk=None):
        spec = self.get_object()
        job_id = request.data.get('job_id')
        rows = request.data.get('results')
        if not job_id or not isinstance(rows, list) or not rows:
            return Response(
                {'detail': 'job_id 和非空 results 数组均为必填项'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        job = ExecutionJob.objects.filter(pk=job_id, project=spec.project).first()
        if job is None:
            return Response({'detail': 'job_id 不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
        if job.is_terminal or job.final_attempt_id:
            return Response({'detail': 'job 已有终态结果，请创建新的 job 记录 contract run'}, status=status.HTTP_409_CONFLICT)
        next_attempt_number = (job.attempts.order_by('-attempt_number').values_list('attempt_number', flat=True).first() or 0) + 1
        expected = generate_contract_cases(spec)
        expected_by_key = {}
        for case in expected:
            for key in (case['contract_key'], case['external_ref'], case['legacy_external_ref']):
                expected_by_key[key] = case
        normalized = []
        seen_contract_keys = set()
        for row in rows[:500]:
            if not isinstance(row, dict):
                return Response({'detail': 'results 中每一项必须是对象'}, status=status.HTTP_400_BAD_REQUEST)
            supplied_key = str(row.get('contract_key') or row.get('case_key') or '').strip()
            operation_key = str(row.get('operation_key') or '').strip()
            kind = str(row.get('case_kind') or row.get('kind') or '').strip().lower()
            case = expected_by_key.get(supplied_key)
            if case is None and operation_key and kind:
                case = next(
                    (item for item in expected if item['operation_key'] == operation_key and item['case_kind'] == kind),
                    None,
                )
            if case is None:
                return Response(
                    {'detail': f'contract case 不存在: {supplied_key or operation_key}'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            row_status = str(row.get('status') or '').strip().lower()
            if row_status in {'pass', 'success', 'succeeded', 'completed'}:
                row_status = 'passed'
            if row_status not in {'passed', 'failed', 'blocked', 'skipped'}:
                return Response({'detail': f'不支持的 contract result status: {row_status}'}, status=status.HTTP_400_BAD_REQUEST)
            if case['contract_key'] in seen_contract_keys:
                return Response({'detail': f'contract case 重复: {case["contract_key"]}'}, status=status.HTTP_400_BAD_REQUEST)
            seen_contract_keys.add(case['contract_key'])
            normalized.append((case, row_status, row))

        try:
            start = ResultEventIngestor.ingest(
                job,
                'run_started',
                {'attempt': next_attempt_number},
                idempotency_key=f'contract-run:{spec.pk}:{job.pk}',
            )
            for case, row_status, row in normalized:
                ResultEventIngestor.ingest(
                    job,
                    'step_finished',
                    {
                        'attempt': next_attempt_number,
                        'case_key': case['contract_key'],
                        'step_key': f"contract:{case['case_kind']}",
                        'step_idempotency_key': f"contract-step:{spec.pk}:{job.pk}:{case['contract_key']}",
                        'status': row_status,
                        'result': row.get('result') or {},
                        'error_message': str(row.get('error_message') or '')[:4000],
                        'duration_ms': row.get('duration_ms'),
                    },
                    idempotency_key=f"contract-step-event:{spec.pk}:{job.pk}:{case['contract_key']}",
                )
            result_rows = [
                {'contract_key': case['contract_key'], 'status': row_status}
                for case, row_status, _row in normalized
            ]
            summary, final_status = _contract_result_summary(expected, result_rows)
            ResultEventIngestor.ingest(
                job,
                'run_finished',
                {
                    'attempt': next_attempt_number,
                    'status': final_status,
                    'result': {
                        'contract_spec_id': spec.pk,
                        'contract_version': spec.version,
                        **summary,
                    },
                },
                idempotency_key=f'contract-finish:{spec.pk}:{job.pk}',
            )
        except ResultEventError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'spec_id': spec.pk,
            'job_id': job.pk,
            'created_results': len(normalized),
            'status': final_status,
            'total': summary['total'],
            'missing': summary['missing'],
            'skipped': summary['skipped'],
            'complete': summary['complete'],
            'coverage': coverage_for_spec(spec),
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='generate-cases')
    def generate_cases(self, request, pk=None):
        return Response({'cases': generate_contract_cases(self.get_object())})
