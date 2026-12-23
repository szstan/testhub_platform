from unittest.mock import Mock
import importlib

import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.assistant.models import AssistantSession


def test_session_key_is_unique_per_user_and_api_replays_keep_history(db, django_user_model):
    user = django_user_model.objects.create_user(username='session-unique')
    other = django_user_model.objects.create_user(username='session-other')
    client = APIClient()
    client.force_authenticate(user)
    first = client.post('/api/assistant/sessions/', {'session_id': 'stable', 'title': 'Original'}, format='json')
    repeat = client.post('/api/assistant/sessions/', {'session_id': 'stable', 'title': 'Replacement'}, format='json')
    assert first.status_code == repeat.status_code == 201 and first.data['id'] == repeat.data['id']
    assert AssistantSession.objects.get(pk=first.data['id']).title == 'Original'
    AssistantSession.objects.create(user=other, session_id='stable')
    with pytest.raises(IntegrityError), transaction.atomic():
        AssistantSession.objects.create(user=user, session_id='stable')
    second = AssistantSession.objects.create(user=user, session_id='second')
    response = client.patch(f'/api/assistant/sessions/{second.pk}/', {'session_id': 'stable'}, format='json')
    assert response.status_code == 400
    second.refresh_from_db()
    assert second.session_id == 'second'


def test_legacy_duplicate_migration_stops_before_history_is_modified():
    migration = importlib.import_module('apps.assistant.migrations.0005_assistantsession_unique_key')
    apps, editor = Mock(), Mock()
    rows = apps.get_model.return_value.objects.using.return_value.values.return_value.annotate.return_value.filter.return_value
    rows.exists.return_value = True
    with pytest.raises(RuntimeError, match='reconcile conversation history'):
        migration.check_legacy_duplicates(apps, editor)
    for operation in ('update', 'delete'):
        assert not getattr(rows, operation).called
