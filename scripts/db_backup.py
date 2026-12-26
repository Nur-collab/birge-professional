#!/usr/bin/env python3
"""Create, verify and restore encrypted Birge PostgreSQL backups.

This is the automated form of RUNBOOK §5.3. It never prints the database
password and never writes the plaintext dump next to the encrypted one.

Usage:
  python scripts/db_backup.py dump --upload s3
  python scripts/db_backup.py dump --output-dir .backups
  python scripts/db_backup.py verify --stamp 20261211-0849
  python scripts/db_backup.py restore --stamp 20261211-0849 --database-url URL
  python scripts/db_backup.py latest

Environment:
  DATABASE_URL                  source database (dump)
  BIRGE_BACKUP_PASSPHRASE       GPG passphrase (CI)
  BIRGE_BACKUP_PASSPHRASE_FILE  file with the GPG passphrase (local machine)
  PG_BIN                        optional directory with pg_dump/pg_restore/psql

Exit codes: 0 ok, 2 usage/config error, 1 verification or restore failure.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DIR = REPO / ".backups"
STAMP_FORMAT = "%Y%m%d-%H%M%S"
STAMP_RE = re.compile(r"^\d{8}-\d{4}(?:\d{2})?$")
NAME_RE = re.compile(r"^birge-(\d{8}-\d{4}(?:\d{2})?)\.dump\.gpg$")


class BackupError(Exception):
    """A check failed while producing or reading a backup."""


def fail(message: str, code: int = 2) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def info(message: str) -> None:
    print(message, flush=True)


# --- helpers ---------------------------------------------------------------


def binary(name: str) -> str:
    prefix = os.environ.get("PG_BIN", "").strip()
    found = shutil.which(name, path=prefix) if prefix else shutil.which(name)
    if not found:
        fail(f"{name} is not installed or not on PATH (PostgreSQL client 18.x is required)")
    return found


def run(
    cmd: list[str],
    what: str,
    env: dict[str, str] | None = None,
    timeout: int | None = 1800,
) -> subprocess.CompletedProcess:
    merged_env = {**os.environ, **env} if env else None
    try:
        result = subprocess.run(
            cmd,
            text=True,
            capture_output=True,
            env=merged_env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"{what} timed out after {timeout}s") from exc
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        raise BackupError(f"{what} failed (exit {result.returncode}): {lines[-1] if lines else 'no output'}")
    return result


def normalize_url(url: str) -> str:
    """Translate a SQLAlchemy URL into one the PostgreSQL CLI tools accept."""
    scheme, sep, rest = url.partition("://")
    if not sep:
        return url
    base_scheme = scheme.split("+", 1)[0].lower()
    if base_scheme == "postgres":
        base_scheme = "postgresql"
    return f"{base_scheme}://{rest}"


def _normalize_host(host: str) -> str:
    clean = host.strip().strip("[]").rstrip(".").lower()
    if not clean:
        return ""
    if clean == "localhost":
        return "loopback"
    try:
        ip_obj = ipaddress.ip_address(clean)
        if ip_obj.is_loopback:
            return "loopback"
        return str(ip_obj)
    except ValueError:
        return clean


def canonical_db_identity(url: str) -> tuple[str, int, str]:
    """Return canonical (host, port, database) to prevent alias-based self-restore."""
    normalized = normalize_url(url)
    try:
        parts = urlsplit(normalized)
    except ValueError as exc:
        raise BackupError("Invalid PostgreSQL URL") from exc
    if parts.scheme not in ("postgresql", "postgres"):
        raise BackupError("Expected a valid postgresql:// URL")
    q_map = {k.lower(): v for k, v in parse_qsl(parts.query, keep_blank_values=True)}
    raw_host = q_map.get("hostaddr") or q_map.get("host") or parts.hostname or ""
    if not raw_host:
        raise BackupError("Expected a valid postgresql:// URL with a host")
    norm_host = raw_host if raw_host.startswith("/") else _normalize_host(raw_host)
    port_raw = q_map.get("port") or (str(parts.port) if parts.port else "")
    port = int(port_raw) if port_raw.isdigit() else 5432
    db_name = unquote(q_map.get("dbname") or (parts.path or "").lstrip("/") or parts.username or "")
    service = q_map.get("service", "")
    if service:
        return (f"service:{service}", 0, db_name)
    return (norm_host, port, db_name)


def pg_conn_args(url: str) -> tuple[str, dict[str, str]]:
    """Strip password from CLI URL (netloc and query) and pass it via PGPASSWORD."""
    normalized = normalize_url(url)
    try:
        parts = urlsplit(normalized)
    except ValueError as exc:
        raise BackupError("Invalid PostgreSQL URL") from exc
    if parts.scheme not in ("postgresql", "postgres"):
        raise BackupError("Expected a postgresql:// connection URL")
    q_pairs = parse_qsl(parts.query, keep_blank_values=True)
    query_passwords = [v for k, v in q_pairs if k.lower() == "password"]
    filtered_pairs = [(k, v) for k, v in q_pairs if k.lower() != "password"]
    secret_pw = unquote(parts.password) if parts.password is not None else None
    if secret_pw is None and query_passwords:
        secret_pw = query_passwords[-1]
    if parts.password is None and not query_passwords:
        return normalized, {}
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port else ""
    user = f"{parts.username}@" if parts.username else ""
    safe_netloc = f"{user}{host}{port}"
    safe_query = urlencode(filtered_pairs)
    safe_url = urlunsplit((parts.scheme, safe_netloc, parts.path, safe_query, parts.fragment))
    return safe_url, ({"PGPASSWORD": secret_pw} if secret_pw is not None else {})


def redact_url(url: str) -> str:
    """Show host and database only; never the user or password."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "unknown"
    q_map = {k.lower(): v for k, v in parse_qsl(parts.query, keep_blank_values=True)}
    host = q_map.get("hostaddr") or q_map.get("host") or parts.hostname or "unknown"
    port_val = q_map.get("port") or (str(parts.port) if parts.port else "")
    port = f":{port_val}" if port_val else ""
    database = unquote(q_map.get("dbname") or parts.path.lstrip("/") or parts.username or "unknown")
    return f"{host}{port}/{database}"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_checksum(path: Path) -> str:
    digest = sha256_of(path)
    path.with_name(path.name + ".sha256").write_text(f"{digest}  {path.name}\n", encoding="utf-8")
    return digest


def read_checksum(encrypted: Path) -> str:
    checksum = encrypted.with_name(encrypted.name + ".sha256")
    if not checksum.is_file():
        raise BackupError(f"missing {checksum.name}")
    expected = checksum.read_text(encoding="utf-8").split()[0].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise BackupError(f"{checksum.name} does not contain a SHA-256")
    return expected


def check_stamp(stamp: str) -> str:
    if not STAMP_RE.fullmatch(stamp):
        fail("--stamp must look like 20261211-0849")
    return stamp


def resolve_stamp(stamp: str | None, directory: Path) -> str:
    if stamp:
        return check_stamp(stamp)
    found = sorted(
        m.group(1) for m in (NAME_RE.match(p.name) for p in directory.glob("birge-*.dump.gpg")) if m
    )
    if not found:
        fail(f"no birge-*.dump.gpg in {directory}; pass --stamp")
    return found[-1]


def artifact_paths(stamp: str, directory: Path) -> dict[str, Path]:
    return {
        "encrypted": directory / f"birge-{stamp}.dump.gpg",
        "checksum": directory / f"birge-{stamp}.dump.gpg.sha256",
        "manifest": directory / f"birge-{stamp}.manifest.txt",
    }


def passphrase() -> str:
    value = os.environ.get("BIRGE_BACKUP_PASSPHRASE", "").strip()
    if value:
        return value
    path = os.environ.get("BIRGE_BACKUP_PASSPHRASE_FILE", "").strip()
    if path:
        file = Path(path).expanduser()
        if not file.is_file():
            fail(f"BIRGE_BACKUP_PASSPHRASE_FILE does not exist: {file}")
        return file.read_text(encoding="utf-8").strip()
    fail("set BIRGE_BACKUP_PASSPHRASE or BIRGE_BACKUP_PASSPHRASE_FILE (never commit it)")


def _passphrase_file(secret: str) -> Path:
    fd, raw_name = tempfile.mkstemp(prefix="birge-gpg-")
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(secret + "\n")
    except Exception:
        try:
            os.unlink(raw_name)
        except OSError:
            pass
        raise
    path = Path(raw_name)
    if os.name == "nt":
        os.chmod(path, 0o600)
    return path


def gpg(secret: str, args: list[str], what: str) -> None:
    key_file = _passphrase_file(secret)
    try:
        run(
            ["gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
             "--passphrase-file", str(key_file), *args],
            what,
        )
    finally:
        key_file.unlink(missing_ok=True)


def gpg_encrypt(plain: Path, target: Path, secret: str) -> None:
    gpg(
        secret,
        ["--symmetric", "--cipher-algo", "AES256", "--s2k-digest-algo", "SHA512",
         "--output", str(target), str(plain)],
        "gpg encryption",
    )


def gpg_decrypt(source: Path, target: Path, secret: str) -> None:
    gpg(
        secret,
        ["--decrypt", "--output", str(target), str(source)],
        "gpg decryption",
    )


# --- database reads --------------------------------------------------------


def psql(url: str, sql: str) -> str:
    safe_url, pg_env = pg_conn_args(url)
    pg_env = {**pg_env, "PGCONNECT_TIMEOUT": "15"}
    result = run(
        [binary("psql"), "--no-psqlrc", "--tuples-only", "--no-align",
         "--field-separator", "|", "--set", "ON_ERROR_STOP=1",
         "--dbname", safe_url, "--command", sql],
        "psql query",
        env=pg_env,
        timeout=120,
    )
    return result.stdout


def table_names(url: str) -> list[str]:
    rows = psql(
        url,
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name",
    )
    names = [line.strip() for line in rows.splitlines() if line.strip()]
    if not names:
        raise BackupError("no public tables found in the database")
    return names


def table_counts(url: str) -> dict[str, int]:
    names = table_names(url)
    query = " UNION ALL ".join(
        "SELECT '{}', count(*) FROM public.\"{}\"".format(
            name.replace("'", "''"), name.replace('"', '""')
        )
        for name in names
    )
    counts: dict[str, int] = {}
    for line in psql(url, query).splitlines():
        name, _, value = line.strip().partition("|")
        if name:
            counts[name] = int(value or 0)
    if sorted(counts) != sorted(names):
        raise BackupError("table counts query returned an unexpected set of tables")
    return counts


def alembic_revision(url: str) -> str:
    value = psql(url, "SELECT version_num FROM alembic_version").strip()
    return value or "unknown"


# --- manifest --------------------------------------------------------------


def format_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))


def parse_manifest(text: str) -> tuple[dict[str, str], dict[str, int]]:
    fields: dict[str, str] = {}
    counts: dict[str, int] = {}
    for line in text.splitlines():
        if line.startswith("Counts (") and "):" in line:
            for item in line.split("):", 1)[1].split(","):
                name, _, value = item.strip().partition("=")
                if name and value.strip().isdigit():
                    counts[name] = int(value)
        elif ": " in line:
            key, _, value = line.partition(": ")
            fields[key.strip()] = value.strip()
    return fields, counts


def manifest_text(
    *,
    stamp: str,
    database: str,
    revision: str,
    counts: dict[str, int],
    plaintext: Path,
    plain_hash: str,
    encrypted: Path,
    encrypted_hash: str,
    dump_version: str,
) -> str:
    return "\n".join(
        [
            "Backup: birge-production",
            f"Created: {datetime.strptime(stamp, STAMP_FORMAT).strftime('%Y-%m-%d %H:%M')} UTC "
            f"(by scripts/db_backup.py)",
            f"Format: PostgreSQL custom dump, {dump_version}",
            f"Source: {database}",
            f"Alembic revision: {revision}",
            f"Counts ({len(counts)} tables): {format_counts(counts)}",
            f"Plaintext file: {plaintext.name} ({plaintext.stat().st_size // 1024} KB; deleted after verification)",
            f"Plaintext SHA-256: {plain_hash}",
            f"Encrypted file: {encrypted.name} ({encrypted.stat().st_size // 1024} KB)",
            f"Encrypted SHA-256: {encrypted_hash}",
            "Encryption: GPG symmetric AES256 (SHA-512 S2K), passphrase outside the repository",
            "Integrity check: decrypt + byte compare OK",
            "Restore check: pending - the weekly workflow restores this dump into a scratch database",
            "Note: never commit the encrypted dump, checksum, manifest or key.",
            "",
        ]
    )


# --- verified read ---------------------------------------------------------


def read_verified_dump(
    stamp: str, directory: Path, workdir: Path
) -> tuple[Path, dict[str, str], dict[str, int]]:
    paths = artifact_paths(stamp, directory)
    if not paths["encrypted"].is_file():
        fail(f"missing {paths['encrypted']}; download the backup first")
    if not paths["manifest"].is_file():
        fail(f"missing {paths['manifest']}")

    expected = read_checksum(paths["encrypted"])
    actual = sha256_of(paths["encrypted"])
    if expected != actual:
        raise BackupError(f"encrypted checksum mismatch: {actual} != {expected}")

    fields, counts = parse_manifest(paths["manifest"].read_text(encoding="utf-8"))
    plain_hash = fields.get("Plaintext SHA-256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", plain_hash):
        raise BackupError("manifest has no plaintext SHA-256")
    if fields.get("Encrypted SHA-256") != actual:
        raise BackupError("manifest encrypted SHA-256 does not match the checksum file")

    plain = workdir / f"birge-{stamp}.dump"
    gpg_decrypt(paths["encrypted"], plain, passphrase())
    if sha256_of(plain) != plain_hash:
        raise BackupError("decrypted dump does not match the manifest SHA-256")
    info(f"verified: {paths['encrypted'].name} sha256 {actual}")
    return plain, fields, counts


# --- commands --------------------------------------------------------------


def dump(args: argparse.Namespace) -> None:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        fail("DATABASE_URL is not set")
    directory = Path(args.output_dir).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime(STAMP_FORMAT)
    paths = artifact_paths(stamp, directory)
    if paths["encrypted"].exists() and not args.force:
        fail(f"{paths['encrypted'].name} already exists; pass --force to replace it")

    secret = passphrase()
    pg_dump = binary("pg_dump")
    pg_restore = binary("pg_restore")
    raw_version = run([pg_dump, "--version"], "pg_dump --version").stdout.strip()
    match = re.search(r"(\d+(?:\.\d+)*)", raw_version)
    dump_version = f"pg_dump {match.group(1)}" if match else raw_version
    info(f"dump: {redact_url(url)} with {dump_version}")

    workdir = Path(tempfile.mkdtemp(prefix="birge-backup-"))
    plain = workdir / f"birge-{stamp}.dump"
    try:
        safe_url, pg_env = pg_conn_args(url)
        pg_env = {**pg_env, "PGCONNECT_TIMEOUT": "15"}
        run(
            [pg_dump, "--format=custom", "--no-owner", "--no-acl",
             "--lock-wait-timeout=30s",
             "--dbname", safe_url, "--file", str(plain)],
            "pg_dump",
            env=pg_env,
            timeout=900,
        )
        plain_hash = sha256_of(plain)
        gpg_encrypt(plain, paths["encrypted"], secret)
        if not paths["encrypted"].is_file() or paths["encrypted"].stat().st_size == 0:
            raise BackupError("gpg produced no encrypted file")
        encrypted_hash = write_checksum(paths["encrypted"])

        checked = workdir / "verify.dump"
        gpg_decrypt(paths["encrypted"], checked, secret)
        if sha256_of(checked) != plain_hash:
            raise BackupError("decrypted dump does not match the plaintext SHA-256")
        run([pg_restore, "--list", str(checked)], "pg_restore --list")

        counts = table_counts(url)
        revision = alembic_revision(url)
        paths["manifest"].write_text(
            manifest_text(
                stamp=stamp,
                database=redact_url(url),
                revision=revision,
                counts=counts,
                plaintext=plain,
                plain_hash=plain_hash,
                encrypted=paths["encrypted"],
                encrypted_hash=encrypted_hash,
                dump_version=dump_version,
            ),
            encoding="utf-8",
        )
        info(f"created: {paths['encrypted']} ({paths['encrypted'].stat().st_size} bytes)")
        info(f"checksum: {encrypted_hash}")
        info(f"counts: {len(counts)} tables, revision {revision}")
        if args.upload:
            run(
                [sys.executable, str(REPO / "scripts" / "backup_upload.py"),
                 args.upload, "--stamp", stamp, "--output-dir", str(directory)],
                "off-site upload",
            )
            run(
                [sys.executable, str(REPO / "scripts" / "backup_upload.py"),
                 "verify", "--target", args.upload, "--stamp", stamp,
                 "--output-dir", str(directory)],
                "off-site verification",
            )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def verify(args: argparse.Namespace) -> None:
    directory = Path(args.output_dir).expanduser().resolve()
    stamp = resolve_stamp(args.stamp, directory)
    workdir = Path(tempfile.mkdtemp(prefix="birge-verify-"))
    try:
        plain, _, _ = read_verified_dump(stamp, directory, workdir)
        run([binary("pg_restore"), "--list", str(plain)], "pg_restore --list")
        info(f"archive: {stamp} is readable")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def restore(args: argparse.Namespace) -> None:
    target = (args.database_url or "").strip()
    if not target:
        fail("restore needs --database-url of an empty scratch database")
    source = os.environ.get("DATABASE_URL", "").strip()
    if source and canonical_db_identity(source) == canonical_db_identity(target):
        fail("refusing to restore over the source database")
    directory = Path(args.output_dir).expanduser().resolve()
    stamp = resolve_stamp(args.stamp, directory)
    workdir = Path(tempfile.mkdtemp(prefix="birge-restore-"))
    try:
        plain, fields, expected = read_verified_dump(stamp, directory, workdir)
        safe_target, pg_env = pg_conn_args(target)
        pg_env = {**pg_env, "PGCONNECT_TIMEOUT": "15"}
        run(
            [binary("pg_restore"), "--no-owner", "--no-acl", "--clean", "--if-exists",
             "--single-transaction", "--exit-on-error",
             "--dbname", safe_target, str(plain)],
            "pg_restore",
            env=pg_env,
        )
        restored_tables = set(table_names(target))
        missing = sorted(set(expected) - restored_tables)
        if missing:
            raise BackupError(f"restored database is missing tables: {', '.join(missing)}")
        revision = fields.get("Alembic revision", "unknown")
        restored_revision = alembic_revision(target)
        if revision != restored_revision:
            raise BackupError(f"alembic revision {restored_revision} != manifest {revision}")
        if args.strict_counts:
            actual = table_counts(target)
            mismatched = {
                name: (expected.get(name), actual.get(name))
                for name in sorted(set(expected) | set(actual))
                if expected.get(name) != actual.get(name)
            }
            if mismatched:
                detail = ", ".join(f"{name}: {want} != {got}" for name, (want, got) in mismatched.items())
                raise BackupError(f"restored counts differ from the manifest: {detail}")
        info(
            f"restore ok: {len(expected)} tables, revision {revision}, dump {stamp}"
            + (" (counts matched)" if args.strict_counts else "")
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def latest(args: argparse.Namespace) -> None:
    print(resolve_stamp(None, Path(args.output_dir).expanduser().resolve()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["dump", "verify", "restore", "latest"])
    parser.add_argument("--output-dir", default=str(DEFAULT_DIR))
    parser.add_argument("--stamp", help="backup stamp, e.g. 20261211-0849 (default: latest)")
    parser.add_argument("--database-url", help="scratch database for restore")
    parser.add_argument("--upload", choices=["s3", "yandex"], help="upload and verify off-site after dump")
    parser.add_argument("--force", action="store_true", help="replace an existing backup with this stamp")
    parser.add_argument(
        "--strict-counts",
        action="store_true",
        help="also require row counts to equal the manifest (may differ if production wrote during the dump)",
    )
    args = parser.parse_args()

    try:
        if args.action == "dump":
            dump(args)
        elif args.action == "verify":
            verify(args)
        elif args.action == "restore":
            restore(args)
        else:
            latest(args)
    except BackupError as exc:
        fail(str(exc), 1)


if __name__ == "__main__":
    main()
