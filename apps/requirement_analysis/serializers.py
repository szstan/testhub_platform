from typing import Any

from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from .document_limits import DocumentExtractionError, validate_document_upload
from .models import (
    RequirementDocument, RequirementAnalysis, BusinessRequirement,
    GeneratedTestCase, AnalysisTask, AIModelConfig, PromptConfig, TestCaseGenerationTask,
    GenerationConfig
)
from .ai_contracts import parse_generated_cases
from .permissions import user_can_write_project


class RequirementDocumentSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(source='uploaded_by.username', read_only=True)
    project_name = serializers.CharField(source='project.name', read_only=True)
    document_type_display = serializers.CharField(source='get_document_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    file_url = serializers.SerializerMethodField()
    
    class Meta:
        model = RequirementDocument
        fields = ['id', 'title', 'file', 'file_url', 'document_type', 'document_type_display', 
                 'status', 'status_display', 'uploaded_by', 'uploaded_by_name', 'project', 
                 'project_name', 'created_at', 'updated_at', 'file_size', 'extracted_text']
        read_only_fields = ['uploaded_by', 'file_size', 'extracted_text']

    def validate(self, attrs):
        if self.instance is None and attrs.get('project') is None:
            raise serializers.ValidationError({'project': '项目不能为空'})
        immutable = {'project', 'document_type', 'status', 'uploaded_by', 'file_size', 'extracted_text'}
        if self.instance is not None and immutable.intersection(attrs):
            raise serializers.ValidationError('需求文档的项目、类型和状态不可直接修改')
        if 'file' in attrs and self.instance is not None:
            has_analysis = RequirementAnalysis.objects.filter(document_id=self.instance.pk).exists()
            has_pending_analysis = AnalysisTask.objects.filter(
                document_id=self.instance.pk, task_type='requirement_analysis',
                status__in=['pending', 'running'],
            ).exists()
            if self.instance.status in {'analyzing', 'analyzed'} or has_analysis or has_pending_analysis:
                raise serializers.ValidationError({'file': '存在待处理分析或已分析的文档不可替换文件'})
        return attrs

    def validate_project(self, value):
        if value is None:
            raise serializers.ValidationError('项目不能为空')
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            raise serializers.ValidationError('必须登录后操作需求文档')
        if user_can_write_project(user, value):
            return value
        raise PermissionDenied('无权写入该项目')
    
    def validate_file(self, value):
        try:
            validate_document_upload(value)
        except DocumentExtractionError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        if self.instance is not None:
            suffix = str(value.name).rsplit('.', 1)[-1].lower()
            if suffix != self.instance.document_type:
                raise serializers.ValidationError('替换文件必须保持文档类型一致')
        return value

    def update(self, instance, validated_data):
        old_name = instance.file.name if 'file' in validated_data and instance.file else ''
        storage = instance.file.storage if old_name else None
        if 'file' in validated_data:
            validated_data['file_size'] = validated_data['file'].size
            validated_data['extracted_text'] = ''
        updated = super().update(instance, validated_data)
        new_name = updated.file.name if updated.file else ''
        if old_name and old_name != new_name:
            from .services import cleanup_document_file_if_unreferenced

            transaction.on_commit(
                lambda name=old_name, file_storage=storage: cleanup_document_file_if_unreferenced(
                    name, storage=file_storage,
                )
            )
        return updated

    def get_file_url(self, obj) -> str | None:
        if obj.file:
            return obj.file.url
        return None


class BusinessRequirementSerializer(serializers.ModelSerializer):
    requirement_type_display = serializers.CharField(source='get_requirement_type_display', read_only=True)
    requirement_level_display = serializers.CharField(source='get_requirement_level_display', read_only=True)
    parent_requirement_name = serializers.CharField(source='parent_requirement.requirement_name', read_only=True)
    
    class Meta:
        model = BusinessRequirement
        fields = ['id', 'requirement_id', 'requirement_name', 'requirement_type', 
                 'requirement_type_display', 'parent_requirement', 'parent_requirement_name',
                 'module', 'requirement_level', 'requirement_level_display', 'reviewer', 
                 'estimated_hours', 'description', 'acceptance_criteria', 'created_at', 'updated_at']


class RequirementAnalysisSerializer(serializers.ModelSerializer):
    document_title = serializers.CharField(source='document.title', read_only=True)
    document_id = serializers.IntegerField(source='document.id', read_only=True)
    requirements = BusinessRequirementSerializer(many=True, read_only=True)
    
    class Meta:
        model = RequirementAnalysis
        fields = ['id', 'document_id', 'document_title', 'analysis_report', 
                 'requirements_count', 'analysis_time', 'created_at', 'updated_at', 'requirements']


class GeneratedTestCaseSerializer(serializers.ModelSerializer):
    priority_display = serializers.CharField(source='get_priority_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    requirement_name = serializers.CharField(source='requirement.requirement_name', read_only=True)
    requirement_id_display = serializers.CharField(source='requirement.requirement_id', read_only=True)
    
    class Meta:
        model = GeneratedTestCase
        fields = ['id', 'case_id', 'title', 'priority', 'priority_display', 'precondition',
                 'test_steps', 'expected_result', 'status', 'status_display', 'generated_by_ai',
                 'reviewed_by_ai', 'review_comments', 'requirement', 'requirement_name',
                 'requirement_id_display', 'created_at', 'updated_at']
        read_only_fields = []

    def validate(self, attrs):
        immutable = {
            'status', 'generated_by_ai', 'reviewed_by_ai', 'review_comments',
            'requirement', 'created_at', 'updated_at',
        }
        if self.instance is not None and immutable.intersection(attrs):
            raise serializers.ValidationError('生成用例的状态、评审字段和关联需求不可直接修改')
        return attrs


class AnalysisTaskSerializer(serializers.ModelSerializer):
    task_type_display = serializers.CharField(source='get_task_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    document_title = serializers.CharField(source='document.title', read_only=True)
    duration = serializers.SerializerMethodField()
    
    class Meta:
        model = AnalysisTask
        fields = ['id', 'task_id', 'task_type', 'task_type_display', 'document', 'document_title',
                 'status', 'status_display', 'progress', 'result', 'error_message', 
                 'started_at', 'completed_at', 'created_at', 'duration']
        read_only_fields = ['task_id', 'result', 'error_message', 'started_at', 'completed_at']
    
    def get_duration(self, obj) -> float | None:
        if obj.started_at and obj.completed_at:
            return (obj.completed_at - obj.started_at).total_seconds()
        return None


class DocumentUploadSerializer(serializers.ModelSerializer):
    """文档上传专用序列化器"""

    class Meta:
        model = RequirementDocument
        fields = ['id', 'title', 'file', 'project']
        read_only_fields = ['id', 'uploaded_by', 'file_size', 'extracted_text']

    def validate_file(self, value):
        try:
            return validate_document_upload(value)
        except DocumentExtractionError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_project(self, value):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            raise serializers.ValidationError('必须登录后上传需求文档')
        if user_can_write_project(user, value):
            return value
        raise PermissionDenied('无权写入该项目')

    def create(self, validated_data):
        user = self.context['request'].user
        if not user.is_authenticated:
            raise serializers.ValidationError('必须登录后上传需求文档')
        validated_data['uploaded_by'] = user

        file = validated_data['file']
        if file.name.lower().endswith('.pdf'):
            validated_data['document_type'] = 'pdf'
        elif file.name.lower().endswith('.docx'):
            validated_data['document_type'] = 'docx'
        elif file.name.lower().endswith('.txt'):
            validated_data['document_type'] = 'txt'
        elif file.name.lower().endswith('.md'):
            validated_data['document_type'] = 'md'
        validated_data['file_size'] = file.size
        return super().create(validated_data)


class LegacyTestCaseGenerationRequestSerializer(serializers.Serializer):
    """测试用例生成请求序列化器"""
    requirement_ids = serializers.ListField(
        child=serializers.IntegerField(),
        help_text="需求ID列表"
    )
    test_level = serializers.ChoiceField(
        choices=[('unit', '单元测试'), ('integration', '集成测试'), ('system', '系统测试'), ('acceptance', '验收测试')],
        default='system',
        help_text="测试级别"
    )
    test_priority = serializers.ChoiceField(
        choices=[('P0', '最高优先级'), ('P1', '高优先级'), ('P2', '中优先级'), ('P3', '低优先级')],
        default='P1',
        help_text="测试优先级"
    )
    test_case_count = serializers.IntegerField(
        min_value=1,
        max_value=200,
        default=50,
        help_text="生成测试用例数量"
    )


class TestCaseReviewRequestSerializer(serializers.Serializer):
    """测试用例评审请求序列化器"""
    test_case_ids = serializers.ListField(
        child=serializers.IntegerField(),
        help_text="测试用例ID列表"
    )
    review_criteria = serializers.CharField(
        max_length=500,
        default="检查测试用例的完整性、准确性和可执行性",
        help_text="评审标准"
    )


class AIModelConfigSerializer(serializers.ModelSerializer):
    """AI模型配置序列化器"""
    model_type_display = serializers.CharField(source='get_model_type_display', read_only=True)
    role_display = serializers.CharField(source='get_role_display', read_only=True)
    created_by_name = serializers.CharField(source='created_by.username', read_only=True)
    api_key_masked = serializers.SerializerMethodField(read_only=True)
    
    class Meta:
        model = AIModelConfig
        fields = ['id', 'name', 'model_type', 'model_type_display', 'role', 'role_display',
                 'api_key', 'api_key_masked', 'base_url', 'model_name', 'max_tokens', 'temperature', 'top_p', 
                 'is_active', 'created_by', 'created_by_name', 'created_at', 'updated_at']
        read_only_fields = ['created_by', 'created_by_name']
        extra_kwargs = {
            'api_key': {'write_only': True}  # API Key只用于写入，不在响应中返回
        }
    
    def get_api_key_masked(self, obj) -> str:
        """返回掩码版本的API Key"""
        if obj.api_key:
            # 显示前3个字符和后4个字符，中间用*替代
            if len(obj.api_key) > 7:
                return f"{obj.api_key[:3]}{'*' * (len(obj.api_key) - 7)}{obj.api_key[-4:]}"
            else:
                return '*' * len(obj.api_key)
        return ''
    
    def create(self, validated_data):
        user = self.context['request'].user
        if not user.is_authenticated:
            raise serializers.ValidationError('必须登录后配置 AI 模型')
        validated_data['created_by'] = user

        return super().create(validated_data)


class PromptConfigSerializer(serializers.ModelSerializer):
    """提示词配置序列化器"""
    prompt_type_display = serializers.CharField(source='get_prompt_type_display', read_only=True)
    created_by_name = serializers.CharField(source='created_by.username', read_only=True)
    
    class Meta:
        model = PromptConfig
        fields = ['id', 'name', 'prompt_type', 'prompt_type_display', 'content', 'is_active',
                 'created_by', 'created_by_name', 'created_at', 'updated_at']
        read_only_fields = ['created_by', 'created_by_name']

    def validate(self, attrs):
        prompt_type = attrs.get('prompt_type')
        if prompt_type is None and self.instance:
            prompt_type = self.instance.prompt_type

        if prompt_type:
            queryset = PromptConfig.objects.filter(prompt_type=prompt_type)
            if self.instance:
                queryset = queryset.exclude(pk=self.instance.pk)

            if queryset.exists():
                prompt_display = dict(PromptConfig.PROMPT_CHOICES).get(prompt_type, prompt_type)
                raise serializers.ValidationError({
                    'prompt_type': f'{prompt_display}已存在，请勿重复添加'
                })

        return attrs
    
    def create(self, validated_data):
        user = self.context['request'].user
        if not user.is_authenticated:
            raise serializers.ValidationError('必须登录后配置提示词')
        validated_data['created_by'] = user

        return super().create(validated_data)


class TestCaseGenerationTaskSerializer(serializers.ModelSerializer):
    """测试用例生成任务序列化器"""
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    created_by_name = serializers.CharField(source='created_by.username', read_only=True)
    project_name = serializers.CharField(source='project.name', read_only=True)
    writer_model_name = serializers.CharField(source='writer_model_config.name', read_only=True)
    reviewer_model_name = serializers.CharField(source='reviewer_model_config.name', read_only=True)
    writer_prompt_name = serializers.CharField(source='writer_prompt_config.name', read_only=True)
    reviewer_prompt_name = serializers.CharField(source='reviewer_prompt_config.name', read_only=True)
    canonical_cases = serializers.SerializerMethodField()
    is_saved_to_records = serializers.BooleanField(read_only=True)

    
    class Meta:
        model = TestCaseGenerationTask
        fields = ['id', 'task_id', 'title', 'requirement_text', 'status', 'status_display',
                 'progress', 'project', 'project_name', 'output_mode', 'writer_model_config', 'writer_model_name',
                 'reviewer_model_config', 'reviewer_model_name', 'writer_prompt_config', 'writer_prompt_name',
                 'reviewer_prompt_config', 'reviewer_prompt_name', 'generated_test_cases',
                 'review_feedback', 'final_test_cases', 'canonical_cases', 'adopted_case_ids',
                 'is_saved_to_records', 'saved_at', 'generation_log', 'error_message',
                 'created_by', 'created_by_name', 'created_at', 'updated_at', 'completed_at']
        read_only_fields = ['task_id', 'status', 'progress', 'generated_test_cases',
                          'review_feedback', 'final_test_cases', 'canonical_cases', 'adopted_case_ids',
                          'is_saved_to_records', 'saved_at', 'generation_log', 'output_mode',
                          'error_message', 'created_by', 'completed_at', 'writer_model_config',
                          'reviewer_model_config', 'writer_prompt_config', 'reviewer_prompt_config']

    @extend_schema_field(serializers.ListField(child=serializers.DictField(child=serializers.JSONField())))
    def get_canonical_cases(self, obj) -> list[dict[str, Any]]:
        return parse_generated_cases(obj.final_test_cases)

    def validate(self, attrs):
        config_fields = {
            'writer_model_config', 'reviewer_model_config',
            'writer_prompt_config', 'reviewer_prompt_config',
        }
        submitted_config_fields = config_fields.intersection(self.initial_data)
        if submitted_config_fields and (
            self.instance is not None or not self.context.get('server_selected_config_refs')
        ):
            raise serializers.ValidationError({
                field: '生成配置由服务端选择，不能通过任务请求修改'
                for field in sorted(submitted_config_fields)
            })
        return attrs

    def validate_project(self, value):
        if value is None:
            raise serializers.ValidationError('项目不能为空')
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if user_can_write_project(user, value):
            return value
        raise serializers.ValidationError('无权写入该项目')

    def update(self, instance, validated_data):
        if 'project' in validated_data and (validated_data['project'] is None or validated_data['project'].pk != instance.project_id):
            raise serializers.ValidationError({'project': '已创建任务不能更换项目'})
        return super().update(instance, validated_data)
    
    def create(self, validated_data):
        # 自动设置创建者和任务ID
        import uuid
        user = self.context['request'].user
        if not user.is_authenticated:
            raise serializers.ValidationError('必须登录后创建生成任务')
        validated_data['created_by'] = user

        if not validated_data.get('task_id'):
            validated_data['task_id'] = f"TASK_{uuid.uuid4().hex[:8].upper()}"
        
        return super().create(validated_data)


class TestCaseGenerationRequestSerializer(serializers.Serializer):
    """新的测试用例生成请求序列化器"""
    title = serializers.CharField(max_length=200, help_text="任务标题")
    requirement_text = serializers.CharField(max_length=100000, help_text="需求描述")
    project = serializers.IntegerField(min_value=1, required=True, allow_null=False, help_text="项目 ID")
    client_request_id = serializers.UUIDField(required=False, help_text="客户端提交 UUID")
    output_mode = serializers.ChoiceField(
        choices=TestCaseGenerationTask.OUTPUT_MODE_CHOICES,
        required=False,
        help_text="输出模式",
    )
    use_writer_model = serializers.BooleanField(default=True, help_text="是否使用编写模型")
    use_reviewer_model = serializers.BooleanField(default=True, help_text="是否使用评审模型")

    def validate_use_writer_model(self, value):
        if not value:
            raise serializers.ValidationError('必须启用测试用例编写模型')
        return value


class TestCaseGenerationSubmissionLookupSerializer(serializers.Serializer):
    client_request_id = serializers.UUIDField(required=True)


class GenerationConfigSerializer(serializers.ModelSerializer):
    """生成行为配置序列化器"""
    default_output_mode_display = serializers.CharField(source='get_default_output_mode_display', read_only=True)

    class Meta:
        model = GenerationConfig
        fields = [
            'id', 'name', 'default_output_mode', 'default_output_mode_display',
            'enable_auto_review', 'review_timeout',
            'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']
