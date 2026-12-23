from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from .serializers import ChatMessageSerializer, ChatSendMessageSerializer


@extend_schema_serializer(component_name='ChatDetailError')
class DetailErrorResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()


class ChatSendMessageErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField(required=False)
    user_message = ChatMessageSerializer(required=False)
    session_id = serializers.ListField(child=serializers.CharField(), required=False)
    message = serializers.ListField(child=serializers.CharField(), required=False)
    non_field_errors = serializers.ListField(child=serializers.CharField(), required=False)


class ChatSendMessageResponseSerializer(serializers.Serializer):
    user_message = ChatMessageSerializer()
    assistant_message = ChatMessageSerializer()
    conversation_id = serializers.CharField(allow_null=True, allow_blank=True)


__all__ = [
    'ChatSendMessageErrorResponseSerializer',
    'DetailErrorResponseSerializer',
    'ChatSendMessageRequestSerializer',
    'ChatSendMessageResponseSerializer',
]

ChatSendMessageRequestSerializer = ChatSendMessageSerializer
