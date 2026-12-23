from rest_framework import serializers
from drf_spectacular.utils import PolymorphicProxySerializer

from .serializers import TestScriptRevisionSummarySerializer


class UiOpenApiErrorSerializer(serializers.Serializer):
    error = serializers.CharField()


class UiDetailErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class UiEnvironmentBrowserSerializer(serializers.Serializer):
    name = serializers.CharField()
    installed = serializers.BooleanField()
    version = serializers.CharField(allow_null=True)
    install_cmd = serializers.CharField()


class UiEnvironmentResponseSerializer(serializers.Serializer):
    os = serializers.CharField()
    system_browsers = serializers.ListField(
        child=UiEnvironmentBrowserSerializer(), min_length=3, max_length=4,
    )
    playwright_browsers = serializers.ListField(
        child=UiEnvironmentBrowserSerializer(), min_length=3, max_length=3,
    )


class UiInstallDriverRequestSerializer(serializers.Serializer):
    browser = serializers.ChoiceField(choices=('chromium', 'firefox', 'webkit'))


class UiInstallDriverSuccessResponseSerializer(serializers.Serializer):
    message = serializers.CharField()


class UiDashboardStatsResponseSerializer(serializers.Serializer):
    project_count = serializers.IntegerField(min_value=0)
    test_case_count = serializers.IntegerField(min_value=0)
    suite_count = serializers.IntegerField(min_value=0)
    suite_entity_count = serializers.IntegerField(min_value=0)
    execution_count = serializers.IntegerField(min_value=0)


class UiRecentExecutionSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=('suite', 'case'))
    name = serializers.CharField()
    status = serializers.ChoiceField(choices=('pending', 'running', 'passed', 'failed', 'error', 'aborted'))
    created_at = serializers.DateTimeField()
    failure_message = serializers.CharField(allow_blank=True)
    failed_step_number = serializers.IntegerField(min_value=1, allow_null=True)


class UiDashboardRecentExecutionsResponseSerializer(serializers.Serializer):
    results = serializers.ListField(child=UiRecentExecutionSummarySerializer(), max_length=5)


class UiTestScriptRevisionPageSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=0)
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = TestScriptRevisionSummarySerializer(many=True)


class UiScriptRollbackRequestSerializer(serializers.Serializer):
    history_id = serializers.IntegerField(
        min_value=1, max_value=2**63 - 1,
        help_text='Revision history row whose previous_revision equals target_revision.',
    )
    target_revision = serializers.IntegerField(
        min_value=1, max_value=2**31 - 1,
        help_text='Older script revision to restore.',
    )
    expected_revision = serializers.IntegerField(
        min_value=1, max_value=2**31 - 1,
        help_text='Current script revision required for the optimistic concurrency check.',
    )


class UiScriptRollbackResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    revision = serializers.IntegerField(min_value=1)
    target_revision = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=('rollback',))


class UiScriptRollbackErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()
    current_revision = serializers.IntegerField(min_value=1, required=False, allow_null=True)


UI_SCRIPT_NOT_FOUND_RESPONSE = PolymorphicProxySerializer(
    component_name='UiScriptNotFoundResponse',
    serializers=(UiOpenApiErrorSerializer, UiDetailErrorSerializer),
    resource_type_field_name=None,
)
