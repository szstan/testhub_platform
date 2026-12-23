from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, viewsets, status, filters
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.pagination import PageNumberPagination
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError, NotFound
from django_filters.rest_framework import DjangoFilterBackend
from django.utils import timezone
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.db.models import BigIntegerField, CharField, Count, Max, Min, Q, Sum, Value
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce
from apps.projects.access import user_can_write_project, writable_projects
from apps.projects.models import Project, ProjectMember
from .models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionBuild,
    ExecutionDataMatrix,
    ExecutionDataset,
    ExecutionDefectLink,
    ExecutionEvent,
    ExecutionFixture,
    ExecutionFixtureAudit,
    ExecutionJob,
    ExecutionJobVariant,
    ExecutionNotificationEvent,
    ExecutionNotificationSubscription,
    ExecutionPluginManifest,
    ExecutionProfile,
    ExecutionQualityGateEvaluation,
    ExecutionRetryPolicy,
    ExecutionSourceBinding,
    ExecutionFailureReview,
    ExecutionFailureReviewAudit,
    ExecutionAISuggestion,
    ExecutionAISuggestionAudit,
    ExecutionRequirementLink,
    WebhookEvent,
    ExecutionStepResult,
    IdempotencyConflict,
    RequirementTestCaseLink,
    TestCaseDefectLink,
    TestCaseRevision,
    TestPlan,
    TestRun,
    TestRunCase,
    TestRunCaseHistory,
)
from .serializers import (
    ExecutionArtifactSerializer,
    ExecutionAttemptSerializer,
    ExecutionBuildSerializer,
    ExecutionDataMatrixSerializer,
    ExecutionDatasetSerializer,
    ExecutionDefectLinkSerializer,
    ExecutionEventSerializer,
    ExecutionFixtureSerializer,
    ExecutionFixtureAuditSerializer,
    ExecutionJobSerializer,
    ExecutionJobVariantSerializer,
    ExecutionNotificationEventSerializer,
    ExecutionNotificationSubscriptionSerializer,
    ExecutionPluginManifestSerializer,
    ExecutionProfileSerializer,
    ExecutionQualityGateEvaluationSerializer,
    ExecutionRetryPolicySerializer,
    ExecutionSourceBindingSerializer,
    ExecutionAISuggestionSerializer,
    ExecutionFailureReviewSerializer,
    ExecutionFailureReviewAuditSerializer,
    ExecutionAISuggestionAuditSerializer,
    ExecutionRequirementLinkSerializer,
    ExecutionStepResultSerializer,
    WebhookEventSerializer,
    RequirementTestCaseLinkSerializer,
    TestCaseDefectLinkSerializer,
    TestCaseRevisionSerializer,
    TestPlanSerializer,
    TestRunSerializer,
    TestRunCaseSerializer,
    TestPlanDetailSerializer,
    TestRunCaseDetailSerializer,
    TestRunCaseHistorySerializer,
    accessible_execution_projects,
)
from .state_machine import InvalidExecutionTransition
from .adapters import AdapterConflict, UnsupportedExecutorError, get_executor_adapter
from .result_events import ResultEventError, ResultEventIngestor, redact_result_payload, redact_result_text
from .run_comparison import compare_jobs, evaluate_release_gate
from .failure_intelligence import (
    FailureAIUnavailable,
    FailureClusterNotFound,
    analyze_job_failures,
    failure_cluster_case_keys,
    suggest_failure_classification,
)
from .ci import WebhookVerificationError, process_webhook, verify_webhook_request
from . import openapi as contracts
from .result_import import ResultImportError, import_results
from .policies import (
    AISuggestionDisabled,
    GovernanceConflict,
    check_dispatch_governance,
    record_ai_suggestion,
    review_ai_suggestion,
)
from apps.testcases.models import TestCase
from apps.projects.models import Project
from apps.requirement_analysis.models import BusinessRequirement
from apps.defects.models import Defect
from apps.users.models import User
from apps.users.permissions import CIServiceTokenPermission
from apps.users.serializers import UserSimpleSerializer


def _integer_parameter(params, name, *, default=None, minimum=1, maximum=2 ** 63 - 1, required=False):
    value = params.get(name)
    if value is None:
        if required:
            raise ValidationError({name: '参数不能为空'})
        return default
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, str))
        or not str(value).isascii()
        or not str(value).isdecimal()
        or len(str(value)) > 19
    ):
        raise ValidationError({name: '参数必须为有效整数'})
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValidationError({name: f'参数必须在 {minimum} 到 {maximum} 之间'})
    return number


def _ensure_project_write(user, project, detail='没有权限管理该项目'):
    if project is None or not user_can_write_project(user, project):
        raise PermissionDenied(detail)


def _ensure_global_or_project_write(user, project, detail='没有权限管理该项目'):
    if project is None:
        if not getattr(user, 'is_staff', False) and not getattr(user, 'is_superuser', False):
            raise PermissionDenied(detail)
        return
    _ensure_project_write(user, project, detail)


class ExecutionPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100

    def get_page_size(self, request):
        return _integer_parameter(
            request.query_params, 'page_size', default=self.page_size, maximum=self.max_page_size,
        )


def get_accessible_projects(user):
    if user is None or not getattr(user, 'is_authenticated', False):
        return Project.objects.none()
    if user.is_staff or user.is_superuser:
        return Project.objects.all()
    return Project.objects.filter(
        Q(owner=user) | Q(members=user)
    ).distinct()

class ResultImportView(APIView):
    """Import JUnit or Allure results into one idempotent CI execution job."""

    permission_classes = [IsAuthenticated, CIServiceTokenPermission]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @extend_schema(
        request={'multipart/form-data': contracts.CIResultUploadSerializer},
        responses={200: contracts.CIImportReceiptSerializer, 201: contracts.CIImportReceiptSerializer,
                   400: OpenApiTypes.OBJECT, 403: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        project_id = _integer_parameter(request.data, 'project_id', required=True)
        result_format = request.data.get('format')
        external_run_id = request.data.get('external_run_id')
        build_reference = request.data.get('build_reference', '')
        uploaded = request.FILES.get('file')
        if not project_id or not result_format or not external_run_id or uploaded is None:
            return Response(
                {'detail': 'project_id、format、external_run_id 和 file 均为必填项'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if getattr(request.auth, 'project_id', None) and int(project_id) != request.auth.project_id:
            return Response({'detail': 'CI token 无权访问该项目'}, status=status.HTTP_403_FORBIDDEN)
        project = accessible_execution_projects(request.user).filter(pk=project_id).first()
        if project is None:
            return Response({'detail': '项目不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
        payload = uploaded.read(20 * 1024 * 1024 + 1)
        try:
            summary = import_results(
                project=project,
                payload=payload,
                result_format=result_format,
                external_run_id=external_run_id,
                requested_by=request.user,
                build_reference=build_reference,
                filename=uploaded.name,
            )
        except ResultImportError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                'job_id': summary.job.id,
                'created': summary.created,
                'format': summary.format,
                'external_run_id': summary.external_run_id,
                'total': summary.total,
                'passed': summary.passed,
                'failed': summary.failed,
                'skipped': summary.skipped,
                'matched': summary.matched,
                'unmatched': summary.unmatched,
                'status': summary.job.final_status or summary.job.status,
            },
            status=status.HTTP_201_CREATED if summary.created else status.HTTP_200_OK,
        )


class ExecutionMetricsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=[contracts.ExecutionMetricsQuerySerializer],
                   responses={200: contracts.ExecutionMetricsSerializer, 400: OpenApiTypes.OBJECT})
    def get(self, request):
        days = _integer_parameter(request.query_params, 'days', default=30, maximum=365)
        since = timezone.now() - timedelta(days=days)
        projects = accessible_execution_projects(request.user)
        project_id = _integer_parameter(request.query_params, 'project')
        if project_id is not None:
            projects = projects.filter(pk=project_id)
        jobs_queryset = ExecutionJob.objects.filter(
            project__in=projects, created_at__gte=since,
        ).order_by()
        total_jobs = jobs_queryset.count()
        ci_summary = jobs_queryset.filter(source_type='ci').annotate(
            unmatched_count=Coalesce(
                Cast(KeyTextTransform('unmatched', 'result'), BigIntegerField()),
                Value(0), output_field=BigIntegerField(),
            ),
        ).aggregate(
            total=Count('pk'),
            associated=Count('pk', filter=Q(unmatched_count=0)),
            unmatched=Sum('unmatched_count', default=0),
        )
        evaluations = ExecutionQualityGateEvaluation.objects.filter(
            job__in=jobs_queryset.values('pk'), stage='release',
        ).aggregate(total=Count('pk'), passed=Count('pk', filter=Q(passed=True)))
        failure_categories = dict(
            ExecutionFailureReview.objects.filter(job__in=jobs_queryset.values('pk'))
            .order_by().values('category').annotate(total=Count('pk'))
            .values_list('category', 'total')
        )
        from apps.quality_intelligence.models import QualityTestProfile
        flaky_count = QualityTestProfile.objects.filter(
            project_type='PROJECT',
            project_id__in=projects.annotate(scope_id=Cast('pk', CharField())).values('scope_id'),
            reliability_status='FLAKY',
        ).count()

        recent_runs = [
            {
                'id': job.pk,
                'project': job.project_id,
                'source_type': job.source_type,
                'source_id': job.source_id,
                'build_reference': job.build_reference,
                'status': job.final_status or job.status,
                'quality_gate': redact_result_payload(job.quality_gate_result or {}),
                'created_at': job.created_at,
                'finished_at': job.finished_at,
                'error_message': redact_result_payload(job.error_message or '')[:512],
            }
            for job in jobs_queryset.order_by('-created_at', '-pk').only(
                'pk', 'project_id', 'source_type', 'source_id', 'build_reference',
                'final_status', 'status', 'quality_gate_result', 'created_at',
                'finished_at', 'error_message',
            )[:10]
        ]
        route_readiness = {}
        for source_type in ('api', 'ui', 'app', 'performance'):
            try:
                adapter = get_executor_adapter(source_type)
                dispatcher = getattr(adapter, 'dispatcher', None)
                supports = getattr(dispatcher, 'supports', None)
                route_readiness[source_type] = bool(callable(supports) and supports(source_type))
            except UnsupportedExecutorError:
                route_readiness[source_type] = False

        binding_counts = dict.fromkeys(('api', 'ui', 'app', 'performance'), 0)
        binding_counts.update(dict(
            ExecutionSourceBinding.objects.filter(project__in=projects, enabled=True)
            .order_by().values('source_type').annotate(total=Count('pk'))
            .values_list('source_type', 'total')
        ))
        last_webhook = WebhookEvent.objects.filter(
            profile__project__in=projects,
        ).only('pk', 'provider', 'status', 'received_at', 'job_id').order_by('-received_at', '-pk').first()
        last_ci_job = ExecutionJob.objects.filter(
            project__in=projects,
            source_type='ci',
        ).only('pk', 'final_status', 'status', 'created_at', 'finished_at').order_by('-created_at', '-pk').first()
        integration_health = {
            'webhook_profiles': ExecutionProfile.objects.filter(
                project__in=projects,
                webhook_enabled=True,
            ).count(),
            'last_webhook': {
                'id': last_webhook.pk,
                'provider': last_webhook.provider,
                'status': last_webhook.status,
                'received_at': last_webhook.received_at,
                'job_id': last_webhook.job_id,
            } if last_webhook else None,
            'last_ci_job': {
                'id': last_ci_job.pk,
                'status': last_ci_job.final_status or last_ci_job.status,
                'created_at': last_ci_job.created_at,
                'finished_at': last_ci_job.finished_at,
            } if last_ci_job else None,
        }
        from apps.quality_intelligence.models import QualityEvidence, QualityFailure, QualityFailureCluster, QualityRun
        from apps.quality_intelligence.permissions import quality_project_filter
        all_jobs = ExecutionJob.objects.filter(project__in=projects)
        artifact_scope = Q(job__project__in=projects) | Q(attempt__job__project__in=projects) | Q(step_result__attempt__job__project__in=projects)
        artifact_queryset = ExecutionArtifact.objects.filter(artifact_scope).distinct()
        artifact_summary = artifact_queryset.aggregate(
            count=Count('id'),
            bytes=Sum('size_bytes'),
            oldest=Min('created_at'),
            latest=Max('created_at'),
        )
        now = timezone.now()
        quality_runs_visible = quality_project_filter(QualityRun.objects.all(), request.user)
        unmapped_quality_runs = 0
        if project_id:
            mapped_run_filter = Q(project_type='PROJECT', project_id=str(project_id))
            quality_runs = quality_runs_visible.filter(mapped_run_filter)
            unmapped_quality_runs = quality_runs_visible.exclude(mapped_run_filter).count()
        else:
            quality_runs = quality_runs_visible
        quality_run_count = quality_runs.count()
        quality_evidence_count = QualityEvidence.objects.filter(run__in=quality_runs).count()
        quality_failure_count = QualityFailure.objects.filter(run__in=quality_runs).count()
        clusters_visible = quality_project_filter(QualityFailureCluster.objects.all(), request.user)
        unmapped_quality_clusters = 0
        if project_id:
            mapped_cluster_filter = Q(mapped_project_id=project_id) | Q(project_type='PROJECT', project_id=str(project_id))
            quality_cluster_count = clusters_visible.filter(mapped_cluster_filter).count()
            unmapped_quality_clusters = clusters_visible.exclude(mapped_cluster_filter).count()
        else:
            quality_cluster_count = clusters_visible.count()
        scale = {
            'execution_jobs': all_jobs.count(),
            'execution_artifacts': int(artifact_summary['count'] or 0),
            'execution_artifact_bytes': int(artifact_summary['bytes'] or 0),
            'expired_execution_artifacts': artifact_queryset.filter(retention_until__isnull=False, retention_until__lt=now).count(),
            'execution_oldest_created_at': artifact_summary['oldest'],
            'execution_latest_created_at': artifact_summary['latest'],
            'quality_runs': quality_run_count,
            'quality_evidence': quality_evidence_count,
            'quality_failures': quality_failure_count,
            'quality_failure_clusters': quality_cluster_count,
            'unmapped_quality_runs': unmapped_quality_runs,
            'unmapped_quality_clusters': unmapped_quality_clusters,
            'thresholds': {
                'execution_jobs': getattr(settings, 'EXECUTION_SCALE_WARNING_JOBS', 100000),
                'execution_artifacts': getattr(settings, 'EXECUTION_SCALE_WARNING_ARTIFACTS', 100000),
                'execution_artifact_bytes': getattr(settings, 'EXECUTION_SCALE_WARNING_ARTIFACT_BYTES', 107374182400),
                'quality_runs': getattr(settings, 'QI_SCALE_WARNING_RUNS', 100000),
                'quality_evidence': getattr(settings, 'QI_SCALE_WARNING_EVIDENCE', 250000),
            },
        }
        scale['warnings'] = [
            key for key, value in (
                ('execution_jobs', scale['execution_jobs']),
                ('execution_artifacts', scale['execution_artifacts']),
                ('execution_artifact_bytes', scale['execution_artifact_bytes']),
                ('quality_runs', scale['quality_runs']),
                ('quality_evidence', scale['quality_evidence']),
            ) if value >= scale['thresholds'][key]
        ]
        return Response({
            'window_days': days,
            'total_jobs': total_jobs,
            'ci_jobs': ci_summary['total'],
            'ci_association_rate': round(ci_summary['associated'] / ci_summary['total'] * 100, 2) if ci_summary['total'] else 0,
            'unmatched_results': ci_summary['unmatched'],
            'gate_evaluations': evaluations['total'],
            'gate_pass_rate': round(evaluations['passed'] / evaluations['total'] * 100, 2) if evaluations['total'] else 0,
            'failure_categories': failure_categories,
            'flaky_profiles': flaky_count,
            'recent_runs': recent_runs,
            'route_readiness': route_readiness,
            'enabled_bindings': binding_counts,
            'integration_health': integration_health,
            'scale': scale,
        })


_EVIDENCE_MAX_OFFSET = 100_000


class ExecutionEvidenceExplorerView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=contracts.EVIDENCE_FILTERS,
                   responses={200: contracts.EvidenceExplorerSerializer, 400: OpenApiTypes.OBJECT,
                              404: OpenApiTypes.OBJECT})
    def get(self, request):
        params = request.query_params
        project_id = _integer_parameter(params, 'project')
        job_id = _integer_parameter(params, 'job')
        attempt_id = _integer_parameter(params, 'attempt')
        quality_run_id = _integer_parameter(params, 'quality_run')
        limit = _integer_parameter(params, 'limit', default=100, maximum=200)
        page_size = _integer_parameter(params, 'page_size', default=limit, maximum=200)
        page = _integer_parameter(params, 'page', default=1, maximum=1000000)
        artifact_page = _integer_parameter(params, 'artifact_page', default=page, maximum=1000000)
        quality_page = _integer_parameter(params, 'quality_page', default=page, maximum=1000000)
        artifact_size = _integer_parameter(params, 'artifact_page_size', default=page_size, maximum=200)
        quality_size = _integer_parameter(params, 'quality_page_size', default=page_size, maximum=200)
        artifact_offset = (artifact_page - 1) * artifact_size
        quality_offset = (quality_page - 1) * quality_size
        if artifact_offset > _EVIDENCE_MAX_OFFSET or quality_offset > _EVIDENCE_MAX_OFFSET:
            raise ValidationError({'page': 'Requested evidence page exceeds the scan limit; narrow the filters'})
        accessible = accessible_execution_projects(request.user)
        if project_id is not None:
            if not accessible.filter(pk=project_id).exists():
                return Response({'detail': '项目不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
            accessible = accessible.filter(pk=project_id)
        artifact_query = ExecutionArtifact.objects.filter(
            Q(job__project__in=accessible)
            | Q(attempt__job__project__in=accessible)
            | Q(step_result__attempt__job__project__in=accessible)
        ).filter(
            Q(job__isnull=True) | Q(job__project__in=accessible),
            Q(attempt__isnull=True) | Q(attempt__job__project__in=accessible),
            Q(step_result__isnull=True) | Q(step_result__attempt__job__project__in=accessible),
        ).distinct()
        if job_id is not None:
            artifact_query = artifact_query.filter(
                Q(job_id=job_id) | Q(attempt__job_id=job_id) | Q(step_result__attempt__job_id=job_id),
            )
        if attempt_id is not None:
            artifact_query = artifact_query.filter(Q(attempt_id=attempt_id) | Q(step_result__attempt_id=attempt_id))
        if params.get('case_key'):
            artifact_query = artifact_query.filter(step_result__case_key=params['case_key'])
        # These filters intentionally have separate vocabularies/tables.
        if params.get('media_type'):
            artifact_query = artifact_query.filter(media_type=params['media_type'])
        artifact_total = artifact_query.count()
        artifacts = (
            list(artifact_query.order_by('-created_at', '-pk')[artifact_offset:artifact_offset + artifact_size])
            if artifact_offset < artifact_total else []
        )

        quality_rows, quality_total = [], 0
        if getattr(settings, 'QUALITY_INTELLIGENCE_ENABLED', False):
            from apps.quality_intelligence.models import QualityEvidence, QualityRun
            from apps.quality_intelligence.permissions import quality_project_filter
            from apps.quality_intelligence.serializers import QualityEvidenceSerializer
            runs = quality_project_filter(QualityRun.objects.all(), request.user)
            if project_id is not None:
                runs = runs.filter(project_type='PROJECT', project_id=str(project_id))
            if quality_run_id is not None:
                runs = runs.filter(pk=quality_run_id)
            evidence_query = QualityEvidence.objects.filter(run__in=runs)
            if params.get('evidence_type'):
                evidence_query = evidence_query.filter(evidence_type=params['evidence_type'])
            if params.get('availability'):
                evidence_query = evidence_query.filter(availability=params['availability'])
            quality_total = evidence_query.count()
            if quality_offset < quality_total:
                quality_rows = QualityEvidenceSerializer(
                    evidence_query.order_by('-created_at', '-pk')[quality_offset:quality_offset + quality_size], many=True,
                ).data

        return Response({
            'execution_artifacts': ExecutionArtifactSerializer(artifacts, many=True).data,
            'quality_evidence': quality_rows,
            'counts': {'execution_artifacts': artifact_total, 'quality_evidence': quality_total},
            'pagination': {
                'execution_artifacts': {
                    'total': artifact_total, 'page': artifact_page, 'page_size': artifact_size,
                    'has_next': artifact_offset + len(artifacts) < artifact_total,
                },
                'quality_evidence': {
                    'total': quality_total, 'page': quality_page, 'page_size': quality_size,
                    'has_next': (quality_page - 1) * quality_size + len(quality_rows) < quality_total,
                },
            },
        })


class TestPlanViewSet(viewsets.ModelViewSet):
    """
    测试计划视图集
    """
    __test__ = False
    queryset = TestPlan.objects.select_related('version', 'creator').prefetch_related(
        'projects', 'assignees',
    ).order_by('-created_at')
    serializer_class = TestPlanSerializer

    def get_queryset(self):
        return self.queryset.filter(
            projects__in=get_accessible_projects(self.request.user)
        ).distinct()

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return TestPlanDetailSerializer
        return TestPlanSerializer

    def _eligible_assignee_ids(self, project_ids, candidate_ids=None):
        project_ids = set(project_ids)
        if not project_ids:
            return set()
        candidate_ids = None if candidate_ids is None else set(candidate_ids)
        accessible_by_user = {}

        for project_id, owner_id in Project.objects.filter(pk__in=project_ids).values_list('pk', 'owner_id'):
            if candidate_ids is None or owner_id in candidate_ids:
                accessible_by_user.setdefault(owner_id, set()).add(project_id)

        memberships = ProjectMember.objects.filter(project_id__in=project_ids)
        if candidate_ids is not None:
            memberships = memberships.filter(user_id__in=candidate_ids)
        for project_id, user_id in memberships.values_list('project_id', 'user_id'):
            accessible_by_user.setdefault(user_id, set()).add(project_id)

        eligible_ids = {
            user_id for user_id, accessible_ids in accessible_by_user.items()
            if project_ids.issubset(accessible_ids)
        }
        privileged_users = User.objects.filter(is_active=True).filter(
            Q(is_staff=True) | Q(is_superuser=True)
        )
        if candidate_ids is not None:
            privileged_users = privileged_users.filter(pk__in=candidate_ids)
        eligible_ids.update(privileged_users.values_list('pk', flat=True))
        return set(User.objects.filter(is_active=True, pk__in=eligible_ids).values_list('pk', flat=True))

    def _validate_assignee_users(self, users, project_ids):
        requested_ids = {user.pk for user in users}
        if not requested_ids:
            return
        eligible_ids = self._eligible_assignee_ids(project_ids, requested_ids)
        if eligible_ids != requested_ids:
            raise ValidationError({'assignees': '指派用户必须能访问全部所选项目'})

    @action(detail=False, methods=['get'], url_path='eligible-assignees')
    def eligible_assignees(self, request):
        raw_project_ids = request.query_params.getlist('project_ids')
        if not raw_project_ids:
            return Response([])
        project_ids = self._validate_project_ids(raw_project_ids)
        assignees = User.objects.filter(
            is_active=True, pk__in=self._eligible_assignee_ids(project_ids),
        ).order_by('username', 'pk')
        return Response(UserSimpleSerializer(assignees, many=True).data)

    def _validate_project_ids(self, project_ids):
        try:
            requested_ids = {int(project_id) for project_id in project_ids}
        except (TypeError, ValueError):
            raise ValidationError({'projects': '项目 ID 格式错误'})

        accessible_ids = set(
            writable_projects(self.request.user).filter(pk__in=requested_ids).values_list('id', flat=True)
        )
        if not requested_ids.issubset(accessible_ids):
            raise PermissionDenied('没有权限修改部分项目')
        return requested_ids

    def _validate_version(self, version, project_ids):
        if version is None:
            return
        requested_ids = {int(project_id) for project_id in project_ids}
        covered_ids = set(version.projects.filter(pk__in=requested_ids).values_list('pk', flat=True))
        if not requested_ids or covered_ids != requested_ids:
            raise ValidationError({'version': '版本必须关联全部所选项目'})

    def _resolve_version(self, version_id):
        if version_id in (None, ''):
            return None
        from apps.versions.models import Version
        try:
            return Version.objects.select_for_update().get(pk=version_id)
        except (Version.DoesNotExist, TypeError, ValueError, OverflowError):
            raise ValidationError({'version': '版本不存在或 ID 无效'})

    def _ensure_current_plan_write(self, plan):
        self._validate_project_ids(list(plan.projects.values_list('pk', flat=True)))

    def _lock_current_plan(self, plan_id):
        current = TestPlan.objects.select_for_update().filter(pk=plan_id).first()
        if current is None:
            raise NotFound()
        return current

    @transaction.atomic
    def perform_destroy(self, instance):
        current = self._lock_current_plan(instance.pk)
        self._ensure_current_plan_write(current)
        current.delete()

    def _reject_result_removal(self):
        raise ValidationError({
            'testcases': '计划已有执行结果或历史，不能通过编辑移除这些项目或用例；请保留原计划并创建新计划。',
        })

    def _ensure_plan_results_retained(self, removed_run_ids):
        from apps.reports.models import TestReport

        if not removed_run_ids:
            return
        # Use current reads even under MySQL REPEATABLE READ. Avoid locking the
        # nullable side of a report/history outer join.
        if TestRun.objects.select_for_update().filter(pk__in=removed_run_ids).filter(
            ~Q(status='untested') | Q(started_at__isnull=False) | Q(completed_at__isnull=False),
        ).exists() or TestReport.objects.select_for_update().filter(execution_id__in=removed_run_ids).exists():
            self._reject_result_removal()

    def _remove_unexecuted_cases(self, candidates):
        # Materialize and lock the exact deletion set *before* looking for results.
        # A writer which got there first must finish before this check; a later
        # writer will find no case after the plan transaction commits.
        ids = list(candidates.select_for_update().order_by('pk').values_list('pk', flat=True))
        if not ids:
            return
        rows = TestRunCase.objects.filter(pk__in=ids)
        recorded = (
            ~Q(status='untested') | Q(executed_at__isnull=False) | Q(executed_by__isnull=False)
            | ~Q(actual_result='') | ~Q(comments='') | ~Q(defects=[])
            | Q(elapsed_time__isnull=False)
        )
        if rows.select_for_update().filter(recorded).exists() or (
            TestRunCaseHistory.objects.select_for_update().filter(run_case_id__in=ids).exists()
        ):
            self._reject_result_removal()
        rows.delete()

    def _sync_test_runs(self, test_plan, project_ids, testcase_ids):
        # Lock in parent -> run -> case order. Both callers are atomic.
        runs = list(test_plan.test_runs.select_for_update().order_by('pk'))
        valid_projects = list(
            Project.objects.filter(id__in=project_ids).filter(
                id__in=get_accessible_projects(self.request.user).values('id')
            )
        )
        valid_project_ids = [project.id for project in valid_projects]
        test_plan.projects.set(valid_project_ids)

        testcase_queryset = TestCase.objects.filter(
            id__in=testcase_ids,
            project_id__in=valid_project_ids
        ).select_related('project')
        removed_run_ids = [run.pk for run in runs if run.project_id not in valid_project_ids]
        self._ensure_plan_results_retained(removed_run_ids)
        if removed_run_ids:
            self._remove_unexecuted_cases(TestRunCase.objects.filter(test_run_id__in=removed_run_ids))
            TestRun.objects.filter(pk__in=removed_run_ids).delete()
        existing_runs = {run.project_id: run for run in runs if run.project_id in valid_project_ids}

        for project in valid_projects:
            test_run = existing_runs.get(project.id)
            if not test_run:
                test_run = TestRun.objects.create(
                    name=f"{test_plan.name} - {project.name} Execution",
                    test_plan=test_plan,
                    project=project,
                    version=test_plan.version,
                    creator=test_plan.creator,
                    assignee=test_plan.creator
                )
                existing_runs[project.id] = test_run
            else:
                test_run.name = f"{test_plan.name} - {project.name} Execution"
                test_run.version = test_plan.version
                test_run.save(update_fields=['name', 'version', 'updated_at'])

            run_testcases = [testcase for testcase in testcase_queryset if testcase.project_id == project.id]
            self._remove_unexecuted_cases(TestRunCase.objects.filter(test_run=test_run).exclude(
                testcase_id__in=[testcase.id for testcase in run_testcases]
            ))

            # TestRunCase is the through table. A subsequent testcases.set()
            # could delete rows outside the checked set, so only insert missing ids.
            existing_case_ids = set(
                TestRunCase.objects.select_for_update().filter(test_run=test_run)
                .order_by('pk').values_list('testcase_id', flat=True)
            )
            new_cases = [
                TestRunCase(
                    test_run=test_run,
                    testcase=testcase,
                    priority=testcase.priority
                )
                for testcase in run_testcases
                if testcase.id not in existing_case_ids
            ]
            if new_cases:
                TestRunCase.objects.bulk_create(new_cases)

    @transaction.atomic
    def perform_create(self, serializer):
        project_ids = self.request.data.get('projects', [])
        testcase_ids = self.request.data.get('testcases', [])
        project_ids = self._validate_project_ids(project_ids)
        if 'assignees' in serializer.validated_data:
            self._validate_assignee_users(serializer.validated_data['assignees'], project_ids)
        version = self._resolve_version(self.request.data.get('version'))
        self._validate_version(version, project_ids)
        test_plan = serializer.save(creator=self.request.user, version=version)
        self._sync_test_runs(test_plan, project_ids, testcase_ids)

    @action(detail=False, methods=['get'])
    def testcases_by_projects(self, request):
        """
        根据项目获取测试用例
        """
        project_ids = request.query_params.getlist('project_ids')
        if not project_ids:
            return Response({
                'error': '请先选择项目',
                'detail': '请先选择项目后再选择测试用例'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        try:
            # 过滤数字字符串和空值
            project_ids = [int(pid) for pid in project_ids if pid and pid.isdigit()]
            
            if not project_ids:
                return Response({
                    'error': '无效的项目 ID',
                    'detail': '请选择有效的项目'
                }, status=status.HTTP_400_BAD_REQUEST)
            
            # 获取指定项目的测试用例
            testcases = TestCase.objects.filter(
                project_id__in=project_ids,
                status__in=['draft', 'active']  # 包含草稿和激活状态的测试用例
            ).filter(
                project_id__in=get_accessible_projects(request.user).values('id')
            ).values('id', 'title', 'priority', 'test_type', 'project__name')
            
            return Response({
                'results': list(testcases)
            })
            
        except ValueError:
            return Response({
                'error': '项目 ID 格式错误',
                'detail': '请提供有效的项目 ID'
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({
                'error': '获取测试用例失败',
                'detail': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @transaction.atomic
    def perform_update(self, serializer):
        # Lock before deriving retained relations or allocating child run changes.
        current_plan = self._lock_current_plan(serializer.instance.pk)
        self._ensure_current_plan_write(current_plan)
        serializer.instance = current_plan
        version = self._resolve_version(
            self.request.data.get('version') if 'version' in self.request.data else current_plan.version_id
        )
        project_ids = (
            self.request.data.get('projects') or [] if 'projects' in self.request.data
            else list(current_plan.projects.values_list('id', flat=True))
        )
        testcase_ids = (
            self.request.data.get('testcases') or [] if 'testcases' in self.request.data
            else list(current_plan.test_runs.values_list('run_cases__testcase_id', flat=True).distinct())
        )
        project_ids = self._validate_project_ids(project_ids)
        assignees = serializer.validated_data.get('assignees', current_plan.assignees.all())
        self._validate_assignee_users(assignees, project_ids)
        self._validate_version(version, project_ids)
        test_plan = serializer.save(version=version)
        self._sync_test_runs(test_plan, project_ids, testcase_ids)


class TestRunViewSet(viewsets.ModelViewSet):
    """
    测试执行视图集
    """
    queryset = TestRun.objects.all().order_by('-created_at')
    serializer_class = TestRunSerializer

    def get_queryset(self):
        return self.queryset.filter(
            project__in=get_accessible_projects(self.request.user)
        ).distinct()

    def _ensure_write(self, instance):
        if not user_can_write_project(self.request.user, instance.project):
            raise PermissionDenied('没有权限修改该执行任务')

    def perform_update(self, serializer):
        self._ensure_write(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._ensure_write(instance)
        instance.delete()

class TestRunCaseViewSet(viewsets.ModelViewSet):
    """Legacy run-case writes and their audit history commit together."""
    queryset = TestRunCase.objects.all()
    serializer_class = TestRunCaseSerializer
    AUDITED_FIELDS = {'status', 'actual_result', 'comments', 'defects', 'elapsed_time'}

    def get_queryset(self):
        return self.queryset.filter(
            test_run__project__in=get_accessible_projects(self.request.user)
        ).distinct()

    def get_object(self):
        scoped = super().get_object()
        if self.action not in {'update', 'partial_update', 'update_status', 'destroy'}:
            return scoped
        # Match plan sync's run -> case lock order; never mutate a stale instance
        # if a concurrent edit removed or moved it while the writer waited.
        if not TestRun.objects.select_for_update().filter(pk=scoped.test_run_id).exists():
            raise NotFound()
        current = TestRunCase.objects.select_for_update().filter(
            pk=scoped.pk, test_run_id=scoped.test_run_id,
        ).first()
        if current is None:
            raise NotFound()
        return current

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return TestRunCaseDetailSerializer
        return TestRunCaseSerializer

    def _ensure_write(self, run_case):
        if not user_can_write_project(self.request.user, run_case.test_run.project):
            raise PermissionDenied('没有权限修改该执行任务用例')

    def _record_history_snapshot(self, run_case):
        return TestRunCaseHistory.objects.create(
            run_case=run_case, status=run_case.status, actual_result=run_case.actual_result,
            comments=run_case.comments, defects=run_case.defects, elapsed_time=run_case.elapsed_time,
            executed_by=self.request.user, executed_at=run_case.executed_at,
        )

    def _save_with_history(self, serializer):
        self._ensure_write(serializer.instance)
        audited = bool(self.AUDITED_FIELDS.intersection(serializer.validated_data))
        overrides = {'executed_by': self.request.user, 'executed_at': timezone.now()} if audited else {}
        run_case = serializer.save(**overrides)
        if audited:
            self._record_history_snapshot(run_case)
        return run_case

    @transaction.atomic
    def perform_create(self, serializer):
        # Acquire the same run mutex before creating a child or its history.
        if not TestRun.objects.select_for_update().filter(pk=serializer.validated_data['test_run'].pk).exists():
            raise NotFound()
        # Explicit execution results on POST need the same audit guarantees.
        audited = (
            serializer.validated_data.get('status', 'untested') != 'untested'
            or ('elapsed_time' in serializer.validated_data and serializer.validated_data['elapsed_time'] is not None)
            or any(serializer.validated_data.get(field) for field in self.AUDITED_FIELDS - {'status', 'elapsed_time'})
        )
        overrides = {'executed_by': self.request.user, 'executed_at': timezone.now()} if audited else {}
        run_case = serializer.save(**overrides)
        if audited:
            self._record_history_snapshot(run_case)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    def perform_update(self, serializer):
        self._save_with_history(serializer)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        self._ensure_write(instance)
        instance.delete()

    @action(detail=True, methods=['patch'])
    @transaction.atomic
    def update_status(self, request, pk=None):
        run_case = self.get_object()
        if 'status' not in request.data:
            raise ValidationError({'status': 'Status is required'})
        update_data = {'status': request.data['status']}
        for field in ('actual_result', 'comments', 'defects'):
            if field in request.data:
                update_data[field] = request.data[field]
        serializer = self.get_serializer(run_case, data=update_data, partial=True)
        serializer.is_valid(raise_exception=True)
        run_case = self._save_with_history(serializer)
        return Response(TestRunCaseDetailSerializer(run_case).data)

    @action(detail=True, methods=['get'])
    def history(self, request, pk=None):
        run_case = self.get_object()
        history = run_case.history.all().order_by('-executed_at')
        return Response(TestRunCaseHistorySerializer(history, many=True).data)

class TestRunCaseHistoryViewSet(viewsets.ReadOnlyModelViewSet):
    """
    测试执行历史视图集（只读）
    """
    queryset = TestRunCaseHistory.objects.all().order_by('-executed_at')
    serializer_class = TestRunCaseHistorySerializer

    def get_queryset(self):
        return self.queryset.filter(
            run_case__test_run__project__in=get_accessible_projects(self.request.user)
        ).distinct()


class ExecutionJobViewSet(viewsets.ModelViewSet):
    """Minimal scoped API for durable execution requests.

    The endpoint intentionally records a pending job only.  Dispatching to an
    executor is a later adapter concern and is reported explicitly as
    ``unsupported`` in create/read responses.
    """

    queryset = ExecutionJob.objects.select_related('project', 'dataset', 'version', 'requested_by').prefetch_related('variants')
    serializer_class = ExecutionJobSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'source_type', 'trigger', 'priority', 'project']
    search_fields = ['source_id', 'build_reference', 'error_message', 'worker']
    ordering_fields = ['created_at', 'updated_at', 'queued_at', 'started_at', 'finished_at', 'priority', 'status']
    ordering = ['-created_at']
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        queryset = self.queryset.filter(
            project__in=accessible_execution_projects(self.request.user)
        ).distinct()
        if getattr(self.request.auth, 'project_id', None):
            queryset = queryset.filter(project_id=self.request.auth.project_id)
        contract_eligible = self.request.query_params.get('contract_eligible')
        if contract_eligible is not None:
            value = contract_eligible.lower()
            if value not in {'true', 'false', '1', '0'}:
                raise ValidationError({'contract_eligible': '参数必须为布尔值'})
            if value in {'true', '1'}:
                queryset = queryset.filter(
                    status='pending', final_attempt__isnull=True, attempts__isnull=True,
                )
        return queryset

    def _ensure_write(self, job_or_project):
        project = getattr(job_or_project, 'project', job_or_project)
        if not user_can_write_project(self.request.user, project):
            raise PermissionDenied('没有权限管理该项目的执行任务')

    def perform_create(self, serializer):
        self._ensure_write(serializer.validated_data['project'])
        serializer.save()

    def perform_update(self, serializer):
        project = serializer.validated_data.get('project', serializer.instance.project)
        self._ensure_write(project)
        serializer.save()

    def perform_destroy(self, instance):
        self._ensure_write(instance)
        instance.delete()

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset()).annotate(_attempts_count=Count('attempts', distinct=True))
        page = self.paginate_queryset(queryset)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        return Response(self.get_serializer(queryset, many=True).data)

    def get_serializer(self, *args, **kwargs):
        if args and 'data' not in kwargs:
            from .source_contract import SourceBindingError, parse_source_id
            instances = list(args[0]) if kwargs.get('many') else [args[0]]
            references = set()
            for job in instances:
                if job.source_type not in {'api', 'ui', 'app', 'performance'}:
                    continue
                try:
                    ref = parse_source_id(job.source_type, job.source_id)
                except SourceBindingError:
                    continue
                references.add((job.project_id, ref.source_type, ref.canonical))
            context = kwargs.setdefault('context', self.get_serializer_context())
            project_ids = {job.project_id for job in instances}
            context['writable_project_ids'] = set(
                writable_projects(self.request.user).filter(pk__in=project_ids).values_list('pk', flat=True)
            )
            bindings = {}
            if references:
                # Inputs are limited to this response page, never the full job
                # history; the serializer must not issue per-row lookups.
                bindings = {
                    (project_id, source_type, source_id): enabled
                    for project_id, source_type, source_id, enabled in ExecutionSourceBinding.objects.filter(
                        project_id__in={item[0] for item in references},
                        source_type__in={item[1] for item in references},
                        source_id__in={item[2] for item in references},
                    ).values_list('project_id', 'source_type', 'source_id', 'enabled')
                }
            context['source_binding_statuses'] = bindings
            if kwargs.get('many'):
                args = (instances, *args[1:])
        return super().get_serializer(*args, **kwargs)

    def create(self, request, *args, **kwargs):
        header_key = request.headers.get('Idempotency-Key') or request.META.get(
            'HTTP_IDEMPOTENCY_KEY'
        )
        body_key = request.data.get('idempotency_key')
        if header_key and body_key and header_key != body_key:
            return Response(
                {'detail': 'Idempotency-Key header does not match request body'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        project_id = _integer_parameter(request.data, 'project')
        if getattr(request.auth, 'project_id', None) and project_id and project_id != request.auth.project_id:
            return Response({'detail': 'CI token 无权访问该项目'}, status=status.HTTP_403_FORBIDDEN)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self._ensure_write(serializer.validated_data['project'])
        try:
            if header_key:
                job = serializer.save(idempotency_key=header_key)
            else:
                job = serializer.save()
        except IdempotencyConflict as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)

        response_serializer = self.get_serializer(job)
        response_status = (
            status.HTTP_201_CREATED if getattr(serializer, '_created', True)
            else status.HTTP_200_OK
        )
        return Response(response_serializer.data, status=response_status)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """Record a cancellation intent without invoking an executor."""
        reason = request.data.get('reason', '') if isinstance(request.data, dict) else ''
        reason = str(reason or '').strip()
        with transaction.atomic():
            job = self.get_queryset().select_for_update().get(pk=pk)
            self._ensure_write(job)
            if job.status in {
                'cancelled', 'passed', 'succeeded', 'completed', 'failed',
                'blocked', 'unsupported',
            }:
                if job.status != 'cancelled':
                    return Response(
                        {'detail': '该执行任务已结束，无法取消', 'status': job.status},
                        status=status.HTTP_409_CONFLICT,
                    )
            else:
                try:
                    job.request_cancel(reason)
                except InvalidExecutionTransition as exc:
                    return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)

        return Response(self.get_serializer(job).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='dispatch')
    def dispatch_job(self, request, pk=None):
        """Dispatch through the source adapter when governance allows it."""
        job = self.get_object()
        self._ensure_write(job)
        governance = check_dispatch_governance(
            job,
            override=bool(request.data.get('quarantine_override')),
            override_reason=str(request.data.get('override_reason') or ''),
            actor=request.user,
        )
        if not governance.get('allowed'):
            return Response(
                {
                    'detail': '执行任务被治理策略阻止',
                    'governance': {
                        'reason': governance.get('reason'),
                        'quarantine_id': getattr(governance.get('quarantine'), 'pk', None),
                        'details': governance.get('details', {}),
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )
        try:
            adapter = get_executor_adapter(job.source_type)
        except UnsupportedExecutorError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
        try:
            receipt = adapter.submit(
                job,
                worker=str(request.data.get('worker') or ''),
                quarantine_override=bool(request.data.get('quarantine_override')),
                override_reason=str(request.data.get('override_reason') or ''),
                requested_by=request.user,
            )
        except AdapterConflict as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
        job.refresh_from_db()
        response_status = status.HTTP_202_ACCEPTED if receipt.supported else status.HTTP_409_CONFLICT
        return Response(
            {
                'job': self.get_serializer(job).data,
                'receipt': {
                    'attempt_id': receipt.attempt_id,
                    'attempt_number': receipt.attempt_number,
                    'status': receipt.status,
                    'supported': receipt.supported,
                    'message': receipt.message,
                    'details': receipt.details,
                },
                'governance': {
                    'allowed': True,
                    'reason': governance.get('reason'),
                },
            },
            status=response_status,
        )

    @action(detail=True, methods=['post'])
    def retry(self, request, pk=None):
        """Queue a new attempt and retain the operator's retry reason."""
        job = self.get_object()
        self._ensure_write(job)
        try:
            adapter = get_executor_adapter(job.source_type)
        except UnsupportedExecutorError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
        reason = str(request.data.get('reason') or 'manual retry requested')[:4000]
        try:
            automatic = serializers.BooleanField().run_validation(request.data.get('automatic', False))
        except ValidationError as exc:
            raise ValidationError({'automatic': exc.detail}) from exc
        try:
            receipt = adapter.retry(
                job,
                reason=reason,
                requested_by=request.user,
                automatic=automatic,
            )
        except AdapterConflict as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
        job.refresh_from_db()
        return Response(
            {
                'job': self.get_serializer(job).data,
                'receipt': {
                    'attempt_id': receipt.attempt_id,
                    'attempt_number': receipt.attempt_number,
                    'status': receipt.status,
                    'supported': receipt.supported,
                    'message': receipt.message,
                    'details': receipt.details,
                },
            },
            status=status.HTTP_202_ACCEPTED,
        )
    @action(detail=True, methods=['post'], url_path='failure-review')
    def failure_review(self, request, pk=None):
        visible_job = self.get_object()
        with transaction.atomic():
            job = ExecutionJob.objects.select_for_update().select_related('project').filter(pk=visible_job.pk).first()
            if job is None:
                raise NotFound()
            self._ensure_write(job)
            signature = str(request.data.get('signature') or '').strip()
            category = str(request.data.get('category') or 'UNKNOWN').strip().upper()
            note = redact_result_text(request.data.get('note') or '')[:4000]
            valid = {choice[0] for choice in ExecutionFailureReview.CATEGORY_CHOICES}
            if not signature or len(signature) > 128 or category not in valid:
                return Response({'detail': 'signature 和有效 category 均为必填项'}, status=status.HTTP_400_BAD_REQUEST)
            requested_case_key = request.data.get('case_key')
            if 'case_key' in request.data and (
                not isinstance(requested_case_key, str) or not requested_case_key.strip() or len(requested_case_key) > 255
            ):
                # Only omission requests a whole-cluster write. Never turn malformed
                # single-case input into updates to every case in the cluster.
                return Response({'detail': 'case_key must be a non-empty string up to 255 characters'}, status=status.HTTP_400_BAD_REQUEST)
            try:
                cluster_case_keys = failure_cluster_case_keys(
                    job, signature, allow_large=bool(requested_case_key),
                )
            except FailureClusterNotFound as exc:
                return Response({'detail': str(exc)}, status=status.HTTP_404_NOT_FOUND)
            except ValueError as exc:
                return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

            case_keys = cluster_case_keys
            if requested_case_key:
                if requested_case_key not in cluster_case_keys:
                    return Response({'detail': 'case_key 不属于该 job/signature'}, status=status.HTTP_400_BAD_REQUEST)
                case_keys = [requested_case_key]

            existing = {
                review.case_key: review
                for review in ExecutionFailureReview.objects.select_for_update().filter(
                    job=job, signature=signature, case_key__in=case_keys,
                ).order_by('case_key')
            }
            review_rows = []
            audit_details = []
            created_count = 0
            for case_key in case_keys:
                review = existing.get(case_key)
                if review is None:
                    review = ExecutionFailureReview.objects.create(
                        job=job,
                        case_key=case_key,
                        signature=signature,
                        category=category,
                        note=note,
                        reviewed_by=request.user,
                        reviewed_at=timezone.now(),
                    )
                    action_name = 'created'
                    previous_category = ''
                    created_count += 1
                else:
                    previous_category = review.category
                    review.history = [*(review.history or []), {
                        'category': previous_category,
                        'note': redact_result_text(review.note or '')[:4000],
                        'reviewed_by': review.reviewed_by_id,
                        'reviewed_at': review.reviewed_at.isoformat() if review.reviewed_at else None,
                    }][-20:]
                    review.category = category
                    review.note = note
                    review.reviewed_by = request.user
                    review.reviewed_at = timezone.now()
                    review.save(update_fields=['category', 'note', 'reviewed_by', 'reviewed_at', 'history', 'updated_at'])
                    action_name = 'updated'
                review_rows.append(review)
                audit_details.append((review, action_name, previous_category))

            analysis = analyze_job_failures(job, request.user)
            cluster = next((item for item in analysis['clusters'] if item['signature'] == signature), None)
            ai_projection = cluster.get('ai_suggestion') if cluster else None
            ai_suggestion = None
            if ai_projection:
                ai_suggestion = ExecutionAISuggestion.objects.select_for_update().filter(
                    pk=ai_projection['id'], job=job, project_id=job.project_id,
                    kind='failure_classification', target_key=signature,
                ).first()

            for review, action_name, previous_category in audit_details:
                ExecutionFailureReviewAudit.objects.create(
                    review=review,
                    action=action_name,
                    previous_category=previous_category,
                    category=category,
                    note=note,
                    actor=request.user,
                    ai_suggestion=ai_suggestion,
                    metadata={
                        'signature': signature,
                        'cluster_case_count': len(cluster_case_keys),
                    },
                )

            all_reviews = list(ExecutionFailureReview.objects.select_for_update().filter(
                job=job, signature=signature, case_key__in=cluster_case_keys,
            ))
            human_categories = {item.category for item in all_reviews}
            ai_reviewed = False
            if ai_suggestion and ai_suggestion.status == 'proposed' and len(all_reviews) == len(cluster_case_keys) and len(human_categories) == 1:
                suggested_category = str((ai_suggestion.output_redacted or {}).get('category') or '').upper()
                human_category = next(iter(human_categories))
                if suggested_category in valid:
                    ai_status = 'approved' if human_category == suggested_category else 'rejected'
                    try:
                        review_ai_suggestion(
                            ai_suggestion,
                            request.user,
                            ai_status,
                            note,
                            audit_action='human_confirmed' if ai_status == 'approved' else 'human_corrected',
                            audit_metadata={
                                'signature': signature,
                                'suggested_category': suggested_category,
                                'human_category': human_category,
                            },
                        )
                        ai_reviewed = True
                    except GovernanceConflict:
                        # A parallel reviewer may have made the suggestion terminal;
                        # the locked human classification and its audit still stand.
                        ai_reviewed = False

            return Response({
                'job_id': job.pk,
                'signature': signature,
                'saved_case_count': len(review_rows),
                'cluster_case_count': len(cluster_case_keys),
                'category': category,
                'ai_reviewed': ai_reviewed,
            }, status=status.HTTP_201_CREATED if created_count == len(review_rows) else status.HTTP_200_OK)

    @extend_schema(parameters=[OpenApiParameter('signature', str, required=True), OpenApiParameter('page', int),
                               OpenApiParameter('page_size', int)], responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=['get'], url_path='failure-cases')
    def failure_cases(self, request, pk=None):
        job = self.get_object()
        signature = str(request.query_params.get('signature') or '').strip()
        if not signature or len(signature) > 128:
            return Response({'detail': 'signature is required'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            page = _integer_parameter(request.query_params, 'page', default=1)
            page_size = _integer_parameter(request.query_params, 'page_size', default=100, maximum=5000)
            case_keys = failure_cluster_case_keys(job, signature, allow_large=True)
        except FailureClusterNotFound as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        start = (page - 1) * page_size
        return Response({'count': len(case_keys), 'results': case_keys[start:start + page_size]})

    @action(detail=True, methods=['get'], url_path='failure-analysis')
    def failure_analysis(self, request, pk=None):
        job = self.get_object()
        return Response(analyze_job_failures(job, request.user))

    @action(detail=True, methods=['post'], url_path='failure-suggestions')
    def failure_suggestions(self, request, pk=None):
        job = self.get_object()
        self._ensure_write(job)
        signature = str(request.data.get('signature') or '').strip()
        if not signature or len(signature) > 128:
            return Response({'detail': 'signature is required'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            suggestion = suggest_failure_classification(job, signature, request.user)
        except FailureAIUnavailable as exc:
            return Response(
                {'detail': 'AI failure classification is unavailable', 'reason': str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        except FailureClusterNotFound as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except Exception:
            # Provider errors are intentionally not echoed: they can contain request
            # details or configuration. No suggestion is stored on this path.
            return Response(
                {'detail': 'AI classification failed; no suggestion was recorded'},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(ExecutionAISuggestionSerializer(suggestion).data)

    @action(detail=True, methods=['get'], url_path='ci-status')
    def ci_status(self, request, pk=None):
        job = self.get_object()
        status_value = job.final_status or job.status
        gate = job.quality_gate_result or {}
        terminal = status_value in {
            'cancelled', 'passed', 'succeeded', 'completed', 'failed', 'blocked', 'unsupported',
        }
        exit_code = None
        if terminal:
            exit_code = 0 if status_value in {'passed', 'succeeded', 'completed'} and gate.get('passed', True) else 1
        return Response({
            'job_id': job.pk,
            'status': status_value,
            'terminal': terminal,
            'exit_code': exit_code,
            'quality_gate': gate,
            'final_result': job.final_result or {},
            'error_message': job.error_message or '',
        })

    @action(detail=True, methods=['post'], url_path='compare')
    def compare(self, request, pk=None):
        job = self.get_object()
        baseline_id = _integer_parameter(request.data, 'baseline_job_id', required=True)
        baseline = self.get_queryset().filter(pk=baseline_id).first()
        if baseline is None:
            return Response({'detail': 'baseline_job_id 不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
        try:
            result = compare_jobs(job, baseline)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)

    @action(detail=True, methods=['post'], url_path='release-gate')
    def release_gate(self, request, pk=None):
        job = self.get_object()
        self._ensure_write(job)
        baseline_id = _integer_parameter(request.data, 'baseline_job_id')
        baseline = None
        if baseline_id:
            baseline = self.get_queryset().filter(pk=baseline_id).first()
            if baseline is None:
                return Response({'detail': 'baseline_job_id 不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
        try:
            max_failed = _integer_parameter(request.data, 'max_failed', default=0, minimum=0)
            max_unmatched = _integer_parameter(request.data, 'max_unmatched', default=0, minimum=0)
            policy_version = str(request.data.get('policy_version') or '').strip()[:128]
            policy_snapshot = request.data.get('policy_snapshot') or {}
            metric_thresholds = request.data.get('metric_thresholds') or {}
            if not isinstance(policy_snapshot, dict):
                raise ValueError('policy_snapshot 必须是对象')
            if not isinstance(metric_thresholds, dict):
                raise ValueError('metric_thresholds 必须是对象')
            result = evaluate_release_gate(
                job,
                baseline=baseline,
                max_failed=max_failed,
                max_unmatched=max_unmatched,
                policy_version=policy_version,
                policy_snapshot=policy_snapshot,
                metric_thresholds=metric_thresholds,
                evaluated_by=request.user,
            )
        except (TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if not result['passed']:
            from .notifications import emit_project_notification
            emit_project_notification(
                job.project,
                'gate_failed',
                f'gate:{job.pk}:{result.get("evaluation_id")}',
                {
                    'job_id': job.pk,
                    'project_id': job.project_id,
                    'policy_version': result.get('policy_version', ''),
                    'failures': result.get('failures', []),
                },
            )
        return Response(result, status=status.HTTP_200_OK if result['passed'] else status.HTTP_409_CONFLICT)

    @action(detail=True, methods=['post'], url_path='events')
    def events(self, request, pk=None):
        job = self.get_object()
        self._ensure_write(job)
        event_type = request.data.get('event_type')
        payload = request.data.get('payload') or {}
        idempotency_key = request.headers.get('Idempotency-Key') or request.data.get('idempotency_key', '')
        try:
            receipt = ResultEventIngestor.ingest(
                job,
                event_type,
                payload,
                idempotency_key=str(idempotency_key or ''),
            )
        except ResultEventError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'event_id': receipt.event_id,
            'created': receipt.created,
            'status': receipt.status,
            'attempt_id': receipt.attempt_id,
            'event_type': receipt.event_type,
        }, status=status.HTTP_201_CREATED if receipt.created else status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='timeline')
    def timeline(self, request, pk=None):
        """Return one permission-scoped job with attempts, steps and artifacts."""
        job = self.get_object()
        attempts = list(job.attempts.order_by('attempt_number'))
        steps = list(ExecutionStepResult.objects.filter(
            attempt__job=job,
        ).select_related('attempt').order_by('attempt_id', 'case_key', 'step_key'))
        artifacts = list(ExecutionArtifact.objects.filter(
            Q(job=job) | Q(attempt__job=job) | Q(step_result__attempt__job=job)
        ).distinct().order_by('-created_at'))
        ai_suggestions = list(job.ai_suggestions.order_by('-created_at'))
        return Response({
            'job': self.get_serializer(job).data,
            'attempts': ExecutionAttemptSerializer(attempts, many=True).data,
            'variants': ExecutionJobVariantSerializer(job.variants.order_by('ordinal'), many=True).data,
            'steps': ExecutionStepResultSerializer(steps, many=True).data,
            'artifacts': ExecutionArtifactSerializer(artifacts, many=True).data,
            'ai_suggestions': ExecutionAISuggestionSerializer(ai_suggestions, many=True).data,
        })


class ExecutionJobVariantViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only per-dataset-variant status and result projection."""

    queryset = ExecutionJobVariant.objects.select_related('job', 'job__project', 'job__dataset')
    serializer_class = ExecutionJobVariantSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['job', 'status', 'variant_key']
    ordering = ['job_id', 'ordinal']

    def get_queryset(self):
        return self.queryset.filter(
            job__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class ExecutionAttemptViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only attempt history scoped through the owning project."""

    queryset = ExecutionAttempt.objects.select_related('job', 'job__project')
    serializer_class = ExecutionAttemptSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['job', 'status', 'worker']
    ordering_fields = ['created_at', 'started_at', 'finished_at', 'attempt_number', 'status']
    ordering = ['job_id', 'attempt_number']

    def get_queryset(self):
        return self.queryset.filter(
            job__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class ExecutionStepResultViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only stable case/step results scoped through the owning project."""

    queryset = ExecutionStepResult.objects.select_related('attempt', 'attempt__job__project')
    serializer_class = ExecutionStepResultSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['attempt', 'status', 'case_key', 'step_key']
    ordering_fields = ['created_at', 'started_at', 'finished_at', 'duration_ms', 'status']
    ordering = ['attempt_id', 'case_key', 'step_key']

    def get_queryset(self):
        return self.queryset.filter(
            attempt__job__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class ExecutionArtifactViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only artifact references scoped through the owning project."""

    queryset = ExecutionArtifact.objects.select_related('job', 'attempt', 'step_result')
    serializer_class = ExecutionArtifactSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['job', 'attempt', 'media_type', 'retention_policy']
    ordering_fields = ['created_at', 'retention_until', 'size_bytes']
    ordering = ['-created_at']

    def get_queryset(self):
        accessible = accessible_execution_projects(self.request.user)
        return self.queryset.filter(
            Q(job__project__in=accessible)
            | Q(attempt__job__project__in=accessible)
            | Q(step_result__attempt__job__project__in=accessible)
        ).distinct()


class ExecutionEventViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExecutionEvent.objects.select_related('job', 'attempt')
    serializer_class = ExecutionEventSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['job', 'attempt', 'event_type', 'status', 'case_key', 'step_key']
    ordering = ['created_at', 'id']

    def get_queryset(self):
        return self.queryset.filter(
            job__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class ExecutionBuildViewSet(viewsets.ModelViewSet):
    queryset = ExecutionBuild.objects.select_related('project', 'version', 'created_by')
    serializer_class = ExecutionBuildSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['project', 'version', 'status', 'branch', 'environment']
    search_fields = ['name', 'build_number', 'branch', 'commit_sha']
    ordering_fields = ['created_at', 'updated_at', 'build_number', 'status']
    ordering = ['-created_at']

    def get_queryset(self):
        return self.queryset.filter(
            project__in=accessible_execution_projects(self.request.user)
        ).distinct()

    def perform_create(self, serializer):
        project = serializer.validated_data['project']
        _ensure_project_write(self.request.user, project, '没有权限创建该项目的构建')
        version = serializer.validated_data.get('version')
        if version is not None and not version.projects.filter(pk=project.pk).exists():
            raise ValidationError({'version': '版本不属于所选项目'})
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        _ensure_project_write(self.request.user, serializer.instance.project, '没有权限修改该项目的构建')
        project = serializer.validated_data.get('project', serializer.instance.project)
        _ensure_project_write(self.request.user, project, '没有权限修改该项目的构建')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.project, '没有权限删除该项目的构建')
        instance.delete()

    @extend_schema(parameters=[OpenApiParameter('scope', str, enum=['build', 'version'])], responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=['get'])
    def decision(self, request, pk=None):
        from .release_decision import build_decision
        build = self.get_object()
        if getattr(request.auth, 'project_id', None) not in (None, build.project_id):
            raise NotFound()
        return Response(build_decision(build, request.query_params.get('scope', 'build')))

    @action(detail=False, methods=['get'])
    def coverage(self, request):
        from .control_plane import requirement_coverage
        from apps.versions.models import Version
        project_id = _integer_parameter(request.query_params, 'project', required=True)
        version_id = _integer_parameter(request.query_params, 'version')
        if not accessible_execution_projects(request.user).filter(pk=project_id).exists():
            raise PermissionDenied('没有权限访问该项目')
        if version_id is not None and not Version.objects.filter(pk=version_id, projects__pk=project_id).exists():
            raise ValidationError({'version': '版本不属于所选项目'})
        return Response(requirement_coverage(project_id, version_id))



class RequirementTestCaseLinkViewSet(viewsets.ModelViewSet):
    queryset = RequirementTestCaseLink.objects.select_related('requirement', 'test_case', 'created_by')
    serializer_class = RequirementTestCaseLinkSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['requirement', 'test_case']
    ordering = ['-created_at']

    def get_queryset(self):
        accessible = accessible_execution_projects(self.request.user)
        return self.queryset.filter(
            test_case__project__in=accessible,
            requirement__analysis__document__project__in=accessible,
        ).distinct()

    def perform_create(self, serializer):
        requirement = serializer.validated_data['requirement']
        test_case = serializer.validated_data['test_case']
        if requirement.analysis.document.project_id != test_case.project_id:
            raise ValidationError('需求和测试用例必须属于同一项目')
        _ensure_project_write(self.request.user, test_case.project, '没有权限关联该项目')
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        _ensure_project_write(self.request.user, serializer.instance.test_case.project, '没有权限修改该项目关联')
        test_case = serializer.validated_data.get('test_case', serializer.instance.test_case)
        _ensure_project_write(self.request.user, test_case.project, '没有权限修改该项目关联')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.test_case.project, '没有权限删除该项目关联')
        instance.delete()


class TestCaseDefectLinkViewSet(viewsets.ModelViewSet):
    queryset = TestCaseDefectLink.objects.select_related('test_case', 'defect', 'created_by')
    serializer_class = TestCaseDefectLinkSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['test_case', 'defect']
    ordering = ['-created_at']

    def get_queryset(self):
        return self.queryset.filter(
            test_case__project__in=accessible_execution_projects(self.request.user),
            defect__project__in=accessible_execution_projects(self.request.user),
        ).distinct()

    def perform_create(self, serializer):
        test_case = serializer.validated_data['test_case']
        defect = serializer.validated_data['defect']
        if test_case.project_id != defect.project_id:
            raise ValidationError('测试用例和缺陷必须属于同一项目')
        _ensure_project_write(self.request.user, test_case.project, '没有权限关联该项目')
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        _ensure_project_write(self.request.user, serializer.instance.test_case.project, '没有权限修改该项目关联')
        test_case = serializer.validated_data.get('test_case', serializer.instance.test_case)
        _ensure_project_write(self.request.user, test_case.project, '没有权限修改该项目关联')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.test_case.project, '没有权限删除该项目关联')
        instance.delete()



class ExecutionRequirementLinkViewSet(viewsets.ModelViewSet):
    queryset = ExecutionRequirementLink.objects.select_related('job', 'requirement')
    serializer_class = ExecutionRequirementLinkSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['job', 'requirement', 'relation_type']

    def get_queryset(self):
        return self.queryset.filter(
            job__project__in=accessible_execution_projects(self.request.user)
        ).distinct()

    def perform_create(self, serializer):
        job = serializer.validated_data['job']
        requirement = serializer.validated_data['requirement']
        if requirement.analysis.document.project_id != job.project_id:
            raise ValidationError('需求和执行任务必须属于同一项目')
        _ensure_project_write(self.request.user, job.project, '没有权限关联该项目')
        serializer.save()

    def perform_update(self, serializer):
        _ensure_project_write(self.request.user, serializer.instance.job.project, '没有权限修改该项目关联')
        job = serializer.validated_data.get('job', serializer.instance.job)
        _ensure_project_write(self.request.user, job.project, '没有权限修改该项目关联')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.job.project, '没有权限删除该项目关联')
        instance.delete()


class ExecutionDefectLinkViewSet(viewsets.ModelViewSet):
    queryset = ExecutionDefectLink.objects.select_related('job', 'defect')
    serializer_class = ExecutionDefectLinkSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['job', 'defect', 'relation_type']

    def get_queryset(self):
        return self.queryset.filter(
            job__project__in=accessible_execution_projects(self.request.user)
        ).distinct()

    def perform_create(self, serializer):
        job = serializer.validated_data['job']
        defect = serializer.validated_data['defect']
        if defect.project_id != job.project_id:
            raise ValidationError('缺陷和执行任务必须属于同一项目')
        _ensure_project_write(self.request.user, job.project, '没有权限关联该项目')
        serializer.save()

    def perform_update(self, serializer):
        _ensure_project_write(self.request.user, serializer.instance.job.project, '没有权限修改该项目关联')
        job = serializer.validated_data.get('job', serializer.instance.job)
        _ensure_project_write(self.request.user, job.project, '没有权限修改该项目关联')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.job.project, '没有权限删除该项目关联')
        instance.delete()



class TestCaseRevisionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = TestCaseRevision.objects.select_related('test_case', 'changed_by')
    serializer_class = TestCaseRevisionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['test_case', 'revision']
    ordering = ['test_case_id', '-revision']

    def get_queryset(self):
        return self.queryset.filter(
            test_case__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class ExecutionSourceBindingViewSet(viewsets.ModelViewSet):
    queryset = ExecutionSourceBinding.objects.select_related('project', 'created_by')
    serializer_class = ExecutionSourceBindingSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['project', 'source_type', 'enabled', 'source_id']
    ordering = ['project_id', 'source_type', 'source_id']
    http_method_names = ['get', 'post', 'put', 'patch', 'head', 'options']

    def get_queryset(self):
        queryset = self.queryset.filter(
            project__in=accessible_execution_projects(self.request.user)
        ).distinct()
        if getattr(self.request.auth, 'project_id', None):
            queryset = queryset.filter(project_id=self.request.auth.project_id)
        return queryset

    @action(detail=False, methods=['get'], url_path='catalog')
    def catalog(self, request):
        """List source projects and native artifacts visible to this actor."""
        source_type = str(request.query_params.get('source_type') or '').strip().lower()
        if source_type not in {'api', 'ui', 'app', 'performance'}:
            raise ValidationError({'source_type': 'source_type must be api, ui, app or performance'})
        native_project_id = _integer_parameter(request.query_params, 'source_project_id')
        limit = _integer_parameter(request.query_params, 'limit', default=200, maximum=500)
        search = str(request.query_params.get('search') or '').strip()[:100]
        source_id = str(request.query_params.get('source_id') or '').strip()
        if source_id and native_project_id is None:
            raise ValidationError({'source_project_id': 'An exact source lookup requires its native project'})
        user = request.user

        if source_type == 'api':
            from apps.api_testing.models import ApiProject, ApiRequest, TestSuite as ApiSuite
            native_projects = ApiProject.objects.all() if user.is_staff or user.is_superuser else ApiProject.objects.filter(
                Q(owner=user) | Q(members=user),
            ).distinct()
        elif source_type == 'ui':
            from apps.ui_automation.access import accessible_projects
            from apps.ui_automation.models import UiProject, TestCase as UiCase, TestSuite as UiSuite
            native_projects = accessible_projects(user)
        elif source_type == 'app':
            from apps.app_automation.access import accessible_projects
            from apps.app_automation.models import AppProject, AppTestCase, AppTestSuite
            native_projects = accessible_projects(user)
        else:
            from apps.perf_testing.access import accessible_projects
            from apps.perf_testing.models import PerfProject, PerfScenario
            native_projects = accessible_projects(user)

        if native_project_id is None:
            if search:
                native_projects = native_projects.filter(name__icontains=search)
            project_rows = list(native_projects.order_by('name', 'pk').values('pk', 'name')[:limit + 1])
            return Response({
                'source_type': source_type,
                'projects': [{'id': row['pk'], 'name': row['name']} for row in project_rows[:limit]],
                'sources': [],
                'has_more_projects': len(project_rows) > limit,
                'has_more_sources': False,
            })

        native_project = native_projects.filter(pk=native_project_id).values('pk', 'name').first()
        if native_project is None:
            return Response({'detail': 'Source project does not exist or is not accessible'}, status=status.HTTP_404_NOT_FOUND)

        def source_row(kind, item, *, environment=None):
            return {
                'id': f'{source_type}:{kind}:{item.pk}',
                'source_type': source_type,
                'kind': kind,
                'name': item.name,
                'label': f'{item.name} ({kind})',
                'native_project_id': native_project['pk'],
                'native_project_name': native_project['name'],
                'environment': environment,
            }

        if source_id:
            from .source_contract import SourceBindingError, parse_source_id, resolve_native_source
            try:
                reference = parse_source_id(source_type, source_id)
            except SourceBindingError as exc:
                raise ValidationError({'source_id': 'Invalid typed source reference'}) from exc
            try:
                source = resolve_native_source(reference, native_project_id, user)
            except SourceBindingError as exc:
                raise NotFound('Native source does not exist or is not accessible') from exc
            if source_type == 'performance' and not source.enabled:
                raise NotFound('Native source does not exist or is not accessible')
            environment = getattr(source, 'environment', None) if source_type == 'api' else None
            item = source_row(reference.kind, source, environment={
                'id': environment.pk, 'name': environment.name,
            } if environment else None)
            return Response({
                'source_type': source_type,
                'projects': [{'id': native_project['pk'], 'name': native_project['name']}],
                'source': item,
                'sources': [item],
                'has_more_projects': False,
                'has_more_sources': False,
            })

        sources = []
        if source_type == 'api':
            suites = ApiSuite.objects.filter(project_id=native_project_id).select_related('environment')
            if search:
                suites = suites.filter(name__icontains=search)
            for suite in suites.order_by('name', 'pk')[:limit + 1]:
                environment = suite.environment
                sources.append(source_row('suite', suite, environment={
                    'id': environment.pk, 'name': environment.name,
                } if environment else None))
            requests = ApiRequest.objects.filter(
                collection__project_id=native_project_id, request_type='HTTP',
            )
            if search:
                requests = requests.filter(name__icontains=search)
            for api_request in requests.order_by('name', 'pk')[:limit + 1]:
                sources.append(source_row('request', api_request))
        elif source_type == 'ui':
            suites = UiSuite.objects.filter(project_id=native_project_id)
            cases = UiCase.objects.filter(project_id=native_project_id)
            if search:
                suites, cases = suites.filter(name__icontains=search), cases.filter(name__icontains=search)
            sources.extend(source_row('suite', item) for item in suites.order_by('name', 'pk')[:limit + 1])
            sources.extend(source_row('case', item) for item in cases.order_by('name', 'pk')[:limit + 1])
        elif source_type == 'app':
            suites = AppTestSuite.objects.filter(project_id=native_project_id)
            cases = AppTestCase.objects.filter(project_id=native_project_id)
            if search:
                suites, cases = suites.filter(name__icontains=search), cases.filter(name__icontains=search)
            sources.extend(source_row('suite', item) for item in suites.order_by('name', 'pk')[:limit + 1])
            sources.extend(source_row('case', item) for item in cases.order_by('name', 'pk')[:limit + 1])
        else:
            scenarios = PerfScenario.objects.filter(project_id=native_project_id, enabled=True)
            if search:
                scenarios = scenarios.filter(name__icontains=search)
            sources.extend(source_row('scenario', item) for item in scenarios.order_by('name', 'pk')[:limit + 1])

        sources.sort(key=lambda row: (row['name'].casefold(), row['kind'], row['id']))
        return Response({
            'source_type': source_type,
            'projects': [{'id': native_project['pk'], 'name': native_project['name']}],
            'sources': sources[:limit],
            'has_more_projects': False,
            'has_more_sources': len(sources) > limit,
        })

    def get_serializer(self, *args, **kwargs):
        if args and 'data' not in kwargs:
            instances = list(args[0]) if kwargs.get('many') else [args[0]]
            context = kwargs.setdefault('context', self.get_serializer_context())
            project_ids = {binding.project_id for binding in instances}
            context['writable_project_ids'] = set(
                writable_projects(self.request.user).filter(pk__in=project_ids).values_list('pk', flat=True)
            )
            if kwargs.get('many'):
                args = (instances, *args[1:])
        return super().get_serializer(*args, **kwargs)

    def perform_create(self, serializer):
        self._ensure_project_write(serializer.validated_data['project'])
        serializer.save(created_by=self.request.user)

    def _ensure_project_write(self, project):
        if not user_can_write_project(self.request.user, project):
            raise PermissionDenied('没有权限管理该项目的执行 source binding')

    def perform_update(self, serializer):
        self._ensure_project_write(serializer.instance.project)
        project = serializer.validated_data.get('project', serializer.instance.project)
        self._ensure_project_write(project)
        serializer.save()

    def perform_destroy(self, instance):
        self._ensure_project_write(instance.project)
        instance.delete()

    @action(detail=True, methods=['post'])
    def disable(self, request, pk=None):
        binding = self.get_object()
        self._ensure_project_write(binding.project)
        binding.enabled = False
        binding.save(update_fields=['enabled', 'updated_at'])
        return Response(self.get_serializer(binding).data)


class ExecutionProfileViewSet(viewsets.ModelViewSet):
    queryset = ExecutionProfile.objects.select_related('project', 'version', 'created_by')
    serializer_class = ExecutionProfileSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['project', 'provider', 'source_type', 'enabled', 'webhook_enabled']
    search_fields = ['name', 'description']
    ordering = ['project_id', 'name']

    def get_queryset(self):
        return self.queryset.filter(
            project__in=accessible_execution_projects(self.request.user)
        ).distinct()

    def perform_create(self, serializer):
        project = serializer.validated_data['project']
        _ensure_project_write(self.request.user, project, '没有权限创建该项目的执行配置')
        version = serializer.validated_data.get('version')
        if version is not None and not version.projects.filter(pk=project.pk).exists():
            raise ValidationError({'version': '版本不属于所选项目'})
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        _ensure_project_write(self.request.user, serializer.instance.project, '没有权限修改该项目的执行配置')
        project = serializer.validated_data.get('project', serializer.instance.project)
        _ensure_project_write(self.request.user, project, '没有权限修改该项目的执行配置')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.project, '没有权限删除该项目的执行配置')
        instance.delete()


class ExecutionRetryPolicyViewSet(viewsets.ModelViewSet):
    queryset = ExecutionRetryPolicy.objects.select_related('project', 'profile', 'created_by')
    serializer_class = ExecutionRetryPolicySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['project', 'profile', 'enabled', 'case_key']
    ordering = ['project_id', 'profile_id', 'case_key', 'id']

    def get_queryset(self):
        return self.queryset.filter(project__in=accessible_execution_projects(self.request.user)).distinct()

    def _validate_scope(self, serializer):
        if serializer.instance is None:
            project = serializer.validated_data.get('project')
            profile = serializer.validated_data.get('profile')
        else:
            _ensure_project_write(self.request.user, serializer.instance.project, '没有权限管理该项目的重试策略')
            project = serializer.validated_data.get('project', serializer.instance.project)
            profile = serializer.validated_data.get('profile', serializer.instance.profile)
        if project is None:
            raise PermissionDenied('执行配置项目不能为空')
        _ensure_project_write(self.request.user, project, '没有权限管理该项目的重试策略')
        if profile is not None and profile.project_id != project.pk:
            raise ValidationError({'profile': '执行配置不属于所选项目'})

    def perform_create(self, serializer):
        self._validate_scope(serializer)
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        self._validate_scope(serializer)
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.project, '没有权限删除该项目的重试策略')
        instance.delete()


class ExecutionQualityGateEvaluationViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExecutionQualityGateEvaluation.objects.select_related('job', 'profile', 'job__project', 'evaluated_by')
    serializer_class = ExecutionQualityGateEvaluationSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['job', 'profile', 'stage', 'passed']
    ordering = ['-created_at']

    def get_queryset(self):
        return self.queryset.filter(job__project__in=accessible_execution_projects(self.request.user)).distinct()


class ExecutionAISuggestionViewSet(viewsets.ModelViewSet):
    queryset = ExecutionAISuggestion.objects.select_related('project', 'job', 'requested_by', 'reviewed_by')
    serializer_class = ExecutionAISuggestionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['project', 'job', 'kind', 'status']
    ordering = ['-created_at']
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        return self.queryset.filter(project__in=accessible_execution_projects(self.request.user)).distinct()

    def create(self, request, *args, **kwargs):
        # Failure-review metrics trust only classifications generated by the job action.
        # Other pre-existing, advisory kinds keep their project-scoped import API.
        data = request.data
        kind = str(data.get('kind') or '')
        if kind == 'failure_classification':
            return Response({'detail': 'Use the job failure-suggestions action.'}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        if kind not in dict(ExecutionAISuggestion.KIND_CHOICES):
            raise ValidationError({'kind': 'Unsupported suggestion kind'})
        project_id = _integer_parameter(data, 'project', required=True)
        project = writable_projects(request.user).filter(pk=project_id).first()
        if project is None:
            raise NotFound()
        job = None
        if data.get('job') not in (None, ''):
            job_id = _integer_parameter(data, 'job', required=True)
            job = ExecutionJob.objects.filter(pk=job_id, project=project).first()
            if job is None:
                raise NotFound()
        try:
            suggestion = record_ai_suggestion(
                project=project, job=job, kind=kind, requested_by=request.user,
                prompt_version=str(data.get('prompt_version') or '1'),
                model_provider=str(data.get('model_provider') or ''), model_name=str(data.get('model_name') or ''),
                target_type=str(data.get('target_type') or ''), target_key=str(data.get('target_key') or ''),
                source_fingerprint=str(data.get('source_fingerprint') or ''),
                input_payload=data.get('input') or data.get('input_redacted') or {},
                output_payload=data.get('output') or data.get('output_redacted') or {},
                input_tokens=data.get('input_tokens', 0), output_tokens=data.get('output_tokens', 0),
                cost_micros=data.get('cost_micros', 0),
            )
        except AISuggestionDisabled as exc:
            raise PermissionDenied(str(exc)) from exc
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValidationError({'detail': 'Invalid AI suggestion data'}) from exc
        return Response(self.get_serializer(suggestion).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='approve')
    def approve(self, request, pk=None):
        return self._review(request, pk, 'approved')

    @action(detail=True, methods=['post'], url_path='reject')
    def reject(self, request, pk=None):
        return self._review(request, pk, 'rejected')

    def _review(self, request, pk, review_status):
        suggestion = self.get_object()
        _ensure_project_write(request.user, suggestion.project, '没有权限审核该项目的 AI 建议')
        try:
            suggestion = review_ai_suggestion(
                suggestion,
                request.user,
                review_status,
                str(request.data.get('note') or '')[:4000],
            )
        except GovernanceConflict as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(self.get_serializer(suggestion).data)


class ExecutionAISuggestionAuditViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExecutionAISuggestionAudit.objects.select_related('suggestion', 'actor', 'suggestion__project')
    serializer_class = ExecutionAISuggestionAuditSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['suggestion', 'action', 'actor']
    ordering = ['-created_at']

    def get_queryset(self):
        return self.queryset.filter(
            suggestion__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class ExecutionFailureReviewViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExecutionFailureReview.objects.select_related('job', 'job__project', 'reviewed_by')
    serializer_class = ExecutionFailureReviewSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['job', 'category', 'case_key']
    ordering = ['-updated_at']

    def get_queryset(self):
        return self.queryset.filter(job__project__in=accessible_execution_projects(self.request.user)).distinct()


class ExecutionFailureReviewAuditViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExecutionFailureReviewAudit.objects.select_related(
        'review', 'review__job', 'review__job__project', 'actor', 'ai_suggestion',
    )
    serializer_class = ExecutionFailureReviewAuditSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['review', 'action', 'actor', 'ai_suggestion']
    ordering = ['-created_at', '-pk']

    def get_queryset(self):
        return self.queryset.filter(
            review__job__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class WebhookEventViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = WebhookEvent.objects.select_related('profile', 'profile__project', 'job')
    serializer_class = WebhookEventSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['profile', 'provider', 'status', 'job']
    ordering = ['-received_at']

    def get_queryset(self):
        return self.queryset.filter(
            profile__project__in=accessible_execution_projects(self.request.user)
        ).distinct()


class CIWebhookView(APIView):
    """Receive signed CI events; no outbound callback is performed by default."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        parameters=contracts.WEBHOOK_HEADERS,
        request={'application/json': OpenApiTypes.OBJECT},
        responses={200: contracts.CIWebhookReceiptSerializer, 202: contracts.CIWebhookReceiptSerializer,
                   400: OpenApiTypes.OBJECT, 401: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT},
    )
    def post(self, request, provider, *args, **kwargs):
        profile_key = request.headers.get('X-TestHub-Profile', '').strip()
        if not profile_key:
            return Response({'detail': 'X-TestHub-Profile is required'}, status=status.HTTP_400_BAD_REQUEST)
        profile = ExecutionProfile.objects.filter(
            pk=profile_key,
            provider=provider,
            enabled=True,
            webhook_enabled=True,
        ).first()
        if profile is None:
            return Response({'detail': 'Webhook profile not found or disabled'}, status=status.HTTP_404_NOT_FOUND)
        try:
            event_id, payload_hash = verify_webhook_request(request, profile, provider)
            payload = request.data if isinstance(request.data, dict) else {}
            receipt = process_webhook(profile, provider, event_id, payload, payload_hash)
        except WebhookVerificationError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_401_UNAUTHORIZED)
        except (ValidationError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'event_id': receipt.event_id,
            'created': receipt.created,
            'job_id': receipt.job_id,
            'status': receipt.status,
        }, status=status.HTTP_202_ACCEPTED if receipt.created else status.HTTP_200_OK)


class ExecutionDatasetViewSet(viewsets.ModelViewSet):
    queryset = ExecutionDataset.objects.select_related('project', 'created_by')
    serializer_class = ExecutionDatasetSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['project', 'enabled']
    search_fields = ['name', 'description']
    ordering_fields = ['id', 'project', 'name', 'created_at', 'updated_at']
    ordering = ['project_id', 'name', 'id']

    def get_queryset(self):
        return self.queryset.filter(project__in=accessible_execution_projects(self.request.user)).distinct()

    def perform_create(self, serializer):
        project = serializer.validated_data['project']
        _ensure_project_write(self.request.user, project, '没有权限创建该项目的数据集')
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        with transaction.atomic():
            current = ExecutionDataset.objects.select_for_update().filter(pk=serializer.instance.pk).first()
            if current is None:
                raise NotFound('数据集不存在或已删除')
            _ensure_project_write(self.request.user, current.project, '没有权限修改该项目的数据集')
            requested_project = serializer.validated_data.get('project', current.project)
            project = Project.objects.filter(pk=requested_project.pk).first()
            _ensure_project_write(self.request.user, project, '没有权限修改该项目的数据集')
            if project.pk != current.project_id and (
                current.execution_jobs.select_for_update().exists() or current.fixtures.select_for_update().exists()
            ):
                raise ValidationError({'project': '已关联执行任务或 fixture 的数据集不能转移项目'})
            serializer.instance = current
            serializer.save(project=project)

    def perform_destroy(self, instance):
        with transaction.atomic():
            current = ExecutionDataset.objects.select_for_update().filter(pk=instance.pk).first()
            if current is None:
                raise NotFound('数据集不存在或已删除')
            _ensure_project_write(self.request.user, current.project, '没有权限删除该项目的数据集')
            if current.execution_jobs.select_for_update().exists() or current.fixtures.select_for_update().exists():
                raise ValidationError({'detail': '已关联执行任务或 fixture 的数据集不能删除；请禁用或设置有效期'})
            current.delete()


class ExecutionDataMatrixViewSet(viewsets.ModelViewSet):
    queryset = ExecutionDataMatrix.objects.select_related('dataset', 'dataset__project')
    serializer_class = ExecutionDataMatrixSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['dataset', 'enabled']
    ordering = ['dataset_id', 'name']

    def get_queryset(self):
        return self.queryset.filter(
            dataset__project__in=accessible_execution_projects(self.request.user)
        ).distinct()

    def _ensure_matrix_write(self, dataset):
        _ensure_project_write(self.request.user, getattr(dataset, 'project', None), '没有权限管理该项目的数据矩阵')

    def perform_create(self, serializer):
        self._ensure_matrix_write(serializer.validated_data['dataset'])
        serializer.save()

    def perform_update(self, serializer):
        self._ensure_matrix_write(serializer.instance.dataset)
        self._ensure_matrix_write(serializer.validated_data.get('dataset', serializer.instance.dataset))
        serializer.save()

    def perform_destroy(self, instance):
        self._ensure_matrix_write(instance.dataset)
        instance.delete()


class ExecutionFixtureViewSet(viewsets.ModelViewSet):
    queryset = ExecutionFixture.objects.select_related('project', 'dataset', 'created_by')
    serializer_class = ExecutionFixtureSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['project', 'dataset', 'run_id', 'status']
    ordering = ['-created_at', '-id']
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        return self.queryset.filter(project__in=accessible_execution_projects(self.request.user)).distinct()

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = serializer.validated_data['project']
        _ensure_project_write(request.user, project, '没有权限准备该项目的执行 fixture')
        from .datasets import DatasetConflict, DatasetError, DatasetPermissionError, register_fixture
        try:
            fixture, created = register_fixture(
                project,
                serializer.validated_data.get('run_id'),
                dataset=serializer.validated_data.get('dataset'),
                references=serializer.validated_data.get('references'),
                created_by=request.user,
                return_created=True,
            )
        except DatasetPermissionError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DatasetConflict as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
        except DatasetError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        output = self.get_serializer(fixture)
        headers = self.get_success_headers(output.data)
        return Response(output.data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK, headers=headers)

    @action(detail=True, methods=['post'])
    def cleanup(self, request, pk=None):
        fixture = self.get_object()
        _ensure_project_write(request.user, fixture.project, '没有权限清理该项目的执行 fixture')
        from .datasets import DatasetConflict, DatasetError, cleanup_fixture, confirm_fixture_cleanup
        if request.data.get('confirmed') is True:
            try:
                result = confirm_fixture_cleanup(
                    fixture,
                    request.data.get('references'),
                    confirmed=True,
                    actor=request.user,
                    note=request.data.get('note', ''),
                )
            except DatasetConflict as exc:
                return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
            except DatasetError as exc:
                return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            return Response(result)
        if 'confirmed' in request.data:
            return Response({'detail': 'confirmed must be true to record cleanup confirmation'}, status=status.HTTP_400_BAD_REQUEST)
        return Response(cleanup_fixture(fixture))


class ExecutionFixtureAuditViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExecutionFixtureAudit.objects.select_related('fixture', 'fixture__project', 'actor')
    serializer_class = ExecutionFixtureAuditSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['fixture', 'action', 'actor']
    ordering = ['-created_at', '-pk']

    def get_queryset(self):
        return self.queryset.filter(
            fixture__project__in=accessible_execution_projects(self.request.user),
        ).distinct()


class ExecutionNotificationSubscriptionViewSet(viewsets.ModelViewSet):
    queryset = ExecutionNotificationSubscription.objects.select_related('project', 'channel', 'created_by')
    serializer_class = ExecutionNotificationSubscriptionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['project', 'event_type', 'enabled', 'channel']
    http_method_names = ['get', 'post', 'put', 'patch', 'head', 'options']
    ordering = ['project_id', 'event_type', 'id']

    def get_queryset(self):
        return self.queryset.filter(project__in=accessible_execution_projects(self.request.user)).distinct().order_by(
            *self.ordering,
        )

    def perform_create(self, serializer):
        project = serializer.validated_data['project']
        _ensure_project_write(self.request.user, project, '没有权限创建该项目的通知订阅')
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        _ensure_project_write(self.request.user, serializer.instance.project, '没有权限修改该项目的通知订阅')
        project = serializer.validated_data.get('project', serializer.instance.project)
        _ensure_project_write(self.request.user, project, '没有权限修改该项目的通知订阅')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_project_write(self.request.user, instance.project, '没有权限删除该项目的通知订阅')
        instance.delete()


class ExecutionNotificationEventViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExecutionNotificationEvent.objects.select_related('project', 'subscription', 'subscription__channel')
    serializer_class = ExecutionNotificationEventSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['project', 'event_type', 'status', 'subscription']

    def get_queryset(self):
        return self.queryset.filter(project__in=accessible_execution_projects(self.request.user)).distinct()


class ExecutionPluginManifestViewSet(viewsets.ModelViewSet):
    queryset = ExecutionPluginManifest.objects.all()
    serializer_class = ExecutionPluginManifestSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = ExecutionPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['project', 'kind', 'enabled']
    search_fields = ['name', 'version']
    ordering_fields = ['id', 'name', 'version', 'kind', 'created_at', 'updated_at']
    ordering = ['id']

    def get_queryset(self):
        return self.queryset.filter(
            Q(project__isnull=True) | Q(project__in=accessible_execution_projects(self.request.user))
        ).distinct()

    def perform_create(self, serializer):
        project = serializer.validated_data.get('project')
        _ensure_global_or_project_write(self.request.user, project, '没有权限创建该插件声明')
        serializer.save()

    def perform_update(self, serializer):
        _ensure_global_or_project_write(self.request.user, serializer.instance.project, '没有权限修改该插件声明')
        project = serializer.validated_data.get('project', serializer.instance.project)
        _ensure_global_or_project_write(self.request.user, project, '没有权限修改该插件声明')
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_global_or_project_write(self.request.user, instance.project, '没有权限删除该插件声明')
        instance.delete()
