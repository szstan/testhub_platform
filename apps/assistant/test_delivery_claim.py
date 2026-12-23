"""Session admission must happen before a blocking upstream request."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.assistant.models import AssistantSession, ChatMessage, DifyConfig
from apps.assistant.serializers import AssistantSessionSerializer


@pytest.fixture
def context(db, django_user_model, settings):
    cache.clear()
    settings.DIFY_ALLOWED_HOSTS = 'dify.invalid'
    user = django_user_model.objects.create_user(username='delivery-claim-user')
    session = AssistantSession.objects.create(user=user, session_id='one-session')
    DifyConfig.objects.create(api_url='https://dify.invalid/v1', api_key='synthetic-only')
    client = APIClient()
    client.force_authenticate(user)
    def send(message='prompt'):
        return client.post('/api/assistant/chat/send_message/',
                           {'session_id': session.session_id, 'message': message}, format='json')
    return session, send


class Reply:
    status_code = 200
    def __init__(self, name):
        self.name = name
    def json(self):
        return {'answer': 'reply', 'conversation_id': self.name, 'message_id': 'message'}


def test_overlapping_first_message_is_rejected_and_next_message_reuses_conversation(context):
    session, send = context
    payloads = []
    def remote(*args, **kwargs):
        payloads.append(kwargs['json'])
        if len(payloads) == 1:
            assert send('overlap').status_code == 409
            assert ChatMessage.objects.filter(session=session).count() == 1
        return Reply('conversation-one')
    with patch('apps.assistant.views.guarded_post', side_effect=remote):
        assert send('first').status_code == 200
        assert send('next').status_code == 200
    assert len(payloads) == 2 and 'conversation_id' not in payloads[0]
    assert payloads[1]['conversation_id'] == 'conversation-one'
    session.refresh_from_db()
    assert session.conversation_id == 'conversation-one' and session.send_claim_id == ''
    assert session.send_claim_expires_at is None
    assert list(session.chat_messages.values_list('delivery_status', flat=True)) == ['sent'] * 4
    assert not {'send_claim_id', 'send_claim_expires_at'} & AssistantSessionSerializer(session).data.keys()


def test_expired_reply_cannot_replace_a_successor_conversation(context):
    session, send = context
    calls = []
    def remote(*args, **kwargs):
        calls.append(kwargs['json'])
        if len(calls) == 1:
            AssistantSession.objects.filter(pk=session.pk).update(
                send_claim_expires_at=timezone.now() - timedelta(seconds=1),
            )
            assert send('replacement').status_code == 200
            return Reply('obsolete')
        return Reply('current')
    with patch('apps.assistant.views.guarded_post', side_effect=remote):
        assert send('expired').status_code == 409
    session.refresh_from_db()
    assert session.conversation_id == 'current' and not session.send_claim_id
    assert list(session.chat_messages.filter(role='assistant').values_list('conversation_id', flat=True)) == ['current']
    assert list(session.chat_messages.filter(role='user').order_by('pk').values_list('delivery_status', flat=True)) == ['failed', 'sent']


def test_failure_releases_claim_for_retry(context):
    import requests
    session, send = context
    with patch('apps.assistant.views.guarded_post', side_effect=[requests.exceptions.Timeout(), Reply('recovered')]):
        assert send().status_code == 408
        session.refresh_from_db()
        assert session.send_claim_id == ''
        assert send('retry').status_code == 200


def test_deleting_session_during_delivery_does_not_recreate_history(context):
    session, send = context
    def remote(*args, **kwargs):
        AssistantSession.objects.filter(pk=session.pk).delete()
        return Reply('deleted')
    with patch('apps.assistant.views.guarded_post', side_effect=remote):
        assert send().status_code == 404
    assert not AssistantSession.objects.exists() and not ChatMessage.objects.exists()


def test_upstream_cannot_switch_an_existing_conversation(context):
    session, send = context
    AssistantSession.objects.filter(pk=session.pk).update(conversation_id='existing')
    with patch('apps.assistant.views.guarded_post', return_value=Reply('unexpected')):
        assert send().status_code == 502
    session.refresh_from_db()
    assert session.conversation_id == 'existing' and not session.send_claim_id
    assert not session.chat_messages.filter(role='assistant').exists()
