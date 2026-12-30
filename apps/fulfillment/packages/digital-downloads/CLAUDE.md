# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Builds the digital deliverable zips for the **Sickle & Torch** Kickstarter and delivers them via
Google Cloud Storage signed URLs. Backer data comes from a BackerKit export CSV; source PDFs live
in a Google Drive folder synced locally (not in this repo).

Pipeline:

```
build-bundles   →  bundle zips + bundle_assignments.csv   (data/outputs/zips/bundles/)
upload-gcs      →  uploaded blobs + delivery_assignments.csv (mail-merge ready)
```

`build-zips` is the per-backer variant (one zip per backer); `build-bundles` groups backers by
their unique (books, system) combination and produces one zip per combination plus a mapping CSV.
`build-bundles` is the one actually used for fulfillment — `build-zips` predates it.

## Commands

```bash
uv sync                                                     # install deps

uv run build-bundles --dry-run                              # plan only, no zips written
uv run build-bundles                                        # write zips + bundle_assignments.csv
uv run build-bundles --digital-dir "/path/to/Sickle & Torch" # override PDF source root
uv run build-bundles --only 12,47                            # limit to specific Backer #s (testing)

uv run upload-gcs data/outputs/zips/bundles \
    --bucket 'gs://typedef/sickle&torch' \
    --signer-email url-signer@my-project.iam.gserviceaccount.com \
    --expiry 7d

uv run ruff check .                                          # lint
```

`upload-gcs` uses gcloud Application Default Credentials (`gcloud auth application-default
login`) and impersonates a signer service account (`--signer-email`) to mint V4 signed URLs (max
lifetime 7 days, the GCS hard limit). `--skip-upload` re-signs existing blobs without re-uploading
(use when URLs have expired but the zips haven't changed).

There is no test suite yet (`tests/` is empty).

## Architecture

Three scripts in `src/digital_downloads/`, run in sequence, sharing one config/helper module:

- **`build_digital_zips.py`** — the original per-backer script. Also doubles as the shared
  config module: `PDF_FILES` (the `(book_label, system) → Path` map), `DIGITAL_COLS` (CSV column
  → book label), `SYS_COL`, `DIGITAL_DIR`, and helpers (`normalize_system`, `claimed_books`,
  `files_for`, etc.) all live here and are imported by the other two scripts.
- **`build_digital_bundles.py`** — imports the `build_digital_zips` *module itself* (aliased
  `bdz`), not just its symbols, because overriding `DIGITAL_DIR`/`PDF_FILES` at runtime (via
  `--digital-dir`) must be visible to `files_for()`, which reads those names off the module at
  call time. Groups backers by `(frozenset(books), system)`, builds one zip per unique
  combination, and writes `bundle_assignments.csv` (Email, Zip filename, Backer name).
- **`upload_bundles_to_gcs.py`** — reads `bundle_assignments.csv`, uploads each unique bundle zip
  to GCS (skipping upload if the remote MD5 already matches), signs a V4 URL per bundle, and
  writes `delivery_assignments.csv` (Email, Backer name, Zip filename, Signed URL, Expires at).
  One signed URL is shared by every backer assigned to the same bundle.

`src/digital_downloads/__init__.py` defines `APP_ROOT`/`DATA_DIR`/`INPUTS_DIR`/`OUTPUTS_DIR` as
the single source of truth for repo-relative paths; all three scripts build their defaults off
these.

**Editing `PDF_FILES` / `DIGITAL_COLS` in `build_digital_zips.py` affects all three scripts** —
there's no independent config per script.

### Data model

Each backer row (from the BackerKit CSV) maps to:
- `books`: which of the 5 titles (rulebook + 4 adventures) they pledged for, derived from
  quantity columns in `DIGITAL_COLS`.
- `system`: `DCC` / `5E` / `Shadowdark` / `ALL_SYSTEMS` (retailer tiers get all three, organized
  into per-system subfolders inside the zip) / `""` (not yet chosen — skipped and reported).

Backers with no system choice, no digital pledge, or an uncollected pledge are skipped and
reported at the end of each run, not silently dropped. Add-ons requiring manual fulfillment
("One Adventure of Your Choice", "Dusk Empire") are listed separately since they have no
book/system mapping.

### Source PDFs (`DIGITAL_DIR`)

The book PDFs are **not** in this repo — they live in a Google Drive folder synced locally.
Defaults to a machine-specific path in `build_digital_zips.py`; override with the `DIGITAL_DIR`
env var or `--digital-dir`. Missing files are reported as gaps in the run output rather than
raising — a zip is still built with whatever's available.

### Outputs

`data/outputs/` (gitignored — includes multi-hundred-MB zips) holds generated zips and
fulfillment CSVs. `data/inputs/` holds the BackerKit export CSV and production tracker (not
gitignored).
