"""Tests for AUD-030 dual-key PII rotation and off-site backup upload guards."""
import importlib.util
from pathlib import Path
import sys

import pytest
import sqlalchemy as sa

ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import database  # noqa: E402
import models  # noqa: E402
import pii_crypto  # noqa: E402
from scripts.rotate_pii_key import rotate_user_payment_pii  # noqa: E402


def _load_backup_upload():
    path = REPO_ROOT / "scripts" / "backup_upload.py"
    spec = importlib.util.spec_from_file_location("backup_upload", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pii_dual_key_decrypt_and_batch_rotation(monkeypatch):
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)

    old_key = "old-rotation-key-1"
    new_key = "new-rotation-key-2"

    monkeypatch.setenv("PII_ENCRYPTION_KEY", old_key)
    monkeypatch.delenv("PII_ENCRYPTION_FALLBACK_KEYS", raising=False)
    old_ciphertext = pii_crypto.encrypt_if_needed("MBank 996555000111")

    with database.SessionLocal() as db:
        user = models.User(
            phone="+996555990001",
            name="Rotation Tester",
            payment_bank="MBank",
            payment_details="Temp",
        )
        user_plain = models.User(
            phone="+996555990002",
            name="Plaintext Legacy",
            payment_bank="Optima",
            payment_details="Temp2",
        )
        db.add_all([user, user_plain])
        db.commit()
        user_id = user.id
        plain_id = user_plain.id

        # Seed one row encrypted with old key and one legacy plaintext row.
        db.execute(
            sa.text("UPDATE users SET payment_details = :pd WHERE id = :uid"),
            {"pd": old_ciphertext, "uid": user_id},
        )
        db.execute(
            sa.text("UPDATE users SET payment_details = :pd WHERE id = :uid"),
            {"pd": "Legacy Optima 4242", "uid": plain_id},
        )
        db.commit()

    monkeypatch.setenv("PII_ENCRYPTION_KEY", new_key)
    with pytest.raises(ValueError):
        pii_crypto.decrypt_if_needed(old_ciphertext)

    monkeypatch.setenv("PII_ENCRYPTION_FALLBACK_KEYS", f" , {old_key} , ")
    assert pii_crypto.decrypt_if_needed(old_ciphertext) == "MBank 996555000111"
    assert pii_crypto.needs_reencryption(old_ciphertext) is True
    assert pii_crypto.needs_reencryption("Legacy Optima 4242") is True
    fresh_ciphertext = pii_crypto.encrypt_if_needed("Fresh")
    assert pii_crypto.needs_reencryption(fresh_ciphertext) is False

    with database.SessionLocal() as db:
        dry_stats = rotate_user_payment_pii(db, dry_run=True, batch_size=1)
        assert dry_stats["users_updated"] >= 2
        assert (
            pii_crypto.needs_reencryption(
                db.execute(
                    sa.text("SELECT payment_details FROM users WHERE id = :uid"),
                    {"uid": user_id},
                ).scalar()
            )
            is True
        )

        apply_stats = rotate_user_payment_pii(db, dry_run=False, batch_size=1)
        assert apply_stats["users_updated"] == dry_stats["users_updated"]
        assert apply_stats["fields_updated"] == dry_stats["fields_updated"]

        rerun_stats = rotate_user_payment_pii(db, dry_run=False, batch_size=10)
        assert rerun_stats["users_updated"] == 0
        assert rerun_stats["fields_updated"] == 0

    monkeypatch.delenv("PII_ENCRYPTION_FALLBACK_KEYS", raising=False)
    with database.SessionLocal() as db:
        rotated_user = db.query(models.User).filter(models.User.id == user_id).one()
        rotated_plain = db.query(models.User).filter(models.User.id == plain_id).one()
        assert rotated_user.payment_details == "MBank 996555000111"
        assert rotated_plain.payment_details == "Legacy Optima 4242"


def test_backup_upload_refuses_secrets_and_tampered_checksums(tmp_path):
    mod = _load_backup_upload()

    for forbidden in ("birge.key", "pii_encryption.txt", ".upload.env", "raw.dump"):
        with pytest.raises(SystemExit):
            mod.assert_safe(tmp_path / forbidden)

    dump = tmp_path / "birge-20261204-0000.dump.gpg"
    dump.write_bytes(b"encrypted-payload")
    checksum = tmp_path / "birge-20261204-0000.dump.gpg.sha256"
    checksum.write_text(f"{mod.sha256_of(dump)}  {dump.name}\n", encoding="utf-8")
    mod.check_checksum(dump, checksum)

    checksum.write_text("0" * 64 + f"  {dump.name}\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        mod.check_checksum(dump, checksum)


def test_backup_upload_prune_keeps_minimum_and_recent_stamps():
    from datetime import datetime, timezone

    mod = _load_backup_upload()
    now = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
    stamps = [
        "20261001-0200",
        "20261015-020030",
        "20261110-0200",
        "20261201-0200",
        "20261218-020015",
    ]
    # Keep at least 2 newest and everything within 30 days (cutoff = 2026-11-19).
    pruned = mod.select_stamps_to_prune(stamps, keep_days=30, keep_min=2, now_utc=now)
    assert pruned == ["20261001-0200", "20261015-020030", "20261110-0200"]

    # Even if every backup is older than 30 days, keep_min prevents deleting the newest set.
    old_only = ["20260101-0100", "20260102-0100", "20260103-0100"]
    assert mod.select_stamps_to_prune(old_only, keep_days=30, keep_min=3, now_utc=now) == []
    assert mod.select_stamps_to_prune(old_only, keep_days=30, keep_min=2, now_utc=now) == ["20260101-0100"]
