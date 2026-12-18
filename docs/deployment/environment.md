# Environment Variables

Complete reference for all variables accepted by Duar. Loaded from `service/.env` (development) or the process environment / `.env.prod` (production).

---

## Required for Production

These have insecure defaults and must be set explicitly in non-development environments.

| Variable | Default | Description |
|----------|---------|-------------|
| `SESSION_SECRET_KEY` | `dev-only-change-me-in-production` | Signs OAuth2 state cookies. Generate with `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `COOKIE_SECURE` | `false` | Set `true` to add `Secure` flag to cookies and enable HSTS. Requires HTTPS. |
| `DEBUG` | `false` | Set `false` for production. Disables `/docs` and `/redoc`, enables fail-closed startup validation. |

!!! note "Service API keys"
    Service API keys are managed via the admin panel (`/admin/service-apps`), not environment variables.

---

## Database

| Variable | Default | Required |
|----------|---------|----------|
| `DATABASE_URL` | `postgresql+asyncpg://identity:identity_dev@localhost:9001/identity?ssl=require` | Yes |

Must use `postgresql+asyncpg://` scheme. Append `?ssl=require` for encrypted connections.

---

## Redis

| Variable | Default | Required |
|----------|---------|----------|
| `REDIS_URL` | `rediss://:duar_dev@localhost:9002/0` | Yes |
| `REDIS_TLS_CA_CERT` | `""` | No |
| `REDIS_TLS_VERIFY` | `none` | No |

- `REDIS_URL` -- use `rediss://` for TLS. Include password in URL (`rediss://:password@host:port/db`).
- `REDIS_TLS_CA_CERT` -- path to CA cert for server certificate verification. Empty = encrypted but no cert verification.
- `REDIS_TLS_VERIFY` -- set `required` in production to verify the server certificate against the CA.

---

## JWT

| Variable | Default | Required |
|----------|---------|----------|
| `JWT_PRIVATE_KEY_PATH` | `keys/private.pem` | Yes |
| `JWT_PUBLIC_KEY_PATH` | `keys/public.pem` | Yes |
| `JWT_ALGORITHM` | `RS256` | No |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | No |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | No |
| `ADMIN_TOKEN_EXPIRE_MINUTES` | `60` | No |
| `AUTHZ_TOKEN_EXPIRE_MINUTES` | `5` | No |

`make setup` generates the RSA key pair. To generate manually:

```bash
openssl genrsa -out keys/private.pem 2048
openssl rsa -in keys/private.pem -pubout -out keys/public.pem
```

---

## OAuth Providers

Configure at least one provider to enable user login. Leave variables empty to disable a provider.

### Google

| Variable | Default | Required |
|----------|---------|----------|
| `GOOGLE_CLIENT_ID` | `""` | No |
| `GOOGLE_CLIENT_SECRET` | `""` | No |

### GitHub

| Variable | Default | Required |
|----------|---------|----------|
| `GITHUB_CLIENT_ID` | `""` | No |
| `GITHUB_CLIENT_SECRET` | `""` | No |

### Microsoft Entra ID

| Variable | Default | Required |
|----------|---------|----------|
| `ENTRA_CLIENT_ID` | `""` | No |
| `ENTRA_CLIENT_SECRET` | `""` | No |
| `ENTRA_TENANT_ID` | `""` | No |
| `ENTRA_CLIENT_AUTH_METHOD` | `client_secret` | No |
| `AZURE_FEDERATED_TOKEN_FILE` | `""` | With `workload_identity` |

`ENTRA_CLIENT_AUTH_METHOD` selects how the service authenticates to Entra's token
endpoint. `client_secret` sends `ENTRA_CLIENT_SECRET`. `workload_identity` uses
[Azure Workload Identity](https://azure.github.io/azure-workload-identity/) instead of
a secret: the federated token at `AZURE_FEDERATED_TOKEN_FILE` (injected by the workload
identity webhook when the pod has the `azure.workload.identity/use: "true"` label and
its service account is annotated with the app registration's client ID) is sent as an
RFC 7523 `client_assertion` on every token request, so token rotation is picked up.
The app registration needs a federated identity credential for that service account.
With `workload_identity`, the public listener (`TIER=public` or `all`) refuses to start
if `ENTRA_CLIENT_ID`, `ENTRA_TENANT_ID` or the token file is missing, or if
`ENTRA_CLIENT_SECRET` is also set. The internal listener never calls Entra's token
endpoint, so it starts without the token and can share the same settings. With
`client_secret` (also what a blank value means), a startup warning
(`app.config.entra_auth`) on the public listener reports a federated token file without a
client secret, the usual sign of a workload identity deployment that did not select it.
Workload identity needs a Kubernetes pod identity: `docker-compose.prod.yml` does not pass
these two variables to the service.

`ENTRA_TENANT_ID` pins the accepted issuer to a single tenant — Duar does not
accept multi-tenant (`organizations` / `common`) issuers. `ENTRA_CLIENT_ID` is the
audience ID tokens must carry: for AuthZ mode that is the client ID the **browser**
signs in with, not an `api://…` application ID URI. Per-app binding is set on each
service app's allowed IdP audiences. See
[Authentication](../guide/authentication.md#supported-idps) for the `email` /
`email_verified` claim behaviour.

---

## Service

| Variable | Default | Required |
|----------|---------|----------|
| `SERVICE_HOST` | `0.0.0.0` | No |
| `SERVICE_PORT` | `9003` | No |
| `TIER` | `all` | No |
| `BASE_URL` | `http://localhost:9003` | Yes |
| `FRONTEND_URL` | `http://localhost:3000` | No |

`BASE_URL` is used for OAuth callback URLs. Set to the public URL of your Duar instance.

`TIER` selects which listener this process is: `all` (default — the full combined app), `public` (browser/human surface, `:9003`), or `internal` (the service-key surface — realm, permissions, authz, roles — on an unpublished `:9010`). See [Deployment → Network Split](index.md#network-split-public--internal-listeners). The internal listener also runs with `SESSION_SECRET_KEY=""` and `CORS_ORIGINS=""` since it drops the Session and CORS middleware.

---

## Security

| Variable | Default | Required |
|----------|---------|----------|
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:9101` | No |
| `ALLOWED_HOSTS` | `""` (derived from `BASE_URL` + `ADMIN_URL`) | No |
| `BEHIND_PROXY` | `false` | No |

- `CORS_ORIGINS` -- comma-separated static origins. Combined with origins derived from registered client app redirect URIs at runtime.
- `ALLOWED_HOSTS` -- comma-separated hostnames. If empty, derived from `BASE_URL` and `ADMIN_URL`. Falls back to `*` if no hostnames found (blocked by startup validation in production).
- `BEHIND_PROXY` -- set `true` when behind a reverse proxy. Rate limiting reads `X-Forwarded-For` instead of TCP connection address.

---

## Admin

| Variable | Default | Required |
|----------|---------|----------|
| `ADMIN_EMAILS` | `""` | No |
| `ADMIN_URL` | `http://localhost:9004` | No |

- `ADMIN_EMAILS` -- comma-separated email addresses automatically granted admin access on login.
- `ADMIN_URL` -- used for CORS and redirect configuration.

---

## Self-serve Workspaces

| Variable | Default | Required |
|----------|---------|----------|
| `SELF_SERVE_ENABLED` | `false` | No |
| `SELF_SERVE_MAX_WORKSPACES_PER_USER` | `3` | No |
| `SELF_SERVE_MAX_CREATES_PER_HOUR` | `30` | No |

With the flag on, also register `{BASE_URL}/onboard/callback/{provider}` as a
redirect URI at each IdP (next to `{BASE_URL}/auth/callback/{provider}`).

---

## Docker / Infrastructure

These are used by `docker-compose.prod.yml` and `.env.prod`. They are not read by the FastAPI application.

| Variable | Default | Required |
|----------|---------|----------|
| `POSTGRES_DB` | `duar` | Yes |
| `POSTGRES_USER` | `duar` | Yes |
| `POSTGRES_PASSWORD` | *(none)* | Yes |
| `REDIS_PASSWORD` | *(none)* | Yes |
| `DUAR_PORT` | `9003` | No |

### Admin image (`ghcr.io/sidxz/duar-admin`)

| Variable | Default | Required |
|----------|---------|----------|
| `DUAR_BACKEND` | `duar:9003` | No |
| `DUAR_ADMIN_BASE_PATH` | `/` | No |
| `DUAR_ADMIN_BEHIND_PROXY` | `false` | No |
| `NGINX_RESOLVER` | *(auto)* | No |

- `DUAR_BACKEND` -- host:port the admin's nginx proxies `/api/*` to (the service's public listener). nginx resolves it at request time without resolv.conf search domains, so in Kubernetes use the fully qualified service name (e.g. `duar.<namespace>.svc.cluster.local:9003`).
- `DUAR_ADMIN_BASE_PATH` -- path prefix the admin is served under (e.g. `/duar-admin`), applied at container start. See [Path-Prefix Deployment](subpath.md).
- `DUAR_ADMIN_BEHIND_PROXY` -- set `true` when a reverse proxy in front of the admin container already appends the client address to `X-Forwarded-For` (the usual case: one ingress in front of both the admin panel and the service). The panel then passes the header on as received, so the service sees the same proxy chain for panel requests as for direct ones and `TRUSTED_PROXY_COUNT` resolves the browser's address on both paths. Leave `false` when browsers reach the admin container directly; its nginx then appends the client address itself. `docker-compose.prod.yml` sets `true`.
- `NGINX_RESOLVER` -- DNS server nginx uses to resolve `DUAR_BACKEND`. By default (unset or blank) the first `nameserver` in the container's `/etc/resolv.conf` (Docker's embedded DNS under Compose, the cluster DNS service in Kubernetes), falling back to `127.0.0.11`. Set it to override, using nginx `resolver` syntax (e.g. `10.0.0.10 ipv6=off`). `docker-compose.prod.yml` does not pass it through: under Compose the default is already right.
