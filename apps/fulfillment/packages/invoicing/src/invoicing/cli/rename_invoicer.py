#!/usr/bin/env python3
"""
rename_invoicer.py
==================
Fetch every invoice on the PayPal account and rewrite the invoicer business name
(invoicer.name.business_name) on each one.

Caveats — read before running:
  * PayPal's update is a FULL-OBJECT replace, so we GET each invoice, change the
    one field, and PUT the whole thing back.
  * Only editable statuses can be changed. DRAFT works reliably; SENT often
    works; PAID / CANCELLED / REFUNDED will be rejected by PayPal (logged, not
    fatal). Default scope is DRAFT only — widen with --status.
  * The per-invoice business name may still be overridden on display by your
    PayPal account's registered business/store name. To change the merchant name
    your customers see going forward, also update it in
    PayPal → Account Settings → Business Profile.
  * Updating does NOT re-notify recipients.

Usage:
    # See what WOULD change (no writes), draft invoices only:
    python scripts/rename_invoicer.py --new-name "Sickle & Torch"

    # Actually apply it:
    python scripts/rename_invoicer.py --new-name "Sickle & Torch" --apply

    # Widen scope / throttle / cap:
    python scripts/rename_invoicer.py --new-name "Sickle & Torch" \
        --status DRAFT,SENT --apply --delay 1 --limit 50

    --status accepts a comma list of PayPal statuses, or ALL.

Config comes from the project-root .env (same as the other scripts).
"""

from __future__ import annotations

import argparse
import sys
import time

import httpx
from dotenv import load_dotenv

from invoicing import APP_ROOT
from invoicing.paypal import PayPalClient, PayPalConfig, PayPalError

# Server-managed fields we must NOT send back in a PUT (PayPal computes these).
READ_ONLY_TOP = {
    "links", "amount", "due_amount", "payments", "refunds",
    "metadata", "status", "parent_id", "recipient_view_url",
}


def business_name_of(inv: dict) -> str:
    # The per-invoice "Invoicing Business name" field is invoicer.business_name
    # (NOT invoicer.name.business_name — that's a person's name object).
    return ((inv.get("invoicer") or {}).get("business_name") or "")


def set_business_name(inv: dict, new_name: str) -> dict:
    """Return a PUT-ready body: the full invoice minus read-only fields, with
    invoicer.business_name set to new_name. This is the field the dashboard
    labels "Invoicing Business name"; when empty PayPal shows the account's
    legal business name instead."""
    body = {k: v for k, v in inv.items() if k not in READ_ONLY_TOP}
    invoicer = dict(body.get("invoicer") or {})
    invoicer["business_name"] = new_name
    body["invoicer"] = invoicer
    return body


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--new-name", required=True,
                    help="the business name to set on every matched invoice")
    ap.add_argument("--status", default="DRAFT",
                    help="comma list of statuses to touch, or ALL (default: DRAFT)")
    ap.add_argument("--apply", action="store_true",
                    help="actually PUT the change (default: dry-run, no writes)")
    ap.add_argument("--limit", type=int, default=None,
                    help="only process the first N matched invoices")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds between updates on an --apply run")
    ap.add_argument("--debug", action="store_true",
                    help="print each PayPal request (method, URL, body)")
    args = ap.parse_args()

    want = None if args.status.strip().upper() == "ALL" else {
        s.strip().upper() for s in args.status.split(",") if s.strip()
    }

    load_dotenv(APP_ROOT / ".env")
    try:
        cfg = PayPalConfig.from_env()
    except ValueError as e:
        print(f"ERROR: bad config — {e}", file=sys.stderr)
        return 2

    print(f"PayPal env: {cfg.env}  ({cfg.base_url})")
    print(f"New name:   {args.new_name!r}")
    print(f"Status:     {'ALL' if want is None else ','.join(sorted(want))}")
    print(f"Mode:       {'APPLY (writing)' if args.apply else 'DRY RUN (no writes)'}")
    print()

    timeout = httpx.Timeout(30.0, connect=10.0)
    with httpx.Client(base_url=cfg.base_url, timeout=timeout) as http:
        client = PayPalClient(http, cfg, debug=args.debug)

        try:
            invoices = client.list_invoices()
        except PayPalError as e:
            print(f"ERROR: could not list invoices — {e}", file=sys.stderr)
            return 1

        matched = [
            inv for inv in invoices
            if want is None or (inv.get("status") or "").upper() in want
        ]
        if args.limit is not None:
            matched = matched[: args.limit]

        print(f"Fetched {len(invoices)} invoice(s); {len(matched)} match the status filter.")
        print()

        changed = skipped = errored = 0
        for i, inv in enumerate(matched, start=1):
            inv_id = inv.get("id", "")
            status = inv.get("status", "")
            old = business_name_of(inv)
            if old == args.new_name:
                skipped += 1
                print(f"  = {i:>3} {inv_id:<28} {status:<10} already {old!r}; skip")
                continue

            if not args.apply:
                print(f"  ~ {i:>3} {inv_id:<28} {status:<10} {old!r} → {args.new_name!r}")
                changed += 1
                continue

            try:
                if args.delay and i > 1:
                    time.sleep(args.delay)
                full = client.get_invoice(inv_id)       # canonical object for PUT
                client.update_invoice(inv_id, set_business_name(full, args.new_name))
                changed += 1
                print(f"  ✓ {i:>3} {inv_id:<28} {status:<10} {old!r} → {args.new_name!r}")
            except PayPalError as e:
                errored += 1
                print(f"  ✗ {i:>3} {inv_id:<28} {status:<10} ERROR: {e}", file=sys.stderr)

    print()
    verb = "would change" if not args.apply else "changed"
    print(f"{verb}: {changed}   skipped (already named): {skipped}   errored: {errored}")
    if not args.apply and changed:
        print("Re-run with --apply to write these changes.")
    return 0 if errored == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
