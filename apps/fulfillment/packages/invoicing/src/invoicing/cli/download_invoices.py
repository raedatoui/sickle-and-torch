#!/usr/bin/env python3
"""
download_invoices.py
====================
Download every invoice on the PayPal account and save them locally:
  * outputs/invoices_export_<date>.json  — full raw invoice objects (one GET
    each, so nothing is trimmed)
  * outputs/invoices_export_<date>.csv   — EVERY field, flattened to dot/bracket
    columns (the CSV header is the union of all keys across all invoices)

Read-only — no invoices are created, sent, or modified.

By default it downloads EVERY invoice. Filters are opt-in:
    --exclude-paid     drop paid/settled invoices
    --exclude-named    drop invoices that already have a business_name set

Usage:
    python scripts/download_invoices.py                       # everything
    python scripts/download_invoices.py --exclude-paid --exclude-named
    python scripts/download_invoices.py --limit 5 --delay 0.5
    python scripts/download_invoices.py --out outputs/my_export
    python scripts/download_invoices.py --list-only   # skip per-invoice GET (trimmed)

Config comes from the project-root .env.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

from invoicing import APP_ROOT
from invoicing.paypal import PayPalClient, PayPalConfig, PayPalError

# Statuses where money was collected — excluded by default (override with --all).
PAID_STATUSES = {"PAID", "MARKED_AS_PAID", "PARTIALLY_PAID", "PARTIALLY_REFUNDED", "REFUNDED"}


def flatten(obj, prefix: str = "") -> dict:
    """Flatten a nested invoice object into {dotted.key: scalar}. Dict keys join
    with '.', list items index with '[i]', so no field is dropped."""
    out: dict = {}
    if isinstance(obj, dict):
        if not obj:
            out[prefix] = ""
        for k, v in obj.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        if not obj:
            out[prefix] = ""
        for i, v in enumerate(obj):
            out.update(flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None,
                    help="output path prefix (default: outputs/invoices_export_<date>)")
    ap.add_argument("--limit", type=int, default=None,
                    help="only download the first N invoices (testing)")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds between per-invoice GETs")
    ap.add_argument("--list-only", action="store_true",
                    help="use the list payload only; skip the per-invoice full GET "
                         "(faster, but invoicer/shipping fields are trimmed)")
    ap.add_argument("--exclude-paid", action="store_true",
                    help=f"drop paid/settled invoices ({', '.join(sorted(PAID_STATUSES))})")
    ap.add_argument("--exclude-named", action="store_true",
                    help="drop invoices that already have an invoicer.business_name set")
    args = ap.parse_args()

    load_dotenv(APP_ROOT / ".env")
    try:
        cfg = PayPalConfig.from_env()
    except ValueError as e:
        print(f"ERROR: bad config — {e}", file=sys.stderr)
        return 2

    today = dt.date.today().isoformat()
    prefix = Path(args.out) if args.out else APP_ROOT / "data" / "outputs" / f"invoices_export_{today}"
    json_path = prefix.with_suffix(".json")
    csv_path = prefix.with_suffix(".csv")

    print(f"PayPal env: {cfg.env}  ({cfg.base_url})")
    print(f"Output:     {json_path}")
    print(f"            {csv_path}")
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

        # Optionally drop paid/settled invoices first — status is in the list
        # payload, so we also avoid wasting a full GET on them.
        if args.exclude_paid:
            before = len(listed)
            listed = [inv for inv in listed
                      if (inv.get("status") or "").upper() not in PAID_STATUSES]
            print(f"Skipped {before - len(listed)} paid/settled invoice(s); {len(listed)} remain.")

        if args.limit is not None:
            listed = listed[: args.limit]

        full: list[dict] = []
        if args.list_only:
            full = listed
        else:
            for i, inv in enumerate(listed, start=1):
                inv_id = inv.get("id", "")
                try:
                    if args.delay and i > 1:
                        time.sleep(args.delay)
                    full.append(client.get_invoice(inv_id))
                    print(f"  ✓ {i:>3}/{len(listed)} {inv_id}")
                except PayPalError as e:
                    full.append(inv)  # fall back to the trimmed list copy
                    print(f"  ✗ {i:>3}/{len(listed)} {inv_id} GET failed ({e}); kept list copy",
                          file=sys.stderr)

    # Optionally drop invoices that already have a business_name set. Needs the
    # full GET — the list payload trims invoicer, so --list-only can't tell.
    if args.exclude_named:
        if args.list_only:
            print("WARNING: --exclude-named needs the full GET; --list-only trims "
                  "invoicer.business_name, so nothing is filtered.", file=sys.stderr)
        else:
            before = len(full)
            full = [inv for inv in full
                    if not ((inv.get("invoicer") or {}).get("business_name"))]
            print(f"Filtered out {before - len(full)} invoice(s) with a business_name set; "
                  f"{len(full)} remain.")

    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(full, indent=2), encoding="utf-8")

    # CSV: flatten every invoice, header = union of all keys (first-seen order).
    flat_rows = [flatten(inv) for inv in full]
    header: list[str] = []
    seen: set[str] = set()
    for r in flat_rows:
        for k in r:
            if k not in seen:
                seen.add(k)
                header.append(k)

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        w.writeheader()
        for r in flat_rows:
            w.writerow(r)

    print()
    print(f"Wrote {len(full)} invoices ({len(header)} columns) →")
    print(f"  {json_path}")
    print(f"  {csv_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
