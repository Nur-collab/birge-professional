"""Tests for the automated encrypted backup job (AUD-045)."""
import argparse
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_db_backup():
    path = REPO_ROOT / "scripts" / "db_backup.py"
    spec = importlib.util.spec_from_file_location("db_backup", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_manifest_round_trip_and_artifact_names(tmp_path):
    mod = _load_db_backup()
    stamp = "20261212-2140"
    encrypted = tmp_path / f"birge-{stamp}.dump.gpg"
    encrypted.write_bytes(b"ciphertext" * 100)
    plain = tmp_path / f"birge-{stamp}.dump"
    plain.write_bytes(b"plaintext" * 100)

    encrypted_hash = mod.write_checksum(encrypted)
    assert mod.read_checksum(encrypted) == encrypted_hash
    assert mod.sha256_of(encrypted) == encrypted_hash

    text = mod.manifest_text(
        stamp=stamp,
        database="db.example.com:5432/birge_production",
        revision="abc123",
        counts={"users": 9, "trips": 45},
        plaintext=plain,
        plain_hash=mod.sha256_of(plain),
        encrypted=encrypted,
        encrypted_hash=encrypted_hash,
        dump_version="pg_dump 18.7",
    )
    assert "Counts (2 tables): trips=45, users=9" in text
    assert "Plaintext SHA-256:" in text

    fields, counts = mod.parse_manifest(text)
    assert counts == {"users": 9, "trips": 45}
    assert fields["Alembic revision"] == "abc123"
    assert fields["Encrypted SHA-256"] == encrypted_hash
    assert fields["Plaintext SHA-256"] == mod.sha256_of(plain)
    assert fields["Format"] == "PostgreSQL custom dump, pg_dump 18.7"

    paths = mod.artifact_paths(stamp, tmp_path)
    assert paths["encrypted"].name == f"birge-{stamp}.dump.gpg"
    assert paths["checksum"].name == f"birge-{stamp}.dump.gpg.sha256"
    assert paths["manifest"].name == f"birge-{stamp}.manifest.txt"


def test_stamp_validation_and_latest(tmp_path):
    mod = _load_db_backup()
    assert mod.check_stamp("20261212-2140") == "20261212-2140"
    assert mod.check_stamp("20261212-214059") == "20261212-214059"
    for bad in ("2026-12-12", "20261212", "../etc/passwd"):
        with pytest.raises(SystemExit):
            mod.check_stamp(bad)

    for stamp in ("20261210-0100", "20261212-2140", "20261212-214005"):
        (tmp_path / f"birge-{stamp}.dump.gpg").write_bytes(b"x")
    assert mod.resolve_stamp(None, tmp_path) == "20261212-214005"
    with pytest.raises(SystemExit):
        mod.resolve_stamp(None, tmp_path / "empty")


def test_url_redaction_and_driver_translation():
    mod = _load_db_backup()
    url = "postgresql+psycopg2://birge:secret@db.example.com:5432/birge_production?sslmode=require"
    assert mod.redact_url(url) == "db.example.com:5432/birge_production"
    assert "secret" not in mod.redact_url(url)
    assert mod.normalize_url(url).startswith("postgresql://birge:secret@")
    assert mod.normalize_url("sqlite:///./local.db") == "sqlite:///./local.db"


def test_restore_refuses_to_overwrite_the_source(monkeypatch):
    mod = _load_db_backup()
    url = "postgresql://birge:secret@localhost:5432/birge"
    monkeypatch.setenv("DATABASE_URL", url)
    args = argparse.Namespace(database_url=url, output_dir=".", stamp=None, strict_counts=False)
    with pytest.raises(SystemExit):
        mod.restore(args)


def test_restore_requires_a_scratch_database(tmp_path):
    mod = _load_db_backup()
    args = argparse.Namespace(database_url="", output_dir=str(tmp_path), stamp=None, strict_counts=False)
    with pytest.raises(SystemExit):
        mod.restore(args)


def test_pg_bin_directory_is_used(tmp_path, monkeypatch):
    mod = _load_db_backup()
    fake = tmp_path / ("pg_dump.exe" if os.name == "nt" else "pg_dump")
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PG_BIN", str(tmp_path))
    assert os.path.normcase(mod.binary("pg_dump")) == os.path.normcase(str(fake))


def test_checksum_file_detects_missing_manifest(tmp_path):
    mod = _load_db_backup()
    encrypted = tmp_path / "birge-20261212-2140.dump.gpg"
    encrypted.write_bytes(b"ciphertext")
    with pytest.raises(mod.BackupError):
        mod.read_checksum(encrypted)

    (tmp_path / f"{encrypted.name}.sha256").write_text("not-a-hash\n", encoding="utf-8")
    with pytest.raises(mod.BackupError):
        mod.read_checksum(encrypted)


def test_pg_conn_args_moves_password_to_env():
    mod = _load_db_backup()
    safe_url, env = mod.pg_conn_args(
        "postgresql+psycopg2://birge:s3cr3t%21@db.example.com:5432/birge_prod?sslmode=require"
    )
    assert "s3cr3t" not in safe_url
    assert safe_url == "postgresql://birge@db.example.com:5432/birge_prod?sslmode=require"
    assert env == {"PGPASSWORD": "s3cr3t!"}


def test_restore_refuses_equivalent_source_url_aliases(monkeypatch):
    mod = _load_db_backup()
    monkeypatch.setenv("DATABASE_URL", "postgres://birge:secret@DB.LOCAL/birge?sslmode=require")
    args = argparse.Namespace(
        database_url="postgresql+psycopg2://other:pw@db.local:5432/birge",
        output_dir=".",
        stamp=None,
        strict_counts=False,
    )
    with pytest.raises(SystemExit):
        mod.restore(args)


def test_pg_conn_args_rejects_non_postgres_scheme():
    mod = _load_db_backup()
    with pytest.raises(mod.BackupError):
        mod.pg_conn_args("http://user:pw@example.com/db")


def test_canonical_db_identity_handles_query_params_empty_db_ipv6_and_unix_socket():
    mod = _load_db_backup()
    assert mod.canonical_db_identity("postgresql://birge:p@host/") == (
        mod.canonical_db_identity("postgresql://birge:p@host/birge")
    )
    assert mod.canonical_db_identity("postgresql://birge:p@other/x?host=prod&dbname=birge") == (
        mod.canonical_db_identity("postgresql://birge:p@prod.:5432/birge")
    )
    assert mod.canonical_db_identity("postgresql://birge:p@localhost/db") == (
        mod.canonical_db_identity("postgresql://birge:p@[::1]:5432/db")
    )
    assert mod.canonical_db_identity("postgresql:///birge?host=/var/run/postgresql") == (
        "/var/run/postgresql",
        5432,
        "birge",
    )
    assert mod.redact_url("postgresql://birge:secret@other/x?host=prod&dbname=birge") == "prod/birge"


def test_pg_conn_args_strips_query_password():
    mod = _load_db_backup()
    safe_url, env = mod.pg_conn_args("postgresql://birge@host/db?sslmode=require&password=LEAKED")
    assert "LEAKED" not in safe_url
    assert "password=" not in safe_url.lower()
    assert env == {"PGPASSWORD": "LEAKED"}


def test_backup_workflow_restore_does_not_set_step_database_url():
    import yaml

    wf_path = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "backup.yml"
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    restore_steps = wf["jobs"]["restore"]["steps"]
    restore_step = next(s for s in restore_steps if "Restore into the scratch database" in s.get("name", ""))
    assert "DATABASE_URL" not in (restore_step.get("env") or {}), (
        "Step-level DATABASE_URL collides with db_backup.py restore() source==target guard"
    )
    assert "RESTORE_URL=" in restore_step["run"]
    assert '--database-url "$RESTORE_URL"' in restore_step["run"]

