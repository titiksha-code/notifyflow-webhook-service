"""Event-type pattern matching for webhook subscriptions.

Supports:
- Exact matches: ``order.created``
- Wildcard all: ``*``
- Prefix wildcards: ``order.*`` matches ``order.created``, ``order.shipped.express``
- Fnmatch-style patterns: ``payment.*.failed``
"""

from fnmatch import fnmatchcase


def matches_pattern(event_type: str, pattern: str) -> bool:
    event_type = event_type.strip().lower()
    pattern = pattern.strip().lower()

    if not event_type or not pattern:
        return False
    if pattern == "*":
        return True
    if pattern.endswith(".*"):
        prefix = pattern[:-2]
        return event_type == prefix or event_type.startswith(f"{prefix}.")
    if "*" in pattern or "?" in pattern:
        return fnmatchcase(event_type, pattern)
    return event_type == pattern


def subscription_matches_event(event_type: str, patterns: list[str]) -> bool:
    return any(matches_pattern(event_type, p) for p in patterns)
