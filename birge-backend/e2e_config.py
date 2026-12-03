"""Configuration helpers for the Playwright E2E backend harness."""

from __future__ import annotations

from collections.abc import Mapping

_POSTGRESQL_PREFIXES = ("postgresql://", "postgresql+psycopg2://")


def resolve_e2e_database_url(env: Mapping[str, str]) -> str | None:
    """Return a validated external PostgreSQL URL, or None for local pgserver.

    CI sets ``E2E_DATABASE_URL`` and ``E2E_ALLOW_EXTERNAL_DATABASE=1`` to a
    postgres:18 service so E2E exercises the same major version as production.
    Local runs leave both unset and keep using the ephemeral pgserver instance.
    """
    value = (env.get("E2E_DATABASE_URL") or "").strip()
    if not value:
        return None
    # A stray E2E_DATABASE_URL must never point the seed/migration harness at
    # production. External databases are accepted only with an explicit opt-in.
    if env.get("E2E_ALLOW_EXTERNAL_DATABASE") != "1":
        raise ValueError(
            "E2E_DATABASE_URL requires E2E_ALLOW_EXTERNAL_DATABASE=1"
        )
    if not value.startswith(_POSTGRESQL_PREFIXES):
        raise ValueError("E2E_DATABASE_URL must be a PostgreSQL URL")
    return value
