"""VAULT_OAUTH_ACCESS_TOKEN_TTL_SECONDS on the server as it ships.

The server is ``python -m obsidian_vault_mcp_ext`` in its own process, the client signs in
the way a connector does (register, login, PKCE), and the token is used for a tool call.
Time passes by moving the stored timestamps back, so the running server's own expiry check
decides. The runs without the setting show the 24 hours the setting is there to replace.
"""

import base64
import hashlib
import json
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import pytest

pytest.importorskip("obsidian_vault_mcp.oauth_state")

from obsidian_vault_mcp import oauth_state
from obsidian_vault_mcp_ext.token_lifetime import apply_access_token_ttl
from test_end_to_end_http import child_env, live_package

NAME = "VAULT_OAUTH_ACCESS_TOKEN_TTL_SECONDS"
DAY = 24 * 60 * 60
YEAR = 365 * DAY
REDIRECT = "https://app.example/cb"
VERIFIER = "verifier-abc123_this-is-long-enough-for-pkce-xyz"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _post(url, *, form=None, body=None, token=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if form is None:
        headers["Content-Type"] = "application/json"
    data = urllib.parse.urlencode(form).encode() if form is not None else json.dumps(body).encode()
    try:
        with _opener.open(urllib.request.Request(url, data=data, headers=headers), timeout=15) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


class Connector:
    def __init__(self, base):
        self.base = base
        _, _, raw = _post(f"{base}/oauth/register", body={"redirect_uris": [REDIRECT]})
        self.client_id = json.loads(raw)["client_id"]

    def sign_in(self):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
        status, headers, raw = _post(f"{self.base}/oauth/authorize", form={
            "response_type": "code", "client_id": self.client_id, "redirect_uri": REDIRECT,
            "code_challenge": challenge, "code_challenge_method": "S256",
            "username": "tester", "password": "test-password",
        })
        assert "location" in headers, (status, raw[:300])
        code = urllib.parse.parse_qs(urllib.parse.urlparse(headers["location"]).query)["code"][0]
        return self._token(grant_type="authorization_code", code=code, redirect_uri=REDIRECT, code_verifier=VERIFIER)

    def refresh(self, pair):
        return self._token(grant_type="refresh_token", refresh_token=pair["refresh_token"])

    def _token(self, **form):
        status, _, raw = _post(f"{self.base}/oauth/token", form={"client_id": self.client_id, **form})
        assert status == 200, raw
        return json.loads(raw)

    def read_status(self, pair):
        status, _, raw = _post(f"{self.base}/", token=pair["access_token"], body={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "vault_read", "arguments": {"path": "note.md"}}})
        assert status != 200 or b"hello" in raw, raw
        return status


@pytest.fixture
def running(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "note.md").write_text("hello\n", encoding="utf-8")
    store = tmp_path / "oauth" / "clients.json"

    def start(ttl):
        env = {"VAULT_OAUTH_USERNAME": "tester", "VAULT_OAUTH_PASSWORD": "test-password",
               "OAUTH_CLIENTS_PATH": str(store)}
        if ttl is not None:
            env[NAME] = ttl
        return live_package(tmp_path, vault, env)

    def days_pass(days):
        (database,) = store.parent.glob("*.sqlite3")
        connection = sqlite3.connect(database, timeout=15)
        with connection:
            moved = connection.execute(
                "UPDATE access_tokens SET issued_at = issued_at - ?, expires_at = expires_at - ?",
                (days * DAY, days * DAY)).rowcount
        connection.close()
        assert moved > 0

    return start, days_pass


@pytest.mark.parametrize("ttl", [None, ""])
def test_without_the_setting_a_token_ends_after_a_day(running, ttl):
    start, days_pass = running
    with start(ttl) as (base, _log):
        connector = Connector(base)
        pair = connector.sign_in()
        assert pair["expires_in"] == DAY
        assert connector.read_status(pair) == 200
        days_pass(2)
        assert connector.read_status(pair) == 401


def test_with_a_year_the_same_token_still_works(running):
    start, days_pass = running
    with start(str(YEAR)) as (base, _log):
        connector = Connector(base)
        pair = connector.sign_in()
        assert pair["expires_in"] == YEAR
        assert connector.refresh(pair)["expires_in"] == YEAR
        days_pass(2)
        assert connector.read_status(pair) == 200
        days_pass(362)
        assert connector.read_status(pair) == 200
        days_pass(2)
        assert connector.read_status(pair) == 401


@pytest.mark.parametrize("raw", ["0", "-5", "five", "1.5", "1e6", "3_600", "365", "3599", str(YEAR + 1), pytest.param("9" * 5000, id="5000-digits"), "\u0663\u0666\u0660\u0660"])
def test_a_value_it_cannot_honour_stops_the_start(monkeypatch, raw):
    monkeypatch.setenv(NAME, raw)
    monkeypatch.setattr(oauth_state, "ACCESS_TOKEN_TTL_SECONDS", DAY)
    with pytest.raises(SystemExit, match=NAME):
        apply_access_token_ttl()
    assert oauth_state.ACCESS_TOKEN_TTL_SECONDS == DAY


def test_the_server_process_refuses_a_bad_value(tmp_path):
    env = child_env(tmp_path, {"VAULT_PATH": str(tmp_path), "VAULT_MCP_TOKEN": "t", NAME: "365"})
    run = subprocess.run([sys.executable, "-m", "obsidian_vault_mcp_ext"], env=env,
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 1 and NAME in run.stderr, (run.returncode, run.stderr[-500:])


@pytest.mark.parametrize("raw", ["3600", f" {YEAR} "])
def test_the_bounds_are_accepted(monkeypatch, raw):
    monkeypatch.setenv(NAME, raw)
    monkeypatch.setattr(oauth_state, "ACCESS_TOKEN_TTL_SECONDS", DAY)
    apply_access_token_ttl()
    assert oauth_state.ACCESS_TOKEN_TTL_SECONDS == int(raw)


def test_a_host_without_the_constant_is_refused_only_when_the_setting_is_used(monkeypatch):
    monkeypatch.delattr(oauth_state, "ACCESS_TOKEN_TTL_SECONDS")
    monkeypatch.delenv(NAME, raising=False)
    apply_access_token_ttl()
    monkeypatch.setenv(NAME, str(YEAR))
    with pytest.raises(SystemExit, match="no ACCESS_TOKEN_TTL_SECONDS"):
        apply_access_token_ttl()
