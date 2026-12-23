from contextlib import contextmanager

from django.db import connection, transaction
from django.db.models import F
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User


class UserTokenIssuanceRejected(Exception):
    def __init__(self, reason='invalid'):
        self.reason = reason
        super().__init__(reason)


@contextmanager
def locked_active_user(user_id):
    """Serialize account security changes and JWT issuance on the user row."""
    with transaction.atomic():
        if connection.vendor == 'sqlite':
            # SQLite ignores SELECT FOR UPDATE. Reserve its writer before any
            # read snapshot, otherwise unrelated analytics/token writes can
            # make blacklist rotation fail during a read-to-write upgrade.
            User.objects.filter(pk=user_id).update(last_login=F('last_login'))
        user = User.objects.select_for_update().filter(pk=user_id).first()
        if user is None:
            raise UserTokenIssuanceRejected('missing')
        if not user.is_active:
            raise UserTokenIssuanceRejected('inactive')
        yield user


def issue_user_tokens(user_id, authorize=None):
    """Recheck local authorization and sign a JWT pair under the user lock.

    Authorization callbacks must perform local checks only; network-backed
    credential validation belongs before this transaction.
    """
    with locked_active_user(user_id) as user:
        if authorize is not None and not authorize(user):
            raise UserTokenIssuanceRejected('unauthorized')
        refresh = RefreshToken.for_user(user)
        access_token = str(refresh.access_token)
        refresh_token = str(refresh)
        return user, access_token, refresh_token
