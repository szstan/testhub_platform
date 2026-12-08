from unittest.mock import patch

import pytest

from apps.mcp.confirm import notify_pending_approval
from apps.mcp.models import McpPendingConfirm
from apps.monitor.models import NotificationChannel
from apps.users.models import User

pytestmark = pytest.mark.django_db


def test_mcp_approval_notices_only_use_active_privileged_channel_owners():
    initiator = User.objects.create_user(username='notice-initiator')
    outsider = User.objects.create_user(username='notice-outsider')
    approver = User.objects.create_user(username='notice-approver', is_staff=True)
    superuser = User.objects.create_user(username='notice-superuser', is_superuser=True)
    inactive = User.objects.create_user(username='notice-inactive', is_staff=True, is_active=False)
    channels = {}
    for label, actor, enabled in [
        ('initiator', initiator, True), ('outsider', outsider, True),
        ('approver', approver, True), ('superuser', superuser, True),
        ('disabled', approver, False), ('inactive', inactive, True),
    ]:
        channels[label] = NotificationChannel.objects.create(name=label, type='EMAIL', config={}, created_by=actor, enabled=enabled)
    pending = McpPendingConfirm.objects.create(user=initiator, tool_name='fixture', arguments={}, preview='Private synthetic project preview', expires_at=McpPendingConfirm.default_expires_at())
    with patch('apps.monitor.utils.notifiers.send_via_channel', return_value=(True, 'captured')) as send:
        notify_pending_approval(pending)
    assert {call.args[0].pk for call in send.call_args_list} == {channels['approver'].pk, channels['superuser'].pk}
    assert all('Private synthetic project preview' in call.args[1] for call in send.call_args_list)


def test_nonprivileged_channels_are_not_used_when_no_approval_channel_exists():
    user = User.objects.create_user(username='notice-no-approver')
    NotificationChannel.objects.create(name='Personal channel', type='EMAIL', config={}, created_by=user, enabled=True)
    pending = McpPendingConfirm.objects.create(user=user, tool_name='fixture', arguments={}, preview='Do not broadcast', expires_at=McpPendingConfirm.default_expires_at())
    with patch('apps.monitor.utils.notifiers.send_via_channel', return_value=(True, 'captured')) as send:
        notify_pending_approval(pending)
    send.assert_not_called()
    pending.refresh_from_db()
    assert pending.status == 'pending'
