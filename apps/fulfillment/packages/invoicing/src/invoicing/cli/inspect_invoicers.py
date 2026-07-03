#!/usr/bin/env python3
"""
inspect_invoicers.py
====================
Read-only diagnostic: pull every invoice via the PayPal API and report what
business name PayPal actually has stored on each, plus dump the raw `invoicer`
object of the first one so we can see the real field shape (not a guess).

No writes. Usage:
    python scripts/inspect_invoicers.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter

import httpx
from dotenv import load_dotenv

from invoicing import APP_ROOT
from invoicing.paypal import PayPalClient, PayPalConfig, PayPalError


def main() -> int:
    load_dotenv(APP_ROOT / ".env")
    try:
        cfg = PayPalConfig.from_env()
    except ValueError as e:
        print(f"ERROR: bad config — {e}", file=sys.stderr)
        return 2

    print(f"PayPal env: {cfg.env}  ({cfg.base_url})")
    print()

    timeout = httpx.Timeout(30.0, connect=10.0)
    with httpx.Client(base_url=cfg.base_url, timeout=timeout) as http:
        client = PayPalClient(http, cfg)
        try:
            invoices = client.list_invoices()
        except PayPalError as e:
            print(f"ERROR: could not list invoices — {e}", file=sys.stderr)
            return 1

    print(f"Total invoices on account: {len(invoices)}")
    print()

    status_counts: Counter = Counter()
    bizname_counts: Counter = Counter()
    for inv in invoices:
        status_counts[inv.get("status", "?")] += 1
        invoicer = inv.get("invoicer") or {}
        biz = invoicer.get("business_name") or "(empty)"
        bizname_counts[biz] += 1

    print("By status:")
    for s, n in status_counts.most_common():
        print(f"  {s:<16} {n}")
    print()
    print("invoicer.business_name values seen:")
    for b, n in bizname_counts.most_common():
        print(f"  {n:>4}  {b!r}")
    print()

    # Per-invoice line (first 30) so we can eyeball it.
    print("First invoices:")
    for inv in invoices[:30]:
        invoicer = inv.get("invoicer") or {}
        name = invoicer.get("name") or {}
        full = name.get("full_name") or f"{name.get('given_name','')} {name.get('surname','')}".strip()
        print(f"  {inv.get('id',''):<30} {inv.get('status',''):<10} "
              f"business_name={invoicer.get('business_name')!r:<24} name={full!r}")
    print()

    # Raw invoicer of the first invoice — the ground truth on field shape.
    if invoices:
        print("Raw `invoicer` object of the first invoice:")
        print(json.dumps(invoices[0].get("invoicer", {}), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
