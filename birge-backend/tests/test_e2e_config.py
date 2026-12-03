import pytest

from e2e_config import resolve_e2e_database_url


def test_absent_external_url_uses_local_pgserver():
    assert resolve_e2e_database_url({}) is None
    assert resolve_e2e_database_url({"E2E_DATABASE_URL": "   "}) is None


def test_external_url_requires_explicit_opt_in():
    with pytest.raises(ValueError, match="E2E_ALLOW_EXTERNAL_DATABASE=1"):
        resolve_e2e_database_url(
            {"E2E_DATABASE_URL": "postgresql://birge:secret@localhost/birge_e2e"}
        )


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://birge:secret@localhost:5432/birge_e2e",
        "postgresql+psycopg2://birge:secret@db:5432/birge_e2e",
    ],
)
def test_accepts_and_strips_postgresql_urls(url):
    assert resolve_e2e_database_url({
        "E2E_DATABASE_URL": f"  {url}\n",
        "E2E_ALLOW_EXTERNAL_DATABASE": "1",
    }) == url


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///./e2e.db",
        "mysql://birge:secret@localhost/birge",
        "localhost:5432/birge_e2e",
    ],
)
def test_rejects_non_postgresql_urls(url):
    with pytest.raises(ValueError, match="PostgreSQL URL"):
        resolve_e2e_database_url({
            "E2E_DATABASE_URL": url,
            "E2E_ALLOW_EXTERNAL_DATABASE": "1",
        })
