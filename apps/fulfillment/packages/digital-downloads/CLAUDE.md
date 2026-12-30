# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Builds the digital deliverable zips for the **Sickle & Torch** Kickstarter, delivers them via
Google Cloud Storage signed URLs, and emails backers their delivery link via Mailgun. Backer data
comes from a BackerKit export CSV; source PDFs live in a Google Drive folder synced locally (not
in this repo). Absorbed the former standalone `send-digital-downloads` (formerly
`sickle-mailing-tools`) app, which handled the Mailgun-send half.

Pipeline — each stage is a separate command, run manually in sequence (no unified pipeline):

```
build-bundles        →  bundle zips + bundle_assignments.csv   (data/outputs/zips/bundles/)
upload-gcs           →  uploaded blobs + delivery_assignments.csv (mail-merge ready)
send-delivery-links  →  emails each backer their signed download link via Mailgun
```

`build-zips` is the per-backer variant (one zip per backer); `build-bundles` groups backers by
their unique (books, system) combination and produces one zip per combination plus a mapping CSV.
`build-bundles` is the one actually used for fulfillment — `build-zips` predates it.

## Commands

```bash
uv sync                                                     # install deps
cp .env.example .env                                        # then fill in MAILGUN_API_KEY

uv run build-bundles --dry-run                              # plan only, no zips written
uv run build-bundles                                        # write zips + bundle_assignments.csv
uv run build-bundles --digital-dir "/path/to/Sickle & Torch" # override PDF source root
uv run build-bundles --only 12,47                            # limit to specific Backer #s (testing)

uv run upload-gcs data/outputs/zips/bundles \
    --bucket 'gs://loreplaypress-downloads/sickle&torch' \
    --signer-email url-signer@my-project.iam.gserviceaccount.com \
    --expiry 7d

# Dry run against the single-recipient fixture (no GCS signing, no Mailgun call)
uv run send-delivery-links \
    --template "sickle & torch delivery" \
    --bucket 'gs://loreplaypress-downloads/sickle&torch' \
    --signer-email url-signer@api-project-992432653598.iam.gserviceaccount.com \
    --csv data/inputs/test_bundle_assignments.csv \
    --dry-run

# Real send (defaults --csv to data/inputs/bundle_assignments.csv)
uv run send-delivery-links \
    --template "sickle & torch delivery" \
    --bucket 'gs://loreplaypress-downloads/sickle&torch' \
    --signer-email url-signer@api-project-992432653598.iam.gserviceaccount.com \
    --expiry 7d

uv run ruff check .                                          # lint
```

`upload-gcs` and `send-delivery-links` both use gcloud Application Default Credentials (`gcloud
auth application-default login`) and impersonate a signer service account (`--signer-email`) to
mint V4 signed URLs (max lifetime 7 days, the GCS hard limit). `upload-gcs --skip-upload` re-signs
existing blobs without re-uploading (use when URLs have expired but the zips haven't changed).
`send-delivery-links` additionally needs `MAILGUN_API_KEY` in `.env` (copy from `.env.example`)
and the named Mailgun stored template (e.g. `"sickle & torch delivery"`) must already exist in the
Mailgun dashboard — the script only *sends against* it, never creates/edits it.

`make test` from the workspace root runs `tests/`, which covers the zip and bundle building. The
upload and send commands have no test. `tester.py` is a throwaway manual script for one-off Mailgun
sends, not a pytest test, and isn't wired into `pyproject.toml` scripts.

## Architecture

Five scripts in `src/digital_downloads/`, sharing one config/helper module and one `APP_ROOT`:

- **`build_digital_zips.py`** — the original per-backer script. Also doubles as the shared
  config module: `PDF_FILES` (the `(book_label, system) → Path` map), `DIGITAL_COLS` (CSV column
  → book label), `SYS_COL`, `DIGITAL_DIR`, and helpers (`normalize_system`, `claimed_books`,
  `files_for`, etc.) all live here and are imported by the other build/upload scripts.
- **`build_digital_bundles.py`** — imports the `build_digital_zips` *module itself* (aliased
  `bdz`), not just its symbols, because overriding `DIGITAL_DIR`/`PDF_FILES` at runtime (via
  `--digital-dir`) must be visible to `files_for()`, which reads those names off the module at
  call time. Groups backers by `(frozenset(books), system)`, builds one zip per unique
  combination, and writes `bundle_assignments.csv` (Email, Zip filename, Backer name).
- **`upload_bundles_to_gcs.py`** — reads `bundle_assignments.csv`, uploads each unique bundle zip
  to GCS (skipping upload if the remote MD5 already matches), signs a V4 URL per bundle, and
  writes `delivery_assignments.csv` (Email, Backer name, Zip filename, Signed URL, Expires at).
  One signed URL is shared by every backer assigned to the same bundle.
- **`send_delivery_links.py`** — reads a bundle-assignments CSV (`Email, Zip filename, Backer
  name` columns) at `data/inputs/bundle_assignments.csv`, generates a V4 signed GCS download URL
  per unique zip (cached so a zip shared by multiple backers is only signed once), and emails
  each backer via the shared [`mailgun-client`](../mailgun-client/) workspace package (also used
  by `invoicing`) using a Mailgun-hosted stored template. Per-row template variables (`name`,
  `download_link`, `zip_filename`, `expires_at`) are passed as Mailgun's `v:<name>` form fields,
  not the `h:X-Mailgun-Variables` SMTP header form — only the former was confirmed (by observing
  real delivered emails) to actually substitute into a stored template body.
- **`tester.py`** — a standalone, hardcoded manual test script for sending a single Mailgun
  message; not part of the CLI/package flow.
- **`assets/templates/*.html`** — design *sources* for the delivery email and newsletter drafts.
  The scripts never read these files directly — they reference the corresponding template by name
  on Mailgun. Treat these as design references to keep in sync with what's uploaded to Mailgun,
  not as live template files.

`src/digital_downloads/__init__.py` defines `APP_ROOT`/`DATA_DIR`/`INPUTS_DIR`/`OUTPUTS_DIR` as
the single source of truth for repo-relative paths; all scripts build their defaults off these.

**Editing `PDF_FILES` / `DIGITAL_COLS` in `build_digital_zips.py` affects all the build/upload
scripts** — there's no independent config per script.

**No unified pipeline**: `build-bundles`'s output `bundle_assignments.csv` (at
`data/outputs/zips/bundles/`) and `send-delivery-links`'s input `bundle_assignments.csv` (at
`data/inputs/`) are two different files at two different paths that happen to share a name — the
file is hand-copied between them; don't add automated wiring between the two without being asked.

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

### Data files

- `data/inputs/` (gitignored — holds backers' records) has the BackerKit export CSV, production
  tracker, `bundle_assignments.csv` (real, PII-bearing backer→reward map), and
  `test_bundle_assignments.csv` (single-recipient dry-run fixture). A fresh clone has none of them;
  the fixture is one row under the header `Email,Zip filename,Backer name`.
- `data/outputs/` (gitignored — includes multi-hundred-MB zips) holds generated zips and
  fulfillment CSVs.

## Conventions

- Package management is `uv`, not raw pip — dependencies live only in `pyproject.toml`.
- Ruff config is centralized at the workspace root (`../../pyproject.toml`); this package's
  `pyproject.toml` only `extend`s it to keep `src = ["src"]` scoped locally (so sibling workspace
  packages like `mailgun-client` are still treated as third-party imports, not first-party).
