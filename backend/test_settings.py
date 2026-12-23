"""Test settings shared by the core and upstream feature suites."""
from copy import deepcopy
import os
from pathlib import Path

from decouple import config
from backend.settings import *  # noqa: F401,F403

SECRET_KEY = 'test-secret-key-for-unit-tests-32chars'
DEBUG = True
TESTING = True
WEBSOCKET_TICKET_REQUIRE_SHARED_CACHE = False
ROOT_URLCONF = 'backend.urls'

class DisableMigrations:
    def __contains__(self, item):
        return True

    def __getitem__(self, item):
        return None


MIGRATION_MODULES = DisableMigrations()

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': '/tmp/testhub_sync.sqlite3',
    }
}

PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.MD5PasswordHasher',
]

AUTH_PASSWORD_VALIDATORS = []

CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels.layers.InMemoryChannelLayer',
    },
}

CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

PERF_ALLOW_PRIVATE_TARGETS = True
UI_ALLOW_PRIVATE_TARGETS = config(
    'UI_ALLOW_PRIVATE_TARGETS', default=False, cast=bool,
)
UI_ALLOWED_PRIVATE_CIDRS = config('UI_ALLOWED_PRIVATE_CIDRS', default='', cast=lambda value: [
    item.strip() for item in value.split(',') if item.strip()
])
MONITOR_ALLOW_PRIVATE_TARGETS = True
MONITOR_ALLOW_PRIVATE_TARGETS = True
MCP_ENABLED = True
MCP_HUMAN_APPROVAL = False
TESTING = True

REDIS_URL = 'redis://localhost:6379/15'

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'test-cache',
    }
}

MEDIA_ROOT = Path('/tmp/testhub_sync_media')

# The PR guard stages a read-only checkout. Write test artifacts only under
# its private scratch directory; never change the production logging dict.
if os.environ.get('TESTHUB_CI_SCRATCH'):
    _scratch = Path(os.environ['TESTHUB_CI_SCRATCH'])
    if not _scratch.is_absolute() or not _scratch.is_dir():
        raise ValueError('TESTHUB_CI_SCRATCH must be an existing absolute directory')
    LOGGING = deepcopy(LOGGING)
    for _handler in LOGGING['handlers'].values():
        if 'filename' in _handler:
            _handler['filename'] = str(_scratch / 'logs' / Path(_handler['filename']).name)
    MEDIA_ROOT = _scratch / 'media'
    JUDGE_KB_DIR = MEDIA_ROOT / 'judge_kb'
    DATABASES['default']['NAME'] = str(_scratch / 'testhub.sqlite3')
