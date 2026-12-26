#!/usr/bin/env python3
"""Upload an encrypted Birge backup off-site (Yandex Disk or S3-compatible).

Only these files are uploaded:
  birge-<stamp>.dump.gpg
  birge-<stamp>.dump.gpg.sha256
  birge-<stamp>.manifest.txt

Encryption keys, `.env` files and plaintext `.dump` files are refused outright.
Credentials are read from the environment or from `.backups/.upload.env`
(gitignored) and are never printed.

Usage:
  python scripts/backup_upload.py yandex --stamp 20261128-0646
  python scripts/backup_upload.py s3     --stamp 20261128-0646
  python scripts/backup_upload.py verify --target yandex --stamp 20261128-0646
  python scripts/backup_upload.py download --target s3 [--stamp 20261128-0646]
  python scripts/backup_upload.py yandex --dry-run

Exit codes: 0 ok, 2 usage/config error, 1 upload or verification failure.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BACKUPS = REPO / ".backups"
ENV_FILE = BACKUPS / ".upload.env"
STAMP_ONLY_RE = re.compile(r"^\d{8}-\d{4}(?:\d{2})?$")
STAMP_RE = re.compile(r"^birge-(\d{8}-\d{4}(?:\d{2})?)\.dump\.gpg$")
ARTIFACT_RE = re.compile(r"^birge-(\d{8}-\d{4}(?:\d{2})?)\.(?:dump\.gpg(?:\.sha256)?|manifest\.txt)$")
FORBIDDEN_HINTS = (".key", ".env", "pii_encryption")


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


def load_env(path: Path = ENV_FILE) -> None:
    """Load KEY=VALUE lines without echoing values."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        fail(f"{name} is not set (put it in .backups/.upload.env, never in git)")
    return value


def resolve_stamp(stamp: str | None, directory: Path = BACKUPS) -> str:
    if stamp:
        if not STAMP_ONLY_RE.fullmatch(stamp):
            fail("--stamp must look like 20261128-0646 or 20261128-064612")
        return stamp
    found = sorted(
        m.group(1) for m in (STAMP_RE.match(p.name) for p in directory.glob("birge-*.dump.gpg")) if m
    )
    if not found:
        fail("no birge-*.dump.gpg in .backups; pass --stamp")
    return found[-1]


def collect(stamp: str, directory: Path = BACKUPS) -> list[Path]:
    files = [
        directory / f"birge-{stamp}.dump.gpg",
        directory / f"birge-{stamp}.dump.gpg.sha256",
        directory / f"birge-{stamp}.manifest.txt",
    ]
    missing = [p.name for p in files if not p.is_file()]
    if missing:
        fail(f"missing backup artifacts: {', '.join(missing)}")
    for path in files:
        assert_safe(path)
    check_checksum(files[0], files[1])
    return files


def assert_safe(path: Path) -> None:
    lower = path.name.lower()
    if any(hint in lower for hint in FORBIDDEN_HINTS) or path.suffix == ".dump":
        fail(f"refusing to upload {path.name}: keys and plaintext never leave the machine")


def check_checksum(dump: Path, checksum: Path) -> None:
    expected = checksum.read_text(encoding="utf-8").split()[0].strip().lower()
    actual = sha256_of(dump)
    if expected != actual:
        fail(f"checksum mismatch for {dump.name}: local file does not match {checksum.name}")
    print(f"preflight: {dump.name} sha256 {actual}")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- Yandex Disk -----------------------------------------------------------


def yandex_request(url: str, token: str, method: str = "GET", data: bytes | None = None) -> bytes:
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Authorization", f"OAuth {token}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        fail(f"Yandex Disk API {exc.code}: {detail}")


def yandex_ensure_dir(token: str, folder: str) -> None:
    query = urllib.parse.urlencode({"path": f"disk:/{folder}"})
    request = urllib.request.Request(
        f"https://cloud-api.yandex.net/v1/disk/resources?{query}", method="PUT"
    )
    request.add_header("Authorization", f"OAuth {token}")
    try:
        urllib.request.urlopen(request, timeout=30).read()
    except urllib.error.HTTPError as exc:
        if exc.code != 409:  # 409 = already exists
            fail(f"cannot create Yandex Disk folder {folder}: HTTP {exc.code}")


def yandex_upload(files: list[Path], dry_run: bool) -> list[str]:
    folder = os.environ.get("YANDEX_DISK_DIR", "birge-backups").strip().strip("/")
    if dry_run:
        return [f"disk:/{folder}/{p.name}" for p in files]
    token = require("YANDEX_DISK_TOKEN")
    yandex_ensure_dir(token, folder)
    uploaded = []
    for path in files:
        remote = f"disk:/{folder}/{path.name}"
        query = urllib.parse.urlencode({"path": remote, "overwrite": "true"})
        href = _json(yandex_request(
            f"https://cloud-api.yandex.net/v1/disk/resources/upload?{query}", token
        ))["href"]
        size = path.stat().st_size
        with path.open("rb") as fh:
            request = urllib.request.Request(href, data=fh, method="PUT")
            request.add_header("Content-Type", "application/octet-stream")
            request.add_header("Content-Length", str(size))
            with urllib.request.urlopen(request, timeout=120):
                pass
        uploaded.append(remote)
        print(f"uploaded: {remote} ({size} bytes)")
    return uploaded


def yandex_download_to(remote: str, target_path: Path) -> int:
    token = require("YANDEX_DISK_TOKEN")
    query = urllib.parse.urlencode({"path": remote})
    href = _json(yandex_request(
        f"https://cloud-api.yandex.net/v1/disk/resources/download?{query}", token
    ))["href"]
    with urllib.request.urlopen(href, timeout=120) as response, target_path.open("wb") as out:
        shutil.copyfileobj(response, out, length=1024 * 1024)
    return target_path.stat().st_size


def yandex_download(remote: str) -> bytes:
    with tempfile.NamedTemporaryFile(delete=True) as tmp:
        yandex_download_to(remote, Path(tmp.name))
        return Path(tmp.name).read_bytes()


# --- S3-compatible ---------------------------------------------------------


def s3_client():
    try:
        import boto3  # type: ignore
    except ImportError:
        fail("boto3 is not installed: pip install boto3 (see scripts/backup_upload.env.example)")
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None,
        region_name=os.environ.get("AWS_DEFAULT_REGION", "auto"),
    )


def s3_upload(files: list[Path], dry_run: bool) -> list[str]:
    prefix = os.environ.get("S3_PREFIX", "birge/backups").strip("/")
    bucket = os.environ.get("S3_BUCKET", "<bucket>").strip() if dry_run else require("S3_BUCKET")
    keys = [f"{prefix}/{p.name}" for p in files]
    if dry_run:
        return [f"s3://{bucket}/{k}" for k in keys]
    client = s3_client()
    for path, key in zip(files, keys, strict=True):
        client.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": "application/octet-stream"})
        print(f"uploaded: s3://{bucket}/{key} ({path.stat().st_size} bytes)")
    return [f"s3://{bucket}/{k}" for k in keys]


def s3_download_to(location: str, target_path: Path) -> int:
    if not location.startswith("s3://"):
        fail(f"invalid S3 location: {location!r}")
    _, _, rest = location.partition("s3://")
    bucket, sep, key = rest.partition("/")
    if not sep or not bucket or not key:
        fail(f"invalid S3 location (expected s3://bucket/key): {location!r}")
    s3_client().download_file(bucket, key, str(target_path))
    return target_path.stat().st_size


def s3_download(location: str) -> bytes:
    with tempfile.NamedTemporaryFile(delete=True) as tmp:
        s3_download_to(location, Path(tmp.name))
        return Path(tmp.name).read_bytes()


# --- verification ----------------------------------------------------------


def _json(payload: bytes) -> dict:
    import json

    return json.loads(payload.decode("utf-8"))


def _parse_stamp_utc(stamp: str) -> datetime:
    fmt = "%Y%m%d-%H%M%S" if len(stamp) == 15 else "%Y%m%d-%H%M"
    return datetime.strptime(stamp, fmt).replace(tzinfo=timezone.utc)


def _list_yandex_items(token: str, folder: str) -> list[dict]:
    items: list[dict] = []
    offset = 0
    page_size = 200
    while True:
        query = urllib.parse.urlencode(
            {"path": f"disk:/{folder}", "limit": page_size, "offset": offset}
        )
        payload = _json(yandex_request(
            f"https://cloud-api.yandex.net/v1/disk/resources?{query}", token
        ))
        embedded = payload.get("_embedded") or {}
        batch = embedded.get("items") or []
        items.extend(batch)
        total = embedded.get("total")
        offset += len(batch)
        if not batch or len(batch) < page_size or (isinstance(total, int) and offset >= total):
            break
    return items


def _yandex_delete(token: str, remote: str) -> None:
    query = urllib.parse.urlencode({"path": remote, "permanently": "true"})
    yandex_request(
        f"https://cloud-api.yandex.net/v1/disk/resources?{query}",
        token,
        method="DELETE",
    )


def select_stamps_to_prune(
    stamps: list[str],
    *,
    keep_days: int,
    keep_min: int,
    now_utc: datetime | None = None,
    complete_stamps: set[str] | None = None,
) -> list[str]:
    """Return backup stamps eligible for deletion while preserving newest keep_min complete sets and keep_days."""
    if keep_days < 0 or keep_min < 0:
        fail("--keep-days and --keep-min must be non-negative")
    ordered = sorted(set(stamps), key=_parse_stamp_utc, reverse=True)
    if complete_stamps is None:
        protected = set(ordered[:keep_min])
    else:
        complete_ordered = [stamp for stamp in ordered if stamp in complete_stamps]
        protected = set(complete_ordered[:keep_min])
    cutoff = (now_utc or datetime.now(timezone.utc)) - timedelta(days=keep_days)
    return sorted(
        stamp for stamp in ordered
        if stamp not in protected and _parse_stamp_utc(stamp) < cutoff
    )


def _complete_stamps(
    by_stamp: dict[str, list[str]],
    sizes: dict[str, int] | None = None,
) -> set[str]:
    """Return stamps that have all three backup artifacts with a non-empty dump."""
    complete: set[str] = set()
    for stamp, paths in by_stamp.items():
        by_name = {path.rsplit("/", 1)[-1]: path for path in paths}
        dump_name = f"birge-{stamp}.dump.gpg"
        required = {
            dump_name,
            f"birge-{stamp}.dump.gpg.sha256",
            f"birge-{stamp}.manifest.txt",
        }
        if not required.issubset(by_name):
            continue
        if sizes is not None and sizes.get(by_name[dump_name], 0) <= 0:
            continue
        complete.add(stamp)
    return complete


def remote_latest(target: str) -> str:
    """Newest complete backup set in the off-site folder for restore drills."""
    by_stamp: dict[str, list[str]] = {}
    sizes: dict[str, int] = {}
    if target == "yandex":
        token = require("YANDEX_DISK_TOKEN")
        folder = os.environ.get("YANDEX_DISK_DIR", "birge-backups").strip().strip("/")
        for item in _list_yandex_items(token, folder):
            name = item.get("name", "")
            match = ARTIFACT_RE.match(name)
            if match:
                path = f"disk:/{folder}/{name}"
                by_stamp.setdefault(match.group(1), []).append(path)
                sizes[path] = int(item.get("size") or 0)
    else:
        bucket = require("S3_BUCKET")
        prefix = os.environ.get("S3_PREFIX", "birge/backups").strip("/")
        client = s3_client()
        for page in client.get_paginator("list_objects_v2").paginate(
            Bucket=bucket, Prefix=f"{prefix}/birge-"
        ):
            for item in page.get("Contents", []):
                key = item["Key"]
                match = ARTIFACT_RE.match(key.rsplit("/", 1)[-1])
                if match:
                    by_stamp.setdefault(match.group(1), []).append(key)
                    sizes[key] = int(item.get("Size") or 0)
    complete = _complete_stamps(by_stamp, sizes=sizes)
    if not complete:
        fail(f"no complete birge-*.dump.gpg set in the {target} backup folder")
    newest_complete = max(complete, key=_parse_stamp_utc)
    newest_any = max(by_stamp, key=_parse_stamp_utc)
    if newest_any != newest_complete:
        print(
            f"warning: skipping newer incomplete backup set {newest_any}; using {newest_complete}",
            file=sys.stderr,
        )
    return newest_complete


def _delete_order(paths: list[str]) -> list[str]:
    """Delete metadata (.manifest.txt/.sha256) first and the .dump.gpg archive last."""
    return sorted(paths, key=lambda p: (1 if p.endswith(".dump.gpg") else 0, p))


def prune(target: str, keep_days: int, keep_min: int, dry_run: bool) -> list[str]:
    """Prune expired backup artifact sets from off-site storage safely."""
    by_stamp: dict[str, list[str]] = {}
    sizes: dict[str, int] = {}
    if target == "yandex":
        token = require("YANDEX_DISK_TOKEN")
        folder = os.environ.get("YANDEX_DISK_DIR", "birge-backups").strip().strip("/")
        for item in _list_yandex_items(token, folder):
            name = item.get("name", "")
            match = ARTIFACT_RE.match(name)
            if match:
                path = f"disk:/{folder}/{name}"
                by_stamp.setdefault(match.group(1), []).append(path)
                sizes[path] = int(item.get("size") or 0)
        to_remove = select_stamps_to_prune(
            list(by_stamp),
            keep_days=keep_days,
            keep_min=keep_min,
            complete_stamps=_complete_stamps(by_stamp, sizes=sizes),
        )
        removed: list[str] = []
        for stamp in to_remove:
            for remote in _delete_order(by_stamp[stamp]):
                if not dry_run:
                    _yandex_delete(token, remote)
                removed.append(remote)
                print(f"{'would delete' if dry_run else 'deleted'}: {remote}")
        return removed

    bucket = require("S3_BUCKET")
    prefix = os.environ.get("S3_PREFIX", "birge/backups").strip("/")
    client = s3_client()
    for page in client.get_paginator("list_objects_v2").paginate(
        Bucket=bucket, Prefix=f"{prefix}/birge-"
    ):
        for item in page.get("Contents", []):
            key = item["Key"]
            match = ARTIFACT_RE.match(key.rsplit("/", 1)[-1])
            if match:
                by_stamp.setdefault(match.group(1), []).append(key)
                sizes[key] = int(item.get("Size") or 0)
    to_remove = select_stamps_to_prune(
        list(by_stamp),
        keep_days=keep_days,
        keep_min=keep_min,
        complete_stamps=_complete_stamps(by_stamp, sizes=sizes),
    )
    removed = []
    for stamp in to_remove:
        for key in _delete_order(by_stamp[stamp]):
            if not dry_run:
                client.delete_object(Bucket=bucket, Key=key)
            location = f"s3://{bucket}/{key}"
            removed.append(location)
            print(f"{'would delete' if dry_run else 'deleted'}: {location}")
    return removed


def download(target: str, stamp: str | None, dest: Path) -> None:
    """Download the encrypted dump, its checksum and the manifest, then check them."""
    stamp = stamp or remote_latest(target)
    if not STAMP_ONLY_RE.fullmatch(stamp):
        fail(f"invalid stamp {stamp!r}")
    dest.mkdir(parents=True, exist_ok=True)
    names = [
        f"birge-{stamp}.dump.gpg",
        f"birge-{stamp}.dump.gpg.sha256",
        f"birge-{stamp}.manifest.txt",
    ]
    if target == "yandex":
        folder = os.environ.get("YANDEX_DISK_DIR", "birge-backups").strip().strip("/")
        for name in names:
            dest_file = dest / name
            fd, tmp_name = tempfile.mkstemp(prefix=".dl-", dir=str(dest))
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                size = yandex_download_to(f"disk:/{folder}/{name}", tmp_path)
                os.replace(tmp_path, dest_file)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            print(f"downloaded: disk:/{folder}/{name} ({size} bytes)")
    else:
        bucket = require("S3_BUCKET")
        prefix = os.environ.get("S3_PREFIX", "birge/backups").strip("/")
        for name in names:
            dest_file = dest / name
            fd, tmp_name = tempfile.mkstemp(prefix=".dl-", dir=str(dest))
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                size = s3_download_to(f"s3://{bucket}/{prefix}/{name}", tmp_path)
                os.replace(tmp_path, dest_file)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            print(f"downloaded: s3://{bucket}/{prefix}/{name} ({size} bytes)")
    collect(stamp, dest)
    print(f"verified local copies for {stamp} in {dest}")


def verify(target: str, stamp: str, directory: Path = BACKUPS) -> None:
    files = collect(stamp, directory)
    dump = files[0]
    local = sha256_of(dump)
    with tempfile.TemporaryDirectory(prefix="birge-verify-dl-") as tmpdir:
        tmp_path = Path(tmpdir) / dump.name
        if target == "yandex":
            folder = os.environ.get("YANDEX_DISK_DIR", "birge-backups").strip().strip("/")
            location = f"disk:/{folder}/{dump.name}"
            yandex_download_to(location, tmp_path)
        else:
            bucket = require("S3_BUCKET")
            prefix = os.environ.get("S3_PREFIX", "birge/backups").strip("/")
            location = f"s3://{bucket}/{prefix}/{dump.name}"
            s3_download_to(location, tmp_path)
        remote_hash = sha256_of(tmp_path)
    if remote_hash != local:
        fail(f"remote copy mismatch for {location}: {remote_hash} != {local}")
    print(f"verified: {location} sha256 {remote_hash} matches local dump")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["yandex", "s3", "verify", "download", "prune"])
    parser.add_argument("--stamp", help="backup stamp, e.g. 20261128-0646 (default: latest)")
    parser.add_argument("--target", choices=["yandex", "s3"], help="required by verify, download, and prune")
    parser.add_argument("--output-dir", default=str(BACKUPS), help="download destination")
    parser.add_argument("--keep-days", type=int, default=30, help="days to retain backups for prune")
    parser.add_argument("--keep-min", type=int, default=10, help="minimum newest backups to retain for prune")
    parser.add_argument("--dry-run", action="store_true", help="show what would be uploaded or deleted")
    args = parser.parse_args()

    load_env()
    directory = Path(args.output_dir).expanduser()

    if args.action == "download":
        download(args.target or "s3", args.stamp, directory)
        return

    if args.action == "prune":
        if not args.target:
            fail("prune needs --target yandex|s3")
        removed = prune(args.target, args.keep_days, args.keep_min, args.dry_run)
        verb = "would delete" if args.dry_run else "deleted"
        print(f"prune complete: {verb} {len(removed)} files")
        return

    stamp = resolve_stamp(args.stamp, directory)

    if args.action == "verify":
        if not args.target:
            fail("verify needs --target yandex|s3")
        verify(args.target, stamp, directory)
        return

    files = collect(stamp, directory)
    if args.action == "yandex":
        locations = yandex_upload(files, args.dry_run)
    else:
        locations = s3_upload(files, args.dry_run)
    verb = "would upload" if args.dry_run else "uploaded"
    print(f"{verb} {len(locations)} files for {stamp}:")
    for location in locations:
        print(f"  {location}")
    print("note: the encryption key is deliberately NOT uploaded; keep it in a password manager.")


if __name__ == "__main__":
    main()
