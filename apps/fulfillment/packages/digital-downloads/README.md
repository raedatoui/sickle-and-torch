# digital-downloads

Builds the digital deliverable zips for the **Sickle & Torch** Kickstarter and delivers them
via Google Cloud Storage signed URLs.

Pipeline:

```
build-bundles   →  bundle zips + bundle_assignments.csv   (data/outputs/zips/)
upload-gcs      →  uploaded blobs + delivery_assignments.csv (mail-merge ready)
```

`build-zips` is the per-backer variant (one zip each); `build-bundles` groups backers by their
unique (books, system) combination and produces one zip per combination plus a mapping CSV.

## Layout

```
src/digital_downloads/
├── build_digital_zips.py      # per-backer zips (also the shared config/helpers)
├── build_digital_bundles.py   # per-bundle zips + bundle_assignments.csv
└── upload_bundles_to_gcs.py   # upload + V4 signed URLs + delivery CSV
data/
├── inputs/    # BackerKit export CSV + production tracker
└── outputs/   # generated zips + fulfillment CSVs (gitignored)
```

## Setup

```bash
uv sync
```

## Source PDFs (`DIGITAL_DIR`)

The book PDFs are **not** in this repo — they live in a Google Drive folder synced locally.
`build_digital_zips.py` defaults to a machine-specific path; override it with either:

```bash
export DIGITAL_DIR="/path/to/Sickle & Torch"        # env var
# or
uv run build-bundles --digital-dir "/path/to/Sickle & Torch"
```

## Commands

```bash
uv run build-bundles --dry-run          # plan only, no zips written
uv run build-bundles                    # write zips + bundle_assignments.csv to data/outputs/zips
uv run upload-gcs data/outputs/zips/bundles \
    --bucket 'gs://typedef/sickle&torch' \
    --signer-email url-signer@my-project.iam.gserviceaccount.com \
    --expiry 7d
```

`upload-gcs` uses gcloud Application Default Credentials (`gcloud auth application-default
login`) and impersonates a signer service account (`--signer-email`) to mint V4 signed URLs
(max lifetime 7 days).

Lint: `uv run ruff check .`
