"""The lab's roles on Databricks (phase 7): one service principal per role, as Unity Catalog grants.

Mirrors the local access model (docs/IMPLEMENTATION.md, phase 3):
  engineer  you, the workspace user who owns the lakehouse catalog: everything
  analyst   silver, gold, semantic, metrics (read only); Ontop logs in as the analyst
  bi        metrics only (the metric tables and metric views)
  ai        gold only
Free Edition's workspace groups are workspace-local, and Unity Catalog accepts only account
groups, so the grants go to the service principals directly. Each one logs in with OAuth
(machine to machine); a secret is created when needed, with a lifetime, and expired ones are
deleted, so no role secret is kept in .env.
"""
from datetime import datetime, timezone

from databricks import sql
from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config, oauth_service_principal

ROLES = {
    "analyst": ["silver", "gold", "semantic", "metrics"],
    "bi": ["metrics"],
    "ai": ["gold"],
}
PREFIX = "lakehouse-"
MAX_SECRETS = 3  # keep at most this many live secrets per service principal


def service_principal(w: WorkspaceClient, role: str):
    name = PREFIX + role
    found = list(w.service_principals.list(filter=f'displayName eq "{name}"'))
    if not found:
        raise SystemExit(f"No service principal {name}: run `just databricks-grants` first.")
    return found[0]


def new_secret(w: WorkspaceClient, role: str, lifetime_seconds: int = 3600) -> tuple[str, str]:
    """(client id, secret) for the role's service principal; deletes expired and surplus secrets."""
    sp = service_principal(w, role)
    now = datetime.now(timezone.utc)
    secrets = sorted(w.service_principal_secrets_proxy.list(sp.id), key=lambda s: s.create_time or "")
    live = []
    for s in secrets:
        expires = datetime.fromisoformat(s.expire_time.replace("Z", "+00:00")) if s.expire_time else None
        if expires and expires <= now:
            w.service_principal_secrets_proxy.delete(sp.id, s.id)
        else:
            live.append(s)
    for s in live[:max(0, len(live) - MAX_SECRETS + 1)]:
        w.service_principal_secrets_proxy.delete(sp.id, s.id)
    created = w.service_principal_secrets_proxy.create(sp.id, lifetime=f"{lifetime_seconds}s")
    return sp.application_id, created.secret


def connect_as(w: WorkspaceClient, http_path: str, client_id: str, secret: str):
    """A SQL connection to the warehouse as a service principal (OAuth M2M)."""
    cfg = Config(host=w.config.host, client_id=client_id, client_secret=secret, auth_type="oauth-m2m")
    return sql.connect(server_hostname=w.config.host.removeprefix("https://").rstrip("/"),
                       http_path=http_path, credentials_provider=lambda: oauth_service_principal(cfg))
