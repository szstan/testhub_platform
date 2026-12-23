from rest_framework import serializers


class ApiDashboardStatsResponseSerializer(serializers.Serializer):
    project_count = serializers.IntegerField(min_value=0)
    interface_count = serializers.IntegerField(min_value=0)
    suite_count = serializers.IntegerField(min_value=0)
    case_count = serializers.IntegerField(min_value=0)
    history_count = serializers.IntegerField(min_value=0)


class ApiTestSuiteAddRequestsRequestSerializer(serializers.Serializer):
    request_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=True,
        help_text='API request IDs that belong to the suite project. An omitted list is treated as empty.',
    )


class ApiTestSuiteAddRequestsResponseSerializer(serializers.Serializer):
    message = serializers.ChoiceField(choices=('添加成功',))


class ApiTestSuiteAddRequestsErrorSerializer(serializers.Serializer):
    error = serializers.CharField()


class ApiTestingDetailErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()
