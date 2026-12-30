# digital-downloads

Builds the digital deliverable zips for the **Sickle & Torch** Kickstarter, delivers them via
Google Cloud Storage signed URLs, and emails backers their delivery links via Mailgun.

Pipeline (each stage is a separate command — no unified pipeline, run manually in order):

```
build-bundles        →  bundle zips + bundle_assignments.csv     (data/outputs/zips/bundles/)
upload-gcs           →  uploaded blobs + delivery_assignments.csv (mail-merge ready)
send-delivery-links  →  emails each backer their signed download link via Mailgun
```

`build-zips` is the per-backer variant (one zip each); `build-bundles` groups backers by their
unique (books, system) combination and produces one zip per combination plus a mapping CSV —
`build-bundles` is the one actually used for fulfillment.

## Layout

```
src/digital_downloads/
├── build_digital_zips.py      # per-backer zips (also the shared config/helpers)
├── build_digital_bundles.py   # per-bundle zips + bundle_assignments.csv
├── upload_bundles_to_gcs.py   # upload + V4 signed URLs + delivery CSV
├── send_delivery_links.py     # sign GCS links + email via Mailgun
├── tester.py                  # throwaway manual Mailgun send test
└── assets/templates/          # design-source HTML (delivery email + newsletter drafts).
                                #   *source only* — scripts reference Mailgun stored templates by name.
data/
├── inputs/    # BackerKit export CSV, production tracker, bundle_assignments.csv (PII, gitignored),
│              # test_bundle_assignments.csv (single-recipient dry-run fixture, committed)
└── outputs/   # generated zips + fulfillment CSVs (gitignored)
```

The Mailgun client itself lives in the sibling [`mailgun-client`](../mailgun-client/) workspace
package, shared with `invoicing`. `tester.py` is untouched and still calls the Mailgun HTTP API
directly via `requests` — it's a throwaway script, not part of the CLI/package flow.

**`build-bundles`'s output `bundle_assignments.csv`** (at `data/outputs/zips/bundles/`) and
**`send-delivery-links`'s input `bundle_assignments.csv`** (at `data/inputs/`) are two different
files at two different paths that happen to share a name — there is no automated hand-off between
them; copy the file over manually between running `build-bundles`/`upload-gcs` and
`send-delivery-links`.

## Setup

```bash
uv sync
cp .env.example .env   # then fill in MAILGUN_API_KEY
```

## Source PDFs (`DIGITAL_DIR`)

The book PDFs are **not** in this repo — they live in a Google Drive folder synced locally.
`build_digital_zips.py` defaults to a machine-specific path; override it with either:

```bash
export DIGITAL_DIR="/path/to/Sickle & Torch"        # env var
# or
uv run build-bundles --digital-dir "/path/to/Sickle & Torch"
```

## Prerequisites for GCS signing / sending delivery links

- **gcloud Application Default Credentials**: `gcloud auth application-default login`
- **`roles/iam.serviceAccountTokenCreator`** on the signer service account (passed via
  `--signer-email`), so the scripts can impersonate it to sign V4 URLs (max lifetime 7 days).
- Access to the GCS bucket (`loreplaypress-downloads`, prefix `sickle&torch`). The bucket is private:
  the zips can only be downloaded through the signed links.
- For `send-delivery-links`: the named Mailgun stored template (e.g. `"sickle & torch delivery"`)
  must already exist in Mailgun, and `MAILGUN_API_KEY` must be set in `.env`.

## Commands

```bash
uv run build-bundles --dry-run          # plan only, no zips written
uv run build-bundles                    # write zips + bundle_assignments.csv to data/outputs/zips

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
```

Lint: `uv run ruff check .` (from within this package, or `make lint` from the workspace root).
