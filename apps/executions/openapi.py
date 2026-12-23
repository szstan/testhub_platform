"""Wire contracts for execution APIViews, not runtime validation or model inputs."""
from drf_spectacular.utils import OpenApiParameter, extend_schema_field
from rest_framework import serializers

from apps.quality_intelligence.serializers import QualityEvidenceSerializer
from .serializers import ExecutionArtifactSerializer


@extend_schema_field({'type': 'string', 'format': 'binary'})
class ResultFileField(serializers.FileField):
    pass


class CIResultUploadSerializer(serializers.Serializer):
    project_id = serializers.IntegerField(min_value=1)
    format = serializers.ChoiceField(choices=('junit', 'allure'))
    external_run_id = serializers.CharField(max_length=255)
    build_reference = serializers.CharField(required=False, allow_blank=True)
    file = ResultFileField(help_text='JUnit XML or Allure JSON, at most 20 MiB and 5000 cases.')


class CIImportReceiptSerializer(serializers.Serializer):
    job_id = serializers.IntegerField()
    created = serializers.BooleanField()
    format = serializers.ChoiceField(choices=('junit', 'allure'))
    external_run_id = serializers.CharField()
    total = serializers.IntegerField()
    passed = serializers.IntegerField()
    failed = serializers.IntegerField()
    skipped = serializers.IntegerField()
    matched = serializers.IntegerField()
    unmatched = serializers.IntegerField()
    status = serializers.CharField()


class ExecutionMetricsQuerySerializer(serializers.Serializer):
    project = serializers.IntegerField(min_value=1, required=False)
    days = serializers.IntegerField(min_value=1, max_value=365, default=30)


class RecentExecutionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    project = serializers.IntegerField()
    source_type = serializers.CharField()
    source_id = serializers.CharField(allow_blank=True)
    build_reference = serializers.CharField(allow_blank=True)
    status = serializers.CharField()
    quality_gate = serializers.JSONField()
    created_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField(allow_null=True)
    error_message = serializers.CharField(allow_blank=True)


class ExecutionMetricsSerializer(serializers.Serializer):
    window_days = serializers.IntegerField()
    total_jobs = serializers.IntegerField()
    ci_jobs = serializers.IntegerField()
    ci_association_rate = serializers.FloatField()
    unmatched_results = serializers.IntegerField()
    gate_evaluations = serializers.IntegerField()
    gate_pass_rate = serializers.FloatField()
    failure_categories = serializers.DictField(child=serializers.IntegerField())
    flaky_profiles = serializers.IntegerField()
    recent_runs = RecentExecutionSerializer(many=True)
    route_readiness = serializers.DictField(child=serializers.BooleanField())
    enabled_bindings = serializers.DictField(child=serializers.IntegerField())
    integration_health = serializers.DictField()
    scale = serializers.DictField()


class EvidencePageSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    has_next = serializers.BooleanField()


class EvidencePaginationSerializer(serializers.Serializer):
    execution_artifacts = EvidencePageSerializer()
    quality_evidence = EvidencePageSerializer()


class EvidenceExplorerSerializer(serializers.Serializer):
    execution_artifacts = ExecutionArtifactSerializer(many=True)
    quality_evidence = QualityEvidenceSerializer(many=True)
    counts = serializers.DictField(child=serializers.IntegerField())
    pagination = EvidencePaginationSerializer()


EVIDENCE_FILTERS = [
    *[OpenApiParameter(name, {'type': 'integer', 'minimum': 1})
      for name in ('project', 'job', 'attempt', 'quality_run')],
    *[OpenApiParameter(name, {'type': 'integer', 'minimum': 1, 'maximum': 200})
      for name in ('limit', 'page_size', 'artifact_page_size', 'quality_page_size')],
    *[OpenApiParameter(name, {'type': 'integer', 'minimum': 1, 'maximum': 1000000},
                       description='Maximum effective offset: 100000.')
      for name in ('page', 'artifact_page', 'quality_page')],
    *[OpenApiParameter(name, str) for name in ('case_key', 'media_type', 'evidence_type', 'availability')],
]


class CIWebhookReceiptSerializer(serializers.Serializer):
    event_id = serializers.CharField()
    created = serializers.BooleanField()
    job_id = serializers.IntegerField(allow_null=True)
    status = serializers.CharField()


WEBHOOK_HEADERS = [
    OpenApiParameter('X-TestHub-Profile', int, OpenApiParameter.HEADER, required=True),
    OpenApiParameter('X-TestHub-Event', str, OpenApiParameter.HEADER,
                     description='Required unless X-GitHub-Delivery, X-Gitlab-Event-UUID or X-Request-ID is supplied.'),
    OpenApiParameter('X-TestHub-Signature', str, OpenApiParameter.HEADER,
                     description='Required signature. GitHub also accepts X-Hub-Signature-256.'),
    OpenApiParameter('X-TestHub-Timestamp', str, OpenApiParameter.HEADER,
                     description='Required Unix timestamp for all providers except github.'),
]
