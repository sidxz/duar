"""Entra ID token-endpoint authentication: client secret or Azure Workload Identity.

``ENTRA_CLIENT_AUTH_METHOD=workload_identity`` replaces the client secret with the
federated token at ``AZURE_FEDERATED_TOKEN_FILE`` (an RFC 7523 ``client_assertion``).
Tests toggle the ``settings`` singleton, matching the project's settings-override
convention.
"""

import importlib
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import parse_qs

import pytest
from authlib.integrations.httpx_client import AsyncOAuth2Client
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI
from pydantic import ValidationError
from structlog.testing import capture_logs

from src import main
from src.auth.providers import (
    _CLIENT_ASSERTION_TYPE,
    _entra_workload_identity_auth,
    entra_token_endpoint_auth,
)
from src.config import Settings, settings
from src.services import token_service

TOKEN_URL = "https://login.microsoftonline.com/tenant-id/oauth2/v2.0/token"

# The HTTP library authlib's client is built on (httpx2 from authlib 1.9, httpx before).
httpx = importlib.import_module(
    next(
        c for c in AsyncOAuth2Client.__mro__ if c.__name__ == "AsyncClient"
    ).__module__.split(".")[0]
)


@pytest.fixture
def token_file(tmp_path):
    path = tmp_path / "azure-identity-token"
    path.write_text("federated-jwt-1\n", encoding="utf-8")
    return path


@pytest.fixture
def workload_identity(monkeypatch, token_file):
    monkeypatch.setattr(settings, "entra_client_id", "entra-client-id")
    monkeypatch.setattr(settings, "entra_tenant_id", "tenant-id")
    monkeypatch.setattr(settings, "entra_client_secret", "")
    monkeypatch.setattr(settings, "entra_client_auth_method", "workload_identity")
    monkeypatch.setattr(settings, "azure_federated_token_file", str(token_file))
    return token_file


def test_client_secret_is_the_default_method():
    assert Settings().entra_client_auth_method == "client_secret"


def test_method_is_normalised_and_validated():
    assert (
        Settings(
            entra_client_auth_method=" Workload_Identity "
        ).entra_client_auth_method
        == "workload_identity"
    )
    with pytest.raises(ValidationError, match="ENTRA_CLIENT_AUTH_METHOD"):
        Settings(entra_client_auth_method="managed_identity")


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_method_is_the_default(blank):
    # A manifest that passes the variable through unset renders it as an empty string.
    assert (
        Settings(entra_client_auth_method=blank).entra_client_auth_method
        == "client_secret"
    )


def test_client_secret_mode_keeps_authlib_default(monkeypatch, token_file):
    # A federated token being present must not switch the method implicitly; it is
    # reported, because sign-in would fail without a client secret.
    monkeypatch.setattr(settings, "entra_client_auth_method", "client_secret")
    monkeypatch.setattr(settings, "entra_client_id", "entra-client-id")
    monkeypatch.setattr(settings, "azure_federated_token_file", str(token_file))
    monkeypatch.setattr(settings, "entra_client_secret", "")
    with capture_logs() as logs:
        assert entra_token_endpoint_auth() is None
    assert [e["reason"] for e in logs] == [
        "workload_identity_token_present_but_not_selected"
    ]

    monkeypatch.setattr(settings, "entra_client_secret", "s3cr3t-value")
    with capture_logs() as logs:
        assert entra_token_endpoint_auth() is None
    assert logs == []


def test_workload_identity_mode_selects_client_assertion(workload_identity):
    assert entra_token_endpoint_auth() is _entra_workload_identity_auth


@pytest.mark.parametrize(
    ("attr", "value", "reason"),
    [
        ("entra_client_id", "", "ENTRA_CLIENT_ID and ENTRA_TENANT_ID must be set"),
        ("entra_tenant_id", "", "ENTRA_CLIENT_ID and ENTRA_TENANT_ID must be set"),
        ("entra_client_secret", "s3cr3t-value", "ENTRA_CLIENT_SECRET must be unset"),
        ("azure_federated_token_file", "", "AZURE_FEDERATED_TOKEN_FILE is not set"),
        ("azure_federated_token_file", "/no/such/token", "does not exist"),
    ],
)
def test_incomplete_or_ambiguous_workload_identity_fails_at_startup(
    workload_identity, monkeypatch, attr, value, reason
):
    monkeypatch.setattr(settings, attr, value)
    with pytest.raises(RuntimeError, match=reason) as exc:
        entra_token_endpoint_auth()
    assert "s3cr3t-value" not in str(exc.value)


def test_registered_entra_client_uses_workload_identity(workload_identity):
    oauth = OAuth()
    oauth.register(
        name="entra_id",
        client_id=settings.entra_client_id,
        client_secret=settings.entra_client_secret,
        access_token_url=TOKEN_URL,
        client_kwargs={"token_endpoint_auth_method": entra_token_endpoint_auth()},
    )
    client = oauth.entra_id._get_oauth_client()
    assert client.token_endpoint_auth_method is _entra_workload_identity_auth


@pytest.mark.asyncio
async def test_code_exchange_and_refresh_send_the_current_assertion(workload_identity):
    requests = []

    def token_endpoint(request):
        requests.append(request)
        return httpx.Response(
            200, json={"access_token": "at", "token_type": "Bearer", "expires_in": 3600}
        )

    async with AsyncOAuth2Client(
        client_id="entra-client-id",
        client_secret="",
        token_endpoint_auth_method=_entra_workload_identity_auth,
        transport=httpx.MockTransport(token_endpoint),
    ) as client:
        await client.fetch_token(
            TOKEN_URL, grant_type="authorization_code", code="auth-code"
        )
        # The token file is rotated in place; the next request must use the new token.
        workload_identity.write_text("federated-jwt-2\n", encoding="utf-8")
        await client.refresh_token(TOKEN_URL, refresh_token="refresh-token")

    assert [r.url for r in requests] == [TOKEN_URL, TOKEN_URL]
    bodies = [parse_qs(r.content.decode()) for r in requests]
    assert [b["client_assertion"] for b in bodies] == [
        ["federated-jwt-1"],
        ["federated-jwt-2"],
    ]
    for request, body in zip(requests, bodies, strict=True):
        assert body["client_id"] == ["entra-client-id"]
        assert body["client_assertion_type"] == [_CLIENT_ASSERTION_TYPE]
        assert "client_secret" not in body
        assert "authorization" not in request.headers
        assert request.headers["content-length"] == str(len(request.content))
    assert bodies[0]["grant_type"] == ["authorization_code"]
    assert bodies[1]["grant_type"] == ["refresh_token"]


@pytest.mark.parametrize("content", [None, "  \n"])
def test_unreadable_or_empty_token_fails_without_leaking(workload_identity, content):
    if content is None:
        workload_identity.unlink()
        reason = "cannot read AZURE_FEDERATED_TOKEN_FILE"
    else:
        workload_identity.write_text(content, encoding="utf-8")
        reason = "is empty"
    with pytest.raises(RuntimeError, match=reason) as exc:
        _entra_workload_identity_auth(
            type("ClientAuth", (), {"client_id": "entra-client-id"})(),
            "POST",
            TOKEN_URL,
            {},
            "",
        )
    assert "federated-jwt" not in str(exc.value)
    assert exc.value.__cause__ is None


def _import_app(then="", **env):
    """Import the app in a fresh interpreter: providers are registered at import."""
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", f"import src.main\n{then}"],
        cwd=Path(__file__).resolve().parents[1],
        env={
            **os.environ,
            "ENTRA_CLIENT_ID": "entra-client-id",
            "ENTRA_TENANT_ID": "tenant-id",
            "ENTRA_CLIENT_SECRET": "",
            **env,
        },
        capture_output=True,
        text=True,
    )


def test_import_selects_workload_identity_without_the_federated_token():
    # A split deployment shares its settings between listeners, but only the one
    # that serves sign-in is given the token.
    result = _import_app(
        "from src.auth.providers import _entra_workload_identity_auth, oauth\n"
        "kwargs = oauth.create_client('entra_id').client_kwargs\n"
        "assert kwargs['token_endpoint_auth_method'] is _entra_workload_identity_auth",
        TIER="internal",
        ENTRA_CLIENT_AUTH_METHOD="workload_identity",
        AZURE_FEDERATED_TOKEN_FILE="",
    )
    assert result.returncode == 0, result.stderr


def test_import_logs_nothing_before_logging_is_configured(token_file):
    result = _import_app(
        ENTRA_CLIENT_AUTH_METHOD="client_secret",
        AZURE_FEDERATED_TOKEN_FILE=str(token_file),
    )
    assert result.returncode == 0, result.stderr
    assert "app.config.entra_auth" not in result.stdout + result.stderr


@pytest.mark.asyncio
async def test_sign_in_listener_refuses_incomplete_workload_identity(
    workload_identity, monkeypatch
):
    monkeypatch.setattr(settings, "azure_federated_token_file", "")
    monkeypatch.setattr(main, "configure_logging", lambda: None)  # process-wide
    # Refused before anything else: a misconfigured release must not migrate first.
    monkeypatch.setattr(
        main,
        "_run_migrations",
        AsyncMock(side_effect=AssertionError("startup reached the migrations")),
    )
    app = FastAPI()
    app.state.tier = "public"
    with pytest.raises(RuntimeError, match="AZURE_FEDERATED_TOKEN_FILE is not set"):
        async with main.lifespan(app):
            pass


@pytest.mark.asyncio
async def test_internal_listener_starts_without_the_federated_token(
    workload_identity, monkeypatch
):
    monkeypatch.setattr(settings, "azure_federated_token_file", "")
    monkeypatch.setattr(settings, "debug", True)  # production checks are not at issue
    monkeypatch.setattr(main, "configure_logging", lambda: None)  # process-wide
    monkeypatch.setattr(token_service, "get_redis", AsyncMock())
    app = FastAPI()
    app.state.tier = "internal"  # serves no sign-in, so it never presents the token
    async with main.lifespan(app):
        pass
