from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .serializers import PerfMetricSampleSerializer


class PerfShareAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = 'apps.perf_testing.auth.ShareTokenAuthentication'
    name = 'perfShareAuth'

    def get_security_definition(self, auto_schema):
        return {
            'type': 'apiKey', 'in': 'query', 'name': 'token',
            'description': 'Expiring share link, restricted to the linked performance execution.',
        }


class StringOrStringListField(serializers.JSONField):
    pass


extend_schema_field({
    'oneOf': [
        {'type': 'string'},
        {'type': 'array', 'items': {'type': 'string'}},
    ],
})(StringOrStringListField)


class ErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()


class DetailErrorResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()


class PerfComparisonValidationErrorResponseSerializer(serializers.Serializer):
    error = StringOrStringListField(help_text=(
        'Direct validation responses use a string; DRF ValidationError responses '
        'serialize the same message as an array of strings.'
    ))


class EngineStatusEntryResponseSerializer(serializers.Serializer):
    name = serializers.ChoiceField(choices=('BUILTIN', 'LOCUST', 'JMETER'))
    label = serializers.CharField()
    available = serializers.BooleanField()
    version = serializers.CharField(allow_null=True, allow_blank=True)
    description = serializers.CharField()


class EngineStatusLimitsResponseSerializer(serializers.Serializer):
    max_concurrency = serializers.IntegerField()
    max_target_rps = serializers.IntegerField()
    max_duration = serializers.IntegerField()
    max_concurrent_executions = serializers.IntegerField()


class EngineStatusResponseSerializer(serializers.Serializer):
    engines = EngineStatusEntryResponseSerializer(many=True)
    websocket = serializers.BooleanField()
    limits = EngineStatusLimitsResponseSerializer()


class PerfComparisonBriefResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    project_id = serializers.IntegerField()
    execution_ids = serializers.ListField(child=serializers.IntegerField())
    reference_execution_id = serializers.IntegerField(allow_null=True)
    has_ai_analysis = serializers.BooleanField()
    created_by = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()


class PerfComparisonListResponseSerializer(serializers.Serializer):
    items = PerfComparisonBriefResponseSerializer(many=True)
    total = serializers.IntegerField()


class PerfComparisonMetricSummaryResponseSerializer(serializers.Serializer):
    total_requests = serializers.IntegerField(allow_null=True)
    tps = serializers.FloatField(allow_null=True)
    peak_tps = serializers.FloatField(allow_null=True)
    avg_rt = serializers.FloatField(allow_null=True)
    p90_rt = serializers.FloatField(allow_null=True)
    p95_rt = serializers.FloatField(allow_null=True)
    p99_rt = serializers.FloatField(allow_null=True)
    max_rt = serializers.FloatField(allow_null=True)
    error_rate = serializers.FloatField(allow_null=True)


class PerfComparisonMetricDeltaResponseSerializer(serializers.Serializer):
    total_requests = serializers.FloatField(allow_null=True)
    tps = serializers.FloatField(allow_null=True)
    peak_tps = serializers.FloatField(allow_null=True)
    avg_rt = serializers.FloatField(allow_null=True)
    p90_rt = serializers.FloatField(allow_null=True)
    p95_rt = serializers.FloatField(allow_null=True)
    p99_rt = serializers.FloatField(allow_null=True)
    max_rt = serializers.FloatField(allow_null=True)
    error_rate = serializers.FloatField(allow_null=True)


class PerfComparisonExecutionResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    execution_no = serializers.CharField()
    scenario_name = serializers.CharField(allow_blank=True)
    status = serializers.CharField()
    sla_result = serializers.CharField()
    created_at = serializers.DateTimeField(allow_null=True)
    duration = serializers.FloatField(allow_null=True)
    load_snapshot = serializers.JSONField()
    is_reference = serializers.BooleanField()
    summary = PerfComparisonMetricSummaryResponseSerializer()
    delta_pct = PerfComparisonMetricDeltaResponseSerializer()
    samples = PerfMetricSampleSerializer(many=True)


class PerfComparisonStepValueResponseSerializer(serializers.Serializer):
    execution_no = serializers.CharField()
    tps = serializers.FloatField(required=False, allow_null=True)
    avg_rt = serializers.FloatField(required=False, allow_null=True)
    p95_rt = serializers.FloatField(required=False, allow_null=True)
    error_rate = serializers.FloatField(required=False, allow_null=True)


class PerfComparisonStepResponseSerializer(serializers.Serializer):
    step_name = serializers.CharField()
    values = PerfComparisonStepValueResponseSerializer(many=True)


class PerfComparisonSnapshotResponseSerializer(serializers.Serializer):
    baseline_execution_no = serializers.CharField(allow_blank=True)
    reference_execution_id = serializers.IntegerField(allow_null=True)
    metric_keys = serializers.ListField(child=serializers.CharField())
    executions = PerfComparisonExecutionResponseSerializer(many=True)
    step_comparison = PerfComparisonStepResponseSerializer(many=True)


class PerfComparisonDetailResponseSerializer(PerfComparisonBriefResponseSerializer):
    snapshot = PerfComparisonSnapshotResponseSerializer()
    ai_analysis = serializers.CharField(allow_null=True, allow_blank=True)


class PerfComparisonCreateRequestSerializer(serializers.Serializer):
    execution_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=9223372036854775807),
        min_length=2,
        max_length=5,
        required=True,
    )
    project_id = serializers.IntegerField(required=False, allow_null=True)
    reference_execution_id = serializers.IntegerField(required=False, allow_null=True)
    title = serializers.CharField(required=False, allow_blank=True, max_length=200)
    ai_analyze = serializers.BooleanField(required=False, default=False)


class PerfRegressionEnvironmentResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=('same', 'different', 'unknown'))
    reason = serializers.ChoiceField(choices=(
        'baseline_missing', 'scenario_mismatch', 'baseline_execution_scenario_mismatch',
        'baseline_execution_missing', 'execution_not_completed', 'same_execution',
        'baseline_execution_not_completed', 'environment_fingerprint_missing',
        'environment_fingerprint_differs', 'environment_fingerprint_matches',
    ))


class PerfRegressionThresholdResponseSerializer(serializers.Serializer):
    metric = serializers.ChoiceField(choices=('avg_rt', 'p95_rt', 'p99_rt', 'tps'))
    label = serializers.CharField()
    direction = serializers.ChoiceField(choices=('lower_better', 'higher_better'))
    baseline_value = serializers.FloatField()
    tolerance_pct = serializers.FloatField()


class PerfRegressionMonitorSampleResponseSerializer(serializers.Serializer):
    ts_offset = serializers.IntegerField()
    sampled_at = serializers.DateTimeField(allow_null=True)
    active_users = serializers.IntegerField(allow_null=True)
    tps = serializers.FloatField(allow_null=True)
    avg_rt = serializers.FloatField(allow_null=True)
    p90_rt = serializers.FloatField(allow_null=True)
    p95_rt = serializers.FloatField(allow_null=True)
    p99_rt = serializers.FloatField(allow_null=True)
    error_rate = serializers.FloatField(allow_null=True)
    total_requests = serializers.IntegerField(allow_null=True)
    cpu_percent = serializers.FloatField(allow_null=True)
    memory_mb = serializers.FloatField(allow_null=True)


class PerfRegressionWindowResponseSerializer(serializers.Serializer):
    metric = serializers.ChoiceField(choices=('avg_rt', 'p95_rt', 'p99_rt', 'tps'))
    label = serializers.CharField()
    baseline_value = serializers.FloatField()
    tolerance_pct = serializers.FloatField()
    direction = serializers.ChoiceField(choices=('lower_better', 'higher_better'))
    worst_value = serializers.FloatField()
    worst_change_pct = serializers.FloatField()
    start_offset = serializers.IntegerField()
    end_offset = serializers.IntegerField()
    start_at = serializers.DateTimeField(allow_null=True)
    end_at = serializers.DateTimeField(allow_null=True)
    copy_text = serializers.CharField()
    sample_count = serializers.IntegerField()
    sample_interval_seconds = serializers.IntegerField(allow_null=True)
    monitor_samples = PerfRegressionMonitorSampleResponseSerializer(many=True)
    monitor_samples_truncated = serializers.BooleanField()
    continuity = serializers.ChoiceField(choices=('observed_samples_only',))


class PerfRegressionWindowAnalysisResponseSerializer(serializers.Serializer):
    has_baseline = serializers.BooleanField()
    baseline_execution_no = serializers.CharField(required=False, allow_blank=True)
    environment = PerfRegressionEnvironmentResponseSerializer()
    evaluation_status = serializers.ChoiceField(choices=(
        'no_baseline', 'environment_same', 'environment_different', 'environment_unknown',
        'no_baseline_metrics', 'no_samples', 'evaluated',
    ))
    sample_total = serializers.IntegerField()
    thresholds = PerfRegressionThresholdResponseSerializer(many=True)
    unavailable_metrics = serializers.ListField(child=serializers.ChoiceField(
        choices=('avg_rt', 'p95_rt', 'p99_rt', 'tps'),
    ))
    sample_interval_seconds = serializers.IntegerField(required=False, allow_null=True)
    window_count = serializers.IntegerField(required=False)
    windows_truncated = serializers.BooleanField(required=False)
    windows = PerfRegressionWindowResponseSerializer(many=True)


class PerfAIAnalysisResponseSerializer(serializers.Serializer):
    analysis = serializers.CharField()


__all__ = [
    'EngineStatusResponseSerializer',
    'DetailErrorResponseSerializer',
    'ErrorResponseSerializer',
    'PerfAIAnalysisResponseSerializer',
    'PerfComparisonBriefResponseSerializer',
    'PerfComparisonCreateRequestSerializer',
    'PerfComparisonDetailResponseSerializer',
    'PerfComparisonListResponseSerializer',
]
