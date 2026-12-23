from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers


class McpToolStatsResponseSerializer(serializers.Serializer):
    calls = serializers.IntegerField()
    success = serializers.IntegerField()
    success_rate = serializers.FloatField(allow_null=True)
    avg_duration_ms = serializers.IntegerField(allow_null=True)


class McpToolAnnotationsResponseSerializer(serializers.Serializer):
    title = serializers.CharField()
    readOnlyHint = serializers.BooleanField()
    destructiveHint = serializers.BooleanField()
    idempotentHint = serializers.BooleanField()
    openWorldHint = serializers.BooleanField()


class McpToolResponseSerializer(serializers.Serializer):
    name = serializers.CharField()
    title = serializers.CharField()
    category = serializers.CharField()
    domain = serializers.CharField()
    summary = serializers.CharField()
    annotations = McpToolAnnotationsResponseSerializer()
    paired_with = serializers.CharField()
    input_schema = serializers.DictField(child=serializers.JSONField())
    examples = serializers.ListField(
        child=serializers.DictField(child=serializers.JSONField()),
    )
    stats = McpToolStatsResponseSerializer()


class McpToolDetailResponseSerializer(McpToolResponseSerializer):
    description = serializers.CharField()


class McpCatalogSummaryResponseSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    by_category = serializers.DictField(child=serializers.IntegerField())
    calls_7d = serializers.IntegerField()


class McpToolCatalogResponseSerializer(serializers.Serializer):
    summary = McpCatalogSummaryResponseSerializer()
    tools = McpToolResponseSerializer(many=True)


@extend_schema_field({
    'type': 'object',
    'properties': {
        'api_key': {
            'type': 'object',
            'properties': {'x-mcp-api-key': {'type': 'string'}},
            'required': ['x-mcp-api-key'],
        },
        'jwt': {
            'type': 'object',
            'properties': {'Authorization': {'type': 'string'}},
            'required': ['Authorization'],
        },
    },
    'required': ['api_key', 'jwt'],
})
class McpAuthHeadersResponseField(serializers.DictField):
    def __init__(self, **kwargs):
        super().__init__(
            child=serializers.DictField(child=serializers.CharField()), **kwargs,
        )


class McpConfigResponseSerializer(serializers.Serializer):
    server_name = serializers.CharField()
    endpoint = serializers.URLField()
    tool_count = serializers.IntegerField()
    api_key = serializers.CharField(help_text='当前认证用户的长期 MCP API-Key。')
    auth_headers = McpAuthHeadersResponseField()


class McpActionErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()


class McpApproveResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=('approved',))
    result = serializers.DictField(child=serializers.JSONField())


class McpRejectResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=('rejected',))
