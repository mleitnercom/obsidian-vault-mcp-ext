"""Frontmatter conditions, matched the way the fork matched them.

Kept apart from the tool so the rules can be read and tested on plain dicts. A value that
cannot be compared (a word against a date, a list against a number) does not match; it never
raises, because one odd note must not fail the search across all others.
"""

from datetime import date, datetime
from typing import Any


def matches(frontmatter: dict[str, Any], field: str, match_type: str, value: Any) -> bool:
    """Whether one condition holds. A note without the field never matches."""
    if field not in frontmatter:
        return False
    actual = frontmatter[field]
    if match_type == "exists":
        return True
    if match_type == "exact":
        return _plain(actual) == _plain(value)
    if match_type == "contains":
        return str(value).lower() in str(actual).lower()
    if match_type in ("lt", "lte", "gt", "gte"):
        return _compare(actual, value, match_type)
    if match_type == "in":
        return isinstance(value, list) and _plain(actual) in [_plain(item) for item in value]
    if not isinstance(actual, list):
        return False
    present = [_plain(item) for item in actual]
    if match_type == "list_contains":
        return _plain(value) in present
    if not isinstance(value, list):
        return False
    wanted = [_plain(item) for item in value]
    if match_type == "list_any":
        return any(item in present for item in wanted)
    if match_type == "list_all":
        return all(item in present for item in wanted)
    return False


def _plain(value: Any) -> Any:
    """YAML turns an unquoted date into a date object; a caller sends the ISO string."""
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _comparable(value: Any) -> date | float | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _compare(actual: Any, wanted: Any, operator: str) -> bool:
    left, right = _comparable(actual), _comparable(wanted)
    if left is None or right is None or type(left) is not type(right):
        return False
    if operator == "lt":
        return left < right
    if operator == "lte":
        return left <= right
    if operator == "gt":
        return left > right
    return left >= right
