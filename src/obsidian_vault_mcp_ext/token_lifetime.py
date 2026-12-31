"""How long the access token of an OAuth client lives.

The host fixes it at 24 hours and leaves the rest to the refresh token. claude.ai does not
reliably use refresh tokens (anthropics/claude-ai-mcp#228, #1194), so a connector then has
to be signed in again every day. This makes the lifetime a setting.

The host has no setting for it. It reads the module constant when it issues a token and
stores the expiry with it, so replacing the constant before the server starts is enough:
``expires_in`` and the check on every request both follow the stored value.
"""

import os

from obsidian_vault_mcp import oauth_state

NAME = "VAULT_OAUTH_ACCESS_TOKEN_TTL_SECONDS"
# The lower bound catches a value meant as days ("365"); the upper one is a year.
MIN_SECONDS = 60 * 60
MAX_SECONDS = 365 * 24 * 60 * 60


def apply_access_token_ttl() -> None:
    """Apply the setting; call it before ``serve()``. Unset or empty keeps the host's value.

    Anything it cannot honour stops the start: a server that silently fell back to one day
    would only be noticed when the clients drop out.
    """
    raw = os.environ.get(NAME, "").strip()
    if not raw:
        return
    if not (len(raw) <= 8 and raw.isascii() and raw.isdigit() and MIN_SECONDS <= int(raw) <= MAX_SECONDS):
        raise SystemExit(f"{NAME} must be whole seconds from {MIN_SECONDS} to {MAX_SECONDS}, got {raw[:40]!r}")
    if not hasattr(oauth_state, "ACCESS_TOKEN_TTL_SECONDS"):
        raise SystemExit(f"{NAME} is set, but this host version has no ACCESS_TOKEN_TTL_SECONDS to apply it to")
    oauth_state.ACCESS_TOKEN_TTL_SECONDS = int(raw)
