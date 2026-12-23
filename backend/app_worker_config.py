"""Private, one-shot Django configuration for the APP pytest process.

Only the worker and its parent need this data. Do not put it in the process
command, environment, pytest output or the environment of ADB/Allure helpers.
"""
import json
import os
import tempfile
from contextlib import contextmanager

import decouple
from django.core.exceptions import ImproperlyConfigured


_FIELDS = (
    'APP_ENV', 'DEBUG', 'ALLOWED_HOSTS', 'SECRET_KEY',
    'DB_NAME', 'DB_USER', 'DB_PASSWORD', 'DB_HOST', 'DB_PORT', 'DB_CONN_MAX_AGE',
    'REDIS_URL', 'APP_APPIUM_ENDPOINTS_JSON', 'APP_SCENE_SECRET_ALIASES_JSON',
    'APP_OCR_MODEL_DIR', 'APP_USE_HTTPS', 'APP_DEVICE_ALLOWED_CIDRS',
    'UI_ALLOW_PRIVATE_TARGETS', 'UI_ALLOWED_PRIVATE_CIDRS',
)
_MAX_BYTES = 8 * 1024 * 1024


@contextmanager
def worker_config_stream():
    # Resolve the same explicit settings as the server (including file-based
    # deployments) without allowing the child to auto-load unrelated providers.
    values = {}
    for name in _FIELDS:
        value = decouple.config(name, default=None)
        if value is not None:
            values[name] = value
    payload = json.dumps(values, ensure_ascii=False).encode('utf-8')
    if len(payload) > _MAX_BYTES:
        raise ImproperlyConfigured('APP runtime configuration exceeds the size limit')
    # Use anonymous memory on Linux. TemporaryFile elsewhere is private and
    # automatically removed on close. Popen duplicates the handle as stdin.
    stream = (os.fdopen(os.memfd_create('app-runtime'), 'w+b')
              if hasattr(os, 'memfd_create') else tempfile.TemporaryFile(mode='w+b'))
    with stream:
        stream.write(payload)
        stream.seek(0)
        yield stream


def read_worker_config(stream):
    raw = stream.read(_MAX_BYTES + 1)
    try:
        if not raw or len(raw) > _MAX_BYTES:
            raise ValueError
        values = json.loads(raw)
        if not isinstance(values, dict) or any(
            k not in _FIELDS or not isinstance(v, str) for k, v in values.items()
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise ImproperlyConfigured('Invalid APP worker configuration') from None
    return decouple.Config(values)
