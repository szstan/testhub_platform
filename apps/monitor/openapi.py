from rest_framework import serializers


class DashboardSchedulerResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=('online', 'offline', 'unknown'))


class DashboardSummaryResponseSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    enabled = serializers.IntegerField()
    disabled = serializers.IntegerField()
    up = serializers.IntegerField()
    down = serializers.IntegerField()
    unknown = serializers.IntegerField()
    availability = serializers.FloatField(allow_null=True)
    active_alerts = serializers.IntegerField()


class DashboardTypeBreakdownResponseSerializer(serializers.Serializer):
    type = serializers.CharField()
    label = serializers.CharField()
    total = serializers.IntegerField()
    UP = serializers.IntegerField()
    DOWN = serializers.IntegerField()
    UNKNOWN = serializers.IntegerField()


class DashboardTrendPointResponseSerializer(serializers.Serializer):
    ts = serializers.DateTimeField()
    up = serializers.IntegerField()
    down = serializers.IntegerField()
    availability = serializers.FloatField(allow_null=True)


class DashboardRecentFailureResponseSerializer(serializers.Serializer):
    target_id = serializers.IntegerField()
    name = serializers.CharField()
    type = serializers.CharField()
    checked_at = serializers.DateTimeField(allow_null=True)
    latency_ms = serializers.IntegerField(allow_null=True)
    message = serializers.CharField(allow_blank=True, allow_null=True)


class DashboardResponseSerializer(serializers.Serializer):
    summary = DashboardSummaryResponseSerializer()
    by_type = DashboardTypeBreakdownResponseSerializer(many=True)
    trend = DashboardTrendPointResponseSerializer(many=True)
    recent_failures = DashboardRecentFailureResponseSerializer(many=True)
