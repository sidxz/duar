import os

import structlog
from authlib.common.urls import add_params_to_qs
from authlib.integrations.starlette_client import OAuth

from src.config import settings

logger = structlog.get_logger()
oauth = OAuth()

# RFC 7523 client assertion type Entra accepts for a federated identity credential.
_CLIENT_ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"


def _read_federated_token() -> str:
    """Read the Azure Workload Identity token. Never cached: the file is rotated
    in place, so every token request presents the current assertion. Errors name
    the file, never its contents."""
    path = settings.azure_federated_token_file
    try:
        with open(path, encoding="utf-8") as f:
            token = f.read().strip()
    except OSError as exc:
        raise RuntimeError(
            f"Entra workload identity: cannot read AZURE_FEDERATED_TOKEN_FILE {path!r} "
            f"({exc.strerror})"
        ) from None
    if not token:
        raise RuntimeError(
            f"Entra workload identity: AZURE_FEDERATED_TOKEN_FILE {path!r} is empty"
        )
    return token


def _entra_workload_identity_auth(client_auth, method, uri, headers, body):
    """Authlib token-endpoint auth method: ``client_secret_post`` with the secret
    replaced by the federated token as an RFC 7523 ``client_assertion``. Applies to
    every token-endpoint request (code exchange and refresh)."""
    body = add_params_to_qs(
        body or "",
        [
            ("client_id", client_auth.client_id),
            ("client_assertion_type", _CLIENT_ASSERTION_TYPE),
            ("client_assertion", _read_federated_token()),
        ],
    )
    if "Content-Length" in headers:
        headers["Content-Length"] = str(len(body))
    return uri, headers, body


def entra_token_endpoint_auth():
    """Return the Entra token-endpoint auth method selected by
    ENTRA_CLIENT_AUTH_METHOD (None = authlib's default client-secret auth).

    Called at startup by the listener that serves sign-in: raises RuntimeError for an
    incomplete or ambiguous workload identity configuration. "client_secret" keeps
    the existing behaviour, including an empty secret for deployments that only
    validate Entra ID tokens."""
    if settings.entra_client_auth_method != "workload_identity":
        if (
            settings.entra_client_id
            and not settings.entra_client_secret
            and settings.azure_federated_token_file
        ):
            # Likely a workload identity deployment that did not select it: sign-in
            # would fail at Entra's token endpoint without a client secret.
            logger.warning(
                "app.config.entra_auth",
                category="app",
                reason="workload_identity_token_present_but_not_selected",
            )
        return None
    problem = None
    if not (settings.entra_client_id and settings.entra_tenant_id):
        problem = "ENTRA_CLIENT_ID and ENTRA_TENANT_ID must be set"
    elif settings.entra_client_secret:
        problem = (
            "ENTRA_CLIENT_SECRET must be unset, not combined with workload identity"
        )
    elif not settings.azure_federated_token_file:
        problem = (
            "AZURE_FEDERATED_TOKEN_FILE is not set; enable Azure Workload Identity for "
            "this workload (pod label azure.workload.identity/use=true and a service "
            "account annotated with azure.workload.identity/client-id)"
        )
    elif not os.path.isfile(settings.azure_federated_token_file):
        problem = (
            f"AZURE_FEDERATED_TOKEN_FILE {settings.azure_federated_token_file!r} "
            "does not exist"
        )
    if problem:
        raise RuntimeError(f"ENTRA_CLIENT_AUTH_METHOD=workload_identity: {problem}")
    return _entra_workload_identity_auth


# Google (OAuth2 + OpenID Connect)
if settings.google_client_id:
    oauth.register(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
        code_challenge_method="S256",
    )

# GitHub (OAuth2 — not full OIDC, uses userinfo endpoint)
# Note: GitHub does not support PKCE as of 2025
if settings.github_client_id:
    oauth.register(
        name="github",
        client_id=settings.github_client_id,
        client_secret=settings.github_client_secret,
        access_token_url="https://github.com/login/oauth/access_token",  # noqa: S106 — a URL, not a secret
        authorize_url="https://github.com/login/oauth/authorize",
        api_base_url="https://api.github.com/",
        client_kwargs={"scope": "user:email"},
    )

# Microsoft EntraID (OAuth2 + OIDC)
if settings.entra_client_id and settings.entra_tenant_id:
    oauth.register(
        name="entra_id",
        client_id=settings.entra_client_id,
        client_secret=settings.entra_client_secret,
        server_metadata_url=(
            f"https://login.microsoftonline.com/{settings.entra_tenant_id}"
            "/v2.0/.well-known/openid-configuration"
        ),
        client_kwargs={
            "scope": "openid email profile",
            # Selected here without checks, so every listener can import this module;
            # the listener that serves sign-in validates it at startup (main.lifespan).
            **(
                {"token_endpoint_auth_method": _entra_workload_identity_auth}
                if settings.entra_client_auth_method == "workload_identity"
                else {}
            ),
        },
        code_challenge_method="S256",
    )

# Dex (self-hosted OIDC) — config-gated; inert unless DEX_CLIENT_ID +
# DEX_SERVER_METADATA_URL are set. Used by the Layer-2 isolation prover for faithful
# token issuance against an ephemeral target. Mirrors the OIDC providers above.
if settings.dex_client_id and settings.dex_server_metadata_url:
    oauth.register(
        name="dex",
        client_id=settings.dex_client_id,
        client_secret=settings.dex_client_secret,
        server_metadata_url=settings.dex_server_metadata_url,
        client_kwargs={"scope": "openid email profile"},
        code_challenge_method="S256",
    )


def get_configured_providers() -> list[str]:
    providers = []
    if settings.google_client_id:
        providers.append("google")
    if settings.github_client_id:
        providers.append("github")
    if settings.entra_client_id and settings.entra_tenant_id:
        providers.append("entra_id")
    if settings.dex_client_id and settings.dex_server_metadata_url:
        providers.append("dex")
    return providers
