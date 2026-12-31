"""Limits for vault_search_frontmatter, under the names the fork read them from.

VAULT_MAX_FRONTMATTER_SEARCH_RESULTS    largest max_results a call may ask for (500)
VAULT_MAX_FRONTMATTER_RESPONSE_BYTES    a page ends early beyond this size (200000)
"""

import os


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


MAX_FRONTMATTER_SEARCH_RESULTS = _env_int("VAULT_MAX_FRONTMATTER_SEARCH_RESULTS", 500)
MAX_FRONTMATTER_RESPONSE_BYTES = _env_int("VAULT_MAX_FRONTMATTER_RESPONSE_BYTES", 200_000)
