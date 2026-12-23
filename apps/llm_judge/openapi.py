from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers


@extend_schema_field(OpenApiTypes.BINARY)
class BinaryUploadField(serializers.FileField):
    pass


@extend_schema_serializer(component_name='JudgeRequestError')
class ErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()


class JudgeServiceFailureResponseSerializer(serializers.Serializer):
    error = serializers.CharField()
    detail = serializers.CharField()


class JudgeFieldValidationErrorSerializer(serializers.Serializer):
    error = serializers.CharField(required=False)
    question = serializers.ListField(child=serializers.CharField(), required=False)
    answer = serializers.ListField(child=serializers.CharField(), required=False)
    ground_truth = serializers.ListField(child=serializers.CharField(), required=False)
    auto_gt = serializers.ListField(child=serializers.CharField(), required=False)
    context = serializers.ListField(child=serializers.CharField(), required=False)
    rubric = serializers.ListField(child=serializers.CharField(), required=False)
    non_field_errors = serializers.ListField(child=serializers.CharField(), required=False)


class RuleFindingResponseSerializer(serializers.Serializer):
    rule = serializers.CharField()
    severity = serializers.ChoiceField(choices=('info', 'warn', 'critical'))
    message = serializers.CharField()
    detail = serializers.DictField(child=serializers.JSONField())


class RuleReportResponseSerializer(serializers.Serializer):
    findings = RuleFindingResponseSerializer(many=True)
    rule_score = serializers.FloatField()
    vetoed = serializers.BooleanField()
    veto_reasons = serializers.ListField(child=serializers.CharField())


class DimensionScoreResponseSerializer(serializers.Serializer):
    id = serializers.CharField()
    score = serializers.FloatField(allow_null=True)
    passed = serializers.BooleanField(allow_null=True)
    reasoning = serializers.CharField()


class JudgeVerdictResponseSerializer(serializers.Serializer):
    reasoning = serializers.CharField()
    dimensions = DimensionScoreResponseSerializer(many=True)
    overall_label = serializers.ChoiceField(choices=(
        'excellent', 'acceptable', 'needs_improvement', 'critical_failure',
    ))
    model = serializers.CharField()
    valid_votes = serializers.IntegerField()
    failed_votes = serializers.IntegerField()
    partial = serializers.BooleanField()


class JudgeSingleMetaResponseSerializer(serializers.Serializer):
    rule_weight = serializers.FloatField()
    llm_weight = serializers.FloatField()
    veto_reasons = serializers.ListField(child=serializers.CharField())
    latency_ms = serializers.IntegerField()
    cache_hit = serializers.BooleanField()


class JudgeSingleResponseSerializer(serializers.Serializer):
    request_id = serializers.CharField()
    rule_report = RuleReportResponseSerializer()
    verdict = JudgeVerdictResponseSerializer()
    dimension_scores = serializers.DictField(child=serializers.FloatField())
    llm_score = serializers.FloatField()
    final_score = serializers.FloatField()
    overall_label = serializers.ChoiceField(choices=(
        'excellent', 'acceptable', 'needs_improvement', 'critical_failure',
    ))
    gate_zone = serializers.ChoiceField(choices=('green', 'yellow', 'red'))
    meta = JudgeSingleMetaResponseSerializer()
    rule_score = serializers.FloatField()
    vetoed = serializers.BooleanField()
    veto_reasons = serializers.ListField(child=serializers.CharField())
    rule_findings = RuleFindingResponseSerializer(many=True)
    judge_model = serializers.CharField()
    latency_ms = serializers.IntegerField()
    cache_hit = serializers.BooleanField()
    record_id = serializers.IntegerField()


class JudgeDashboardTrendSerializer(serializers.Serializer):
    day = serializers.DateField()
    mean_score = serializers.FloatField(allow_null=True)
    cnt = serializers.IntegerField()


class JudgeZoneDistributionResponseSerializer(serializers.Serializer):
    green = serializers.IntegerField()
    yellow = serializers.IntegerField()
    red = serializers.IntegerField()


class JudgeDashboardVetoCountResponseSerializer(serializers.Serializer):
    rule = serializers.CharField()
    count = serializers.IntegerField()


class JudgeDashboardStatsResponseSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    vetoed_count = serializers.IntegerField()
    veto_rate = serializers.FloatField()
    pass_rate = serializers.FloatField()
    zone_distribution = JudgeZoneDistributionResponseSerializer()
    label_distribution = serializers.DictField(child=serializers.IntegerField())
    veto_top5 = JudgeDashboardVetoCountResponseSerializer(many=True)
    daily_trend = JudgeDashboardTrendSerializer(many=True)
    cache_hit_rate = serializers.FloatField()
    avg_latency_ms = serializers.FloatField()
    mean_score = serializers.FloatField()
    days = serializers.IntegerField()


class JudgeServiceConfigResponseSerializer(serializers.Serializer):
    judge_model = serializers.CharField()
    judge_mock = serializers.BooleanField()
    n_runs = serializers.IntegerField()
    rule_llm_fallback = serializers.BooleanField()
    cache_timeout = serializers.IntegerField()
    has_api_key = serializers.BooleanField()


class JudgeServiceConnectionResponseSerializer(serializers.Serializer):
    ok = serializers.BooleanField()
    message = serializers.CharField()


class BatchFileUploadRequestSerializer(serializers.Serializer):
    file = BinaryUploadField(
        required=False,
        allow_empty_file=True,
        help_text='CSV, XLSX/XLSM, TXT, MD; maximum size 10 MiB.',
    )


class BatchFileUploadErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()
    filename = serializers.CharField(required=False, allow_blank=True)


class BatchCasePreviewSerializer(serializers.Serializer):
    question = serializers.CharField()
    answer = serializers.CharField()
    ground_truth = serializers.JSONField(required=False)
    auto_gt = serializers.BooleanField(required=False)
    context = serializers.JSONField(required=False)


class BatchFileParseResponseSerializer(serializers.Serializer):
    filename = serializers.CharField(allow_blank=True)
    total_rows = serializers.IntegerField()
    valid_rows = serializers.IntegerField()
    errors = serializers.ListField(child=serializers.CharField())
    preview = BatchCasePreviewSerializer(many=True)
    cases = BatchCasePreviewSerializer(many=True)
