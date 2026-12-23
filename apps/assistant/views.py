from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema
from django.shortcuts import render
from django.conf import settings
from .delivery import DeliverySuperseded, acquire_delivery, finalize_delivery, release_delivery
from apps.core.http_transport import guarded_post
import requests
from .models import AssistantSession, AssistantMessage, ChatMessage, DifyConfig
from .views_config import _validate_dify_url
from .serializers import (
    AssistantSessionSerializer,
    AssistantSessionCreateSerializer,
    AssistantMessageSerializer,
    ChatMessageSerializer,
    ChatSendMessageSerializer,
)
from .throttles import AssistantMessageRateThrottle
from .openapi import (
    ChatSendMessageErrorResponseSerializer,
    ChatSendMessageRequestSerializer,
    ChatSendMessageResponseSerializer,
    DetailErrorResponseSerializer,
)


class AssistantSessionViewSet(viewsets.ModelViewSet):
    """智能助手会话视图集"""
    queryset = AssistantSession.objects.none()
    permission_classes = [permissions.IsAuthenticated]
    
    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return AssistantSessionCreateSerializer
        return AssistantSessionSerializer
    
    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return AssistantSession.objects.none()
        return AssistantSession.objects.filter(user=self.request.user)
    
    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
    
    @action(detail=True, methods=['post'], throttle_classes=[AssistantMessageRateThrottle])
    def add_message(self, request, pk=None):
        """添加消息到会话"""
        session = self.get_object()
        serializer = AssistantMessageSerializer(data=request.data)
        
        if serializer.is_valid():
            serializer.save(session=session)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=['get'])
    def messages(self, request, pk=None):
        """获取会话的聊天消息"""
        session = self.get_object()
        messages = session.chat_messages.all()
        serializer = ChatMessageSerializer(messages, many=True)
        return Response(serializer.data)


class ChatViewSet(viewsets.ViewSet):
    """聊天功能ViewSet"""
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        request=ChatSendMessageRequestSerializer,
        responses={
            200: ChatSendMessageResponseSerializer,
            400: ChatSendMessageErrorResponseSerializer,
            404: ChatSendMessageErrorResponseSerializer,
            408: ChatSendMessageErrorResponseSerializer,
            409: ChatSendMessageErrorResponseSerializer,
            502: ChatSendMessageErrorResponseSerializer,
            429: DetailErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=['post'], throttle_classes=[AssistantMessageRateThrottle])
    def send_message(self, request):
        """发送消息到Dify API"""
        serializer = ChatSendMessageSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        session_id = serializer.validated_data['session_id']
        message = serializer.validated_data['message']
        session = AssistantSession.objects.filter(
            session_id=session_id,
            user=request.user
        ).order_by('-updated_at').first()
        if session is None:
            return Response(
                {'error': '会话不存在'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # 获取Dify配置
        dify_config = DifyConfig.get_active_config()
        if not dify_config:
            return Response(
                {'error': '未配置Dify API，请先在配置中心配置'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        delivery = acquire_delivery(session, message)
        if delivery is None:
            return Response({'error': '该会话正在发送消息，请等待完成后重试'}, status=status.HTTP_409_CONFLICT)
        session, user_message = delivery.session, delivery.prompt

        def fail_delivery(error_message, response_status):
            user_message.delivery_status = 'failed'
            user_message.delivery_error = error_message
            if not ChatMessage.objects.filter(pk=user_message.pk).update(
                delivery_status='failed', delivery_error=error_message,
            ):
                return Response({'error': '会话已删除'}, status=status.HTTP_404_NOT_FOUND)
            return Response({
                'error': error_message,
                'user_message': ChatMessageSerializer(user_message).data,
            }, status=response_status)

        try:
            # 调用Dify API
            headers = {
                'Authorization': f'Bearer {dify_config.api_key}',
                'Content-Type': 'application/json'
            }
            
            payload = {
                'inputs': {},
                'query': message,
                'user': str(request.user.id),
                'response_mode': 'blocking'
            }
            
            # 如果有conversation_id，添加到请求中以保持会话连续性
            if session.conversation_id:
                payload['conversation_id'] = session.conversation_id
            
            api_url = _validate_dify_url(dify_config.api_url)
            response = guarded_post(
                f'{api_url}/chat-messages',
                allow_private=bool((getattr(settings, 'DIFY_ALLOWED_HOSTS', '') or '').strip()),
                headers=headers,
                json=payload,
                timeout=30,
                allow_redirects=False,
            )
            
            if response.status_code == 200:
                try:
                    data = response.json()
                except ValueError:
                    data = None
                if (not isinstance(data, dict) or not isinstance(data.get('answer'), str)
                        or not data['answer'].strip() or data.get('event') == 'error'):
                    return fail_delivery('Dify API 返回无效回复', status.HTTP_502_BAD_GATEWAY)
                for field in ('conversation_id', 'message_id'):
                    value = data.get(field)
                    if value is not None and (
                        not isinstance(value, str) or len(value) > ChatMessage._meta.get_field(field).max_length
                    ):
                        return fail_delivery('Dify API 返回无效回复', status.HTTP_502_BAD_GATEWAY)

                if session.conversation_id and data.get('conversation_id') not in (None, '', session.conversation_id):
                    return fail_delivery('Dify API 返回了不匹配的会话', status.HTTP_502_BAD_GATEWAY)
                try:
                    assistant_message, conversation_id = finalize_delivery(delivery, data)
                except DeliverySuperseded:
                    return fail_delivery('本次发送已过期，请刷新会话后重试', status.HTTP_409_CONFLICT)
                
                return Response({
                    'user_message': ChatMessageSerializer(user_message).data,
                    'assistant_message': ChatMessageSerializer(assistant_message).data,
                    'conversation_id': conversation_id
                })
            else:
                return fail_delivery(
                    f'Dify API错误: {response.status_code}',
                    status.HTTP_502_BAD_GATEWAY,
                )
                
        except ValueError:
            return fail_delivery('Dify API 地址不可用', status.HTTP_400_BAD_REQUEST)
        except requests.exceptions.Timeout:
            return fail_delivery('API请求超时', status.HTTP_408_REQUEST_TIMEOUT)
        except requests.exceptions.RequestException:
            return fail_delivery('API请求失败', status.HTTP_502_BAD_GATEWAY)
        finally:
            release_delivery(delivery)


def assistant_view(request):
    """智能助手页面视图 - 用于iframe内嵌"""
    return render(request, 'assistant/assistant.html')
