from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers

from .models import GenerationConfig


@extend_schema_field(OpenApiTypes.BINARY)
class BinaryUploadField(serializers.FileField):
    pass


@extend_schema_serializer(component_name='RequirementAnalysisError')
class ErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()


class RequirementDocumentUploadRequestSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    file = BinaryUploadField()
    project = serializers.IntegerField(required=False, allow_null=True)


class RequirementAnalysisSubmissionResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    document_id = serializers.IntegerField()
    task_id = serializers.CharField()
    analysis_task_id = serializers.CharField()


class AnalyzeTextRequestSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField()
    project = serializers.IntegerField(required=False, allow_null=True)


class UploadAndAnalyzeValidationErrorSerializer(serializers.Serializer):
    error = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField())
    )


class ConfigModelStatusResponseSerializer(serializers.Serializer):
    configured = serializers.BooleanField()
    enabled = serializers.BooleanField()
    name = serializers.CharField(allow_blank=True, allow_null=True)
    id = serializers.IntegerField(allow_null=True)
    required = serializers.BooleanField()
    provider = serializers.CharField(allow_blank=True, allow_null=True, required=False)


class ConfigPromptStatusResponseSerializer(serializers.Serializer):
    configured = serializers.BooleanField()
    enabled = serializers.BooleanField()
    name = serializers.CharField(allow_blank=True, allow_null=True)
    id = serializers.IntegerField(allow_null=True)
    required = serializers.BooleanField()


class ConfigGenerationStatusResponseSerializer(serializers.Serializer):
    configured = serializers.BooleanField()
    enabled = serializers.BooleanField()
    name = serializers.CharField(allow_blank=True, allow_null=True)
    id = serializers.IntegerField(allow_null=True)
    required = serializers.BooleanField()
    default_output_mode = serializers.ChoiceField(choices=GenerationConfig.OUTPUT_MODE_CHOICES)
    enable_auto_review = serializers.BooleanField()


class ConfigStatusResponseSerializer(serializers.Serializer):
    overall_status = serializers.ChoiceField(choices=('enabled', 'disabled', 'not_configured'))
    message = serializers.CharField()
    writer_model = ConfigModelStatusResponseSerializer()
    writer_prompt = ConfigPromptStatusResponseSerializer()
    reviewer_model = ConfigModelStatusResponseSerializer()
    reviewer_prompt = ConfigPromptStatusResponseSerializer()
    generation_config = ConfigGenerationStatusResponseSerializer()


__all__ = [
    'AnalyzeTextRequestSerializer',
    'ConfigStatusResponseSerializer',
    'ErrorResponseSerializer',
    'RequirementAnalysisSubmissionResponseSerializer',
    'RequirementDocumentUploadRequestSerializer',
    'UploadAndAnalyzeValidationErrorSerializer',
]
