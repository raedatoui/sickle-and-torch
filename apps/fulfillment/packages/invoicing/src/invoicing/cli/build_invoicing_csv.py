"""Build the PayPal invoicing input CSV.

Criteria: backer has a shipping address AND has a shipping cost row in one of
the shipping tabs. Output matches the schema in specs/invoicing-spec.md.
"""
import re

import pandas as pd

from invoicing import APP_ROOT

DATA = APP_ROOT / "data" / "inputs" / "raw"
OUT = APP_ROOT / "data" / "inputs" / "paypal_invoices.csv"

COUNTRY_TO_ISO2 = {
    "United States": "US",
    "Canada": "CA",
    "United Kingdom": "GB",
    "Germany": "DE",
    "France": "FR",
    "Austria": "AT",
    "Belgium": "BE",
    "Sweden": "SE",
    "Serbia": "RS",
    "Australia": "AU",
    "Netherlands": "NL",
    "Italy": "IT",
    "Spain": "ES",
    "Switzerland": "CH",
    "Ireland": "IE",
    "Norway": "NO",
    "Denmark": "DK",
    "Finland": "FI",
    "Poland": "PL",
    "Portugal": "PT",
    "New Zealand": "NZ",
    "Japan": "JP",
}

SHIPPING_FILES = {
    "Full Bundle": "shipping_full_bundle.csv",
    "Rulebook": "shipping_rulebook.csv",
    "Four Adventures": "shipping_four_adventures.csv",
    "Forbidden Citadel": "shipping_forbidden_citadel.csv",
    "Retailer": "shipping_retailer.csv",
}


def infer_system_from_bundle(bundle: str) -> str:
    if not bundle:
        return ""
    b = bundle.lower()
    hits = [s for s, k in [("DCC", "dcc"), ("5E", "5e"), ("Shadowdark", "shadowdark")] if k in b]
    if len(hits) > 1:
        return "ALL_SYSTEMS"
    if hits:
        return hits[0]
    if "all.zip" in b:
        return "ALL_SYSTEMS"
    return ""


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)

    # Build email -> (charge_amount, source_tab) lookup
    shipping_lookup: dict[str, tuple[float, str]] = {}
    money_re = re.compile(r"\$([\d,]+\.\d{2})")

    for tab_name, fname in SHIPPING_FILES.items():
        df = pd.read_csv(DATA / fname, dtype=str).fillna("")
        for _, row in df.iterrows():
            email = row["Email"].strip().lower()
            if not email:
                continue
            # Skip "no address" rows
            if "no address" in row.get("Country", "").lower():
                continue
            charge_raw = row.get("Shipping Charge", "")
            # Extract the last $ amount (handles retailer's "6 x $7.23 ($43.38)" by grabbing the total)
            amounts = money_re.findall(charge_raw)
            if not amounts:
                continue
            charge = float(amounts[-1].replace(",", ""))
            shipping_lookup[email] = (charge, tab_name)

    print(f"Shipping cost rows usable: {len(shipping_lookup)}")

    # Load backers + bundles for system inference
    backers = pd.read_csv(DATA / "backers.csv", dtype=str).fillna("")
    bundles = pd.read_csv(DATA / "digital_bundles.csv", dtype=str).fillna("")
    bundle_lookup = dict(
        zip(bundles["Email"].str.lower().str.strip(), bundles["Zip filename"], strict=False)
    )

    rows = []
    skipped_no_addr = 0
    skipped_no_ship = 0
    skipped_unknown_country = []

    for _, b in backers.iterrows():
        email = b["Email"].strip().lower()
        if b["Has Address"].strip().lower() != "yes":
            skipped_no_addr += 1
            continue
        if email not in shipping_lookup:
            skipped_no_ship += 1
            continue
        charge, source_tab = shipping_lookup[email]
        country_name = b["Ship Country"].strip()
        iso2 = COUNTRY_TO_ISO2.get(country_name, "")
        if not iso2:
            skipped_unknown_country.append((b["Name"], country_name))
            iso2 = country_name  # leave as-is so it's visible
        # System: prefer matrix, fall back to bundle filename
        system = b["System"].strip() or infer_system_from_bundle(bundle_lookup.get(email, ""))
        rows.append({
            "name": b["Ship Name"].strip() or b["Name"].strip(),
            "email": b["Email"].strip(),
            "product": f"{b['Reward Title'].strip()} — shipping ({source_tab})",
            "system": system,
            "address_line_1": b["Ship Address 1"].strip(),
            "address_line_2": b["Ship Address 2"].strip(),
            "city": b["Ship City"].strip(),
            "state": b["Ship State"].strip(),
            "postal_code": b["Ship Postal"].strip(),
            "country_code": iso2,
            "shipping_cost": f"{charge:.2f}",
        })

    out_df = pd.DataFrame(rows)
    out_df.to_csv(OUT, index=False)

    print(f"\nWrote: {OUT}")
    print(f"Rows: {len(out_df)}")
    print(f"Skipped — no address: {skipped_no_addr}")
    print(f"Skipped — no shipping cost row: {skipped_no_ship}")
    if skipped_unknown_country:
        print("\nUnknown country codes (left as full name — add to map):")
        for name, country in skipped_unknown_country:
            print(f"  {name}: {country!r}")
    print(f"\nTotal shipping to invoice: ${out_df['shipping_cost'].astype(float).sum():.2f}")
    print("\nBy source tab:")
    print(out_df["product"].str.extract(r"\((.*?)\)$")[0].value_counts().to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
