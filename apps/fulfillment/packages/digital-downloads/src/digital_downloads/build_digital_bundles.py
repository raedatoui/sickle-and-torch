#!/usr/bin/env python3
"""
build_digital_bundles.py
========================
Variant of build_digital_zips.py that produces *bundle* zips instead of
per-backer zips, plus a CSV mapping each backer's email to the bundle they
should receive.

Instead of one zip per backer, we group backers by the unique combination of
(books pledged, system chosen) and create one zip per unique combination. The
mapping CSV (default: bundle_assignments.csv) lists, for each collected backer:

    Email, Zip filename, Backer name

so you can mail-merge from BackerKit / your ESP without duplicating the same
PDFs across hundreds of zips.

Zip names use the full book titles. Examples:

    Sickle & Torch - all.zip
        ... contains every book in every system version (retailer tier).
    Sickle & Torch - all - DCC.zip
        ... contains every book, DCC version only.
    Sickle & Torch - Thrall Hold of the Blood Bailiff - DCC.zip
        ... single book, DCC.
    Sickle & Torch - Rulebook + Thrall Hold of the Blood Bailiff - 5E.zip
        ... two books, 5E.

Usage:
    python3 build_digital_bundles.py
    python3 build_digital_bundles.py --csv path/to/export.csv --out path/to/zips
    python3 build_digital_bundles.py --dry-run

Backers who haven't picked a system yet, or who have no digital pledge, are
skipped and reported at the end (same behavior as build_digital_zips.py).
"""

from __future__ import annotations

import argparse
import csv
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

# Pull the configuration (paths, column headers, helpers) from the sibling
# script so the two stay in lockstep when files / columns change. We import
# the module itself (not just symbols) so that overriding PDF_FILES /
# DIGITAL_DIR at runtime propagates to files_for(), which reads them off
# the module.
from digital_downloads import build_digital_zips as bdz
from digital_downloads.build_digital_zips import (
    ALL_SYSTEMS,
    DEFAULT_CSV,
    DEFAULT_OUT,
    DIGITAL_COLS,
    SYS_COL,
    claimed_addons,
    claimed_books,
    files_for,
    normalize_system,
)

# ---------------------------------------------------------------------------
# Bundle naming
# ---------------------------------------------------------------------------

# Short label (used internally + in DIGITAL_COLS) -> full human title.
BOOK_TITLES: dict[str, str] = {
    "rulebook": "Rulebook",
    "thrall":   "Thrall Hold of the Blood Bailiff",
    "alcazar":  "Roving Alcazar of the Golden Principal",
    "chapel":   "Perilous Chapel of the Omni-Patriarch",
    "citadel":  "Forbidden Citadel of the Panopticon Overmind",
}

# Order books appear in zip names — matches DIGITAL_COLS order.
BOOK_ORDER = [label for _, label in DIGITAL_COLS]

ALL_BOOKS = frozenset(BOOK_ORDER)
ZIP_PREFIX = "Sickle & Torch"
MAPPING_CSV_DEFAULT = "bundle_assignments.csv"


def books_tag(books: frozenset[str]) -> str:
    """Human-readable book portion of a zip name."""
    if books == ALL_BOOKS:
        return "all"
    ordered = [b for b in BOOK_ORDER if b in books]
    return " + ".join(BOOK_TITLES[b] for b in ordered)


def system_tag(system: str) -> str:
    """Human-readable system portion of a zip name (empty string for retailers)."""
    if system == "ALL_SYSTEMS":
        return ""        # 'sickle & torch - all.zip' for the everything bundle
    return system        # 'DCC' / '5E' / 'Shadowdark'


def bundle_zip_name(books: frozenset[str], system: str) -> str:
    parts = [ZIP_PREFIX, books_tag(books)]
    sys_part = system_tag(system)
    if sys_part:
        parts.append(sys_part)
    return " - ".join(parts) + ".zip"


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

def bundle_contents(books: frozenset[str], system: str) -> tuple[list[tuple[Path, str]], list[str]]:
    """
    Resolve a (books, system) bundle into (zip entries, missing-file descriptions).
    For ALL_SYSTEMS bundles we include every system version, organized into
    per-system subfolders (mirrors build_digital_zips.py's retailer behavior).
    """
    book_list = [b for b in BOOK_ORDER if b in books]
    contents: list[tuple[Path, str]] = []
    missing: list[str] = []

    if system == "ALL_SYSTEMS":
        for sysv in ALL_SYSTEMS:
            paths, miss = files_for(book_list, sysv)
            for p in paths:
                contents.append((p, f"{sysv}/{p.name}"))
            missing.extend(miss)
    else:
        paths, miss = files_for(book_list, system)
        for p in paths:
            contents.append((p, p.name))
        missing.extend(miss)

    return contents, missing


def write_zip(out_path: Path, contents: list[tuple[Path, str]], dry_run: bool) -> None:
    if dry_run:
        return
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for src, arcname in contents:
            zf.write(src, arcname=arcname)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--csv", default=str(DEFAULT_CSV), help="BackerKit export CSV")
    ap.add_argument("--out", default=str(DEFAULT_OUT / "bundles"),
                    help="Output directory for bundle zips and the mapping CSV")
    ap.add_argument("--digital-dir", default=str(bdz.DIGITAL_DIR),
                    help="Root folder containing the PDF subfolders")
    ap.add_argument("--mapping-csv", default=None,
                    help=f"Path to the email-to-zip mapping CSV "
                         f"(default: <out>/{MAPPING_CSV_DEFAULT})")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print plan, don't write zips or the mapping CSV")
    ap.add_argument("--only", help="Comma-separated Backer #s to include (testing)")
    args = ap.parse_args()

    # Honor --digital-dir by rewriting the imported module's PDF_FILES paths
    # in place — files_for() reads bdz.PDF_FILES, so we must mutate it there.
    if args.digital_dir and Path(args.digital_dir) != bdz.DIGITAL_DIR:
        new_root = Path(args.digital_dir)
        old = str(bdz.DIGITAL_DIR)
        bdz.PDF_FILES = {
            key: (Path(str(p).replace(old, str(new_root))) if p else None)
            for key, p in bdz.PDF_FILES.items()
        }
        bdz.DIGITAL_DIR = new_root

    csv_path = Path(args.csv)
    out_dir = Path(args.out)
    mapping_csv = Path(args.mapping_csv) if args.mapping_csv else out_dir / MAPPING_CSV_DEFAULT

    if not bdz.DIGITAL_DIR.exists():
        print(f"ERROR: digital asset folder not found: {bdz.DIGITAL_DIR}", file=sys.stderr)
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
    skipped_no_email: list[str] = []
    manual_addons: list[str] = []

    # Bundle key -> list of (email, name, backer_id) for the mapping CSV.
    bundle_recipients: dict[tuple[frozenset[str], str], list[tuple[str, str, str]]] = defaultdict(list)

    for row in rows:
        backer_id = (row.get("Backer Number") or "").strip()
        if only and backer_id not in only:
            continue

        name = (row.get("Backer Name") or "").strip() or "unknown"
        email = (row.get("Email") or "").strip()

        if (row.get("Pledged Status") or "").strip() != "collected":
            summary["uncollected"] += 1
            continue

        books = claimed_books(row)
        if not books:
            summary["no_digital_pledge"] += 1
            continue

        for addon in claimed_addons(row):
            manual_addons.append(f"  Backer {backer_id:>4} {name:<30} {email:<35} → {addon}")

        system = normalize_system(row.get(SYS_COL, ""))
        if not system:
            skipped_no_system.append(f"  Backer {backer_id:>4} {name:<30} {email:<35} owes: {', '.join(books)}")
            summary["skipped_no_system"] += 1
            continue

        if not email:
            skipped_no_email.append(f"  Backer {backer_id:>4} {name:<30} (no email on file)")
            summary["skipped_no_email"] += 1
            # Still group them — you'll want to know what bundle they should get
            # once you track down a contact method.

        key = (frozenset(books), system)
        bundle_recipients[key].append((email, name, backer_id))

    # ------------------------------------------------------------------
    # Build one zip per unique bundle.
    # ------------------------------------------------------------------
    built: list[tuple[str, Path, int, int]] = []   # (label, path, file_count, recipient_count)
    missing_files: list[str] = []
    bundle_name_by_key: dict[tuple[frozenset[str], str], str] = {}

    for key, recipients in sorted(bundle_recipients.items(),
                                  key=lambda kv: (-len(kv[1]), bundle_zip_name(*kv[0]))):
        books, system = key
        zip_name = bundle_zip_name(books, system)
        bundle_name_by_key[key] = zip_name
        zip_path = out_dir / zip_name

        contents, miss = bundle_contents(books, system)
        for m in miss:
            missing_files.append(f"  Bundle {zip_name}: {m}")

        if not contents:
            summary["zero_files_resolved"] += 1
            continue

        write_zip(zip_path, contents, args.dry_run)
        built.append((zip_name, zip_path, len(contents), len(recipients)))
        summary["bundles_built"] += 1

    # ------------------------------------------------------------------
    # Write the email -> zip mapping CSV.
    # ------------------------------------------------------------------
    mapping_rows: list[tuple[str, str, str]] = []  # (email, zip_filename, backer_name)
    for key, recipients in bundle_recipients.items():
        zip_name = bundle_name_by_key.get(key)
        if not zip_name:
            continue
        for email, name, _backer_id in recipients:
            mapping_rows.append((email, zip_name, name))

    # Sort: by zip name, then by name, for a tidy CSV.
    mapping_rows.sort(key=lambda r: (r[1], r[2].lower(), r[0].lower()))

    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        with mapping_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Email", "Zip filename", "Backer name"])
            w.writerows(mapping_rows)

    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------
    print()
    print(f"Digital bundle plan ({'DRY RUN' if args.dry_run else 'WROTE ZIPS + CSV'})")
    print(f"  CSV input:   {csv_path}")
    print(f"  Output dir:  {out_dir}")
    print(f"  Mapping CSV: {mapping_csv}")
    print()
    print(f"  Unique bundles built:            {summary['bundles_built']}")
    print(f"  Total backer assignments:        {len(mapping_rows)}")
    print(f"  Skipped — no system chosen:      {summary['skipped_no_system']}")
    print(f"  Skipped — no digital pledged:    {summary['no_digital_pledge']}")
    print(f"  Skipped — uncollected pledge:    {summary['uncollected']}")
    if summary['skipped_no_email']:
        print(f"  Backers with no email on file:   {summary['skipped_no_email']}")
    if summary['zero_files_resolved']:
        print(f"  Bundles skipped — no files yet:  {summary['zero_files_resolved']}")

    if built:
        print()
        print("Bundles:")
        for zip_name, zip_path, fcount, rcount in built:
            size_mb = (zip_path.stat().st_size / (1024 * 1024)) if (not args.dry_run and zip_path.exists()) else 0
            size_str = f"{size_mb:6.1f} MB" if size_mb else "      "
            print(f"  {zip_name:<70}  {fcount:>2} files  {rcount:>4} recipients  {size_str}")

    if missing_files:
        print()
        print(f"FILE GAPS ({len(missing_files)} entries — bundles will be incomplete):")
        for m in missing_files[:50]:
            print(m)
        if len(missing_files) > 50:
            print(f"  ... and {len(missing_files) - 50} more")

    if skipped_no_system:
        print()
        print(f"WAITING ON SURVEY ({len(skipped_no_system)} backers — chase these in BackerKit):")
        for s in skipped_no_system:
            print(s)

    if skipped_no_email:
        print()
        print(f"NO EMAIL ON FILE ({len(skipped_no_email)} backers — bundle assigned but not deliverable):")
        for s in skipped_no_email:
            print(s)

    if manual_addons:
        print()
        print(f"MANUAL ADD-ONS ({len(manual_addons)} entries — handle these by hand):")
        for a in manual_addons:
            print(a)

    return 0


if __name__ == "__main__":
    sys.exit(main())
