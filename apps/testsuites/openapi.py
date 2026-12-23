from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .serializers import TestCaseSummarySerializer


SCALAR_CASE_ID_SCHEMA = {
    'oneOf': [
        {'type': 'integer', 'minimum': 1},
        {'type': 'string', 'pattern': '^[1-9][0-9]*$'},
    ],
    'description': '正整数 ID，也接受数字字符串。',
}

SINGLE_CASE_ID_SCHEMA = {
    'oneOf': [
        *SCALAR_CASE_ID_SCHEMA['oneOf'],
        {
            'type': 'object',
            'properties': {'id': {'type': 'integer', 'minimum': 1}},
            'required': ['id'],
            'additionalProperties': False,
        },
    ],
    'description': '正整数 ID、数字字符串或仅含 id 的对象。',
}

BATCH_CASE_ID_SCHEMA = {
    'oneOf': [
        *SCALAR_CASE_ID_SCHEMA['oneOf'],
        {
            'type': 'object',
            'properties': {
                'id': {'type': 'integer', 'minimum': 1},
                'test_case_id': {'type': 'integer', 'minimum': 1},
                'testcase_id': {'type': 'integer', 'minimum': 1},
            },
            'anyOf': [
                {'required': ['id']},
                {'required': ['test_case_id']},
                {'required': ['testcase_id']},
            ],
            'additionalProperties': False,
        },
    ],
    'description': '正整数 ID、数字字符串或含 id/test_case_id/testcase_id 之一的对象。',
}

BATCH_CASE_IDS_VALUE_SCHEMA = {
    'oneOf': [
        BATCH_CASE_ID_SCHEMA,
        {'type': 'array', 'items': BATCH_CASE_ID_SCHEMA},
    ],
    'description': '支持单个 ID 或 ID 列表；列表元素可为 ID 或兼容 ID 对象。',
}


@extend_schema_field(SINGLE_CASE_ID_SCHEMA)
class FlexibleTestCaseIdField(serializers.JSONField):
    """Input field matching the single-case view's ID compatibility values."""


@extend_schema_field(BATCH_CASE_IDS_VALUE_SCHEMA)
class FlexibleTestCaseIdsField(serializers.JSONField):
    """Input field matching the batch view's scalar/list aliases."""


@extend_schema_field(SCALAR_CASE_ID_SCHEMA)
class ScalarTestCaseIdField(serializers.JSONField):
    """Input field matching the reorder view's scalar ID parser."""


class TestSuiteCaseMutationRequestSerializer(serializers.Serializer):
    test_case_id = FlexibleTestCaseIdField(required=False)
    testcase_id = FlexibleTestCaseIdField(required=False)
    order = serializers.IntegerField(required=False, min_value=0)


class TestSuiteAddCasesRequestSerializer(serializers.Serializer):
    test_case_ids = FlexibleTestCaseIdsField(
        required=False,
        help_text='与 testcase_ids 或 testcases 三选一。',
    )
    testcase_ids = FlexibleTestCaseIdsField(required=False)
    testcases = FlexibleTestCaseIdsField(required=False)


class TestSuiteCaseOrderRequestSerializer(serializers.Serializer):
    test_case_id = ScalarTestCaseIdField(required=False)
    testcase_id = ScalarTestCaseIdField(required=False)
    order = serializers.IntegerField(min_value=0)


class TestSuiteReorderRequestSerializer(serializers.Serializer):
    test_case_orders = TestSuiteCaseOrderRequestSerializer(
        many=True, required=False,
        help_text='与 testcase_orders 二选一；每项须含测试用例 ID 和非负 order。',
    )
    testcase_orders = TestSuiteCaseOrderRequestSerializer(many=True, required=False)


class TestSuiteCaseResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    testcase = TestCaseSummarySerializer()
    testcase_id = serializers.IntegerField()
    test_case_id = serializers.IntegerField()
    order = serializers.IntegerField()


class TestSuiteAddCasesResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    added = serializers.IntegerField()
    testcases = TestSuiteCaseResponseSerializer(many=True)


class TestSuiteCaseMutationResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    deleted = serializers.BooleanField()
    test_case_id = serializers.IntegerField()


class TestSuiteReorderResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    updated = serializers.IntegerField()
    testcases = TestSuiteCaseResponseSerializer(many=True)
