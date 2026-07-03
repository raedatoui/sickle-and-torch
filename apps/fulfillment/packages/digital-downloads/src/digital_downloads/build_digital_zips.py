#!/usr/bin/env python3
"""
build_digital_zips.py
=====================
Build a per-backer ZIP of digital deliverables for the Sickle & Torch
Kickstarter, based on the BackerKit export.

For each backer that has chosen a system:
  - Look up which PDFs they pledged for (rulebook + 4 adventures)
  - Pull the matching system version (DCC / 5E / Shadowdark) from disk
  - Bundle them into a zip named e.g.  001_Alex_Duden_DCC.zip

Backers in retailer tiers ("ALL_SYSTEMS") get all three system versions
of every book they're owed, organized into per-system subfolders.

Backers without a system choice yet are skipped and logged.

Add-ons that require manual fulfillment ("One Adventure of Your Choice",
"Dusk Empire") are reported at the end so you can handle them by hand.

Usage:
    python3 build_digital_zips.py
    python3 build_digital_zips.py --csv path/to/export.csv --out path/to/zips

Run with --dry-run to print the plan without writing zip files.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

from digital_downloads import APP_ROOT

# ---------------------------------------------------------------------------
# Configuration — change these if your folder layout moves.
# ---------------------------------------------------------------------------

DEFAULT_CSV = APP_ROOT / "data" / "inputs" / "Sickle & Torch - All rewards - 2026-05-08 0219 UTC.csv"

# Digital asset master folder (on Google Drive — synced locally via Drive for Desktop).
# Machine-specific; override with the DIGITAL_DIR env var or the --digital-dir flag.
DIGITAL_DIR = Path(
    os.environ.get(
        "DIGITAL_DIR",
        "/Users/raed/Library/CloudStorage/GoogleDrive-raed.atoui@gmail.com/"
        ".shortcut-targets-by-id/1xA98tAUbSyjaH5TYJAofiKdFAwsChrZn/Sickle & Torch",
    )
)
DEFAULT_OUT = APP_ROOT / "data" / "outputs" / "zips"

# Map: (book_label, system) -> path to the digital PDF on disk.
# Update if you rename / move files. Set value to None for "not yet available".
PDF_FILES: dict[tuple[str, str], Path | None] = {
    ("rulebook", "DCC"):        DIGITAL_DIR / "RULEBOOK" / "Sickle & Torch - Rulebook DCC_DIGITAL.pdf",
    ("rulebook", "5E"):         DIGITAL_DIR / "RULEBOOK" / "Sickle & Torch - Rulebook 5E_DIGITAL.pdf",
    ("rulebook", "Shadowdark"): DIGITAL_DIR / "RULEBOOK" / "Sickle & Torch - Rulebook Shadowdark_DIGITAL.pdf",

    ("thrall", "DCC"):          DIGITAL_DIR / "Thrall Hold of the Blood Bailiff" / "Thrall Hold of the Blood Bailiff_DCC_DIGITAL.pdf",
    ("thrall", "5E"):           DIGITAL_DIR / "Thrall Hold of the Blood Bailiff" / "Thrall Hold of the Blood Bailiff_5e_DIGITAL.pdf",
    ("thrall", "Shadowdark"):   DIGITAL_DIR / "Thrall Hold of the Blood Bailiff" / "Thrall Hold of the Blood Bailiff_shadowdark_DIGITAL.pdf",

    ("alcazar", "DCC"):         DIGITAL_DIR / "Roving Alcazar of the Golden Principal" / "Roving Alcazar of the Golden Principal_DCC_DIGITAL.pdf",
    ("alcazar", "5E"):          DIGITAL_DIR / "Roving Alcazar of the Golden Principal" / "Roving Alcazar of the Golden Principal_5E_DIGITAL.pdf",
    ("alcazar", "Shadowdark"):  DIGITAL_DIR / "Roving Alcazar of the Golden Principal" / "Roving Alcazar of the Golden Principal_Shadowdark_DIGITAL.pdf",

    ("chapel", "DCC"):          DIGITAL_DIR / "Perilous Chapel of the Omni-Patriarch" / "Perilous Chapel of the Omni-Patriarch_DCC_DIGITAL.pdf",
    ("chapel", "5E"):           DIGITAL_DIR / "Perilous Chapel of the Omni-Patriarch" / "Perilous Chapel of the Omni-Patriarch_5e_DIGITAL.pdf",
    ("chapel", "Shadowdark"):   DIGITAL_DIR / "Perilous Chapel of the Omni-Patriarch" / "Perilous Chapel of the Omni-Patriarch_Shadowdark_DIGITAL.pdf",

    ("citadel", "DCC"):         DIGITAL_DIR / "Forbidden Citadel of the Panopticon Overmind" / "Forbidden Citadel of the Panopticon Overmind_DCC_DIGITAL.pdf",
    ("citadel", "5E"):          DIGITAL_DIR / "Forbidden Citadel of the Panopticon Overmind" / "Forbidden Citadel of the Panopticon Overmind_5E_DIGITAL.pdf",
    ("citadel", "Shadowdark"):  DIGITAL_DIR / "Forbidden Citadel of the Panopticon Overmind" / "Forbidden Citadel of the Panopticon Overmind_Shadowdark_DIGITAL.pdf",
}

# (CSV column header, short label) for each digital deliverable.
DIGITAL_COLS = [
    ("Sickle & Torch Rulebook PDF (5E or DCC or Shadowdark)",        "rulebook"),
    ("Thrall Hold of the Blood Bailiff PDF (5e or DCC or SD)",       "thrall"),
    ("Roving Alcazar of the Golden Principal PDF (5e or DCC or SD)", "alcazar"),
    ("Perilous Chapel of the Omni-Patriarch PDF (5e or DCC or SD)",  "chapel"),
    ("Forbidden Citadel of the Panopticon Overmind PDF (5e/DCC/SD)", "citadel"),
]

# Add-ons that need manual fulfillment (no system mapping).
MANUAL_ADDON_COLS = [
    ("One Adventure of Your Choice (pdf)", "One Adventure of Your Choice (PDF)"),
    ("[Addon: 11046934] One Dusk Empire Adventure (PDF)", "Dusk Empire Adventure (PDF)"),
]

SYS_COL = (
    "Please choose one of the three available systems. You will receive the "
    "book(s) you have pledged for in your chosen system version. Retail "
    "support pledges do not need to choose, they will receive books in all "
    "three system versions."
)

ALL_SYSTEMS = ("DCC", "5E", "Shadowdark")

# ---------------------------------------------------------------------------

def to_int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def normalize_system(raw: str) -> str:
    """Map BackerKit's free-form system answer onto DCC / 5E / Shadowdark / ALL / ''."""
    s = (raw or "").strip()
    if not s:
        return ""
    if "," in s:                       # retailer tier with all three
        return "ALL_SYSTEMS"
    low = s.lower()
    if "dungeon" in low or low == "dcc":
        return "DCC"
    if "shadowdark" in low or low == "sd":
        return "Shadowdark"
    if "5e" in low or "5.5" in low or "d&d" in low:
        return "5E"
    return s  # unknown — caller will skip


def safe_filename(s: str) -> str:
    """Make a string safe to use as a filename component."""
    s = re.sub(r"[^\w\s.-]", "", s, flags=re.UNICODE).strip()
    s = re.sub(r"\s+", "_", s)
    return s or "unknown"


def claimed_books(row: dict) -> list[str]:
    """Return the short labels of digital books this backer pledged for."""
    return [label for col, label in DIGITAL_COLS if to_int(row.get(col, "")) > 0]


def claimed_addons(row: dict) -> list[str]:
    return [label for col, label in MANUAL_ADDON_COLS if to_int(row.get(col, "")) > 0]


def files_for(books: list[str], system: str) -> tuple[list[Path], list[str]]:
    """
    Resolve (book, system) pairs to actual file paths.
    Returns (existing_paths, missing_descriptions).
    """
    paths: list[Path] = []
    missing: list[str] = []
    for book in books:
        p = PDF_FILES.get((book, system))
        if p is None:
            missing.append(f"{book} ({system}) — no file mapped")
        elif not p.exists():
            missing.append(f"{book} ({system}) — file missing on disk: {p}")
        else:
            paths.append(p)
    return paths, missing


def build_zip(out_path: Path, contents: list[tuple[Path, str]], dry_run: bool) -> None:
    """contents = [(source_path, name_inside_zip), ...]"""
    if dry_run:
        return
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for src, arcname in contents:
            zf.write(src, arcname=arcname)


def main() -> int:
    global DIGITAL_DIR, PDF_FILES

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default=str(DEFAULT_CSV), help="BackerKit export CSV")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="Output directory for zips")
    ap.add_argument("--digital-dir", default=str(DIGITAL_DIR),
                    help="Root folder containing RULEBOOK / Thrall Hold / Roving Alcazar / Perilous Chapel / Forbidden Citadel subfolders")
    ap.add_argument("--dry-run", action="store_true", help="Print plan, don't write zips")
    ap.add_argument("--only", help="Comma-separated Backer #s to include (testing)")
    args = ap.parse_args()

    # Allow runtime override of the digital asset root.
    if args.digital_dir and Path(args.digital_dir) != DIGITAL_DIR:
        new_root = Path(args.digital_dir)
        # Rebuild PDF_FILES against the new root by string-replacing the path prefix.
        old = str(DIGITAL_DIR)
        PDF_FILES = {
            key: (Path(str(p).replace(old, str(new_root))) if p else None)
            for key, p in PDF_FILES.items()
        }
        DIGITAL_DIR = new_root

    csv_path = Path(args.csv)
    out_dir  = Path(args.out)

    if not DIGITAL_DIR.exists():
        print(f"ERROR: digital asset folder not found: {DIGITAL_DIR}", file=sys.stderr)
        print("       Pass --digital-dir to point at the right location.", file=sys.stderr)
        return 2

    if not csv_path.exists():
        print(f"ERROR: CSV not found: {csv_path}", file=sys.stderr)
        return 2

    only = set(args.only.split(",")) if args.only else None

    with csv_path.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    summary = Counter()
    skipped_no_system: list[str] = []
    missing_files: list[str] = []
    manual_addons: list[str] = []
    built: list[tuple[str, Path, int]] = []   # (label, path, file_count)

    for row in rows:
        backer_id = (row.get("Backer Number") or "").strip()
        if only and backer_id not in only:
            continue

        name = (row.get("Backer Name") or "").strip() or "unknown"
        if (row.get("Pledged Status") or "").strip() != "collected":
            summary["uncollected"] += 1
            continue

        books = claimed_books(row)
        if not books:
            summary["no_digital_pledge"] += 1
            continue

        # Note add-ons that need manual fulfillment
        for addon in claimed_addons(row):
            manual_addons.append(f"  Backer {backer_id:>4} {name:<30} → {addon}")

        system = normalize_system(row.get(SYS_COL, ""))
        if not system:
            skipped_no_system.append(f"  Backer {backer_id:>4} {name:<30} owes: {', '.join(books)}")
            summary["skipped_no_system"] += 1
            continue

        # Build zip contents
        contents: list[tuple[Path, str]] = []
        if system == "ALL_SYSTEMS":
            for sysv in ALL_SYSTEMS:
                paths, miss = files_for(books, sysv)
                for p in paths:
                    contents.append((p, f"{sysv}/{p.name}"))
                for m in miss:
                    missing_files.append(f"  Backer {backer_id} ({name}): {m}")
        else:
            paths, miss = files_for(books, system)
            for p in paths:
                contents.append((p, p.name))
            for m in miss:
                missing_files.append(f"  Backer {backer_id} ({name}): {m}")

        if not contents:
            summary["zero_files_resolved"] += 1
            continue

        sys_tag = system if system != "ALL_SYSTEMS" else "ALL"
        zip_name = f"{int(backer_id):04d}_{safe_filename(name)}_{sys_tag}.zip" if backer_id.isdigit() \
                   else f"{safe_filename(backer_id)}_{safe_filename(name)}_{sys_tag}.zip"
        zip_path = out_dir / zip_name

        build_zip(zip_path, contents, args.dry_run)
        built.append((f"Backer {backer_id} {name} [{sys_tag}]", zip_path, len(contents)))
        summary["built"] += 1

    # ---- report ------------------------------------------------------------
    print()
    print(f"Digital fulfillment plan ({'DRY RUN' if args.dry_run else 'WROTE ZIPS'})")
    print(f"  CSV:        {csv_path}")
    print(f"  Output dir: {out_dir}")
    print()
    print(f"  Zips built:                    {summary['built']}")
    print(f"  Skipped — no system chosen:    {summary['skipped_no_system']}")
    print(f"  Skipped — no digital pledged:  {summary['no_digital_pledge']}")
    print(f"  Skipped — uncollected pledge:  {summary['uncollected']}")
    if summary['zero_files_resolved']:
        print(f"  Skipped — no files resolvable: {summary['zero_files_resolved']}")

    if missing_files:
        print()
        print(f"FILE GAPS ({len(missing_files)} entries — these backers got an incomplete zip):")
        for m in missing_files[:50]:
            print(m)
        if len(missing_files) > 50:
            print(f"  ... and {len(missing_files) - 50} more")

    if skipped_no_system:
        print()
        print(f"WAITING ON SURVEY ({len(skipped_no_system)} backers — chase these in BackerKit):")
        for s in skipped_no_system:
            print(s)

    if manual_addons:
        print()
        print(f"MANUAL ADD-ONS ({len(manual_addons)} entries — pick the title and add to the zip by hand):")
        for a in manual_addons:
            print(a)

    if built and not args.dry_run:
        total_bytes = sum(p.stat().st_size for _, p, _ in built)
        print()
        print(f"  Total zip size: {total_bytes / (1024*1024):.1f} MB across {len(built)} files")

    return 0


if __name__ == "__main__":
    sys.exit(main())
