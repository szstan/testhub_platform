from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers


@extend_schema_field(OpenApiTypes.BINARY)
class TestCaseAttachmentBinaryUploadField(serializers.FileField):
    pass


class TestCaseAttachmentUploadRequestSerializer(serializers.Serializer):
    file = TestCaseAttachmentBinaryUploadField()
    name = serializers.CharField(required=False, allow_blank=True)


class TestCaseSyncAcceptedResponseSerializer(serializers.Serializer):
    profile_id = serializers.IntegerField()
    task_id = serializers.CharField()
    status = serializers.ChoiceField(choices=('queued', 'running'))


class TestCaseContractErrorSerializer(serializers.Serializer):
    error = serializers.CharField()


class TestCaseDetailErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()
