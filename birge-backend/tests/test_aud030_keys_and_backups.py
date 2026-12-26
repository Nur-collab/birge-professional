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


def test_backup_upload_prune_ignores_orphans_when_protecting_keep_min():
    from datetime import datetime, timezone

    mod = _load_backup_upload()
    now = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
    # 2 newer incomplete/orphan stamps + 2 older complete sets.
    by_stamp = {
        "20261221-0200": ["birge/backups/birge-20261221-0200.manifest.txt"],
        "20261220-0200": ["birge/backups/birge-20261220-0200.dump.gpg.sha256"],
        "20261010-0200": [
            "birge/backups/birge-20261010-0200.dump.gpg",
            "birge/backups/birge-20261010-0200.dump.gpg.sha256",
            "birge/backups/birge-20261010-0200.manifest.txt",
        ],
        "20261001-0200": [
            "birge/backups/birge-20261001-0200.dump.gpg",
            "birge/backups/birge-20261001-0200.dump.gpg.sha256",
            "birge/backups/birge-20261001-0200.manifest.txt",
        ],
        "20260901-0200": ["birge/backups/birge-20260901-0200.manifest.txt"],
    }
    complete = mod._complete_stamps(by_stamp)
    assert complete == {"20261010-0200", "20261001-0200"}
    pruned = mod.select_stamps_to_prune(
        list(by_stamp),
        keep_days=30,
        keep_min=2,
        now_utc=now,
        complete_stamps=complete,
    )
    # Both complete backups stay protected despite 2 newer orphan artifacts; old orphan is pruned.
    assert pruned == ["20260901-0200"]


def test_rotate_user_payment_pii_skips_concurrently_modified_row(monkeypatch):
    from cryptography.fernet import Fernet
    import pii_crypto
    from scripts.rotate_pii_key import rotate_user_payment_pii

    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    old_key = Fernet.generate_key().decode("ascii")
    new_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("PII_ENCRYPTION_KEY", old_key)
    monkeypatch.delenv("PII_ENCRYPTION_FALLBACK_KEYS", raising=False)
    old_cipher = pii_crypto.encrypt_if_needed("Old MBank 111")

    with database.SessionLocal() as db:
        user = models.User(phone="+996555330009", name="Concurrent User", payment_details=None)
        db.add(user)
        db.flush()
        db.execute(
            sa.text("UPDATE users SET payment_details = :val WHERE id = :uid"),
            {"val": old_cipher, "uid": user.id},
        )
        db.commit()
        user_id = user.id

    monkeypatch.setenv("PII_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("PII_ENCRYPTION_FALLBACK_KEYS", old_key)
    concurrent_cipher = pii_crypto.encrypt_if_needed("New Optima 999")
    real_reencrypt = __import__("scripts.rotate_pii_key", fromlist=["reencrypt_to_primary"]).reencrypt_to_primary

    def _simulate_race(val):
        if val == old_cipher:
            with database.SessionLocal() as other_db:
                other_db.execute(
                    sa.text("UPDATE users SET payment_details = :val WHERE id = :uid"),
                    {"val": concurrent_cipher, "uid": user_id},
                )
                other_db.commit()
        return real_reencrypt(val)

    monkeypatch.setattr("scripts.rotate_pii_key.reencrypt_to_primary", _simulate_race)
    with database.SessionLocal() as db:
        stats = rotate_user_payment_pii(db, dry_run=False, batch_size=10)
    assert stats["conflicts"] == 1
    assert stats["users_updated"] == 0
    with database.SessionLocal() as db:
        assert db.query(models.User).filter_by(id=user_id).one().payment_details == "New Optima 999"


def test_remote_latest_skips_incomplete_and_zero_byte_dumps(monkeypatch):
    import importlib.util
    from pathlib import Path

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "backup_upload.py"
    spec = importlib.util.spec_from_file_location("backup_upload_s8", script_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    class FakePaginator:
        def paginate(self, **_kwargs):
            return [
                {
                    "Contents": [
                        # Complete, non-empty older backup
                        {"Key": "birge/backups/birge-20261224-0220.dump.gpg", "Size": 1000},
                        {"Key": "birge/backups/birge-20261224-0220.dump.gpg.sha256", "Size": 90},
                        {"Key": "birge/backups/birge-20261224-0220.manifest.txt", "Size": 400},
                        # Newer zero-byte dump (must be ignored!)
                        {"Key": "birge/backups/birge-20261225-0220.dump.gpg", "Size": 0},
                        {"Key": "birge/backups/birge-20261225-0220.dump.gpg.sha256", "Size": 90},
                        {"Key": "birge/backups/birge-20261225-0220.manifest.txt", "Size": 400},
                        # Newest incomplete dump missing manifest (must be ignored!)
                        {"Key": "birge/backups/birge-20261226-0220.dump.gpg", "Size": 1200},
                        {"Key": "birge/backups/birge-20261226-0220.dump.gpg.sha256", "Size": 90},
                    ]
                }
            ]

    class FakeS3:
        def get_paginator(self, _name):
            return FakePaginator()

    monkeypatch.setenv("S3_BUCKET", "test-bucket")
    monkeypatch.setattr(mod, "s3_client", lambda: FakeS3())
    assert mod.remote_latest("s3") == "20261224-0220"
    assert mod._delete_order(
        [
            "birge/backups/birge-20261224-0220.dump.gpg",
            "birge/backups/birge-20261224-0220.dump.gpg.sha256",
            "birge/backups/birge-20261224-0220.manifest.txt",
        ]
    )[-1].endswith(".dump.gpg")

