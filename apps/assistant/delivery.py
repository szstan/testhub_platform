"""Per-session, database-backed admission for blocking Dify deliveries."""
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from .models import AssistantSession, ChatMessage


class DeliverySuperseded(RuntimeError):
    pass


@dataclass
class Delivery:
    session: AssistantSession
    prompt: ChatMessage
    token: str


def acquire_delivery(session, message):
    now = timezone.now()
    token = uuid4().hex
    with transaction.atomic():
        # Conditional UPDATE is atomic on SQLite as well as MySQL. No network
        # operation runs while this transaction or the finalization lock is held.
        won = AssistantSession.objects.filter(pk=session.pk, user_id=session.user_id).filter(
            Q(send_claim_id='') | Q(send_claim_expires_at__lte=now),
        ).update(send_claim_id=token, send_claim_expires_at=now + timedelta(seconds=90))
        if not won:
            return None
        current = AssistantSession.objects.get(pk=session.pk)
        ChatMessage.objects.filter(session=current, role='user', delivery_status='pending').update(
            delivery_status='failed', delivery_error='上次发送已超时，请重试',
        )
        prompt = ChatMessage.objects.create(
            session=current, role='user', content=message,
            conversation_id=current.conversation_id, delivery_status='pending',
        )
    return Delivery(current, prompt, token)


def finalize_delivery(delivery, data):
    with transaction.atomic():
        if connection.vendor == 'sqlite':
            owned = AssistantSession.objects.filter(
                pk=delivery.session.pk, send_claim_id=delivery.token,
                send_claim_expires_at__gt=timezone.now(),
            ).update(send_claim_id=delivery.token)
            if not owned:
                raise DeliverySuperseded()
        current = AssistantSession.objects.select_for_update().filter(
            pk=delivery.session.pk, send_claim_id=delivery.token,
            send_claim_expires_at__gt=timezone.now(),
        ).first()
        if current is None:
            raise DeliverySuperseded()
        conversation = data.get('conversation_id') or current.conversation_id
        if conversation and not current.conversation_id:
            current.conversation_id = conversation
            current.save(update_fields=['conversation_id', 'updated_at'])
        reply = ChatMessage.objects.create(
            session=current, role='assistant', content=data['answer'],
            conversation_id=conversation, message_id=data.get('message_id'),
        )
        prompt = delivery.prompt
        prompt.conversation_id = conversation
        prompt.delivery_status, prompt.delivery_error = 'sent', ''
        prompt.save(update_fields=['conversation_id', 'delivery_status', 'delivery_error'])
    return reply, conversation


def release_delivery(delivery):
    # An expired sender must never release a successor's claim.
    AssistantSession.objects.filter(pk=delivery.session.pk, send_claim_id=delivery.token).update(
        send_claim_id='', send_claim_expires_at=None,
    )
