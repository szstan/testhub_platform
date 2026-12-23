from rest_framework import serializers
from drf_spectacular.openapi import AutoSchema
from drf_spectacular.utils import PolymorphicProxySerializer

from .constants import NATIVE_ELEMENT_STRATEGIES
from .serializers import AppDeviceSerializer, AppTestConfigSerializer, AppTestExecutionSerializer


class RecorderLeaseDeleteBodyAutoSchema(AutoSchema):
    """Keep the recorder's documented JSON body on its token-fenced DELETE."""

    def _get_request_body(self, direction='request'):
        if self.method != 'DELETE':
            return super()._get_request_body(direction)
        original_method = self.method
        self.method = 'POST'
        try:
            return super()._get_request_body(direction)
        finally:
            self.method = original_method


class AppOpenApiErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class AppiumIdentityRequestSerializer(serializers.Serializer):
    expected_user_id = serializers.IntegerField(min_value=1)
    lease_token = serializers.CharField(max_length=1024, trim_whitespace=False)
    idempotency_key = serializers.UUIDField()


class AppiumSessionStartRequestSerializer(AppiumIdentityRequestSerializer):
    project_id = serializers.IntegerField(min_value=1)
    app_package_id = serializers.IntegerField(min_value=1)


class AppiumLocatorContainerRequestSerializer(serializers.Serializer):
    strategy = serializers.ChoiceField(choices=tuple(sorted(NATIVE_ELEMENT_STRATEGIES)))
    value = serializers.CharField(min_length=1, max_length=512, trim_whitespace=False)


class AppiumLocatorRequestSerializer(AppiumLocatorContainerRequestSerializer):
    container = AppiumLocatorContainerRequestSerializer(required=False, allow_null=True)


class AppiumScreenshotRequestSerializer(AppiumIdentityRequestSerializer):
    action = serializers.ChoiceField(choices=('screenshot',))


class AppiumTreeRequestSerializer(AppiumIdentityRequestSerializer):
    action = serializers.ChoiceField(choices=('tree',))


class AppiumLocateElementRequestSerializer(AppiumIdentityRequestSerializer):
    action = serializers.ChoiceField(choices=('locate',))
    element_id = serializers.IntegerField(min_value=1)


class AppiumLocateByLocatorRequestSerializer(AppiumIdentityRequestSerializer):
    action = serializers.ChoiceField(choices=('locate',))
    locator = AppiumLocatorRequestSerializer()


class AppiumClickRequestSerializer(AppiumIdentityRequestSerializer):
    action = serializers.ChoiceField(choices=('click',))
    element_id = serializers.IntegerField(min_value=1)


APPIUM_OPERATION_REQUEST = PolymorphicProxySerializer(
    component_name='AppiumSessionOperationRequest',
    serializers=(
        AppiumScreenshotRequestSerializer,
        AppiumTreeRequestSerializer,
        AppiumLocateElementRequestSerializer,
        AppiumLocateByLocatorRequestSerializer,
        AppiumClickRequestSerializer,
    ),
    resource_type_field_name=None,
)


class AppiumAcceptedOperationResponseSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('queued', 'running', 'succeeded', 'failed', 'unknown'))


class AppiumOperationPendingResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('queued', 'running'))


class AppiumOperationFailedResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('failed',))
    error = serializers.CharField()
    recovery_required = serializers.BooleanField()


class AppiumOperationUnknownResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('unknown',))
    error = serializers.CharField()
    recovery_required = serializers.BooleanField()


class AppiumScreenshotResultSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    screenshot = serializers.CharField(help_text='PNG image data URI.')


class AppiumTreeNodeSerializer(serializers.Serializer):
    node_id = serializers.IntegerField(min_value=0)
    class_name = serializers.CharField()
    resource_id = serializers.CharField()
    text = serializers.CharField()
    content_desc = serializers.CharField()
    bounds = serializers.CharField()
    clickable = serializers.BooleanField()
    enabled = serializers.BooleanField()
    displayed = serializers.BooleanField()
    password = serializers.BooleanField()


class AppiumTreeResultSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    nodes = serializers.ListField(child=AppiumTreeNodeSerializer(), max_length=10000)
    screenshot = serializers.CharField(help_text='PNG image data URI; editable regions are masked.')


class AppiumLocatedBoundsSerializer(serializers.Serializer):
    x = serializers.FloatField()
    y = serializers.FloatField()
    width = serializers.FloatField()
    height = serializers.FloatField()


class AppiumLocateResultSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    element_id = serializers.IntegerField(min_value=1, required=False)
    count = serializers.IntegerField(min_value=0)
    ambiguous_container = serializers.BooleanField()
    bounds = AppiumLocatedBoundsSerializer(required=False)
    displayed = serializers.BooleanField(required=False)
    enabled = serializers.BooleanField(required=False)


class AppiumRecordedStepSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=('click',))
    element_id = serializers.IntegerField(min_value=1)


class AppiumClickResultSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    action_outcome = serializers.ChoiceField(choices=('completed',))
    recovery_required = serializers.BooleanField()
    recorded_step = AppiumRecordedStepSerializer()


class AppiumStartedResultSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    status = serializers.ChoiceField(choices=('active',))
    session_id = serializers.UUIDField()


class AppiumClosedResultSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    status = serializers.ChoiceField(choices=('closed',))
    lease_ended = serializers.BooleanField()


class AppiumOperationStartedResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('succeeded',))
    result = AppiumStartedResultSerializer()


class AppiumOperationClosedResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('succeeded',))
    result = AppiumClosedResultSerializer()


class AppiumOperationScreenshotResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('succeeded',))
    result = AppiumScreenshotResultSerializer()


class AppiumOperationTreeResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('succeeded',))
    result = AppiumTreeResultSerializer()


class AppiumOperationLocateResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('succeeded',))
    result = AppiumLocateResultSerializer()


class AppiumOperationClickResponseSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=('succeeded',))
    result = AppiumClickResultSerializer()


APPIUM_OPERATION_RESPONSE = PolymorphicProxySerializer(
    component_name='AppiumOperationPollResponse',
    serializers=(
        AppiumOperationStartedResponseSerializer,
        AppiumOperationClosedResponseSerializer,
        AppiumOperationScreenshotResponseSerializer,
        AppiumOperationTreeResponseSerializer,
        AppiumOperationLocateResponseSerializer,
        AppiumOperationClickResponseSerializer,
        AppiumOperationFailedResponseSerializer,
        AppiumOperationUnknownResponseSerializer,
    ),
    resource_type_field_name=None,
)


class RecorderTapRequestSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=('tap',))
    lease_token = serializers.CharField(max_length=1024, trim_whitespace=False)
    expected_user_id = serializers.IntegerField(min_value=1)
    x = serializers.IntegerField(min_value=0, max_value=100000)
    y = serializers.IntegerField(min_value=0, max_value=100000)


class RecorderSwipeRequestSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=('swipe',))
    lease_token = serializers.CharField(max_length=1024, trim_whitespace=False)
    expected_user_id = serializers.IntegerField(min_value=1)
    x1 = serializers.IntegerField(min_value=0, max_value=100000)
    y1 = serializers.IntegerField(min_value=0, max_value=100000)
    x2 = serializers.IntegerField(min_value=0, max_value=100000)
    y2 = serializers.IntegerField(min_value=0, max_value=100000)
    duration_ms = serializers.IntegerField(min_value=1, max_value=1500, required=False, default=300)


class RecorderKeyRequestSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=('key',))
    lease_token = serializers.CharField(max_length=1024, trim_whitespace=False)
    expected_user_id = serializers.IntegerField(min_value=1)
    key = serializers.ChoiceField(choices=('back', 'home', 'enter'))


RECORDER_INTERACTION_REQUEST = PolymorphicProxySerializer(
    component_name='RecorderInteractionRequest',
    serializers=(RecorderTapRequestSerializer, RecorderSwipeRequestSerializer, RecorderKeyRequestSerializer),
    resource_type_field_name='action',
)


class RecorderInteractionResponseSerializer(serializers.Serializer):
    action_outcome = serializers.ChoiceField(choices=('completed', 'not_dispatched', 'unknown'))
    recovery_required = serializers.BooleanField()
    success = serializers.BooleanField(required=False)
    detail = serializers.CharField(required=False)


class RecorderLeaseAcquireRequestSerializer(serializers.Serializer):
    expected_user_id = serializers.IntegerField(min_value=1)


class RecorderLeaseReleaseRequestSerializer(serializers.Serializer):
    expected_user_id = serializers.IntegerField(min_value=1)
    lease_token = serializers.CharField(min_length=1, max_length=1024, trim_whitespace=False)


class RecorderLeaseAcquireResponseSerializer(serializers.Serializer):
    device = AppDeviceSerializer()
    lease_token = serializers.CharField()
    lease_seconds = serializers.IntegerField(min_value=1)


class RecorderLeaseReleaseResponseSerializer(serializers.Serializer):
    device = AppDeviceSerializer()


class AppConfigSaveRequestSerializer(serializers.Serializer):
    adb_path = serializers.CharField(required=False, max_length=500)


class AppConfigCurrentResponseSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    data = AppTestConfigSerializer()


class AppConfigSaveResponseSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    message = serializers.CharField()
    data = AppTestConfigSerializer()


class AppConfigValidationErrorResponseSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(False,))
    message = serializers.CharField()
    errors = serializers.DictField(child=serializers.ListField(child=serializers.CharField()))


class AppConfigErrorResponseSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(False,))
    message = serializers.CharField()


class AppDashboardDeviceCountsSerializer(serializers.Serializer):
    total = serializers.IntegerField(min_value=0)
    online = serializers.IntegerField(min_value=0)
    locked = serializers.IntegerField(min_value=0)
    available = serializers.IntegerField(min_value=0)


class AppDashboardCaseCountsSerializer(serializers.Serializer):
    total = serializers.IntegerField(min_value=0)


class AppDashboardExecutionCountsSerializer(serializers.Serializer):
    total = serializers.IntegerField(min_value=0)
    success = serializers.IntegerField(min_value=0)
    failed = serializers.IntegerField(min_value=0)
    evaluated_count = serializers.IntegerField(min_value=0)
    pass_rate = serializers.FloatField(min_value=0, max_value=100)


class AppDashboardDataSerializer(serializers.Serializer):
    devices = AppDashboardDeviceCountsSerializer()
    test_cases = AppDashboardCaseCountsSerializer()
    executions = AppDashboardExecutionCountsSerializer()
    recent_executions = serializers.ListField(child=AppTestExecutionSerializer(), max_length=10)


class AppDashboardStatisticsResponseSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(True,))
    data = AppDashboardDataSerializer()


class AppDashboardErrorResponseSerializer(serializers.Serializer):
    success = serializers.ChoiceField(choices=(False,))
    message = serializers.CharField()
