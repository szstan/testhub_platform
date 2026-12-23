from copy import deepcopy

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from .models import UnifiedNotificationConfig


class UnifiedNotificationConfigSerializer(serializers.ModelSerializer):
    """统一通知配置序列化器"""

    webhook_bots = serializers.JSONField(write_only=True, required=False, allow_null=False)
    webhook_bots_display = serializers.SerializerMethodField()

    class Meta:
        model = UnifiedNotificationConfig
        fields = [
            'id', 'name', 'config_type', 'webhook_bots',
            'is_default', 'is_active', 'created_at', 'updated_at',
            'created_by', 'webhook_bots_display'
        ]
        read_only_fields = ['created_at', 'updated_at', 'created_by', 'webhook_bots_display']

    def validate_webhook_bots(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError('机器人配置必须为对象')

        allowed_bots = {'feishu', 'wechat', 'dingtalk'}
        allowed_fields = {
            'name', 'enabled', 'enable_ui_automation', 'enable_api_testing',
            'webhook_url', 'secret',
        }
        updates = {}
        for bot_type, config in value.items():
            if bot_type not in allowed_bots:
                raise serializers.ValidationError('包含不支持的机器人类型')
            if not isinstance(config, dict):
                raise serializers.ValidationError({bot_type: '机器人配置必须为对象'})

            bot_update = {}
            for field, field_value in config.items():
                if field not in allowed_fields or (field == 'secret' and bot_type != 'dingtalk'):
                    raise serializers.ValidationError({bot_type: '包含不支持的配置字段'})
                if field == 'webhook_url':
                    if field_value is None:
                        bot_update[field] = None
                    elif not isinstance(field_value, str):
                        raise serializers.ValidationError({bot_type: {field: '请输入有效的 HTTPS Webhook URL'}})
                    elif field_value.strip():
                        url = field_value.strip()
                        if len(url) > 2048:
                            raise serializers.ValidationError({bot_type: {field: 'Webhook URL 长度不能超过 2048 个字符'}})
                        try:
                            URLValidator(schemes=['https'])(url)
                        except DjangoValidationError:
                            raise serializers.ValidationError({bot_type: {field: '请输入有效的 HTTPS Webhook URL'}})
                        bot_update[field] = url
                elif field == 'secret':
                    if field_value is None:
                        bot_update[field] = None
                    elif not isinstance(field_value, str):
                        raise serializers.ValidationError({bot_type: {field: '签名密钥必须为文本'}})
                    elif field_value:
                        if len(field_value) > 512:
                            raise serializers.ValidationError({bot_type: {field: '签名密钥长度不能超过 512 个字符'}})
                        bot_update[field] = field_value
                elif field == 'name':
                    if not isinstance(field_value, str) or len(field_value) > 100:
                        raise serializers.ValidationError({bot_type: {field: '机器人名称长度不能超过 100 个字符'}})
                    bot_update[field] = field_value
                elif type(field_value) is not bool:
                    raise serializers.ValidationError({bot_type: {field: '该值必须为布尔值'}})
                else:
                    bot_update[field] = field_value
            updates[bot_type] = bot_update
        return updates

    def validate(self, attrs):
        submitted = attrs.get('webhook_bots')
        if submitted is None or self.instance is None:
            return attrs

        merged = deepcopy(self.instance.webhook_bots or {})
        if not isinstance(merged, dict):
            merged = {}
        for bot_type, bot_update in submitted.items():
            existing = merged.get(bot_type)
            bot_config = dict(existing) if isinstance(existing, dict) else {}
            for field, field_value in bot_update.items():
                if field in {'webhook_url', 'secret'} and field_value is None:
                    bot_config.pop(field, None)
                else:
                    bot_config[field] = field_value
            merged[bot_type] = bot_config
        attrs['webhook_bots'] = merged
        return attrs

    @extend_schema_field(serializers.ListField(child=serializers.DictField(child=serializers.JSONField())))
    def get_webhook_bots_display(self, obj):
        """Return configured metadata without exposing credential values."""
        configs = obj.webhook_bots if isinstance(obj.webhook_bots, dict) else {}
        display_list = []
        for bot_type, config in configs.items():
            if not isinstance(config, dict):
                continue
            display = {
                'type': bot_type,
                'name': config.get('name', f'{bot_type}机器人'),
                'enabled': config.get('enabled', True),
                'enable_ui_automation': config.get('enable_ui_automation', True),
                'enable_api_testing': config.get('enable_api_testing', True),
                'webhook_url_configured': bool(config.get('webhook_url')),
            }
            if bot_type == 'dingtalk':
                display['secret_configured'] = bool(config.get('secret'))
            display_list.append(display)
        return display_list
