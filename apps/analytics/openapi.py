from drf_spectacular.utils import PolymorphicProxySerializer, extend_schema_serializer
from rest_framework import serializers

from .serializers import AnalyticsEventCreateSerializer


@extend_schema_serializer(component_name='AnalyticsEventBatchRequest')
class AnalyticsEventBatchRequestSchemaSerializer(serializers.Serializer):
    events = AnalyticsEventCreateSerializer(many=True, allow_empty=False)


ANALYTICS_EVENT_REQUEST_SCHEMA = PolymorphicProxySerializer(
    component_name='AnalyticsEventIngestRequest',
    serializers=[
        AnalyticsEventCreateSerializer,
        AnalyticsEventCreateSerializer(many=True, allow_empty=False),
        AnalyticsEventBatchRequestSchemaSerializer,
    ],
    resource_type_field_name=None,
    many=False,
)


@extend_schema_serializer(component_name='AnalyticsEventCreatedResponse')
class AnalyticsEventCreatedSchemaSerializer(serializers.Serializer):
    created = serializers.IntegerField(read_only=True, min_value=1)
