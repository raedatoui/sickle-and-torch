#!/usr/bin/env python3
"""
send_reminders.py
==================
Email each backer in an unpaid-invoices CSV (from invoice-list-unpaid) a
reminder that their PayPal invoice is still unpaid, via a SEPARATE Mailgun
template (REMINDER_TEMPLATE = "shipping-invoice-reminder", hardcoded in
email_content.py) from the one invoice-send uses for the original
invoice-delivery email.

Usage:
    python scripts/send_reminders.py \
        --input outputs/unpaid_invoices_<date>.csv \
        --log outputs/reminder_log_<date>.csv \
        [--dry-run] [--limit N]

Every row in --input is eligible — invoice-list-unpaid has already filtered to
status=SENT, so there's no local status filter here (unlike send_emails.py).

STALENESS WARNING: this script does NOT re-check payment status against
PayPal before sending. If a backer pays between when you ran
invoice-list-unpaid and when you run this, they will still get a reminder.
Re-run invoice-list-unpaid immediately before invoice-send-reminders to
minimize that window, rather than reusing an old unpaid_invoices_*.csv.

De-dup: reads/writes its own reminder-log CSV (SEPARATE file from
send_emails.py's send-log, e.g. reminder_log_<date>.csv vs send_log_<date>.csv)
keyed the same way (invoice_id, else email) — so re-running this script is
safe, and a reminder send is never blocked by / doesn't collide with the
original invoice-delivery send log.

Config comes from a .env in the project root (see .env.example):
MAILGUN_DOMAIN / MAILGUN_API_KEY / MAILGUN_FROM / MAILGUN_REPLY_TO (shared with
invoice-send). The template itself is not env-configured — REMINDER_TEMPLATE
in email_content.py is hardcoded to "shipping-invoice-reminder", the template
name created in Mailgun's dashboard.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
from mailgun_client import MAILGUN_BASE, MailgunClient, MailgunConfig

from invoicing import APP_ROOT
from invoicing.email_content import REMINDER_SUBJECT, REMINDER_TEMPLATE, reminder_template_vars
from invoicing.io_csv import read_invoice_rows, read_send_log, write_send_log


def dedup_key(row: dict) -> str:
    """Same shape as send_emails.py's dedup_key — duplicated, not imported:
    every cli/*.py module in this repo is self-contained (no cli-to-cli
    imports), and this keeps send_reminders.py runnable in isolation."""
    return (row.get("invoice_id") or "").strip() or f"email:{(row.get('email') or '').strip()}"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--input", required=True, help="unpaid-invoices CSV from invoice-list-unpaid")
    ap.add_argument("--log", required=True, help="where to write the reminder-log CSV")
    ap.add_argument("--dry-run", action="store_true",
                    help="print intended sends; no Mailgun call")
    ap.add_argument("--limit", type=int, default=None,
                    help="only process the first N rows (testing)")
    args = ap.parse_args()

    input_path = Path(args.input)
    log_path = Path(args.log)

    if not input_path.exists():
        print(f"ERROR: input not found: {input_path}", file=sys.stderr)
        return 2

    rows = read_invoice_rows(input_path)
    eligible = rows[: args.limit] if args.limit is not None else rows
    limited = len(rows) - len(eligible)

    print(f"Input:    {input_path}")
    print(f"Log:      {log_path}")
    print(f"Rows:     {len(rows)} total, {len(eligible)} eligible"
          + (f", {limited} held by --limit" if limited else ""))
    print(f"Mode:     {'DRY RUN' if args.dry_run else 'LIVE'}")
    print()

    # ----- dry run: log what would be sent -------------------------------
    if args.dry_run:
        # Don't clobber a real send log: writing dry_run rows over it would
        # erase the 'sent' history the live de-dup relies on.
        existing_real = [r for r in read_send_log(log_path)
                         if (r.get("status") or "").strip() not in ("", "dry_run")]
        if existing_real:
            print(f"ERROR: {log_path} already holds {len(existing_real)} real send row(s); "
                  f"refusing to overwrite it in --dry-run. Use a different --log path.",
                  file=sys.stderr)
            return 2
        log_rows: list[dict] = []
        for r in eligible:
            v = reminder_template_vars(r)
            print(f"  [dry-run] → {r.get('name','')} <{r.get('email','')}>  "
                  f"template={REMINDER_TEMPLATE}  pay_url={v['pay_url']}  amount={v['amount']}")
            log_rows.append({
                "email": r.get("email", ""),
                "invoice_id": r.get("invoice_id", ""),
                "mailgun_id": "",
                "status": "dry_run",
                "error": "",
            })
        write_send_log(log_path, log_rows)
        print()
        print(f"Wrote {len(log_rows)} dry-run rows to {log_path}")
        return 0

    # ----- live run --------------------------------------------------------
    load_dotenv(APP_ROOT / ".env")
    try:
        cfg = MailgunConfig.from_env()
    except ValueError as e:
        print(f"ERROR: bad config — {e}", file=sys.stderr)
        return 2

    # De-dup against any prior log: keep history, skip already-sent recipients.
    # Keyed via dedup_key (invoice_id or email) so it round-trips the CSV.
    prior = read_send_log(log_path)
    results_by_id: dict[str, dict] = {dedup_key(r): r for r in prior}
    already_sent = {dedup_key(r) for r in prior if r.get("status") == "sent"}

    sent = errored = skipped_dup = 0
    timeout = httpx.Timeout(30.0, connect=10.0)
    with httpx.Client(base_url=MAILGUN_BASE, timeout=timeout) as http:
        mg = MailgunClient(http, cfg)
        for r in eligible:
            key = dedup_key(r)
            invoice_id = r.get("invoice_id", "")
            email = r.get("email", "")
            if key in already_sent:
                skipped_dup += 1
                print(f"  = {email:<32} already sent ({invoice_id or email}); skipping")
                continue

            try:
                mailgun_id = mg.send_template(
                    to_name=r.get("name", ""),
                    to_email=email,
                    subject=REMINDER_SUBJECT,
                    template=REMINDER_TEMPLATE,
                    variables=reminder_template_vars(r),
                )
                entry = {"email": email, "invoice_id": invoice_id,
                         "mailgun_id": mailgun_id, "status": "sent", "error": ""}
                sent += 1
                print(f"  ✓ {email:<32} {mailgun_id}")
            except Exception as e:  # noqa: BLE001 — log every row, keep going
                entry = {"email": email, "invoice_id": invoice_id,
                         "mailgun_id": "", "status": "error", "error": str(e)}
                errored += 1
                print(f"  ✗ {email:<32} ERROR: {e}", file=sys.stderr)

            results_by_id[key] = entry

    write_send_log(log_path, list(results_by_id.values()))

    print()
    print(f"Wrote {len(results_by_id)} rows to {log_path}")
    print(f"  sent:        {sent}")
    print(f"  skipped dup: {skipped_dup}")
    print(f"  errored:     {errored}")
    return 0 if errored == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
