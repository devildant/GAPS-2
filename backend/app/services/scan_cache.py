"""Preferences shared by provider metadata caches, independent of stored scan results."""

DEFAULT_DAYS = 7


def valid_days(value):
    # Keep the JSON value exactly representable in JavaScript.
    return type(value) is int and 0 <= value <= 2**53 - 1


def duration(preferences):
    days = preferences.get('scanCacheDays')
    return (days if valid_days(days) else DEFAULT_DAYS) * 86400
