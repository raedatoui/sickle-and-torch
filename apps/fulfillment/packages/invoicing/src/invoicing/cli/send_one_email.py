#!/usr/bin/env python3
"""
send_one_email.py
=================
Send a SINGLE Mailgun email to one recipient. No CSV, no PayPal —
just set the RECIPIENT_* values in .env and run it. Useful for testing the template
or one-off resends.

It reuses the same Mailgun client, template, and subject as the rest of the
pipeline (email_content.py + the shared mailgun-client package), so what you
see here matches a real --send.

Usage:
    python scripts/send_one_email.py            # actually send
    python scripts/send_one_email.py --dry-run  # print what would send, no call

Config (the recipient and the Mailgun domain/key/from) comes from the project-root .env.
"""

from __future__ import annotations

import argparse
import os
import sys

import httpx
from dotenv import load_dotenv
from mailgun_client import MAILGUN_BASE, MailgunClient, MailgunConfig

from invoicing import APP_ROOT
from invoicing.email_content import INVOICE_TEMPLATE, SUBJECT, template_vars

# The fields the email template uses (see email_content.template_vars), plus the address.
# Each one is RECIPIENT_<FIELD> in .env.
RECIPIENT_FIELDS = ("email", "name", "product", "system", "amount", "invoice_number", "pay_url")

# Leave None to use SUBJECT from invoicing/email_content.py; set a string to override.
SUBJECT_OVERRIDE: str | None = None


def recipient_from_env() -> dict[str, str]:
    recipient = {field: os.environ.get(f"RECIPIENT_{field.upper()}", "").strip() for field in RECIPIENT_FIELDS}
    missing = [f"RECIPIENT_{field.upper()}" for field, value in recipient.items() if not value]
    if missing:
        raise ValueError(f"missing required env vars: {', '.join(missing)}")
    return recipient


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true",
                    help="print what would be sent; no Mailgun call")
    args = ap.parse_args()

    subject = SUBJECT_OVERRIDE or SUBJECT
    load_dotenv(APP_ROOT / ".env")
    try:
        recipient = recipient_from_env()
    except ValueError as e:
        print(f"ERROR: bad config — {e}", file=sys.stderr)
        return 2
    variables = template_vars(recipient)

    print(f"To:       {recipient['name']} <{recipient['email']}>")
    print(f"Subject:  {subject}")
    print(f"Vars:     {variables}")
    print(f"Mode:     {'DRY RUN' if args.dry_run else 'LIVE'}")
    print()

    if args.dry_run:
        print("[dry-run] nothing sent.")
        return 0

    try:
        cfg = MailgunConfig.from_env()
    except ValueError as e:
        print(f"ERROR: bad config — {e}", file=sys.stderr)
        return 2

    print(f"Mailgun:  {cfg.domain}  template={INVOICE_TEMPLATE}")
    timeout = httpx.Timeout(30.0, connect=10.0)
    with httpx.Client(base_url=MAILGUN_BASE, timeout=timeout) as http:
        mg = MailgunClient(http, cfg)
        try:
            mailgun_id = mg.send_template(
                to_name=recipient["name"], to_email=recipient["email"],
                subject=subject, template=INVOICE_TEMPLATE, variables=variables)
        except Exception as e:  # noqa: BLE001
            print(f"✗ send failed: {e}", file=sys.stderr)
            return 1

    print(f"✓ sent → {recipient['email']}  {mailgun_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
