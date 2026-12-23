from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests
from django.test import override_settings
from rest_framework.test import APIClient

from apps.assistant.models import AssistantSession, ChatMessage, DifyConfig
from apps.users.models import User


class _DifyResponse:
    status_code = 200

    @staticmethod
    def json():
        return {
            'answer': 'reply',
            'conversation_id': 'conversation-1',
            'message_id': 'message-1',
        }


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _send(user, session, message='prompt'):
    return _client(user).post(
        '/api/assistant/chat/send_message/',
        {'session_id': session.session_id, 'message': message},
        format='json',
    )


@pytest.mark.django_db
@override_settings(DIFY_ALLOWED_HOSTS='dify.example.test')
def test_non_200_dify_response_persists_a_retryable_failed_prompt():
    status_code = 503
    expected_error = f'Dify API错误: {status_code}'
    user = User.objects.create_user(username='assistant-failed-non-200')
    session = AssistantSession.objects.create(user=user, session_id='failed-non-200')
    DifyConfig.objects.create(api_url='https://dify.example.test/v1', api_key='test-key')
    upstream = SimpleNamespace(status_code=status_code)

    with patch('apps.assistant.views.guarded_post', return_value=upstream):
        response = _send(user, session)

    assert response.status_code == 502
    assert response.data['error'] == expected_error
    assert response.data['user_message']['delivery_status'] == 'failed'
    assert response.data['user_message']['delivery_error'] == expected_error
    history = _client(user).get(f'/api/assistant/sessions/{session.pk}/messages/')
    assert history.status_code == 200
    assert history.data[0]['content'] == 'prompt'
    assert history.data[0]['delivery_status'] == 'failed'
    assert history.data[0]['delivery_error'] == expected_error
    assert ChatMessage.objects.filter(session=session, role='assistant').count() == 0


@pytest.mark.django_db
@override_settings(DIFY_ALLOWED_HOSTS='dify.example.test')
@pytest.mark.parametrize('body', [
    None, [], {'conversation_id': 'invalid-session'}, {'answer': '   '}, {'answer': 123},
    {'event': 'error', 'answer': 'not a reply'}, {'answer': 'reply', 'message_id': ['bad']},
    {'answer': 'reply', 'conversation_id': 'x' * 201},
])
def test_invalid_success_payload_keeps_failed_prompt_and_allows_retry(body):
    user = User.objects.create_user(username='invalid-assistant-response')
    session = AssistantSession.objects.create(user=user, session_id='malformed-response')
    DifyConfig.objects.create(api_url='https://dify.example.test/v1', api_key='test-key')

    def decode():
        if body is None:
            raise ValueError('invalid JSON')
        return body

    upstream = SimpleNamespace(status_code=200, json=decode)
    with patch('apps.assistant.views.guarded_post', side_effect=[upstream, _DifyResponse()]):
        failed = _send(user, session)
        assert failed.status_code == 502
        assert failed.data['user_message']['delivery_status'] == 'failed'
        session.refresh_from_db()
        assert not session.conversation_id
        assert not session.chat_messages.filter(role='assistant').exists()
        assert _send(user, session, 'retry').status_code == 200
    assert list(session.chat_messages.order_by('pk').values_list('role', 'delivery_status')) == [
        ('user', 'failed'), ('user', 'sent'), ('assistant', 'sent'),
    ]


@pytest.mark.django_db
@override_settings(DIFY_ALLOWED_HOSTS='dify.example.test')
def test_dify_timeout_persists_failed_status_and_success_marks_delivery_sent():
    user = User.objects.create_user(username='assistant-timeout-state')
    session = AssistantSession.objects.create(user=user, session_id='timeout-state')
    DifyConfig.objects.create(api_url='https://dify.example.test/v1', api_key='test-key')

    with patch('apps.assistant.views.guarded_post', side_effect=requests.exceptions.Timeout):
        failed = _send(user, session, 'will time out')

    assert failed.status_code == 408
    assert failed.data['user_message']['delivery_status'] == 'failed'
    assert failed.data['user_message']['delivery_error'] == 'API请求超时'

    with patch('apps.assistant.views.guarded_post', return_value=_DifyResponse()):
        sent = _send(user, session, 'retry prompt')

    assert sent.status_code == 200
    assert sent.data['user_message']['delivery_status'] == 'sent'
    assert sent.data['user_message']['delivery_error'] == ''
    assert sent.data['assistant_message']['delivery_status'] == 'sent'
    assert list(ChatMessage.objects.filter(session=session, role='user').values_list('delivery_status', flat=True)) == [
        'failed', 'sent',
    ]


@pytest.mark.django_db
def test_session_create_returns_stable_id_for_followup_selection():
    user = User.objects.create_user(username='assistant-session-id')
    response = _client(user).post(
        '/api/assistant/sessions/',
        {'session_id': 'new-session-id', 'title': 'New session'},
        format='json',
    )
    assert response.status_code == 201
    assert response.data['id'] == AssistantSession.objects.get(session_id='new-session-id').pk
