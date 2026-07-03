#!/usr/bin/env python3
"""
send_one_email.py
=================
Send a SINGLE Mailgun email to one hard-coded recipient. No CSV, no PayPal —
just edit the RECIPIENT dict below and run it. Useful for testing the template
or one-off resends.

It reuses the same Mailgun client, template, and subject as the rest of the
pipeline (email_content.py + the shared mailgun-client package), so what you
see here matches a real --send.

Usage:
    python scripts/send_one_email.py            # actually send
    python scripts/send_one_email.py --dry-run  # print what would send, no call

Config (Mailgun domain/key/from/template) comes from the project-root .env.
"""

from __future__ import annotations

import argparse
import sys

import httpx
from dotenv import load_dotenv
from mailgun_client import MAILGUN_BASE, MailgunClient, MailgunConfig

from invoicing import APP_ROOT
from invoicing.email_content import INVOICE_TEMPLATE, SUBJECT, template_vars

# ---------------------------------------------------------------------------
# EDIT ME — the one recipient + the template variables to render.
# These are the fields the email template uses (see email_content.template_vars).
# ---------------------------------------------------------------------------
RECIPIENT = {
    "amount": "7.50",
    "invoice_number": "ST-0001",
    "name": "Ada Example",
    "pay_url": "https://example.com/pay/#INV-1",
    "product": "Rulebook",
    "system": "5E",
    "email": "ada@example.com"
}

# Leave None to use SUBJECT from invoicing/email_content.py; set a string to override.
SUBJECT_OVERRIDE: str | None = None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true",
                    help="print what would be sent; no Mailgun call")
    args = ap.parse_args()

    subject = SUBJECT_OVERRIDE or SUBJECT
    variables = template_vars(RECIPIENT)

    print(f"To:       {RECIPIENT['name']} <{RECIPIENT['email']}>")
    print(f"Subject:  {subject}")
    print(f"Vars:     {variables}")
    print(f"Mode:     {'DRY RUN' if args.dry_run else 'LIVE'}")
    print()

    if args.dry_run:
        print("[dry-run] nothing sent.")
        return 0

    load_dotenv(APP_ROOT / ".env")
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
                to_name=RECIPIENT["name"], to_email=RECIPIENT["email"],
                subject=subject, template=INVOICE_TEMPLATE, variables=variables)
        except Exception as e:  # noqa: BLE001
            print(f"✗ send failed: {e}", file=sys.stderr)
            return 1

    print(f"✓ sent → {RECIPIENT['email']}  {mailgun_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
