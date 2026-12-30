#!/usr/bin/env python3
"""
generate_invoices.py
====================
Bill Kickstarter backers for post-campaign shipping by creating one PayPal
invoice each, then *sending* it with `send_to_recipient=false` so PayPal emails
nobody — we keep the returned `payer-view` link and deliver it ourselves via
send_emails.py.

Pipeline:
    generate_invoices.py            →  outputs/invoices_<timestamp>.csv
    generate_invoices.py --send     →  invoices CSV + emails sent per row
    send_emails.py                  →  outputs/send_log_<timestamp>.csv

Usage:
    python scripts/generate_invoices.py \
        --input inputs/backers.csv \
        --output outputs/invoices_2026-06-05.csv \
        [--send] [--log outputs/send_log_2026-06-05.csv] \
        [--dry-run] [--limit N]

--send emails the pay link via Mailgun right after each invoice is created, so
one command does the whole job (only rows that actually got an invoice are
emailed). Without it, this just writes the invoices CSV for send_emails.py.

--dry-run skips all PayPal/Mailgun calls and emits the same CSV with placeholder
invoice ids / pay urls, so the flow can be validated end-to-end without burning
real invoices or sending real email.

Invoice numbers are left to PayPal (auto-assigned, unique), so there's no dedup
— re-running creates a new invoice per row. Run it deliberately.

Config comes from a .env in the project root (see .env.example).
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import httpx
from dotenv import load_dotenv
from mailgun_client import MAILGUN_BASE, MailgunClient, MailgunConfig

from invoicing import APP_ROOT
from invoicing.email_content import INVOICE_TEMPLATE, SUBJECT, template_vars
from invoicing.io_csv import (
    Backer,
    BackerCSVError,
    read_backers,
    write_invoices,
    write_send_log,
)
from invoicing.paypal import PayPalClient, PayPalConfig


def default_log_path(output_path: Path) -> Path:
    """Where the send log goes when --send is used without --log."""
    name = output_path.name
    if "invoices" in name:
        return output_path.with_name(name.replace("invoices", "send_log"))
    return output_path.with_name(f"send_log_{name}")


def process(backers: list[Backer], paypal_client: PayPalClient | None,
            mg_client: MailgunClient | None, *, dry_run: bool,
            send: bool, delay: float = 0.0) -> tuple[list[dict], list[dict], dict]:
    """For each backer: create+send the PayPal invoice, then (when --send) email
    the pay link via Mailgun. Returns (invoice_rows, send_log_rows, stats).
    Per-row try/except — one failure never aborts the batch. `delay` seconds are
    slept between backers on a live run to stay under PayPal's velocity limits."""
    invoice_date = dt.date.today().isoformat()
    inv_rows: list[dict] = []
    log_rows: list[dict] = []
    stats = dict(created=0, errored=0, mailed=0, mail_errored=0)

    for i, backer in enumerate(backers, start=1):
        if delay and not dry_run and i > 1:
            time.sleep(delay)
        row = backer.to_csv_dict()
        row["amount"] = backer.amount_str

        # ---- invoice ----
        if dry_run:
            row.update(
                invoice_id=f"DRYRUN-{i}",
                invoice_number="",
                pay_url=f"https://example.com/dry/{i}",
                status="dry_run",
                error="",
            )
            stats["created"] += 1
            print(f"  [dry-run] {i:>3} {backer.email:<32} {backer.amount_str} USD")
        else:
            try:
                result = paypal_client.create_and_send(backer, invoice_date)
                row.update(
                    invoice_id=result.invoice_id,
                    invoice_number=result.invoice_number,
                    pay_url=result.pay_url,
                    status="created",
                    error="",
                )
                stats["created"] += 1
                print(f"  ✓ {i:>3} {backer.email:<32} {result.invoice_id}  → {result.pay_url}")
            except Exception as e:  # noqa: BLE001 — log every row, keep going
                row.update(invoice_id="", pay_url="", status="error", error=str(e))
                stats["errored"] += 1
                print(f"  ✗ {i:>3} {backer.email:<32} ERROR: {e}", file=sys.stderr)

        inv_rows.append(row)

        # ---- email (only when requested, and only if there's a pay link) ----
        if not send:
            continue
        if row["status"] not in ("created", "dry_run"):
            log_rows.append({"email": backer.email, "invoice_id": row.get("invoice_id", ""),
                             "mailgun_id": "", "status": "skipped", "error": "no invoice"})
            continue
        if dry_run:
            print(f"        ✉ [dry-run] → {backer.name} <{backer.email}>  pay_url={row['pay_url']}")
            log_rows.append({"email": backer.email, "invoice_id": row["invoice_id"],
                             "mailgun_id": "", "status": "dry_run", "error": ""})
            continue
        try:
            mailgun_id = mg_client.send_template(
                to_name=backer.name, to_email=backer.email, subject=SUBJECT,
                template=INVOICE_TEMPLATE, variables=template_vars(row))
            log_rows.append({"email": backer.email, "invoice_id": row["invoice_id"],
                             "mailgun_id": mailgun_id, "status": "sent", "error": ""})
            stats["mailed"] += 1
            print(f"        ✉ sent → {backer.email:<32} {mailgun_id}")
        except Exception as e:  # noqa: BLE001 — log every row, keep going
            log_rows.append({"email": backer.email, "invoice_id": row["invoice_id"],
                             "mailgun_id": "", "status": "error", "error": str(e)})
            stats["mail_errored"] += 1
            print(f"        ✉ ✗ {backer.email:<32} EMAIL ERROR: {e}", file=sys.stderr)

    return inv_rows, log_rows, stats


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--input", required=True, help="backers.csv to bill")
    ap.add_argument("--output", required=True, help="where to write the invoices CSV")
    ap.add_argument("--send", action="store_true",
                    help="email the pay link via Mailgun right after each invoice")
    ap.add_argument("--log", default=None,
                    help="send-log CSV path when --send (default: derived from --output)")
    ap.add_argument("--dry-run", action="store_true",
                    help="skip PayPal/Mailgun; emit placeholder invoice ids / pay urls")
    ap.add_argument("--limit", type=int, default=None,
                    help="only process the first N backers (testing)")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds to wait between backers on a live run, to stay "
                         "under PayPal's invoice velocity/risk limits (e.g. 3)")
    ap.add_argument("--debug", action="store_true",
                    help="print the full PayPal request (method, URL, JSON body) before each call")
    args = ap.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    log_path = (Path(args.log) if args.log else default_log_path(output_path)) if args.send else None

    if not input_path.exists():
        print(f"ERROR: input not found: {input_path}", file=sys.stderr)
        return 2

    # Load + validate everything up front; fail fast on a malformed file.
    try:
        backers = read_backers(input_path)
    except BackerCSVError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    if args.limit is not None:
        backers = backers[: args.limit]

    print(f"Input:   {input_path}")
    print(f"Output:  {output_path}")
    print(f"Backers: {len(backers)}")
    print(f"Send:    {'yes → ' + str(log_path) if args.send else 'no (invoices only)'}")
    if args.delay and not args.dry_run:
        print(f"Delay:   {args.delay}s between backers")
    print(f"Mode:    {'DRY RUN' if args.dry_run else 'LIVE'}")
    print()

    if args.dry_run:
        inv_rows, log_rows, stats = process(backers, None, None,
                                            dry_run=True, send=args.send)
        write_invoices(output_path, inv_rows)
        if args.send:
            write_send_log(log_path, log_rows)
    else:
        load_dotenv(APP_ROOT / ".env")
        try:
            cfg = PayPalConfig.from_env()
            mg_cfg = MailgunConfig.from_env() if args.send else None
        except ValueError as e:
            print(f"ERROR: bad config — {e}", file=sys.stderr)
            return 2
        # Invoicer (business) name shown on every invoice.
        cfg.invoicer_name = "Lore Play Press"
        print(f"PayPal env: {cfg.env}  ({cfg.base_url})")
        if args.send:
            print(f"Mailgun:    {mg_cfg.domain}  template={INVOICE_TEMPLATE}")
        print()
        timeout = httpx.Timeout(30.0, connect=10.0)
        # Both clients live for the whole run (different base_urls). Writing the
        # CSVs inside the context means a crash mid-batch still persists the
        # rows that already succeeded.
        with ExitStack() as stack:
            pp_http = stack.enter_context(httpx.Client(base_url=cfg.base_url, timeout=timeout))
            paypal_client = PayPalClient(pp_http, cfg, debug=args.debug)
            mg_client = None
            if args.send:
                mg_http = stack.enter_context(httpx.Client(base_url=MAILGUN_BASE, timeout=timeout))
                mg_client = MailgunClient(mg_http, mg_cfg)
            inv_rows, log_rows, stats = process(backers, paypal_client, mg_client,
                                                dry_run=False, send=args.send,
                                                delay=args.delay)
            write_invoices(output_path, inv_rows)
            if args.send:
                write_send_log(log_path, log_rows)

    print()
    print(f"Wrote {len(inv_rows)} rows to {output_path}")
    print(f"  created/dry_run:  {stats['created']}")
    print(f"  errored:          {stats['errored']}")
    if args.send:
        print(f"Send log → {log_path}")
        print(f"  emailed:          {stats['mailed']}")
        print(f"  email errored:    {stats['mail_errored']}")
    return 0 if (stats["errored"] == 0 and stats["mail_errored"] == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
