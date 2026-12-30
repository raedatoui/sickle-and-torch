import csv
import sys
import zipfile

import pytest

from digital_downloads import build_digital_bundles as bundles
from digital_downloads import build_digital_zips as zips

COLUMN = {label: column for column, label in zips.DIGITAL_COLS}


@pytest.fixture
def assets(tmp_path, monkeypatch):
    """Empty stand-ins for every mapped PDF under a temporary root, in place of the Google Drive folder."""
    root = tmp_path / "assets"
    files = {key: root / path.relative_to(zips.DIGITAL_DIR) for key, path in zips.PDF_FILES.items()}
    for path in files.values():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"invented")
    # main() replaces both when it gets --digital-dir; monkeypatch puts them back afterwards.
    monkeypatch.setattr(zips, "DIGITAL_DIR", root)
    monkeypatch.setattr(zips, "PDF_FILES", files)
    return root


def backer(number, books, system, status="collected"):
    row = {
        "Backer Number": number,
        "Backer Name": f"Person {number}",
        "Email": f"p{number}@example.com",
        "Pledged Status": status,
    }
    row[zips.SYS_COL] = system
    row.update({COLUMN[b]: "1" for b in books})
    return row


BACKERS = [
    backer("1", ["rulebook", "thrall"], "DCC"),
    backer("2", ["rulebook", "thrall"], "DCC"),
    backer("3", ["chapel"], "DCC, 5E, Shadowdark"),
    backer("4", ["rulebook"], ""),
    backer("5", ["rulebook"], "5E", status="dropped"),
    backer("6", [], "5E"),
]


def run(module, tmp_path, monkeypatch):
    path = tmp_path / "export.csv"
    fields = ["Backer Number", "Backer Name", "Email", "Pledged Status", zips.SYS_COL, *COLUMN.values()]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(BACKERS)
    out = tmp_path / "out"
    monkeypatch.setattr(
        sys, "argv", ["x", "--csv", str(path), "--out", str(out), "--digital-dir", str(zips.DIGITAL_DIR)]
    )
    assert module.main() == 0
    return out


def names(path):
    with zipfile.ZipFile(path) as zf:
        return sorted(zf.namelist())


def pdfs(books, system):
    return sorted(zips.PDF_FILES[b, system].name for b in books)


@pytest.mark.parametrize(
    ("answer", "system"),
    [
        ("Dungeon Crawl Classics", "DCC"),
        ("dcc", "DCC"),
        ("Shadowdark", "Shadowdark"),
        ("5e", "5E"),
        ("DCC, 5E", "ALL_SYSTEMS"),
        ("", ""),
    ],
)
def test_reads_the_system_answer(answer, system):
    assert zips.normalize_system(answer) == system


def test_one_zip_per_backer_with_the_pledged_books(assets, tmp_path, monkeypatch):
    out = run(zips, tmp_path, monkeypatch)
    assert sorted(p.name for p in out.iterdir()) == [
        "0001_Person_1_DCC.zip",
        "0002_Person_2_DCC.zip",
        "0003_Person_3_ALL.zip",
    ]
    assert names(out / "0001_Person_1_DCC.zip") == pdfs(["rulebook", "thrall"], "DCC")
    # A retailer gets every system, each in its own folder.
    assert names(out / "0003_Person_3_ALL.zip") == sorted(
        f"{s}/{zips.PDF_FILES['chapel', s].name}" for s in zips.ALL_SYSTEMS
    )


def test_one_zip_per_bundle_and_a_row_per_backer(assets, tmp_path, monkeypatch):
    out = run(bundles, tmp_path, monkeypatch)
    shared = bundles.bundle_zip_name(frozenset({"rulebook", "thrall"}), "DCC")
    retail = bundles.bundle_zip_name(frozenset({"chapel"}), "ALL_SYSTEMS")
    assert sorted(p.name for p in out.glob("*.zip")) == sorted([shared, retail])
    assert names(out / shared) == pdfs(["rulebook", "thrall"], "DCC")
    with (out / bundles.MAPPING_CSV_DEFAULT).open() as f:
        mapping = {row["Email"]: row["Zip filename"] for row in csv.DictReader(f)}
    assert mapping == {"p1@example.com": shared, "p2@example.com": shared, "p3@example.com": retail}


def test_names_bundles_by_title():
    assert bundles.bundle_zip_name(bundles.ALL_BOOKS, "ALL_SYSTEMS") == "Sickle & Torch - all.zip"
    both = bundles.bundle_zip_name(frozenset({"thrall", "rulebook"}), "5E")
    assert both == "Sickle & Torch - Rulebook + Thrall Hold of the Blood Bailiff - 5E.zip"


def test_reports_a_book_with_no_file(assets):
    zips.PDF_FILES["rulebook", "DCC"].unlink()
    paths, missing = zips.files_for(["rulebook", "thrall"], "DCC")
    assert [p.name for p in paths] == pdfs(["thrall"], "DCC")
    assert len(missing) == 1 and "file missing on disk" in missing[0]
