#!/usr/bin/env python3
"""
send_emails.py
==============
Deliver each PayPal pay link through our own Mailgun template (`invoice`) so
the recipient sees our branding and a CTA pointing at the invoice's payer-view
URL. PayPal itself never emails anyone (see generate_invoices.py).

Usage:
    python scripts/send_emails.py \
        --input outputs/invoices_<timestamp>.csv \
        --log outputs/send_log_<timestamp>.csv \
        [--dry-run] [--limit N]

Reads the invoices CSV produced by generate_invoices.py. Sends only rows with
status=created (also status=dry_run when --dry-run, so a dry invoices file can
be exercised end-to-end).

De-dup: on a live run we read an existing --log file first and skip any
invoice_id already marked `sent`, so re-running is safe.

Config comes from a .env in the project root (see .env.example).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
from mailgun_client import MAILGUN_BASE, MailgunClient, MailgunConfig

from invoicing import APP_ROOT
from invoicing.email_content import INVOICE_TEMPLATE, SUBJECT, template_vars
from invoicing.io_csv import read_invoice_rows, read_send_log, write_send_log


def select_rows(rows: list[dict], dry_run: bool) -> list[dict]:
    """Keep only rows we should send: status=created (+ dry_run if --dry-run)."""
    ok = {"created"}
    if dry_run:
        ok.add("dry_run")
    return [r for r in rows if (r.get("status") or "").strip() in ok]


def dedup_key(row: dict) -> str:
    """A stable key that round-trips through the send-log CSV columns, so a
    re-run recomputes the same key for the same recipient: invoice_id when
    present, else the email."""
    return (row.get("invoice_id") or "").strip() or f"email:{(row.get('email') or '').strip()}"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--input", required=True, help="invoices CSV from generate_invoices.py")
    ap.add_argument("--log", required=True, help="where to write the send-log CSV")
    ap.add_argument("--dry-run", action="store_true",
                    help="print intended sends; no Mailgun call")
    ap.add_argument("--limit", type=int, default=None,
                    help="only process the first N eligible rows (testing)")
    args = ap.parse_args()

    input_path = Path(args.input)
    log_path = Path(args.log)

    if not input_path.exists():
        print(f"ERROR: input not found: {input_path}", file=sys.stderr)
        return 2

    rows = read_invoice_rows(input_path)
    eligible_all = select_rows(rows, args.dry_run)
    # Compute skipped-by-status BEFORE --limit, or the count folds in rows the
    # limit dropped.
    skipped_status = len(rows) - len(eligible_all)
    eligible = eligible_all[: args.limit] if args.limit is not None else eligible_all
    limited = len(eligible_all) - len(eligible)

    print(f"Input:    {input_path}")
    print(f"Log:      {log_path}")
    print(f"Rows:     {len(rows)} total, {len(eligible)} eligible, "
          f"{skipped_status} skipped (status)" + (f", {limited} held by --limit" if limited else ""))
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
            v = template_vars(r)
            print(f"  [dry-run] → {r.get('name','')} <{r.get('email','')}>  "
                  f"template={INVOICE_TEMPLATE}  pay_url={v['pay_url']}  amount={v['amount']}")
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
                    subject=SUBJECT,
                    template=INVOICE_TEMPLATE,
                    variables=template_vars(r),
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
