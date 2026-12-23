from rest_framework import serializers

from .models import McpCallLog, McpPendingConfirm


class McpCallLogSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True, default='')

    class Meta:
        model = McpCallLog
        fields = ['id', 'username', 'tool_name', 'args_digest', 'args_brief',
                  'client_name', 'status', 'duration_ms', 'error', 'created_at']


class McpPendingConfirmSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True, default='')
    can_approve = serializers.SerializerMethodField()

    class Meta:
        model = McpPendingConfirm
        fields = ['id', 'username', 'tool_name', 'preview', 'arguments',
                  'status', 'awaiting_human', 'result', 'expires_at',
                  'created_at', 'updated_at', 'can_approve']

    def get_can_approve(self, instance) -> bool:
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(
            user and user.is_authenticated
            and (user.is_staff or user.is_superuser)
            and instance.user_id != user.pk
            and instance.status == 'pending'
        )

    def to_representation(self, instance):
        from .actions import _mask_value_tree

        data = super().to_representation(instance)
        data['arguments'] = _mask_value_tree(instance.arguments or {})
        data['result'] = _mask_value_tree(instance.result or {})
        return data
