from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import extend_schema_field
from .models import (
    Artifact,
    Attempt,
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionBuild,
    ExecutionDataMatrix,
    ExecutionDataset,
    ExecutionDefectLink,
    ExecutionEvent,
    ExecutionFixture,
    ExecutionFixtureAudit,
    ExecutionJob,
    ExecutionJobVariant,
    ExecutionNotificationEvent,
    ExecutionNotificationSubscription,
    ExecutionPluginManifest,
    ExecutionProfile,
    ExecutionQualityGateEvaluation,
    ExecutionRetryPolicy,
    ExecutionSourceBinding,
    ExecutionFailureReview,
    ExecutionFailureReviewAudit,
    ExecutionAISuggestion,
    ExecutionAISuggestionAudit,
    WebhookEvent,
    ExecutionRequirementLink,
    ExecutionStepResult,
    IdempotencyConflict,
    RequirementTestCaseLink,
    StepResult,
    TestCaseDefectLink,
    TestCaseRevision,
    TestPlan,
    TestRun,
    TestRunCase,
    TestRunCaseHistory,
)
from apps.projects.models import Project
from apps.projects.access import user_can_write_project
from apps.defects.models import Defect
from apps.users.models import User
from apps.users.serializers import UserSimpleSerializer
from apps.versions.models import Version
from .source_contract import (
    SourceBindingAccessError,
    SourceBindingError,
    is_active_actor,
    is_privileged_actor,
    parse_source_id,
    resolve_native_source,
)


_APP_SOURCE_METADATA_DEFAULTS = {
    'approved': False,
    'capabilities': {},
    'lease_seconds': 3600,
}
_APP_PRIVILEGED_METADATA_KEYS = frozenset(_APP_SOURCE_METADATA_DEFAULTS)


def accessible_execution_projects(user):
    if user is None or not getattr(user, 'is_authenticated', False):
        return Project.objects.none()
    if user.is_staff or user.is_superuser:
        return Project.objects.all()
    return Project.objects.filter(Q(owner=user) | Q(members=user)).distinct()


def _ensure_project_access(user, project, detail='没有权限访问该项目'):
    if project is None or user is None or not getattr(user, 'is_authenticated', False):
        return
    if not accessible_execution_projects(user).filter(pk=project.pk).exists():
        raise PermissionDenied(detail)


def _project_from_requirement(requirement):
    return requirement.analysis.document.project_id


class ExecutionSourceReferenceSerializer(serializers.Serializer):
    source_type = serializers.CharField()
    kind = serializers.CharField()
    object_id = serializers.IntegerField()
    canonical = serializers.CharField()


class ExecutionSourceBindingSerializer(serializers.ModelSerializer):
    created_by = UserSimpleSerializer(read_only=True)
    source_reference = serializers.SerializerMethodField()
    route_configured = serializers.SerializerMethodField()
    executor_status = serializers.SerializerMethodField()
    can_write = serializers.SerializerMethodField()

    class Meta:
        model = ExecutionSourceBinding
        fields = (
            'id', 'project', 'source_type', 'source_id', 'source_project_id',
            'metadata', 'enabled', 'created_by', 'created_at', 'updated_at',
            'source_reference', 'route_configured', 'executor_status', 'can_write',
        )
        read_only_fields = (
            'id', 'created_by', 'created_at', 'updated_at',
            'source_reference', 'route_configured', 'executor_status', 'can_write',
        )

    def validate(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        project = attrs.get('project', getattr(self.instance, 'project', None))
        source_type = attrs.get('source_type', getattr(self.instance, 'source_type', ''))
        source_id = attrs.get('source_id', getattr(self.instance, 'source_id', ''))
        source_project_id = str(
            attrs.get('source_project_id', getattr(self.instance, 'source_project_id', '')) or ''
        ).strip()
        metadata = attrs.get('metadata', getattr(self.instance, 'metadata', {}) or {})
        if project is None or not is_active_actor(user) or not user_can_write_project(user, project):
            raise PermissionDenied('没有权限管理该项目的执行 source binding')
        if not source_project_id:
            raise serializers.ValidationError({'source_project_id': 'source_project_id 不能为空'})
        if not isinstance(metadata, dict):
            raise serializers.ValidationError({'metadata': 'metadata 必须是对象'})
        try:
            reference = parse_source_id(source_type, source_id)
            resolve_native_source(reference, source_project_id, user)
        except SourceBindingAccessError as exc:
            raise PermissionDenied(str(exc)) from exc
        except SourceBindingError as exc:
            raise serializers.ValidationError({'source_id': str(exc)}) from exc

        previous_type = getattr(self.instance, 'source_type', None)
        previous_metadata = getattr(self.instance, 'metadata', {}) or {}
        was_app_binding = previous_type == 'app'
        if was_app_binding or source_type == 'app':
            previous_values = dict(_APP_SOURCE_METADATA_DEFAULTS)
            if was_app_binding:
                previous_values.update(previous_metadata)
            effective_values = dict(_APP_SOURCE_METADATA_DEFAULTS)
            effective_values.update(metadata)
            changed = any(
                previous_values[key] != effective_values[key]
                for key in _APP_PRIVILEGED_METADATA_KEYS
            )
            scope_changed = self.instance is not None and any((
                self.instance.project_id != project.pk,
                previous_type != source_type,
                self.instance.source_id != reference.canonical,
                str(self.instance.source_project_id or '').strip() != source_project_id,
                not self.instance.enabled and attrs.get('enabled', self.instance.enabled),
            ))
            has_privileged_metadata = any(
                previous_values[key] != _APP_SOURCE_METADATA_DEFAULTS[key]
                or effective_values[key] != _APP_SOURCE_METADATA_DEFAULTS[key]
                for key in _APP_PRIVILEGED_METADATA_KEYS
            )
            if (changed or (scope_changed and has_privileged_metadata)) and not is_privileged_actor(user):
                raise PermissionDenied('仅特权用户可以修改 APP source binding 的审批、能力、租约配置或已批准范围')
        attrs['source_id'] = reference.canonical
        attrs['source_project_id'] = source_project_id
        return attrs

    def get_can_write(self, obj) -> bool:
        request = self.context.get('request')
        writable_ids = self.context.get('writable_project_ids')
        if writable_ids is not None:
            return obj.project_id in writable_ids
        return bool(request and user_can_write_project(request.user, obj.project))

    @extend_schema_field(ExecutionSourceReferenceSerializer(allow_null=True))
    def get_source_reference(self, obj) -> dict[str, str | int] | None:
        try:
            reference = parse_source_id(obj.source_type, obj.source_id)
            return {
                'source_type': reference.source_type,
                'kind': reference.kind,
                'object_id': reference.object_id,
                'canonical': reference.canonical,
            }
        except Exception:
            return None

    def get_route_configured(self, obj) -> bool:
        from .adapters import get_executor_adapter, UnsupportedExecutorError
        try:
            adapter = get_executor_adapter(obj.source_type)
        except UnsupportedExecutorError:
            return False
        dispatcher = getattr(adapter, 'dispatcher', None)
        supports = getattr(dispatcher, 'supports', None)
        return bool(callable(supports) and supports(obj.source_type))

    def get_executor_status(self, obj) -> str:
        if not self.get_route_configured(obj):
            return 'unsupported'
        return 'ready' if obj.enabled else 'disabled_binding'

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from .result_events import redact_result_payload
        result['metadata'] = redact_result_payload(result.get('metadata') or {})
        return result


class ExecutionAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionAttempt
        fields = (
            'id', 'job', 'variant', 'attempt_number', 'idempotency_key', 'status', 'worker',
            'result', 'retry_reason', 'retry_requested_by', 'retry_requested_at', 'retry_policy',
            'retry_mode', 'retry_decision', 'retry_scheduled_at', 'is_final',
            'error_type', 'error_message', 'started_at', 'finished_at',
            'created_at', 'updated_at',
        )
        read_only_fields = (
            'id', 'profile', 'provider', 'external_event_id', 'payload_hash',
            'payload_summary', 'status', 'job', 'error_message', 'received_at',
            'processed_at', 'retry_requested_by', 'retry_requested_at', 'retry_policy',
            'retry_mode', 'retry_decision', 'retry_scheduled_at', 'is_final',
        )


class ExecutionStepResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionStepResult
        fields = (
            'id', 'attempt', 'case_key', 'step_key', 'idempotency_key', 'status',
            'result', 'error_type', 'error_message', 'duration_ms', 'started_at',
            'finished_at', 'created_at', 'updated_at',
        )
        read_only_fields = (
            'id', 'attempt', 'case_key', 'step_key', 'idempotency_key', 'status',
            'result', 'error_type', 'error_message', 'duration_ms', 'started_at',
            'finished_at', 'created_at', 'updated_at',
        )


class ExecutionArtifactSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionArtifact
        fields = (
            'id', 'job', 'attempt', 'step_result', 'idempotency_key', 'uri',
            'content_hash', 'media_type', 'size_bytes', 'retention_policy',
            'retention_until', 'metadata', 'created_at', 'updated_at',
        )
        read_only_fields = fields

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from apps.quality_intelligence.adapters.base import safe_reference
        from .result_events import redact_result_payload
        result['uri'] = safe_reference(result.get('uri', ''))
        result['metadata'] = redact_result_payload(result.get('metadata') or {})
        return result


class ExecutionDatasetSerializer(serializers.ModelSerializer):
    created_by = UserSimpleSerializer(read_only=True)
    variants_count = serializers.SerializerMethodField()
    is_expired = serializers.SerializerMethodField()

    class Meta:
        model = ExecutionDataset
        fields = '__all__'
        read_only_fields = ('id', 'created_by', 'created_at', 'updated_at', 'variants_count', 'is_expired')
        extra_kwargs = {'secret_refs': {'write_only': True}}

    def get_variants_count(self, obj) -> int:
        try:
            from .datasets import expand_dataset
            return len(expand_dataset(obj))
        except Exception:
            return 0

    def get_is_expired(self, obj) -> bool:
        return obj.is_expired

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from .result_events import redact_result_payload
        result['data'] = redact_result_payload(result.get('data') or [])
        result['matrix'] = redact_result_payload(result.get('matrix') or {})
        result['description'] = redact_result_payload(result.get('description') or '')
        return result

    def validate(self, attrs):
        project = attrs.get('project', getattr(self.instance, 'project', None))
        _ensure_project_access(self.context.get('request').user if self.context.get('request') else None, project,
                               '没有权限管理该项目的数据集')
        return attrs


class ExecutionDataMatrixSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionDataMatrix
        fields = '__all__'
        read_only_fields = ('id', 'created_at', 'updated_at')

    def validate(self, attrs):
        dataset = attrs.get('dataset', getattr(self.instance, 'dataset', None))
        user = self.context.get('request').user if self.context.get('request') else None
        if dataset is not None:
            _ensure_project_access(user, dataset.project, '没有权限管理该数据集项目')
        return attrs


class ExecutionFixtureSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionFixture
        fields = '__all__'
        read_only_fields = (
            'id', 'created_by', 'created_at', 'cleaned_at', 'cleanup_confirmed_at',
            'status', 'cleanup_required', 'cleanup_error',
        )

    def validate(self, attrs):
        project = attrs.get('project', getattr(self.instance, 'project', None))
        dataset = attrs.get('dataset', getattr(self.instance, 'dataset', None))
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        _ensure_project_access(user, project, '没有权限管理该项目的执行 fixture')
        if dataset is not None and (project is None or dataset.project_id != project.pk):
            raise serializers.ValidationError({'dataset': '数据集不属于执行 fixture 项目'})
        return attrs

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from .result_events import redact_result_payload
        result['references'] = redact_result_payload(result.get('references') or {})
        result['cleanup_error'] = redact_result_payload(result.get('cleanup_error') or '')[:4000]
        return result


class ExecutionFixtureAuditSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionFixtureAudit
        fields = ('id', 'fixture', 'action', 'references', 'note', 'external_action_performed', 'actor', 'created_at')
        read_only_fields = fields

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from .result_events import redact_result_payload
        result['references'] = redact_result_payload(result.get('references') or {})
        result['note'] = redact_result_payload(result.get('note') or '')[:4000]
        return result


class ExecutionNotificationSubscriptionSerializer(serializers.ModelSerializer):
    created_by = UserSimpleSerializer(read_only=True)

    class Meta:
        model = ExecutionNotificationSubscription
        fields = '__all__'
        read_only_fields = ('id', 'created_by', 'created_at', 'updated_at')

    def validate(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        project = attrs.get('project', getattr(self.instance, 'project', None))
        channel = attrs.get('channel', getattr(self.instance, 'channel', None))
        if project is None or not accessible_execution_projects(user).filter(pk=project.pk).exists():
            raise PermissionDenied('没有权限管理该项目的通知订阅')
        if channel is None:
            raise serializers.ValidationError({'channel': '通知渠道不能为空'})
        if not (getattr(user, 'is_staff', False) or getattr(user, 'is_superuser', False)) and channel.created_by_id not in {None, getattr(user, 'pk', None)}:
            raise PermissionDenied('没有权限使用该通知渠道')
        return attrs


class ExecutionNotificationEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionNotificationEvent
        fields = '__all__'
        read_only_fields = (
            'id', 'project', 'subscription', 'event_key', 'event_type', 'status',
            'delivery_claim_id', 'delivery_claim_expires_at', 'delivery_attempts',
            'next_attempt_at', 'payload', 'error_message', 'sent_at', 'created_at',
        )

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from .result_events import redact_result_payload
        result['payload'] = redact_result_payload(result.get('payload') or {})
        result['error_message'] = redact_result_payload(result.get('error_message') or '')[:1000]
        return result


class ExecutionPluginManifestSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionPluginManifest
        fields = '__all__'
        read_only_fields = ('id', 'created_at', 'updated_at')

    def validate(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        project = attrs.get('project', getattr(self.instance, 'project', None))
        if project is None:
            if user is not None and getattr(user, 'is_authenticated', False) and not (user.is_staff or user.is_superuser):
                raise PermissionDenied('仅管理员可以管理全局插件声明')
        else:
            _ensure_project_access(user, project, '没有权限管理该项目插件声明')
        return attrs


class ExecutionProfileSerializer(serializers.ModelSerializer):
    created_by = UserSimpleSerializer(read_only=True)
    secret_configured = serializers.SerializerMethodField()

    class Meta:
        model = ExecutionProfile
        fields = '__all__'
        extra_kwargs = {'webhook_secret_ref': {'write_only': True}}
        read_only_fields = ('id', 'created_by', 'created_at', 'updated_at', 'secret_configured')

    def get_secret_configured(self, obj) -> bool:
        import os
        return bool(obj.webhook_secret_ref and os.environ.get(obj.webhook_secret_ref))

    def validate(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        project = attrs.get('project', getattr(self.instance, 'project', None))
        if project is None or not accessible_execution_projects(user).filter(pk=project.pk).exists():
            raise PermissionDenied('没有权限访问该项目')

        version = attrs.get('version', getattr(self.instance, 'version', None))
        if version is not None and not version.projects.filter(pk=project.pk).exists():
            raise serializers.ValidationError({'version': '版本不属于所选项目'})
        return attrs


class ExecutionRetryPolicySerializer(serializers.ModelSerializer):
    created_by = UserSimpleSerializer(read_only=True)

    class Meta:
        model = ExecutionRetryPolicy
        fields = '__all__'
        read_only_fields = ('id', 'created_by', 'created_at', 'updated_at')


class ExecutionQualityGateEvaluationSerializer(serializers.ModelSerializer):
    policy_version = serializers.CharField(read_only=True, required=False)
    policy_snapshot = serializers.JSONField(read_only=True, required=False)

    class Meta:
        model = ExecutionQualityGateEvaluation
        fields = (
            'id', 'attempt', 'evaluation_key', 'job', 'profile', 'stage', 'passed',
            'summary', 'failures', 'policy_version', 'policy_snapshot', 'reason', 'evaluated_by', 'created_at',
        )
        read_only_fields = fields


class ExecutionFailureReviewSerializer(serializers.ModelSerializer):
    reviewed_by = UserSimpleSerializer(read_only=True)

    class Meta:
        model = ExecutionFailureReview
        fields = '__all__'
        read_only_fields = ('id', 'reviewed_by', 'reviewed_at', 'history', 'created_at', 'updated_at')

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from .result_events import redact_result_payload
        result['note'] = redact_result_payload(result.get('note') or '')
        result['history'] = redact_result_payload(result.get('history') or [])
        return result


class ExecutionFailureReviewAuditSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionFailureReviewAudit
        fields = (
            'id', 'review', 'action', 'previous_category', 'category', 'note',
            'actor', 'ai_suggestion', 'metadata', 'created_at',
        )
        read_only_fields = fields

    def to_representation(self, instance):
        result = super().to_representation(instance)
        from .result_events import redact_result_payload
        result['note'] = redact_result_payload(result.get('note') or '')
        result['metadata'] = redact_result_payload(result.get('metadata') or {})
        return result

class ExecutionAISuggestionSerializer(serializers.ModelSerializer):
    requested_by = UserSimpleSerializer(read_only=True)
    reviewed_by = UserSimpleSerializer(read_only=True)

    class Meta:
        model = ExecutionAISuggestion
        fields = '__all__'
        read_only_fields = (
            'id', 'status', 'suggestion_hash', 'input_redacted', 'output_redacted',
            'target_type', 'target_key', 'source_fingerprint',
            'requested_by', 'reviewed_by', 'reviewed_at', 'review_note',
            'created_at', 'updated_at',
        )

    def to_representation(self, instance):
        result = super().to_representation(instance)
        # The service already redacts values; retain a second serializer boundary.
        from .result_events import redact_result_payload
        result['input_redacted'] = redact_result_payload(result.get('input_redacted') or {})
        result['output_redacted'] = redact_result_payload(result.get('output_redacted') or {})
        if instance.kind == 'failure_classification':
            # Failure messages are private execution evidence. Clients receive the
            # human-readable suggestion but never the provider input transcript.
            result['input_redacted'] = {}
        result['review_note'] = str(result.get('review_note') or '')[:4000]
        return result


class ExecutionAISuggestionAuditSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionAISuggestionAudit
        fields = (
            'id', 'suggestion', 'action', 'actor', 'previous_status', 'new_status',
            'note', 'metadata', 'created_at',
        )
        read_only_fields = fields


class WebhookEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookEvent
        fields = (
            'id', 'profile', 'provider', 'external_event_id', 'payload_hash',
            'payload_summary', 'status', 'job', 'error_message', 'received_at', 'processed_at',
        )
        read_only_fields = fields


class ExecutionEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionEvent
        fields = '__all__'
        read_only_fields = (
            'id', 'job', 'attempt', 'event_type', 'event_key', 'idempotency_key',
            'case_key', 'step_key', 'status', 'payload', 'occurred_at', 'created_at',
        )


class ExecutionJobVariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionJobVariant
        fields = (
            'id', 'job', 'variant_key', 'ordinal', 'payload', 'status', 'result',
            'error_type', 'error_message', 'dispatch_id', 'started_at', 'finished_at',
            'created_at', 'updated_at',
        )
        read_only_fields = fields


class ExecutionJobSerializer(serializers.ModelSerializer):
    """Minimal public contract for creating and observing a job."""

    project = serializers.PrimaryKeyRelatedField(queryset=Project.objects.all())
    version = serializers.PrimaryKeyRelatedField(
        queryset=Version.objects.all(),
        required=False,
        allow_null=True,
    )
    build = serializers.PrimaryKeyRelatedField(
        queryset=ExecutionBuild.objects.all(),
        required=False,
        allow_null=True,
    )
    profile = serializers.PrimaryKeyRelatedField(
        queryset=ExecutionProfile.objects.all(),
        required=False,
        allow_null=True,
    )
    dataset = serializers.PrimaryKeyRelatedField(
        queryset=ExecutionDataset.objects.all(),
        required=False,
        allow_null=True,
    )
    requested_by = UserSimpleSerializer(read_only=True)
    dataset_snapshot = serializers.JSONField(read_only=True)
    variants = ExecutionJobVariantSerializer(many=True, read_only=True)
    executor_status = serializers.SerializerMethodField()
    execution_supported = serializers.SerializerMethodField()
    source_binding_status = serializers.SerializerMethodField(required=False)
    attempts_count = serializers.SerializerMethodField()
    can_write = serializers.SerializerMethodField()

    class Meta:
        model = ExecutionJob
        fields = (
            'id', 'project', 'dataset', 'dataset_snapshot', 'variants', 'source_type', 'source_id', 'version', 'build', 'profile',
            'build_reference', 'trigger', 'environment_snapshot', 'priority',
            'status', 'cancel_reason', 'attempt', 'worker', 'requested_by',
            'result', 'final_result', 'final_attempt', 'final_status', 'quality_gate_result', 'retry_policy_snapshot', 'finalized_at',
            'error_type', 'error_message', 'idempotency_key',
            'queued_at', 'started_at', 'finished_at', 'cancelled_at',
            'created_at', 'updated_at', 'executor_status',
            'execution_supported', 'source_binding_status', 'attempts_count', 'can_write',
        )
        read_only_fields = (
            'id', 'dataset_snapshot', 'variants', 'status', 'cancel_reason', 'attempt', 'worker', 'requested_by',
            'result', 'final_result', 'final_attempt', 'final_status', 'quality_gate_result', 'retry_policy_snapshot', 'finalized_at',
            'error_type', 'error_message', 'queued_at', 'started_at',
            'finished_at', 'cancelled_at', 'created_at', 'updated_at',
            'executor_status', 'execution_supported', 'source_binding_status', 'attempts_count', 'can_write',
        )
        extra_kwargs = {
            'idempotency_key': {'required': False, 'allow_blank': False},
        }

    def get_executor_status(self, obj) -> str:
        from .adapters import get_executor_adapter, UnsupportedExecutorError
        try:
            adapter = get_executor_adapter(obj.source_type)
        except UnsupportedExecutorError:
            return 'unsupported'
        dispatcher = getattr(adapter, 'dispatcher', None)
        supports = getattr(dispatcher, 'supports', None)
        if not callable(supports) or not supports(obj.source_type):
            return 'unsupported'
        binding_status = self.get_source_binding_status(obj)
        if binding_status in {'missing', 'invalid', 'disabled'}:
            return f'{binding_status}_binding'
        return 'ready'

    def get_source_binding_status(self, obj) -> str:
        if obj.source_type not in {'api', 'ui', 'app', 'performance'}:
            return 'not_required'
        try:
            from .source_contract import parse_source_id
            reference = parse_source_id(obj.source_type, obj.source_id)
        except Exception:
            return 'invalid'

        key = (obj.project_id, reference.source_type, reference.canonical)
        if 'source_binding_statuses' in self.context:
            statuses = self.context['source_binding_statuses']
            if key not in statuses:
                return 'missing'
            return 'ready' if statuses[key] else 'disabled'

        cache = getattr(self, '_source_binding_status_cache', None)
        if cache is None:
            cache = self._source_binding_status_cache = {}
        if key not in cache:
            binding = ExecutionSourceBinding.objects.filter(
                project_id=obj.project_id,
                source_type=reference.source_type,
                source_id=reference.canonical,
            ).only('enabled').first()
            cache[key] = (
                'missing' if binding is None else 'ready' if binding.enabled else 'disabled'
            )
        return cache[key]

    def get_execution_supported(self, obj) -> bool:
        return self.get_executor_status(obj) == 'ready'

    def get_attempts_count(self, obj) -> int:
        if hasattr(obj, '_attempts_count'):
            return obj._attempts_count
        return obj.attempts.count()

    def get_can_write(self, obj) -> bool:
        request = self.context.get('request')
        writable_ids = self.context.get('writable_project_ids')
        if writable_ids is not None:
            return obj.project_id in writable_ids
        return bool(request and user_can_write_project(request.user, obj.project))

    def validate(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        project = attrs.get('project', getattr(self.instance, 'project', None))
        if project is not None and not user_can_write_project(user, project):
            raise PermissionDenied('没有权限访问该项目')

        dataset = attrs.get('dataset')
        if dataset is not None:
            if not accessible_execution_projects(user).filter(pk=dataset.project_id).exists():
                raise PermissionDenied('没有权限访问该数据集项目')
            if project is None or dataset.project_id != project.pk:
                raise serializers.ValidationError({'dataset': '数据集不属于所选项目'})
            if not dataset.enabled:
                raise serializers.ValidationError({'dataset': '数据集已禁用'})

        version = attrs.get('version')
        build = attrs.get('build')
        if version is not None and project is not None:
            if not version.projects.filter(pk=project.pk).exists():
                raise serializers.ValidationError({'version': '版本不属于所选项目'})
        if build is not None and project is not None and build.project_id != project.pk:
            raise serializers.ValidationError({'build': '构建不属于所选项目'})
        profile = attrs.get('profile')
        if profile is not None and project is not None and profile.project_id != project.pk:
            raise serializers.ValidationError({'profile': '执行配置不属于所选项目'})
        return attrs

    def create(self, validated_data):
        request = self.context.get('request')
        requested_by = validated_data.pop('requested_by', None)
        if requested_by is None:
            requested_by = getattr(request, 'user', None)
        project = validated_data.pop('project')
        idempotency_key = validated_data.pop('idempotency_key', None)
        from .datasets import DatasetError
        try:
            with transaction.atomic():
                dataset = validated_data.get('dataset')
                if dataset is not None:
                    try:
                        dataset = ExecutionDataset.objects.select_for_update().get(pk=dataset.pk)
                    except ExecutionDataset.DoesNotExist as exc:
                        raise serializers.ValidationError({'dataset': '数据集已删除或不可用'}) from exc
                    validated_data['dataset'] = dataset

                current_project = Project.objects.filter(pk=project.pk).first()
                if current_project is None or not user_can_write_project(requested_by, current_project):
                    raise PermissionDenied('没有权限访问该项目')
                if dataset is not None:
                    if not accessible_execution_projects(requested_by).filter(pk=dataset.project_id).exists():
                        raise PermissionDenied('没有权限访问该数据集项目')
                    if dataset.project_id != current_project.pk:
                        raise serializers.ValidationError({'dataset': '数据集不属于所选项目'})
                project = current_project

                job, created = ExecutionJob.objects.create_idempotent(
                    project=project,
                    idempotency_key=idempotency_key,
                    requested_by=requested_by,
                    defaults=validated_data,
                )
                if created and job.dataset_id:
                    job.initialize_dataset_variants()
        except DatasetError as exc:
            raise serializers.ValidationError({'dataset': str(exc)}) from exc
        self._created = created
        return job


class ExecutionBuildSerializer(serializers.ModelSerializer):
    created_by = UserSimpleSerializer(read_only=True)

    class Meta:
        model = ExecutionBuild
        fields = '__all__'
        read_only_fields = ('id', 'created_by', 'created_at', 'updated_at')

    def validate(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        project = attrs.get('project', getattr(self.instance, 'project', None))
        _ensure_project_access(user, project, '没有权限管理该项目的构建')
        version = attrs.get('version', getattr(self.instance, 'version', None))
        if version is not None and project is not None and not version.projects.filter(pk=project.pk).exists():
            raise serializers.ValidationError({'version': '版本不属于所选项目'})
        return attrs


class RequirementTestCaseLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = RequirementTestCaseLink
        fields = '__all__'
        read_only_fields = ('id', 'created_by', 'created_at')

    def validate(self, attrs):
        requirement = attrs.get('requirement', getattr(self.instance, 'requirement', None))
        test_case = attrs.get('test_case', getattr(self.instance, 'test_case', None))
        project_id = _project_from_requirement(requirement) if requirement is not None else None
        if requirement is not None and test_case is not None and project_id != test_case.project_id:
            raise serializers.ValidationError('需求和测试用例必须属于同一项目')
        user = self.context.get('request').user if self.context.get('request') else None
        project = Project.objects.filter(pk=project_id).first() if project_id is not None else None
        _ensure_project_access(user, project, '没有权限关联该项目')
        return attrs


class TestCaseDefectLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = TestCaseDefectLink
        fields = '__all__'
        read_only_fields = ('id', 'created_by', 'created_at')

    def validate(self, attrs):
        test_case = attrs.get('test_case', getattr(self.instance, 'test_case', None))
        defect = attrs.get('defect', getattr(self.instance, 'defect', None))
        if test_case is not None and defect is not None and test_case.project_id != defect.project_id:
            raise serializers.ValidationError('测试用例和缺陷必须属于同一项目')
        user = self.context.get('request').user if self.context.get('request') else None
        project = getattr(test_case, 'project', None)
        _ensure_project_access(user, project, '没有权限关联该项目')
        return attrs


class ExecutionRequirementLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionRequirementLink
        fields = '__all__'
        read_only_fields = ('id', 'created_at')

    def validate(self, attrs):
        job = attrs.get('job', getattr(self.instance, 'job', None))
        requirement = attrs.get('requirement', getattr(self.instance, 'requirement', None))
        project_id = _project_from_requirement(requirement) if requirement is not None else None
        if job is not None and requirement is not None and job.project_id != project_id:
            raise serializers.ValidationError('需求和执行任务必须属于同一项目')
        user = self.context.get('request').user if self.context.get('request') else None
        _ensure_project_access(user, getattr(job, 'project', None), '没有权限关联该执行任务')
        return attrs


class ExecutionDefectLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExecutionDefectLink
        fields = '__all__'
        read_only_fields = ('id', 'created_at')

    def validate(self, attrs):
        job = attrs.get('job', getattr(self.instance, 'job', None))
        defect = attrs.get('defect', getattr(self.instance, 'defect', None))
        if job is not None and defect is not None and job.project_id != defect.project_id:
            raise serializers.ValidationError('缺陷和执行任务必须属于同一项目')
        user = self.context.get('request').user if self.context.get('request') else None
        _ensure_project_access(user, getattr(job, 'project', None), '没有权限关联该执行任务')
        return attrs


class TestCaseRevisionSerializer(serializers.ModelSerializer):
    changed_by = UserSimpleSerializer(read_only=True)

    class Meta:
        model = TestCaseRevision
        fields = '__all__'
        read_only_fields = ('id', 'changed_by', 'created_at')


class TestRunCaseHistorySerializer(serializers.ModelSerializer):
    executed_by = UserSimpleSerializer(read_only=True)
    
    class Meta:
        model = TestRunCaseHistory
        fields = ('id', 'status', 'actual_result', 'comments', 'defects', 'elapsed_time', 'executed_by', 'executed_at')

class TestRunCaseSimpleSerializer(serializers.ModelSerializer):
    testcase = serializers.StringRelatedField()
    class Meta:
        model = TestRunCase
        fields = ('id', 'testcase', 'status', 'actual_result', 'comments', 'defects', 'elapsed_time')

class TestRunCaseDetailSerializer(serializers.ModelSerializer):
    testcase = serializers.StringRelatedField()
    executed_by = UserSimpleSerializer(read_only=True)
    history = TestRunCaseHistorySerializer(many=True, read_only=True)
    
    class Meta:
        model = TestRunCase
        fields = ('id', 'testcase', 'status', 'priority', 'actual_result', 'comments', 
                 'defects', 'elapsed_time', 'executed_by', 'executed_at', 'created_at', 
                 'updated_at', 'history')

class TestRunProgressSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    untested = serializers.IntegerField()
    passed = serializers.IntegerField()
    failed = serializers.IntegerField()
    blocked = serializers.IntegerField()
    retest = serializers.IntegerField()
    tested = serializers.IntegerField(required=False)
    progress = serializers.FloatField()


class TestRunSerializer(serializers.ModelSerializer):
    run_cases = TestRunCaseSimpleSerializer(many=True, read_only=True)
    progress = serializers.SerializerMethodField()
    project_id = serializers.IntegerField(read_only=True)
    can_write = serializers.SerializerMethodField()

    class Meta:
        model = TestRun
        fields = ('id', 'name', 'project_id', 'can_write', 'status', 'assignee', 'progress', 'run_cases')

    def get_can_write(self, obj) -> bool:
        request = self.context.get('request')
        return bool(request and user_can_write_project(request.user, obj.project))

    @extend_schema_field(TestRunProgressSerializer())
    def get_progress(self, obj) -> dict[str, int | float]:
        return obj.progress_stats


class TestPlanSerializer(serializers.ModelSerializer):
    __test__ = False
    creator = UserSimpleSerializer(read_only=True)
    projects = serializers.StringRelatedField(many=True, read_only=True)
    project_ids = serializers.SerializerMethodField()
    version = serializers.StringRelatedField()
    version_id = serializers.SerializerMethodField()
    assignees = serializers.PrimaryKeyRelatedField(
        many=True, queryset=User.objects.filter(is_active=True), required=False,
    )

    class Meta:
        model = TestPlan
        fields = (
            'id', 'name', 'description', 'projects', 'project_ids', 'version',
            'version_id', 'creator', 'created_at', 'is_active', 'assignees',
        )

    def get_project_ids(self, obj) -> list[int]:
        return [project.pk for project in obj.projects.all()]

    def get_version_id(self, obj) -> int | None:
        return obj.version_id


class TestPlanCaseSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    priority = serializers.CharField()
    test_type = serializers.CharField()
    project__name = serializers.CharField()


class TestPlanDetailSerializer(serializers.ModelSerializer):
    test_runs = TestRunSerializer(many=True, read_only=True)
    creator = UserSimpleSerializer(read_only=True)
    projects = serializers.StringRelatedField(many=True, read_only=True)
    project_ids = serializers.SerializerMethodField()
    version = serializers.StringRelatedField()
    version_id = serializers.SerializerMethodField()
    testcases = serializers.SerializerMethodField()

    class Meta:
        model = TestPlan
        fields = '__all__'

    def get_project_ids(self, obj) -> list[int]:
        return [project.pk for project in obj.projects.all()]

    def get_version_id(self, obj) -> int | None:
        return obj.version_id

    @extend_schema_field(TestPlanCaseSummarySerializer(many=True))
    def get_testcases(self, obj) -> list[dict[str, int | str]]:
        testcase_map = {}
        for test_run in obj.test_runs.prefetch_related('testcases__project').all():
            for testcase in test_run.testcases.all():
                testcase_map[testcase.id] = {
                    'id': testcase.id,
                    'title': testcase.title,
                    'priority': testcase.priority,
                    'test_type': testcase.test_type,
                    'project__name': testcase.project.name if testcase.project else ''
                }
        return list(testcase_map.values())

class TestRunCaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = TestRunCase
        fields = '__all__'
        read_only_fields = ('executed_by', 'executed_at', 'created_at', 'updated_at')

    def validate(self, attrs):
        test_run = attrs.get('test_run', getattr(self.instance, 'test_run', None))
        testcase = attrs.get('testcase', getattr(self.instance, 'testcase', None))
        if test_run is not None and testcase is not None and test_run.project_id != testcase.project_id:
            raise serializers.ValidationError({'testcase': '测试用例必须属于执行任务所在项目'})
        user = self.context.get('request').user if self.context.get('request') else None
        _ensure_project_access(user, getattr(test_run, 'project', None), '没有权限管理该执行任务用例')
        if user is not None and not user_can_write_project(user, getattr(test_run, 'project', None)):
            raise PermissionDenied('没有权限修改该执行任务用例')
        if 'defects' in attrs:
            defect_ids = attrs['defects']
            if not isinstance(defect_ids, list) or len(defect_ids) > 100:
                raise serializers.ValidationError({'defects': '缺陷必须是最多 100 个 ID 的列表'})
            normalized_ids = []
            for defect_id in defect_ids:
                valid_string_id = (
                    isinstance(defect_id, str) and len(defect_id) <= 19
                    and defect_id.isascii() and defect_id.isdecimal()
                )
                if isinstance(defect_id, bool) or not (isinstance(defect_id, int) or valid_string_id):
                    raise serializers.ValidationError({'defects': '缺陷 ID 必须是有效整数'})
                normalized_id = int(defect_id)
                if not 1 <= normalized_id <= 2**63 - 1:
                    raise serializers.ValidationError({'defects': '缺陷 ID 必须是有效的正整数'})
                normalized_ids.append(normalized_id)
            if len(set(normalized_ids)) != len(normalized_ids):
                raise serializers.ValidationError({'defects': '缺陷 ID 不能重复'})
            valid_ids = set(Defect.objects.filter(
                project_id=getattr(test_run, 'project_id', None), pk__in=normalized_ids,
            ).values_list('pk', flat=True))
            if valid_ids != set(normalized_ids):
                raise serializers.ValidationError({'defects': '关联缺陷必须属于执行任务所在项目'})
            attrs['defects'] = normalized_ids
        return attrs
