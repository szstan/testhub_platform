"""Expiry-safe auth counters for Django's native Redis cache and local caches."""
from django.core.cache.backends.redis import RedisCacheClient


_INCREMENT_WINDOW_LUA = """
local raw = redis.call('GET', KEYS[1])
local value = 0
if raw then
    value = tonumber(raw)
    if not value or value < 0 or value ~= math.floor(value) or value >= 9007199254740991 then
        return redis.error_reply('Invalid auth window counter')
    end
end
local ttl = redis.call('PTTL', KEYS[1])
if ttl == -2 then
    value = 0
end
if ttl < 0 then
    ttl = tonumber(ARGV[1])
else
    ttl = math.max(ttl, 1)
end
local next_value = value + 1
redis.call('SET', KEYS[1], string.format('%.0f', next_value), 'PX', ttl)
return next_value
"""

_RELEASE_RESERVATION_LUA = """
local raw = redis.call('GET', KEYS[1])
if not raw then
    return 0
end
local count = tonumber(raw)
if not count or count ~= math.floor(count) or math.abs(count) > 9007199254740991 then
    return redis.error_reply('Invalid auth reservation counter')
end
local ttl = redis.call('PTTL', KEYS[1])
if ttl == -2 then
    return 0
end
if ttl == -1 and count <= 0 then
    redis.call('DEL', KEYS[1])
    return 0
end
if ttl < 0 then
    ttl = tonumber(ARGV[1])
else
    ttl = math.max(ttl, 1)
end
local remaining = math.max(count - 1, 0)
redis.call('SET', KEYS[1], string.format('%.0f', remaining), 'PX', ttl)
return remaining
"""


def _redis_counter_connection(cache_backend, key):
    # ConnectionProxy forwards these attributes to its current backend, so the
    # normal django.core.cache.cache entry uses the same path as direct instances.
    cache_client = getattr(cache_backend, '_cache', None)
    if not isinstance(cache_client, RedisCacheClient):
        return None
    redis_key = cache_backend.make_and_validate_key(key)
    return cache_client.get_client(redis_key, write=True), redis_key


def increment_window_counter(cache_backend, key, window):
    connection = _redis_counter_connection(cache_backend, key)
    if connection is not None:
        client, redis_key = connection
        window_ms = max(1, int(window)) * 1000
        return int(client.eval(_INCREMENT_WINDOW_LUA, 1, redis_key, window_ms))

    if cache_backend.add(key, 1, timeout=window):
        return 1
    try:
        return cache_backend.incr(key)
    except ValueError:
        if cache_backend.add(key, 1, timeout=window):
            return 1
        return cache_backend.incr(key)


def release_window_reservation(cache_backend, key, window):
    connection = _redis_counter_connection(cache_backend, key)
    if connection is not None:
        client, redis_key = connection
        window_ms = max(1, int(window)) * 1000
        return int(client.eval(_RELEASE_RESERVATION_LUA, 1, redis_key, window_ms))

    try:
        return cache_backend.decr(key)
    except ValueError:
        return 0
