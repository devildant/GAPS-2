"""Preferences shared by provider metadata caches, independent of stored scan results."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import time

from app.models.language import normalize_language
from app.services import config_store

DEFAULT_DAYS = 7


def valid_days(value):
    # Keep the JSON value exactly representable in JavaScript.
    return type(value) is int and 0 <= value <= 2**53 - 1


def duration(preferences):
    days = preferences.get('scanCacheDays')
    return (days if valid_days(days) else DEFAULT_DAYS) * 86400


@dataclass(frozen=True)
class Policy:
    ttl: int
    language: str
    started: float
    fresh: bool = False


_current = ContextVar('scan_cache_policy', default=None)


@contextmanager
def session(fresh=False):
    """Freeze settings before inventory. Nested calls share the original policy."""
    if _current.get() is not None:
        yield _current.get()
        return
    prefs = config_store.get('preferences', {}) or {}
    policy = Policy(duration(prefs), normalize_language(prefs.get('language')), time.time(), fresh)
    token = _current.set(policy)
    try:
        yield policy
    finally:
        _current.reset(token)


def workers():
    """Pass only immutable scan settings to provider threads, never Flask requests."""
    return dict(initializer=_current.set, initargs=(_current.get(),))


def language(default):
    policy = _current.get()
    return policy.language if policy else default


def timestamp():
    policy = _current.get()
    return policy.started if policy else time.time()


def enabled():
    policy = _current.get()
    return policy is None or policy.ttl > 0


def retention(default):
    """Pruning uses the captured duration even on a forced refresh."""
    policy = _current.get()
    return policy.ttl if policy else default


def cutoff(default=DEFAULT_DAYS * 86400):
    policy = _current.get()
    if policy and (policy.fresh or not policy.ttl):
        return float('inf')
    return time.time() - (policy.ttl if policy else default)
