"""Authenticated DRF API for derived quality-intelligence data."""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, F, Q, Window
from django.db.models.functions import RowNumber
from django.utils import timezone
from rest_framework import generics, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.defects.models import Defect
from apps.projects.models import Project
from apps.projects.access import user_can_write_project
from apps.quality_intelligence.adapters.base import (
    AdapterError,
    SourceNotFoundError,
    SourceNotTerminalError,
    safe_reference,
)
from apps.quality_intelligence.filters import apply_quality_filters
from apps.quality_intelligence.models import (
    QualityBaseline,
    QualityComparison,
    QualityEvidence,
    QualityFailure,
    QualityFailureCluster,
    QualityFailureClusterAudit,
    QualityFailureReviewAudit,
    QualityMetricObservation,
    QualityQuarantine,
    QualityQuarantineApprovalStatus,
    QualityQuarantineAudit,
    QualityRun,
    QualityRunItem,
    QualityTestProfile,
    QualityQuarantineStatus,
)
from apps.quality_intelligence.permissions import (
    QualityIntelligenceEnabledPermission,
    QualityProjectWritePermission,
    can_access_source_execution,
    can_write_quality_project,
    is_privileged,
    quality_project_filter,
    source_execution_queryset,
)
from apps.quality_intelligence.serializers import (
    FailureReviewSerializer,
    IngestSerializer,
    QualityBaselineSerializer,
    QualityBaselineWriteSerializer,
    QualityComparisonSerializer,
    QualityEvidenceSerializer,
    QualityFailureSerializer,
    QualityFailureClusterAuditSerializer,
    QualityFailureClusterSerializer,
    QualityFailureReviewAuditSerializer,
    QualityMetricObservationSerializer,
    QualityQuarantineSerializer,
    QualityQuarantineAuditSerializer,
    QualityRunItemSerializer,
    QualityRunSerializer,
    QualityTestProfileSerializer,
    QuarantineCreateSerializer,
)
from apps.quality_intelligence.services.baseline import compare_baseline
from apps.quality_intelligence.services.ingestion import ingest_source
from apps.quality_intelligence.services.maintenance import (
    SUPPORTED_MAINTENANCE_WINDOWS,
    build_maintenance_queue_rows,
    maintenance_profile_queryset,
)
from apps.quality_intelligence.services.governance import (
    QuarantineGovernanceError,
    approve_quarantine,
    record_quarantine_audit,
    reject_quarantine,
    release_quarantine,
)
from apps.quality_intelligence.services.redaction import bound_text, redact_payload, redact_text

logger = logging.getLogger(__name__)


class QualityPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


def _error(code: str, message: str, http_status: int, **extra: Any) -> Response:
    payload = {"error_code": code, "detail": message}
    payload.update(extra)
    return Response(payload, status=http_status)


def _safe_error_message(exc: Exception) -> str:
    return bound_text(redact_text(str(exc), max_length=512), 512)


def _run_queryset(user):
    return quality_project_filter(
        QualityRun.objects.all().select_related(), user
    )


def _item_queryset(user):
    return QualityRunItem.objects.filter(run__in=_run_queryset(user)).select_related("run")


def _evidence_queryset(user):
    return QualityEvidence.objects.filter(run__in=_run_queryset(user)).select_related("run", "item")


def _failure_queryset(user):
    return QualityFailure.objects.filter(run__in=_run_queryset(user)).select_related("run", "item")


def _metric_queryset(user):
    return QualityMetricObservation.objects.filter(run__in=_run_queryset(user)).select_related("run", "item", "profile")


def _profile_queryset(user):
    return quality_project_filter(QualityTestProfile.objects.all(), user)


def _baseline_queryset(user):
    return quality_project_filter(QualityBaseline.objects.all(), user)


def _comparison_queryset(user):
    return QualityComparison.objects.filter(
        Q(baseline__isnull=True) | Q(baseline__in=_baseline_queryset(user)),
        run__in=_run_queryset(user),
    ).select_related("run", "baseline", "profile")


def _cluster_queryset(user):
    queryset = QualityFailureCluster.objects.all().select_related('owner', 'defect', 'mapped_project', 'last_failure_run', 'last_fixed_run')
    return quality_project_filter(queryset, user)



def _cluster_project(cluster, user):
    if cluster.mapped_project_id:
        if is_privileged(user):
            return cluster.mapped_project
        if cluster.mapped_project.owner_id == getattr(user, 'pk', None) or cluster.mapped_project.members.filter(pk=user.pk).exists():
            return cluster.mapped_project
        return None
    if cluster.project_type not in {'PROJECT', 'EXECUTION'}:
        return None
    queryset = Project.objects.filter(pk=cluster.project_id)
    if is_privileged(user):
        return queryset.first()
    return queryset.filter(Q(owner=user) | Q(members=user)).distinct().first()


def _record_cluster_audit(cluster, action, actor, previous, current, note=''):
    return QualityFailureClusterAudit.objects.create(
        cluster=cluster,
        action=action,
        actor=actor,
        previous_value=redact_payload(previous or {}),
        new_value=redact_payload(current or {}),
        note=bound_text(redact_text(note, max_length=4096), 4096),
    )


def _paginate(view, queryset, serializer_class):
    page = view.paginate_queryset(queryset)
    if page is not None:
        return view.get_paginated_response(serializer_class(page, many=True).data)
    return Response(serializer_class(queryset, many=True).data)


def _parse_project_write_access(user, source_type: str, project_id: Any, project_type: str) -> bool:
    return can_write_quality_project(user, source_type, project_type, project_id)


def _choose_baseline(run: QualityRun, observation: QualityMetricObservation):
    queryset = QualityBaseline.objects.filter(
        source_type=run.source_type,
        project_type=run.project_type,
        project_id=run.project_id,
        metric_key=observation.metric_key,
        environment_fingerprint=run.environment_fingerprint,
        active=True,
    )
    if observation.profile_id:
        profile_match = queryset.filter(profile_id=observation.profile_id).first()
        if profile_match is not None:
            return profile_match
    return queryset.filter(profile__isnull=True).first() or queryset.first()


def recompute_run_comparisons(run: QualityRun) -> list[QualityComparison]:
    """Rebuild comparisons from quality metrics only; never reads source apps."""

    with transaction.atomic():
        QualityComparison.objects.filter(run=run).delete()
        observations = list(
            run.metrics.select_related("item", "profile").order_by("metric_key", "sample_key", "id")
        )
        selected: dict[str, QualityMetricObservation] = {}
        for observation in observations:
            previous = selected.get(observation.metric_key)
            if previous is None or (
                observation.sample_key == "summary" and previous.sample_key != "summary"
            ):
                selected[observation.metric_key] = observation
        comparisons: list[QualityComparison] = []
        for metric_key, observation in selected.items():
            baseline = _choose_baseline(run, observation)
            actual = {
                "value": observation.value,
                "source_type": run.source_type,
                "project_type": run.project_type,
                "project_id": run.project_id,
                "profile_id": observation.profile_id,
                "environment_fingerprint": run.environment_fingerprint,
                "unit": observation.unit,
            }
            baseline_data = None
            if baseline is not None:
                baseline_data = {
                    "value": baseline.value,
                    "source_type": baseline.source_type,
                    "project_type": baseline.project_type,
                    "project_id": baseline.project_id,
                    "profile_id": baseline.profile_id,
                    "environment_fingerprint": baseline.environment_fingerprint,
                    "tolerance": baseline.tolerance,
                    "direction": baseline.direction,
                    "unit": baseline.unit,
                    "metric_key": baseline.metric_key,
                }
            result = compare_baseline(actual, baseline_data, metric_key=metric_key)
            comparisons.append(
                QualityComparison.objects.create(
                    run=run,
                    baseline=baseline,
                    profile=observation.profile,
                    metric_key=metric_key,
                    baseline_value=result.get("baseline_value"),
                    actual_value=result.get("actual_value"),
                    delta=result.get("delta"),
                    tolerance=result.get("tolerance"),
                    unit=observation.unit,
                    verdict=result.get("verdict", "ERROR"),
                    details=redact_payload(
                        {
                            "delta_pct": result.get("delta_pct"),
                            "allowed_delta": result.get("allowed_delta"),
                            "direction": result.get("direction"),
                            "reason": result.get("reason"),
                            "mismatch_fields": result.get("mismatch_fields", []),
                            "sample_key": observation.sample_key,
                        }
                    ),
                )
            )
        return comparisons


class IngestionOutcomeSerializer(serializers.Serializer):
    source_type = serializers.CharField()
    source_execution_id = serializers.CharField()
    quality_run_id = serializers.IntegerField(allow_null=True)
    quality_status = serializers.CharField()
    created = serializers.BooleanField()
    updated = serializers.BooleanField()
    reused = serializers.BooleanField()
    source_missing = serializers.BooleanField()
    dry_run = serializers.BooleanField()
    warnings = serializers.ListField(child=serializers.CharField())


class IngestionResponseSerializer(serializers.Serializer):
    ingestion = IngestionOutcomeSerializer()
    run = QualityRunSerializer()


class IngestView(APIView):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]

    @extend_schema(request=IngestSerializer, responses={
        200: IngestionResponseSerializer, 201: IngestionResponseSerializer,
        400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT,
        409: OpenApiTypes.OBJECT, 500: OpenApiTypes.OBJECT,
    })
    def post(self, request):
        serializer = IngestSerializer(data=request.data)
        if not serializer.is_valid():
            return _error("INVALID_INGEST_REQUEST", "invalid source ingestion request", status.HTTP_400_BAD_REQUEST, fields=serializer.errors)
        source_type = serializer.validated_data["source_type"]
        execution_id = serializer.validated_data["source_execution_id"]
        try:
            execution = source_execution_queryset(source_type, execution_id)
        except (TypeError, ValueError):
            return _error("INVALID_SOURCE_EXECUTION", "source_execution_id is invalid", status.HTTP_400_BAD_REQUEST)
        if execution is None or not can_access_source_execution(request.user, source_type, execution):
            return _error("SOURCE_NOT_FOUND", "source execution not found", status.HTTP_404_NOT_FOUND)
        try:
            result = ingest_source(source_type, execution_id, allow_missing=False)
        except SourceNotTerminalError:
            return _error("SOURCE_RUNNING", "source execution is not terminal", status.HTTP_409_CONFLICT)
        except SourceNotFoundError:
            return _error("SOURCE_NOT_FOUND", "source execution not found", status.HTTP_404_NOT_FOUND)
        except AdapterError as exc:
            return _error("INGESTION_INVALID", _safe_error_message(exc), status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("quality source ingestion failed", extra={"source_type": source_type})
            return _error("INGESTION_FAILED", "quality ingestion failed", status.HTTP_500_INTERNAL_SERVER_ERROR)
        return Response(
            {
                "ingestion": result.as_dict(),
                "run": QualityRunSerializer(result.quality_run).data,
            },
            status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK,
        )


class MaintenanceQueueView(generics.GenericAPIView):
    """Paginated read-only maintenance signals from visible QI source data."""

    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options"]

    @extend_schema(
        parameters=[OpenApiParameter('days', int, enum=list(SUPPORTED_MAINTENANCE_WINDOWS)),
                    OpenApiParameter('page', int), OpenApiParameter('page_size', int)],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        try:
            days = int(request.query_params.get("days", "30"))
        except (TypeError, ValueError):
            days = 0
        if days not in SUPPORTED_MAINTENANCE_WINDOWS:
            return _error("INVALID_MAINTENANCE_WINDOW", "days must be one of 7, 30, or 90", status.HTTP_400_BAD_REQUEST)
        params = request.query_params.copy()
        params.pop("days", None)
        now = timezone.now()
        queryset = maintenance_profile_queryset(request.user, days=days, params=params, now=now)
        profiles = self.paginate_queryset(queryset)
        rows = build_maintenance_queue_rows(profiles, request.user, days=days, now=now)
        return self.get_paginated_response(rows)


class RunViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated, QualityProjectWritePermission]
    serializer_class = QualityRunSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        queryset = _run_queryset(self.request.user).order_by("-created_at")
        return apply_quality_filters(queryset, self.request.query_params)

    @action(detail=True, methods=["get"], url_path="items")
    def items(self, request, pk=None):
        run = self.get_object()
        queryset = QualityRunItem.objects.filter(run=run).order_by("id")
        queryset = apply_quality_filters(queryset, request.query_params)
        return _paginate(self, queryset, QualityRunItemSerializer)

    @action(detail=True, methods=["get"], url_path="evidence")
    def evidence(self, request, pk=None):
        run = self.get_object()
        queryset = QualityEvidence.objects.filter(run=run).order_by("-created_at")
        return _paginate(self, queryset, QualityEvidenceSerializer)

    @action(detail=True, methods=["post"], url_path="recompute")
    def recompute(self, request, pk=None):
        run = self.get_object()
        comparisons = recompute_run_comparisons(run)
        return Response(
            {
                "run": QualityRunSerializer(run).data,
                "comparisons": QualityComparisonSerializer(comparisons, many=True).data,
                "classification_mode": "deterministic",
            }
        )


class ItemViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    serializer_class = QualityRunItemSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        queryset = _item_queryset(self.request.user).order_by("-created_at", "id")
        return apply_quality_filters(queryset, self.request.query_params)

    @action(detail=True, methods=["get"], url_path="evidence")
    def evidence(self, request, pk=None):
        item = self.get_object()
        queryset = QualityEvidence.objects.filter(item=item).order_by("-created_at")
        return _paginate(self, queryset, QualityEvidenceSerializer)


class EvidenceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    serializer_class = QualityEvidenceSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        queryset = _evidence_queryset(self.request.user).order_by("-created_at")
        return apply_quality_filters(queryset, self.request.query_params)


class FailureViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated, QualityProjectWritePermission]
    serializer_class = QualityFailureSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options", "patch", "post"]

    def get_queryset(self):
        queryset = _failure_queryset(self.request.user).order_by("-created_at")
        return apply_quality_filters(queryset, self.request.query_params)

    @action(detail=True, methods=["patch", "post"], url_path="review")
    def review(self, request, pk=None):
        failure = self.get_object()
        serializer = FailureReviewSerializer(data=request.data)
        if not serializer.is_valid():
            return _error("INVALID_FAILURE_REVIEW", "invalid failure review", status.HTTP_400_BAD_REQUEST, fields=serializer.errors)
        values = serializer.validated_data
        previous_taxonomy = failure.taxonomy_code
        failure.taxonomy_code = values["taxonomy_code"]
        if "subtype" in values:
            failure.subtype = values["subtype"]
        failure.classifier = "HUMAN"
        failure.reviewer = request.user
        failure.reviewed_at = timezone.now()
        failure.review_note = bound_text(redact_text(values.get("review_note", ""), max_length=4096), 4096)
        failure.save(update_fields=["taxonomy_code", "subtype", "classifier", "reviewer", "reviewed_at", "review_note", "updated_at"])
        QualityFailureReviewAudit.objects.create(
            failure=failure,
            source_failure_key=failure.dedupe_key,
            actor=request.user,
            previous_taxonomy=previous_taxonomy,
            new_taxonomy=failure.taxonomy_code,
            note=failure.review_note,
        )
        return Response(QualityFailureSerializer(failure).data)


class FailureReviewAuditViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    serializer_class = QualityFailureReviewAuditSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        return QualityFailureReviewAudit.objects.filter(
            failure__run__in=_run_queryset(self.request.user)
        ).select_related("failure", "actor").order_by("-created_at")


class FailureClusterViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated, QualityProjectWritePermission]
    serializer_class = QualityFailureClusterSerializer
    pagination_class = QualityPagination
    http_method_names = ['get', 'head', 'options', 'patch', 'post']

    def get_queryset(self):
        queryset = _cluster_queryset(self.request.user).order_by('-last_seen_at', '-created_at')
        return apply_quality_filters(queryset, self.request.query_params, date_field='last_seen_at')

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=['get'], url_path='history')
    def history(self, request, pk=None):
        cluster = self.get_object()
        failures = QualityFailure.objects.filter(
            Q(item__isnull=True) | Q(item__run_id=F('run_id')),
            cluster_key=cluster.cluster_key,
            run__source_type=cluster.source_type, run__project_type=cluster.project_type,
            run__project_id=cluster.project_id, run__in=_run_queryset(request.user),
        ).select_related('run', 'item').order_by('-run__finished_at', '-created_at', '-pk')
        page = self.paginate_queryset(failures)
        page = list(page if page is not None else failures[:50])
        item_ids = [failure.item_id for failure in page if failure.item_id]
        evidence_by_item = defaultdict(list)
        evidence = QualityEvidence.objects.filter(item_id__in=item_ids, run_id=F('item__run_id'))
        evidence_counts = dict(
            evidence.values("item_id").annotate(total=Count("pk")).values_list("item_id", "total")
        )
        evidence_rows = evidence.select_related("run", "item").annotate(
            evidence_rank=Window(
                expression=RowNumber(),
                partition_by=[F("item_id")],
                order_by=[F("created_at").desc(), F("pk").desc()],
            )
        ).filter(evidence_rank__lte=20).order_by("item_id", "-created_at", "-pk")
        for evidence in evidence_rows:
            evidence_by_item[evidence.item_id].append(QualityEvidenceSerializer(evidence).data)
        failure_ids = [failure.pk for failure in page]
        review_counts = dict(
            QualityFailureReviewAudit.objects.filter(failure_id__in=failure_ids)
            .values("failure_id").annotate(total=Count("pk")).values_list("failure_id", "total")
        )
        reviews_by_failure = defaultdict(list)
        review_rows = QualityFailureReviewAudit.objects.filter(
            failure_id__in=failure_ids,
            failure__run__in=_run_queryset(request.user),
        ).select_related("actor").annotate(
            review_rank=Window(
                expression=RowNumber(),
                partition_by=[F("failure_id")],
                order_by=[F("created_at").desc(), F("pk").desc()],
            )
        ).filter(review_rank__lte=10).order_by("failure_id", "-created_at", "-pk")
        for review in review_rows:
            reviews_by_failure[review.failure_id].append(QualityFailureReviewAuditSerializer(review).data)
        entries = [
            {
                'failure': QualityFailureSerializer(failure).data,
                'run': QualityRunSerializer(failure.run).data,
                'item': QualityRunItemSerializer(failure.item).data if failure.item else None,
                'evidence': evidence_by_item.get(failure.item_id, []),
                'evidence_truncated': evidence_counts.get(failure.item_id, 0) > 20,
                'review_history': reviews_by_failure.get(failure.pk, []),
                'review_history_truncated': review_counts.get(failure.pk, 0) > 10,
            }
            for failure in page
        ]
        if self.paginator is not None:
            return self.get_paginated_response(entries)
        return Response({'count': len(entries), 'results': entries})

    def _save_audit(self, cluster, action, previous, current, note=''):
        _record_cluster_audit(cluster, action, self.request.user, previous, current, note)

    @action(detail=True, methods=['post'], url_path='map-project')
    def map_project(self, request, pk=None):
        cluster = self.get_object()
        project = Project.objects.filter(pk=request.data.get('project_id')).first()
        if project is None or not user_can_write_project(request.user, project):
            return _error('PROJECT_FORBIDDEN', 'project is not writable', status.HTTP_404_NOT_FOUND)
        previous = {'project_id': cluster.project_id}
        cluster.mapped_project = project
        cluster.save(update_fields=['mapped_project', 'updated_at'])
        _record_cluster_audit(cluster, 'PROJECT_MAPPED', request.user, previous, {'project_id': project.pk})
        return Response(QualityFailureClusterSerializer(cluster).data)

    @action(detail=True, methods=['patch', 'post'], url_path='owner')
    def owner(self, request, pk=None):
        cluster = self.get_object()
        owner_id = request.data.get('owner_id')
        owner = None
        if owner_id not in (None, ''):
            owner = get_user_model().objects.filter(pk=owner_id).first()
            if owner is None:
                return _error('OWNER_NOT_FOUND', 'owner not found', status.HTTP_404_NOT_FOUND)
            project = _cluster_project(cluster, request.user)
            if project is None:
                if not is_privileged(request.user) and owner.pk != request.user.pk:
                    return _error('OWNER_FORBIDDEN', 'owner must be the current user for this source project', status.HTTP_403_FORBIDDEN)
            elif not is_privileged(request.user) and not (
                project.owner_id == owner.pk or project.members.filter(pk=owner.pk).exists()
            ):
                return _error('OWNER_FORBIDDEN', 'owner is not a member of the cluster project', status.HTTP_403_FORBIDDEN)
        previous = {'owner_id': cluster.owner_id}
        cluster.owner = owner
        cluster.save(update_fields=['owner', 'updated_at'])
        self._save_audit(cluster, 'OWNER_CHANGED', previous, {'owner_id': cluster.owner_id})
        return Response(QualityFailureClusterSerializer(cluster).data)

    @action(detail=True, methods=['post'], url_path='link-defect')
    def link_defect(self, request, pk=None):
        cluster = self.get_object()
        project = _cluster_project(cluster, request.user)
        if project is None:
            return _error('DEFECT_LINK_UNSUPPORTED', 'cluster source is not mapped to a TestHub project', status.HTTP_400_BAD_REQUEST)
        defect = Defect.objects.filter(pk=request.data.get('defect_id'), project=project).first()
        if defect is None:
            return _error('DEFECT_NOT_FOUND', 'defect not found in the cluster project', status.HTTP_404_NOT_FOUND)
        previous = {'defect_id': cluster.defect_id}
        cluster.defect = defect
        cluster.external_provider = defect.external_provider or cluster.external_provider
        cluster.external_key = defect.external_key or cluster.external_key
        cluster.external_url = defect.external_url or cluster.external_url
        cluster.save(update_fields=['defect', 'external_provider', 'external_key', 'external_url', 'updated_at'])
        self._save_audit(cluster, 'DEFECT_LINKED', previous, {'defect_id': defect.pk})
        return Response(QualityFailureClusterSerializer(cluster).data)

    @action(detail=True, methods=['post'], url_path='create-defect')
    def create_defect(self, request, pk=None):
        cluster = self.get_object()
        if cluster.defect_id:
            return Response(QualityFailureClusterSerializer(cluster).data)
        project = _cluster_project(cluster, request.user)
        if project is None:
            return _error('DEFECT_CREATE_UNSUPPORTED', 'cluster source is not mapped to a TestHub project', status.HTTP_400_BAD_REQUEST)
        title = bound_text(redact_text(request.data.get('title') or f'Automated failure: {cluster.signature}', max_length=300), 300)
        description = bound_text(redact_text(request.data.get('description') or cluster.metadata.get('last_message', ''), max_length=10000), 10000)
        source = {
            'API': 'api_testing',
            'UI': 'ui_automation',
            'APP': 'app_automation',
            'PERF': 'manual',
            'EXECUTION': 'api_testing',
        }.get(cluster.source_type, 'manual')
        defect = Defect.objects.create(
            title=title,
            description=description,
            actual_result=description,
            project=project,
            reporter=request.user,
            assignee=cluster.owner,
            source=source,
            defect_type='performance' if cluster.taxonomy_code == 'PERFORMANCE' else 'functional',
        )
        cluster.defect = defect
        cluster.save(update_fields=['defect', 'updated_at'])
        self._save_audit(cluster, 'DEFECT_CREATED', {}, {'defect_id': defect.pk}, note='human-confirmed cluster action')
        return Response(QualityFailureClusterSerializer(cluster).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='link-external')
    def link_external(self, request, pk=None):
        cluster = self.get_object()
        provider = bound_text(redact_text(request.data.get('provider', ''), max_length=32), 32)
        key = bound_text(redact_text(request.data.get('key', ''), max_length=255), 255)
        url = safe_reference(request.data.get('url', ''))
        if not provider or not key:
            return _error('EXTERNAL_LINK_INVALID', 'provider and key are required', status.HTTP_400_BAD_REQUEST)
        previous = {
            'external_provider': cluster.external_provider,
            'external_key': cluster.external_key,
            'external_url': cluster.external_url,
        }
        cluster.external_provider = provider
        cluster.external_key = key
        cluster.external_url = url
        cluster.save(update_fields=['external_provider', 'external_key', 'external_url', 'updated_at'])
        self._save_audit(cluster, 'EXTERNAL_LINKED', previous, {
            'external_provider': provider,
            'external_key': key,
            'external_url': url,
        })
        return Response(QualityFailureClusterSerializer(cluster).data)


class FailureClusterAuditViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    serializer_class = QualityFailureClusterAuditSerializer
    pagination_class = QualityPagination
    http_method_names = ['get', 'head', 'options']

    def get_queryset(self):
        return QualityFailureClusterAudit.objects.filter(
            cluster__in=_cluster_queryset(self.request.user)
        ).select_related('cluster', 'actor').order_by('-created_at')


class ProfileViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated, QualityProjectWritePermission]
    serializer_class = QualityTestProfileSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        queryset = _profile_queryset(self.request.user).order_by("-last_seen_at", "-created_at")
        return apply_quality_filters(queryset, self.request.query_params, date_field="last_seen_at")

    @action(detail=True, methods=["get"], url_path="history")
    def history(self, request, pk=None):
        profile = self.get_object()
        queryset = QualityRunItem.objects.filter(
            run__source_type=profile.source_type,
            run__project_type=profile.project_type,
            run__project_id=profile.project_id,
            test_key=profile.test_key,
            run__in=_run_queryset(request.user),
        ).filter(
            Q(environment_fingerprint=profile.environment_fingerprint)
            | Q(environment_fingerprint__in=['', 'unknown'], run__environment_fingerprint=profile.environment_fingerprint)
        ).order_by("-created_at", "-id")
        return _paginate(self, queryset, QualityRunItemSerializer)

    @action(detail=True, methods=["post"], url_path="quarantine")
    def quarantine(self, request, pk=None):
        profile = self.get_object()
        serializer = QuarantineCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return _error("INVALID_QUARANTINE", "invalid quarantine request", status.HTTP_400_BAD_REQUEST, fields=serializer.errors)
        values = serializer.validated_data
        starts_at = values.get("starts_at") or timezone.now()
        expires_at = values.get("expires_at")
        if expires_at is not None and expires_at <= starts_at:
            return _error("INVALID_QUARANTINE", "expires_at must be after starts_at", status.HTTP_400_BAD_REQUEST)
        requires_approval = bool(values.get("requires_approval"))
        approval_status = (
            QualityQuarantineApprovalStatus.PENDING
            if requires_approval else QualityQuarantineApprovalStatus.APPROVED
        )
        now = timezone.now()
        quarantine = QualityQuarantine.objects.create(
            profile=profile,
            status=QualityQuarantineStatus.ACTIVE,
            reason=bound_text(redact_text(values["reason"], max_length=4096), 4096),
            owner=request.user,
            approval_status=approval_status,
            approved_by=None if requires_approval else request.user,
            approved_at=None if requires_approval else now,
            approval_note="" if requires_approval else "created by authenticated operator",
            note=bound_text(redact_text(values.get("note", ""), max_length=4096), 4096),
            created_by=request.user,
            starts_at=starts_at,
            expires_at=expires_at,
        )
        record_quarantine_audit(
            quarantine,
            action="CREATE",
            actor=request.user,
            reason=values["reason"],
            previous_status="",
            new_status=approval_status,
            metadata={"requires_approval": requires_approval},
        )
        if not requires_approval:
            record_quarantine_audit(
                quarantine,
                action="APPROVE",
                actor=request.user,
                reason="created by authenticated operator",
                previous_status="PENDING",
                new_status="APPROVED",
            )
        return Response(QualityQuarantineSerializer(quarantine).data, status=status.HTTP_201_CREATED)


class QuarantineViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated, QualityProjectWritePermission]
    serializer_class = QualityQuarantineSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options", "post"]

    def get_queryset(self):
        params = self.request.query_params
        profile_scope = {key: params[key] for key in (
            'source_type', 'project_type', 'project_id', 'environment_fingerprint',
        ) if params.get(key) not in (None, '')}
        profiles = apply_quality_filters(_profile_queryset(self.request.user), profile_scope)
        queryset = QualityQuarantine.objects.filter(profile__in=profiles).select_related('profile').order_by('-created_at')
        requested_status = params.get('status')
        if requested_status not in (None, ''):
            if requested_status not in QualityQuarantineStatus.values:
                raise ValidationError({'status': 'invalid quarantine status'})
            queryset = queryset.filter(status=requested_status)
        return apply_quality_filters(queryset, params)

    @action(detail=True, methods=["post"], url_path="approve")
    def approve(self, request, pk=None):
        quarantine = self.get_object()
        try:
            quarantine = approve_quarantine(quarantine, request.user, request.data.get("note", ""))
        except QuarantineGovernanceError as exc:
            return _error("QUARANTINE_APPROVAL_INVALID", str(exc), status.HTTP_409_CONFLICT)
        return Response(QualityQuarantineSerializer(quarantine).data)

    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, pk=None):
        quarantine = self.get_object()
        try:
            quarantine = reject_quarantine(quarantine, request.user, request.data.get("note", ""))
        except QuarantineGovernanceError as exc:
            return _error("QUARANTINE_APPROVAL_INVALID", str(exc), status.HTTP_409_CONFLICT)
        return Response(QualityQuarantineSerializer(quarantine).data)

    @action(detail=True, methods=["post"], url_path="release")
    def release(self, request, pk=None):
        quarantine = self.get_object()
        try:
            quarantine = release_quarantine(quarantine, request.user, request.data.get("reason", ""))
        except QuarantineGovernanceError as exc:
            return _error("QUARANTINE_TERMINAL", str(exc), status.HTTP_400_BAD_REQUEST)
        return Response(QualityQuarantineSerializer(quarantine).data)


class QuarantineAuditViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    serializer_class = QualityQuarantineAuditSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        queryset = QualityQuarantineAudit.objects.filter(
            profile__in=_profile_queryset(self.request.user)
        ).select_related("quarantine", "profile", "execution_job", "actor").order_by("-created_at")
        return apply_quality_filters(queryset, self.request.query_params, date_field="created_at")


class MetricViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    serializer_class = QualityMetricObservationSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        queryset = _metric_queryset(self.request.user).order_by("-created_at")
        return apply_quality_filters(queryset, self.request.query_params)


class BaselineViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    pagination_class = QualityPagination
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]

    def get_queryset(self):
        queryset = _baseline_queryset(self.request.user).select_related("profile", "source_run").order_by("-updated_at")
        return apply_quality_filters(queryset, self.request.query_params, date_field="updated_at")

    def get_serializer_class(self):
        if self.request.method in {"POST", "PUT", "PATCH"}:
            return QualityBaselineWriteSerializer
        return QualityBaselineSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            return _error("INVALID_BASELINE", "invalid baseline", status.HTTP_400_BAD_REQUEST, fields=serializer.errors)
        values = dict(serializer.validated_data)
        profile_id = values.pop("profile_id", None)
        if not _parse_project_write_access(request.user, values["source_type"], values["project_id"], values["project_type"]):
            return _error("PROJECT_FORBIDDEN", "project is not writable", status.HTTP_404_NOT_FOUND)
        if profile_id is not None:
            profile = _profile_queryset(request.user).filter(
                pk=profile_id,
                source_type=values["source_type"],
                project_type=values["project_type"],
                project_id=values["project_id"],
            ).first()
            if profile is None:
                return _error("PROFILE_NOT_FOUND", "quality profile not found", status.HTTP_404_NOT_FOUND)
            values["profile"] = profile
        values["snapshot"] = redact_payload(values.get("snapshot", {}) or {})
        baseline = QualityBaseline.objects.create(
            **values,
            created_by=request.user,
            updated_by=request.user,
        )
        return Response(QualityBaselineSerializer(baseline).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        baseline = self.get_object()
        if not _parse_project_write_access(
            request.user, baseline.source_type, baseline.project_id, baseline.project_type,
        ):
            return _error("PROJECT_FORBIDDEN", "project is not writable", status.HTTP_404_NOT_FOUND)
        serializer = self.get_serializer(baseline, data=request.data, partial=kwargs.pop("partial", False))
        if not serializer.is_valid():
            return _error("INVALID_BASELINE", "invalid baseline", status.HTTP_400_BAD_REQUEST, fields=serializer.errors)
        values = dict(serializer.validated_data)
        has_profile = "profile_id" in values
        profile_id = values.pop("profile_id", None)
        source_type = values.get("source_type", baseline.source_type)
        project_type = values.get("project_type", baseline.project_type)
        project_id = values.get("project_id", baseline.project_id)
        if not _parse_project_write_access(request.user, source_type, project_id, project_type):
            return _error("PROJECT_FORBIDDEN", "project is not writable", status.HTTP_404_NOT_FOUND)
        if has_profile:
            if profile_id is None:
                values["profile"] = None
            else:
                profile = _profile_queryset(request.user).filter(
                    pk=profile_id,
                    source_type=source_type,
                    project_type=project_type,
                    project_id=project_id,
                ).first()
                if profile is None:
                    return _error("PROFILE_NOT_FOUND", "quality profile not found", status.HTTP_404_NOT_FOUND)
                values["profile"] = profile
        elif baseline.profile_id and not _profile_queryset(request.user).filter(
            pk=baseline.profile_id, source_type=source_type, project_type=project_type, project_id=project_id,
        ).exists():
            return _error("PROFILE_NOT_FOUND", "quality profile identity does not match baseline", status.HTTP_404_NOT_FOUND)
        for key, value in values.items():
            if key == "snapshot":
                value = redact_payload(value or {})
            setattr(baseline, key, value)
        baseline.updated_by = request.user
        baseline.save()
        return Response(QualityBaselineSerializer(baseline).data)

    def destroy(self, request, *args, **kwargs):
        baseline = self.get_object()
        if not _parse_project_write_access(
            request.user, baseline.source_type, baseline.project_id, baseline.project_type,
        ):
            return _error("PROJECT_FORBIDDEN", "project is not writable", status.HTTP_404_NOT_FOUND)
        baseline.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ComparisonViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]
    serializer_class = QualityComparisonSerializer
    pagination_class = QualityPagination
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        queryset = _comparison_queryset(self.request.user).order_by("-created_at")
        return apply_quality_filters(queryset, self.request.query_params)


@extend_schema(responses=OpenApiTypes.OBJECT)
class SummaryView(APIView):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]

    def get(self, request):
        runs = apply_quality_filters(_run_queryset(request.user), request.query_params)
        run_list = list(runs.only("id", "source_type", "quality_status", "project_id"))
        run_ids = [run.id for run in run_list]
        items = QualityRunItem.objects.filter(run_id__in=run_ids)
        failures = QualityFailure.objects.filter(run_id__in=run_ids)
        by_source: dict[str, int] = defaultdict(int)
        by_quality: dict[str, int] = defaultdict(int)
        by_outcome: dict[str, int] = defaultdict(int)
        by_taxonomy: dict[str, int] = defaultdict(int)
        for run in run_list:
            by_source[run.source_type] += 1
            by_quality[run.quality_status] += 1
        for item in items:
            by_outcome[item.outcome] += 1
        for failure in failures:
            by_taxonomy[failure.taxonomy_code] += 1
        return Response(
            {
                "run_count": len(run_list),
                "item_count": items.count(),
                "failure_count": failures.count(),
                "runs_by_source": dict(by_source),
                "runs_by_quality_status": dict(by_quality),
                "items_by_outcome": dict(by_outcome),
                "failures_by_taxonomy": dict(by_taxonomy),
                "classification_mode": "deterministic",
            }
        )


@extend_schema(responses=OpenApiTypes.OBJECT)
class TrendView(APIView):
    permission_classes = [QualityIntelligenceEnabledPermission, IsAuthenticated]

    def get(self, request):
        runs = apply_quality_filters(_run_queryset(request.user), request.query_params)
        buckets: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "partial": 0, "failed_items": 0, "passed_items": 0})
        for run in runs.only("id", "created_at", "quality_status"):
            key = run.created_at.date().isoformat() if run.created_at else "unknown"
            buckets[key]["runs"] += 1
            if run.quality_status == "PARTIAL":
                buckets[key]["partial"] += 1
            item_counts = run.items.values("outcome").annotate(count=Count("id"))
            for row in item_counts:
                if row["outcome"] in {"FAIL", "ERROR"}:
                    buckets[key]["failed_items"] += row["count"]
                elif row["outcome"] == "PASS":
                    buckets[key]["passed_items"] += row["count"]
        points = [{"date": key, **buckets[key]} for key in sorted(buckets)]
        return Response({"points": points, "classification_mode": "deterministic"})


__all__ = [
    "BaselineViewSet",
    "ComparisonViewSet",
    "EvidenceViewSet",
    "FailureViewSet",
    "FailureReviewAuditViewSet",
    "IngestView",
    "ItemViewSet",
    "MetricViewSet",
    "ProfileViewSet",
    "QuarantineViewSet",
    "QuarantineAuditViewSet",
    "RunViewSet",
    "SummaryView",
    "TrendView",
    "recompute_run_comparisons",
]
