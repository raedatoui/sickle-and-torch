"""
send_delivery_links.py
======================
Read a bundle-assignments CSV and, for each recipient, generate a fresh GCS
V4 signed download link, then email it via Mailgun using a *stored* template
that lives on Mailgun (same pattern as main.py / tester.py).

Input CSV (default: bundle_assignments.csv from the fulfillment pipeline)
must have these columns:

    Email, Zip filename, Backer name

The Mailgun-hosted template should reference these Handlebars variables —
the script passes them per-row via v:<name> form fields (the mechanism
confirmed to actually substitute into a stored template body — see the
shared mailgun-client package for why):

    {{ name }}            — Backer name
    {{ download_link }}   — Generated V4 signed URL
    {{ zip_filename }}    — Zip filename
    {{ expires_at }}      — ISO-8601 UTC expiry timestamp

Auth: MAILGUN_API_KEY from .env or the environment.
GCS:  gcloud Application Default Credentials + impersonation of --signer-email.

Usage:
    python send_delivery_links.py \\
        --csv "/path/to/Digital bundles - bundle_assignments.csv" \\
        --template "sickle & torch delivery" \\
        --bucket 'gs://loreplaypress-downloads/sickle&torch' \\
        --signer-email url-signer@api-project-992432653598.iam.gserviceaccount.com \\
        --expiry 7d

    python send_delivery_links.py --csv ... --template ... --bucket ... --dry-run
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import httpx
from dotenv import load_dotenv
from mailgun_client import MAILGUN_BASE, MailgunClient, MailgunConfig, MailgunError

from digital_downloads import APP_ROOT

load_dotenv(APP_ROOT / ".env")

# --- Defaults --------------------------------------------------------------

# Default to the gitignored PII export under data/inputs/, but the user normally
# passes --csv pointing at the latest BackerKit-driven export.
DEFAULT_CSV = APP_ROOT / "data" / "inputs" / "bundle_assignments.csv"

MAILGUN_DOMAIN = "sickleandtorch.com"
DEFAULT_FROM = "Sickle & Torch<mob@sickleandtorch.com>"
DEFAULT_SUBJECT = "Your Sickle & Torch books are ready"

DEFAULT_EXPIRY = "7d"          # V4 signed URLs max out at 7 days.
MAX_EXPIRY_SECONDS = 7 * 24 * 60 * 60
DEFAULT_PREFIX = "sickle-and-torch/"


# --- GCS signing -----------------------------------------------------------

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


def split_bucket_url(bucket_arg: str, prefix_arg: str | None) -> tuple[str, str]:
    """Accept either 'name' or 'gs://name/prefix' and return (bucket_name, prefix)."""
    if bucket_arg.startswith("gs://"):
        rest = bucket_arg[len("gs://"):]
        if "/" in rest:
            bucket_name, url_prefix = rest.split("/", 1)
            if url_prefix and not url_prefix.endswith("/"):
                url_prefix += "/"
        else:
            bucket_name, url_prefix = rest, ""
        prefix = prefix_arg if prefix_arg is not None else url_prefix
    else:
        bucket_name = bucket_arg
        prefix = prefix_arg if prefix_arg is not None else DEFAULT_PREFIX
    return bucket_name, prefix


def get_storage_client_and_signer(signer_email: str | None):
    """Return (storage_client, impersonated_credentials_or_None)."""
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


def sign_url(bucket, prefix: str, zip_name: str,
             expiration: dt.timedelta, signing_creds) -> str:
    object_name = f"{prefix}{zip_name}"
    blob = bucket.blob(object_name)
    return blob.generate_signed_url(
        version="v4",
        expiration=expiration,
        method="GET",
        response_disposition=f'attachment; filename="{zip_name}"',
        credentials=signing_creds,
    )


# --- Main ------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--csv", default=str(DEFAULT_CSV),
                    help=f"Bundle-assignments CSV path (default: {DEFAULT_CSV}).")
    ap.add_argument("--template", required=True,
                    help="Name of the Mailgun-hosted stored template to use. "
                         "Reference variables in it as {{ name }}, {{ download_link }}, "
                         "{{ zip_filename }}, {{ expires_at }}.")
    ap.add_argument("--bucket", required=True,
                    help="GCS bucket — bare name or gs://bucket/prefix URL.")
    ap.add_argument("--prefix", default=None,
                    help=f"Object prefix inside the bucket "
                         f"(default: {DEFAULT_PREFIX!r}, or whatever follows the bucket "
                         f"in a gs://bucket/prefix URL).")
    ap.add_argument("--signer-email", default=None,
                    help="Service account email to impersonate for signing. "
                         "Required when ADC is a user account; you must have "
                         "roles/iam.serviceAccountTokenCreator on it.")
    ap.add_argument("--expiry", default=DEFAULT_EXPIRY,
                    help=f"Signed URL lifetime (e.g. '5m', '2h', '7d'). "
                         f"Max 7d. Default {DEFAULT_EXPIRY}.")
    ap.add_argument("--from", dest="mail_from", default=DEFAULT_FROM,
                    help=f"From address (default: {DEFAULT_FROM!r}).")
    ap.add_argument("--subject", default=DEFAULT_SUBJECT,
                    help=f"Subject line (default: {DEFAULT_SUBJECT!r}).")
    ap.add_argument("--sleep", type=float, default=0.0,
                    help="Seconds to sleep between sends (gentle throttling). Default 0.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print what would be sent; don't hit Mailgun or sign URLs.")
    args = ap.parse_args()

    # Validate expiry
    try:
        expiration = parse_duration(args.expiry)
    except (ValueError, KeyError):
        print(f"ERROR: could not parse --expiry={args.expiry!r}. Use e.g. '5m', '2h', '7d'.",
              file=sys.stderr)
        return 2
    if expiration.total_seconds() < 1 or expiration.total_seconds() > MAX_EXPIRY_SECONDS:
        print(f"ERROR: --expiry must be between 1s and 7d (V4 limit). Got {args.expiry!r}.",
              file=sys.stderr)
        return 2

    bucket_name, prefix = split_bucket_url(args.bucket, args.prefix)

    api_key = os.getenv("MAILGUN_API_KEY")
    if not api_key and not args.dry_run:
        print("ERROR: MAILGUN_API_KEY not set (check your .env).", file=sys.stderr)
        return 2

    csv_path = Path(args.csv)
    if not csv_path.exists():
        print(f"ERROR: CSV not found: {csv_path}", file=sys.stderr)
        return 2

    with csv_path.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    required_cols = {"Email", "Zip filename", "Backer name"}
    if rows and not required_cols.issubset(rows[0].keys()):
        print(f"ERROR: CSV must have columns: {sorted(required_cols)}.", file=sys.stderr)
        print(f"       Got: {list(rows[0].keys())}", file=sys.stderr)
        return 2

    missing_zip = [r for r in rows if not (r.get("Zip filename") or "").strip()]
    missing_email = [r for r in rows if not (r.get("Email") or "").strip()]
    deliverable = [r for r in rows
                   if (r.get("Email") or "").strip()
                   and (r.get("Zip filename") or "").strip()]

    expires_at = (dt.datetime.now(dt.UTC) + expiration).replace(microsecond=0).isoformat()

    print(f"CSV:           {csv_path}")
    print(f"Template:      {args.template}  (hosted on Mailgun)")
    print(f"From:          {args.mail_from}")
    print(f"Subject:       {args.subject}")
    print(f"Bucket:        gs://{bucket_name}/{prefix}")
    print(f"Signer:        {args.signer_email or '(default ADC — must be a service account)'}")
    print(f"Expiry:        {args.expiry}  (~{int(expiration.total_seconds())}s, expires {expires_at})")
    print(f"Mode:          {'DRY RUN' if args.dry_run else 'LIVE'}")
    print(f"Rows:          {len(rows)} total, {len(deliverable)} deliverable")
    if missing_zip:
        print(f"               ({len(missing_zip)} skipped — no Zip filename)")
    if missing_email:
        print(f"               ({len(missing_email)} skipped — no Email)")
    print()

    # Set up GCS + Mailgun once; reuse across rows. Cache URL per unique zip so
    # we sign each blob at most once even though we email per recipient.
    bucket = None
    signing_creds = None
    mg: MailgunClient | None = None

    url_cache: dict[str, str] = {}
    sent = 0
    failed: list[tuple[str, str]] = []

    with ExitStack() as stack:
        if not args.dry_run:
            client, signing_creds = get_storage_client_and_signer(args.signer_email)
            bucket = client.bucket(bucket_name)
            if not bucket.exists():
                print(f"ERROR: bucket gs://{bucket_name} does not exist or is inaccessible.",
                      file=sys.stderr)
                return 2

            mg_http = stack.enter_context(
                httpx.Client(base_url=MAILGUN_BASE, timeout=httpx.Timeout(30.0, connect=10.0))
            )
            mg = MailgunClient(mg_http, MailgunConfig(
                domain=MAILGUN_DOMAIN, api_key=api_key, from_addr=args.mail_from,
            ))

        for i, row in enumerate(deliverable, 1):
            email = row["Email"].strip()
            name = (row.get("Backer name") or "").strip()
            zip_filename = row["Zip filename"].strip()

            # Sign (or pull from cache).
            if args.dry_run:
                download_link = "(dry-run — URL not generated)"
            else:
                if zip_filename not in url_cache:
                    try:
                        url_cache[zip_filename] = sign_url(
                            bucket, prefix, zip_filename, expiration, signing_creds,
                        )
                    except Exception as e:
                        failed.append((email, f"sign error for {zip_filename!r}: {e}"))
                        print(f"  ✗ {i:>3}/{len(deliverable)}  → {email}  SIGN ERROR: {e}")
                        continue
                download_link = url_cache[zip_filename]

            variables = {
                "name": name,
                "download_link": download_link,
                "zip_filename": zip_filename,
                "expires_at": expires_at,
            }

            if args.dry_run:
                print(f"  [dry-run] {i:>3}/{len(deliverable)}  → {email:<35} "
                      f"({name})  zip={zip_filename}")
                continue

            print(json.dumps(variables))
            try:
                mailgun_id = mg.send_template(
                    to_name=name, to_email=email, subject=args.subject,
                    template=args.template, variables=variables,
                )
            except MailgunError as e:
                print(f"  ✗ {i:>3}/{len(deliverable)}  → {email}  ERROR: {e}")
                failed.append((email, str(e)))
                continue

            sent += 1
            print(f"  ✓ {i:>3}/{len(deliverable)}  → {email}  ({mailgun_id})")

            if args.sleep > 0 and i < len(deliverable):
                time.sleep(args.sleep)

    print()
    print(f"Sent:          {sent}")
    print(f"Failed:        {len(failed)}")
    print(f"Unique bundles signed: {len(url_cache)}")
    if failed:
        print()
        print("Failures:")
        for email, msg in failed:
            print(f"  {email}: {msg}")

    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
