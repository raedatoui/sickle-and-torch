#!/usr/bin/env python3
"""
upload_bundles_to_gcs.py
========================
Upload the bundle zips produced by build_digital_bundles.py to a Google Cloud
Storage bucket and generate one V4 signed URL per unique bundle, then emit a
mail-merge-ready CSV joining each backer's email to their signed URL.

Pipeline:
    build_digital_bundles.py   →  ZIPs + bundle_assignments.csv
    upload_bundles_to_gcs.py   →  uploaded blobs + delivery_assignments.csv

Signed URLs are V4 (max lifetime 7 days). One URL is generated per *bundle*,
so every backer assigned to the same bundle in bundle_assignments.csv shares
the same URL — fine for this kind of fulfillment blast, and keeps the link
list short.

Authentication:
    Uses gcloud Application Default Credentials. Run:
        gcloud auth application-default login

    A user account ADC has no private key, so signing requires impersonating
    a service account that you have the `roles/iam.serviceAccountTokenCreator`
    role on. Pass that service account's email with --signer-email.

    (If you switch to a service account JSON key later, ADC will pick it up
    via GOOGLE_APPLICATION_CREDENTIALS and the signer-email flag becomes
    optional.)

Dependencies:
    pip install google-cloud-storage google-auth

Usage:
    # Positional: the folder of zips to upload.
    # --bucket accepts either a bare name or a gs://bucket/prefix URL.
    python3 upload_bundles_to_gcs.py /path/to/bundles \
        --bucket gs://loreplaypress-downloads/sickle\\&torch \
        --signer-email url-signer@my-project.iam.gserviceaccount.com \
        --expiry 5m

    python3 upload_bundles_to_gcs.py --bucket sickle-and-torch-fulfillment --dry-run
    python3 upload_bundles_to_gcs.py --bucket ... --expiry 3d
    python3 upload_bundles_to_gcs.py --bucket ... --prefix sickle-and-torch/2026-05/
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import sys
from collections import defaultdict
from pathlib import Path

from digital_downloads import APP_ROOT

# ---------------------------------------------------------------------------
# Defaults — keep in lockstep with build_digital_bundles.py output layout.
# ---------------------------------------------------------------------------

DEFAULT_BUNDLES_DIR = APP_ROOT / "data" / "outputs" / "zips" / "bundles"
DEFAULT_MAPPING_CSV = DEFAULT_BUNDLES_DIR / "bundle_assignments.csv"
DEFAULT_DELIVERY_CSV = DEFAULT_BUNDLES_DIR / "delivery_assignments.csv"

DEFAULT_EXPIRY = "7d"          # V4 signed URLs max out at 7 days.
MAX_EXPIRY_SECONDS = 7 * 24 * 60 * 60
DEFAULT_PREFIX = "sickle-and-torch/"


def parse_duration(s: str) -> dt.timedelta:
    """Parse '5m', '2h', '3d', or a bare integer (seconds) into a timedelta."""
    s = (s or "").strip().lower()
    if not s:
        raise ValueError("empty duration")
    unit = s[-1]
    if unit in "smhd":
        num = float(s[:-1])
        mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        return dt.timedelta(seconds=num * mult)
    return dt.timedelta(seconds=float(s))


def md5_of(path: Path, chunk: int = 1024 * 1024) -> str:
    """Return the hex md5 of a file — used to skip uploads that are already in sync."""
    h = hashlib.md5()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def b64_md5(hexdigest: str) -> str:
    """GCS reports md5_hash as base64; convert from hex for comparison."""
    import base64
    return base64.b64encode(bytes.fromhex(hexdigest)).decode("ascii")


def load_mapping(csv_path: Path) -> tuple[list[dict], list[str]]:
    """Read the email→zip mapping CSV; return rows and the ordered set of zip filenames."""
    with csv_path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    seen: dict[str, None] = {}
    for r in rows:
        seen.setdefault(r["Zip filename"], None)
    return rows, list(seen)


def get_storage_client_and_signer(signer_email: str | None):
    """
    Returns (storage_client, signing_credentials_or_None).

    If signer_email is given we build impersonated credentials so that V4
    signing works under user ADC. Otherwise we let the storage client try to
    sign with whatever ADC produced (works when ADC is a service account JSON
    key, fails noisily when ADC is a user account).
    """
    try:
        from google.auth import default as auth_default
        from google.cloud import storage
    except ImportError as e:
        print("ERROR: google-cloud-storage is not installed.", file=sys.stderr)
        print("       Install with: pip install google-cloud-storage google-auth", file=sys.stderr)
        raise SystemExit(2) from e

    source_creds, project = auth_default()
    client = storage.Client(credentials=source_creds, project=project)

    if not signer_email:
        return client, None

    from google.auth import impersonated_credentials
    target_creds = impersonated_credentials.Credentials(
        source_credentials=source_creds,
        target_principal=signer_email,
        target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
        lifetime=3600,
    )
    return client, target_creds


def upload_if_changed(blob, local_path: Path, dry_run: bool) -> str:
    """
    Upload local_path to `blob` if the blob is missing or its md5 differs.
    Returns one of: 'uploaded', 'skipped' (already in sync), 'dry-run'.
    """
    blob.reload(timeout=30) if blob.exists() else None
    if blob.exists() and blob.md5_hash:
        local_b64 = b64_md5(md5_of(local_path))
        if blob.md5_hash == local_b64:
            return "skipped"

    if dry_run:
        return "dry-run"

    blob.upload_from_filename(str(local_path), timeout=600)
    return "uploaded"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("bundles_dir", nargs="?", default=str(DEFAULT_BUNDLES_DIR),
                    help="Directory containing the bundle zip files (positional).")
    ap.add_argument("--bucket", required=True,
                    help="GCS bucket name, or a gs://bucket/prefix URL (must already exist).")
    ap.add_argument("--prefix", default=None,
                    help=f"Object-name prefix inside the bucket. Defaults to {DEFAULT_PREFIX!r}, "
                         f"or whatever follows the bucket in a gs://bucket/prefix URL passed to --bucket.")
    ap.add_argument("--mapping-csv", default=None,
                    help="bundle_assignments.csv (default: <bundles_dir>/bundle_assignments.csv).")
    ap.add_argument("--out-csv", default=None,
                    help="Where to write the mail-merge CSV (default: <bundles_dir>/delivery_assignments.csv).")
    ap.add_argument("--signer-email", default=None,
                    help="Service account email to impersonate for signing. "
                         "Required when ADC is a user account; you must have "
                         "roles/iam.serviceAccountTokenCreator on it.")
    ap.add_argument("--expiry", default=DEFAULT_EXPIRY,
                    help="Signed URL lifetime (e.g. '5m', '2h', '7d'). "
                         f"Max 7d — V4 signed URL limit. Default {DEFAULT_EXPIRY}.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Don't upload or generate URLs; print plan only.")
    ap.add_argument("--skip-upload", action="store_true",
                    help="Don't upload anything; just regenerate signed URLs against the "
                         "blobs already in the bucket and rewrite the delivery CSV. "
                         "Use when URLs have expired but the zips haven't changed.")
    ap.add_argument("--only", help="Comma-separated zip filenames to limit to (testing).")
    args = ap.parse_args()

    # Accept --bucket as either "name" or "gs://name/prefix/..."
    bucket_arg = args.bucket
    cli_prefix = args.prefix
    if bucket_arg.startswith("gs://"):
        rest = bucket_arg[len("gs://"):]
        if "/" in rest:
            bucket_name, url_prefix = rest.split("/", 1)
            if url_prefix and not url_prefix.endswith("/"):
                url_prefix += "/"
        else:
            bucket_name, url_prefix = rest, ""
        bucket_arg = bucket_name
        if cli_prefix is None:
            cli_prefix = url_prefix
    if cli_prefix is None:
        cli_prefix = DEFAULT_PREFIX
    args.bucket = bucket_arg
    args.prefix = cli_prefix

    try:
        expiration = parse_duration(args.expiry)
    except (ValueError, KeyError):
        print(f"ERROR: could not parse --expiry={args.expiry!r}. Use e.g. '5m', '2h', '7d'.",
              file=sys.stderr)
        return 2
    if expiration.total_seconds() < 1 or expiration.total_seconds() > MAX_EXPIRY_SECONDS:
        print(f"ERROR: --expiry must be between 1s and 7d (V4 signed URL limit). Got {args.expiry!r}.",
              file=sys.stderr)
        return 2

    bundles_dir = Path(args.bundles_dir)
    mapping_csv = Path(args.mapping_csv) if args.mapping_csv else bundles_dir / "bundle_assignments.csv"
    out_csv = Path(args.out_csv) if args.out_csv else bundles_dir / "delivery_assignments.csv"

    if not mapping_csv.exists():
        print(f"ERROR: mapping CSV not found: {mapping_csv}", file=sys.stderr)
        print("       Run build_digital_bundles.py first.", file=sys.stderr)
        return 2

    rows, zip_names = load_mapping(mapping_csv)
    if args.only:
        wanted = set(args.only.split(","))
        zip_names = [z for z in zip_names if z in wanted]
        rows = [r for r in rows if r["Zip filename"] in wanted]

    # Verify every zip exists on disk before talking to GCS.
    # Skipped in --skip-upload mode: we're only re-signing existing blobs,
    # so the local files don't need to be present.
    if not args.skip_upload:
        missing_local = [z for z in zip_names if not (bundles_dir / z).exists()]
        if missing_local:
            print("ERROR: missing local zip files:", file=sys.stderr)
            for z in missing_local:
                print(f"  {bundles_dir / z}", file=sys.stderr)
            return 2

    # Group recipients by zip so we can report counts.
    recipients_by_zip: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        recipients_by_zip[r["Zip filename"]].append(r)

    print(f"Bucket:        gs://{args.bucket}/{args.prefix}")
    print(f"Bundles dir:   {bundles_dir}")
    print(f"Mapping CSV:   {mapping_csv}")
    print(f"Out CSV:       {out_csv}")
    print(f"Expiry:        {args.expiry}  ({int(expiration.total_seconds())}s)")
    print(f"Signer:        {args.signer_email or '(default ADC — must be a service account)'}")
    mode = "DRY RUN" if args.dry_run else ("SIGN ONLY (no upload)" if args.skip_upload else "LIVE")
    print(f"Mode:          {mode}")
    print()

    client, signing_creds = (None, None)
    if not args.dry_run:
        client, signing_creds = get_storage_client_and_signer(args.signer_email)
        bucket = client.bucket(args.bucket)
        if not bucket.exists():
            print(f"ERROR: bucket gs://{args.bucket} does not exist or is inaccessible.", file=sys.stderr)
            return 2
    else:
        bucket = None

    expires_at = dt.datetime.now(dt.UTC) + expiration

    # zip filename -> signed URL (or None in dry-run)
    url_by_zip: dict[str, str | None] = {}

    missing_blobs: list[str] = []

    for zip_name in zip_names:
        local_path = bundles_dir / zip_name
        object_name = f"{args.prefix}{zip_name}"
        size_mb = (local_path.stat().st_size / (1024 * 1024)) if local_path.exists() else 0.0
        recipient_count = len(recipients_by_zip[zip_name])

        if args.dry_run:
            url_by_zip[zip_name] = None
            print(f"  [dry-run] {zip_name}  {size_mb:6.1f} MB  {recipient_count:>3} recipients  → gs://{args.bucket}/{object_name}")
            continue

        blob = bucket.blob(object_name)

        if args.skip_upload:
            if not blob.exists():
                # Don't sign a URL pointing at nothing.
                missing_blobs.append(f"gs://{args.bucket}/{object_name}")
                url_by_zip[zip_name] = None
                print(f"  ! {zip_name}  {recipient_count:>3} recipients  (blob NOT in bucket — skipped)")
                continue
            status = "sign-only"
        else:
            status = upload_if_changed(blob, local_path, dry_run=False)

        signed_url = blob.generate_signed_url(
            version="v4",
            expiration=expiration,
            method="GET",
            response_disposition=f'attachment; filename="{zip_name}"',
            credentials=signing_creds,           # None → use client default
        )
        url_by_zip[zip_name] = signed_url

        marker = {"uploaded": "↑", "skipped": "=", "sign-only": "~", "dry-run": "·"}[status]
        print(f"  {marker} {zip_name}  {size_mb:6.1f} MB  {recipient_count:>3} recipients  ({status})")

    # ----- write the delivery CSV ------------------------------------------------
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    expires_iso = expires_at.replace(microsecond=0).isoformat()

    delivery_rows = []
    for r in rows:
        zip_name = r["Zip filename"]
        delivery_rows.append({
            "Email":       r["Email"],
            "Backer name": r["Backer name"],
            "Zip filename": zip_name,
            "Signed URL":  url_by_zip.get(zip_name, "") or "",
            "Expires at":  expires_iso if not args.dry_run else "",
        })
    delivery_rows.sort(key=lambda r: (r["Zip filename"], r["Backer name"].lower(), r["Email"].lower()))

    if not args.dry_run:
        with out_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["Email", "Backer name", "Zip filename", "Signed URL", "Expires at"])
            w.writeheader()
            w.writerows(delivery_rows)

    if not args.dry_run:
        signed = [(z, url_by_zip[z]) for z in zip_names if url_by_zip.get(z)]
        if signed:
            print()
            print("Signed URLs:")
            for z, url in signed:
                print(f"  {z}: {url}")

    print()
    print(f"Bundles processed: {len(zip_names)}")
    print(f"Backer rows:       {len(delivery_rows)}")
    if not args.dry_run:
        print(f"Delivery CSV:      {out_csv}")
        print(f"URLs expire at:    {expires_iso}")
        if args.skip_upload:
            print("Mode:              sign-only (no uploads performed)")
    else:
        print("(dry run — no uploads, no URLs, no CSV written)")

    if missing_blobs:
        print()
        print(f"WARNING — {len(missing_blobs)} blob(s) not found in the bucket; their rows in the "
              f"delivery CSV have an empty Signed URL:")
        for b in missing_blobs:
            print(f"  {b}")
        print("  (Run without --skip-upload to upload them, then re-sign.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
