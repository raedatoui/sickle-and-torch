#!/usr/bin/env python3
"""
list_unpaid_invoices.py
========================
Read-only: pull every PayPal invoice with status SENT or UNPAID (activated and
handed a payer-view link via invoice-generate, but not yet paid — PayPal moves
a SENT invoice to UNPAID once its due date passes) and write them to a CSV
that invoice-send-reminders reads.

"Unpaid" here means status is SENT or UNPAID — DRAFT, PARTIALLY_PAID, PAID,
MARKED_AS_PAID, CANCELLED, etc. are all excluded (not configurable; this
command has one job).

Usage:
    python scripts/list_unpaid_invoices.py
    python scripts/list_unpaid_invoices.py --out outputs/unpaid_invoices_2026-07-03.csv
    python scripts/list_unpaid_invoices.py --limit 5 --delay 0.5

No invoices are created, sent, updated, or cancelled — GET only.

Config comes from the project-root .env.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

from invoicing import APP_ROOT
from invoicing.io_csv import write_unpaid_invoices
from invoicing.paypal import PayPalClient, PayPalConfig, PayPalError

TARGET_STATUSES = {"SENT", "UNPAID"}


def _system_from_description(description: str) -> str:
    """Recover the game system from items[0].description, which
    create_invoice() (paypal.py) sets verbatim as f"Game system: {backer.system}"."""
    prefix = "Game system: "
    d = description or ""
    return d[len(prefix):] if d.startswith(prefix) else d


def _row_from_invoice(inv: dict) -> dict:
    """Map one full-GET invoice object (client.get_invoice()) to an
    UNPAID_INVOICE_FIELDS row."""
    detail = inv.get("detail") or {}
    metadata = detail.get("metadata") or {}
    payment_term = detail.get("payment_term") or {}
    recipients = inv.get("primary_recipients") or [{}]
    billing_info = (recipients[0] or {}).get("billing_info") or {}
    name = billing_info.get("name") or {}
    items = inv.get("items") or [{}]
    item0 = items[0] or {}
    amount = inv.get("amount") or {}
    due_amount = inv.get("due_amount") or {}

    return {
        "invoice_id": inv.get("id", ""),
        "invoice_number": detail.get("invoice_number", ""),
        "status": inv.get("status", ""),
        "name": name.get("full_name", ""),
        "email": billing_info.get("email_address", ""),
        "product": item0.get("name", ""),
        "system": _system_from_description(item0.get("description", "")),
        "amount": amount.get("value", ""),
        "due_amount": due_amount.get("value", ""),
        "currency": amount.get("currency_code", ""),
        "due_date": payment_term.get("due_date", ""),
        "pay_url": metadata.get("recipient_view_url", ""),
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None,
                    help="output CSV path (default: data/outputs/unpaid_invoices_<date>.csv)")
    ap.add_argument("--limit", type=int, default=None,
                    help="only fetch the first N unpaid invoices (testing)")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds between per-invoice GETs")
    args = ap.parse_args()

    load_dotenv(APP_ROOT / ".env")
    try:
        cfg = PayPalConfig.from_env()
    except ValueError as e:
        print(f"ERROR: bad config — {e}", file=sys.stderr)
        return 2

    today = dt.date.today().isoformat()
    out_path = Path(args.out) if args.out else APP_ROOT / "data" / "outputs" / f"unpaid_invoices_{today}.csv"

    print(f"PayPal env: {cfg.env}  ({cfg.base_url})")
    print(f"Output:     {out_path}")
    print()

    timeout = httpx.Timeout(30.0, connect=10.0)
    with httpx.Client(base_url=cfg.base_url, timeout=timeout) as http:
        client = PayPalClient(http, cfg)
        try:
            listed = client.list_invoices()
        except PayPalError as e:
            print(f"ERROR: could not list invoices — {e}", file=sys.stderr)
            return 1

        print(f"Found {len(listed)} invoice(s) on the account.")
        unpaid = [inv for inv in listed if (inv.get("status") or "").upper() in TARGET_STATUSES]
        print(f"{len(unpaid)} with status in {sorted(TARGET_STATUSES)}.")

        if args.limit is not None:
            unpaid = unpaid[: args.limit]

        rows: list[dict] = []
        failed = 0
        for i, inv in enumerate(unpaid, start=1):
            inv_id = inv.get("id", "")
            try:
                if args.delay and i > 1:
                    time.sleep(args.delay)
                full = client.get_invoice(inv_id)
                # Defensive re-check: status can change in the gap between the
                # list call and this GET (e.g. the backer paid seconds ago).
                if (full.get("status") or "").upper() not in TARGET_STATUSES:
                    print(f"  ~ {i:>3}/{len(unpaid)} {inv_id} status changed to "
                          f"{full.get('status')!r} since listing; skipping")
                    continue
                rows.append(_row_from_invoice(full))
                print(f"  ✓ {i:>3}/{len(unpaid)} {inv_id}")
            except PayPalError as e:
                failed += 1
                print(f"  ✗ {i:>3}/{len(unpaid)} {inv_id} GET failed ({e}); skipped",
                      file=sys.stderr)

    write_unpaid_invoices(out_path, rows)

    print()
    print(f"Wrote {len(rows)} unpaid invoice(s) → {out_path}")
    if failed:
        print(f"  {failed} invoice(s) skipped (GET failed)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
