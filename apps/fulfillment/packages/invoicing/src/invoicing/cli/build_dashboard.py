"""Build the Sickle & Torch Customer Dashboard xlsx.

Joins backers + digital bundle zips by email; preserves shipping cost tabs.
"""
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from invoicing import APP_ROOT

DATA = APP_ROOT / "data" / "inputs" / "raw"
OUT = APP_ROOT / "data" / "outputs" / "Sickle_Torch_Customer_Dashboard.xlsx"


# Infer system from bundle filename when System is blank
# (digital bundles sheet is authoritative — if someone has a bundle assigned,
# the bundle filename shows which system they picked)
def infer_system(bundle: str) -> str:
    if not bundle:
        return ""
    b = bundle.lower()
    # Multi-system bundles
    has_dcc = "dcc" in b
    has_5e = "5e" in b
    has_sd = "shadowdark" in b
    systems = [s for s, present in [("DCC", has_dcc), ("5E", has_5e), ("Shadowdark", has_sd)] if present]
    if len(systems) > 1:
        return "ALL_SYSTEMS"
    if systems:
        return systems[0]
    if "all.zip" in b:  # retailer tier
        return "ALL_SYSTEMS"
    return ""


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)

    # Load sources
    backers = pd.read_csv(DATA / "backers.csv", dtype=str).fillna("")
    bundles = pd.read_csv(DATA / "digital_bundles.csv", dtype=str).fillna("")

    # Drop PDF detail columns (I-W in the matrix: cols 9-23, 0-indexed 8-22)
    pdf_cols = [
        "rulebook PDF", "thrall PDF", "alcazar PDF", "chapel PDF", "citadel PDF",
        "rulebook PRINT (interior)", "rulebook PRINT (cover)",
        "thrall PRINT (interior)", "thrall PRINT (cover)",
        "alcazar PRINT (interior)", "alcazar PRINT (cover)",
        "chapel PRINT (interior)", "chapel PRINT (cover)",
        "citadel PRINT (interior)", "citadel PRINT (cover)",
    ]
    backers = backers.drop(columns=pdf_cols)

    # Normalize email for join
    backers["_email_key"] = backers["Email"].str.lower().str.strip()
    bundles["_email_key"] = bundles["Email"].str.lower().str.strip()

    # Join: pull zip filename onto backer
    bundles_min = bundles[["_email_key", "Zip filename"]].rename(
        columns={"Zip filename": "Backed Product (Zip)"}
    )
    master = backers.merge(bundles_min, on="_email_key", how="left").drop(columns="_email_key")

    # Reorder: put Backed Product right after System
    cols = [
        "Backer #", "Name", "Email", "Reward Title", "Survey Done", "Has Address",
        "System (raw)", "System", "Backed Product (Zip)",
        "Ship Name", "Ship Address 1", "Ship Address 2",
        "Ship City", "Ship State", "Ship Postal", "Ship Country", "Ship Phone",
    ]
    master = master[cols].fillna("")

    mask = master["System"].str.strip() == ""
    inferred = master.loc[mask, "Backed Product (Zip)"].apply(infer_system)
    backfilled_idx = inferred[inferred != ""].index
    master.loc[backfilled_idx, "System"] = inferred.loc[backfilled_idx]
    # Having a system implies the survey was answered (it's the same question)
    master.loc[backfilled_idx, "Survey Done"] = "yes"
    print(f"Backfilled System + Survey Done for {len(backfilled_idx)} backers from bundle filename")

    # Sort by Backer # numerically
    master["_sort"] = pd.to_numeric(master["Backer #"], errors="coerce")
    master = master.sort_values("_sort").drop(columns="_sort").reset_index(drop=True)

    # Load shipping tabs
    shipping_tabs = {
        "Full Bundle Shipping": pd.read_csv(DATA / "shipping_full_bundle.csv", dtype=str).fillna(""),
        "Rulebook Shipping": pd.read_csv(DATA / "shipping_rulebook.csv", dtype=str).fillna(""),
        "Four Adventures Shipping": pd.read_csv(DATA / "shipping_four_adventures.csv", dtype=str).fillna(""),
        "Forbidden Citadel Shipping": pd.read_csv(DATA / "shipping_forbidden_citadel.csv", dtype=str).fillna(""),
        "Retailer Shipping": pd.read_csv(DATA / "shipping_retailer.csv", dtype=str).fillna(""),
    }

    # Build Missing & Issues tab
    PHYSICAL_REWARDS = {
        "Sickle & Torch Full Bundle",
        "Sickle & Torch Rulebook",
        "Forbidden Citadel of the Panopticon",
        "The Fall of the Dusk Empire Campaign",
        "Retailer Tier: Six Full Bundles",
    }
    REWARD_TO_SHIPPING = {
        "Sickle & Torch Full Bundle": "Full Bundle Shipping",
        "Sickle & Torch Rulebook": "Rulebook Shipping",
        "Forbidden Citadel of the Panopticon": "Forbidden Citadel Shipping",
        "The Fall of the Dusk Empire Campaign": "Four Adventures Shipping",
        "Retailer Tier: Six Full Bundles": "Retailer Shipping",
    }
    shipping_emails = {
        name: set(df["Email"].str.lower().str.strip()) for name, df in shipping_tabs.items()
    }

    issues_rows = []
    for _, row in master.iterrows():
        issues = []
        reward = row["Reward Title"].strip()
        email = row["Email"].strip().lower()
        survey = row["Survey Done"].strip().lower()
        has_address = row["Has Address"].strip().lower()
        system = row["System"].strip()
        bundle = row["Backed Product (Zip)"].strip()

        if not reward:
            issues.append("No reward selected")
        else:
            if survey != "yes":
                issues.append("Survey not done")
            if not system:
                issues.append("No system chosen")
            if not bundle:
                issues.append("No digital bundle entry")
            if reward in PHYSICAL_REWARDS:
                if has_address != "yes":
                    issues.append("No shipping address")
                tab = REWARD_TO_SHIPPING[reward]
                if email not in shipping_emails[tab]:
                    issues.append(f"Not in {tab} tab")

        if issues:
            issues_rows.append({
                "Backer #": row["Backer #"],
                "Name": row["Name"],
                "Email": row["Email"],
                "Reward Title": reward or "(none)",
                "Survey Done": row["Survey Done"],
                "Has Address": row["Has Address"],
                "Issue Count": len(issues),
                "Issues": "; ".join(issues),
            })

    issues_df = pd.DataFrame(issues_rows)
    issues_df["_sort"] = pd.to_numeric(issues_df["Backer #"], errors="coerce")
    issues_df = (
        issues_df.sort_values(["Issue Count", "_sort"], ascending=[False, True])
        .drop(columns="_sort")
        .reset_index(drop=True)
    )

    # Write xlsx
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        master.to_excel(w, sheet_name="Master", index=False)
        issues_df.to_excel(w, sheet_name="Missing & Issues", index=False)
        for name, df in shipping_tabs.items():
            df.to_excel(w, sheet_name=name, index=False)

    # Format
    wb = load_workbook(OUT)
    header_font = Font(name="Arial", bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill("solid", start_color="2F4F4F")
    body_font = Font(name="Arial", size=10)
    thin = Side(border_style="thin", color="D0D0D0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    col_widths = {
        "Master": {
            "A": 8, "B": 28, "C": 32, "D": 36, "E": 12, "F": 12,
            "G": 30, "H": 12, "I": 70,
            "J": 26, "K": 30, "L": 24, "M": 18, "N": 8, "O": 12, "P": 18, "Q": 18,
        },
        "Missing & Issues": {
            "A": 8, "B": 28, "C": 32, "D": 38, "E": 12, "F": 12, "G": 12, "H": 70,
        },
    }

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        # Header
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            cell.border = border
        ws.row_dimensions[1].height = 28

        # Body
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.font = body_font
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = border

        # Freeze header + first 3 cols on Master, just header elsewhere
        ws.freeze_panes = "D2" if sheet_name == "Master" else "A2"

        # Column widths
        if sheet_name in col_widths:
            for letter, width in col_widths[sheet_name].items():
                ws.column_dimensions[letter].width = width
        else:
            # Auto-ish for shipping tabs
            for col_idx in range(1, ws.max_column + 1):
                letter = get_column_letter(col_idx)
                max_len = max(
                    (len(str(c.value)) for c in ws[letter] if c.value is not None),
                    default=10,
                )
                ws.column_dimensions[letter].width = min(max(max_len + 2, 12), 50)

        # Auto-filter on header row
        ws.auto_filter.ref = ws.dimensions

    wb.save(OUT)

    # Stats
    print(f"Saved: {OUT}")
    print(f"Master rows: {len(master)}")
    matched = (master["Backed Product (Zip)"] != "").sum()
    print(f"Backers with bundle match: {matched}/{len(master)}")
    print(f"Unmatched: {(master['Backed Product (Zip)'] == '').sum()}")
    unmatched = master[master["Backed Product (Zip)"] == ""][["Backer #", "Name", "Email"]]
    if not unmatched.empty:
        print("\nUnmatched backers:")
        print(unmatched.to_string(index=False))
    for name, df in shipping_tabs.items():
        print(f"{name}: {len(df)} rows")
    print(f"\nMissing & Issues: {len(issues_df)} backers flagged")
    print(issues_df["Issues"].value_counts().head(20).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
