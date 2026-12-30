# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A small Python CLI toolkit that bills Kickstarter backers of the "Sickle & Torch" tabletop RPG (published by Lore Play Press) for post-campaign shipping. It creates one PayPal invoice per backer via the PayPal Invoicing v2 API, then delivers the pay link through a branded Mailgun email — PayPal is used purely as an invoice/payment backend (`send_to_recipient=false`) and never emails the customer directly. Everything is file-based (CSV in/out); there is no web server or database.

## Commands

    uv sync                          # install deps into .venv
    cp .env.example .env             # then fill in PayPal + Mailgun credentials
    uv run ruff check .              # lint (the only configured quality gate)
    uv run ruff format .             # format

    uv run <command>                 # any console-script entry point below

`make test` from the workspace root runs `tests/`, which covers the CSVs, amounts and email variables. The PayPal and send commands have no test: the `--dry-run` flags on the billing/email scripts are the substitute — they simulate the full flow with placeholder ids/URLs and make no external calls.

### CLI entry points (`pyproject.toml [project.scripts]`, all `invoicing.cli.*:main`)

| Command | Role |
|---|---|
| `invoice-build-csv` | ETL: raw BackerKit export + shipping tabs → `data/inputs/paypal_invoices.csv` |
| `invoice-build-dashboard` | ETL: raw export → `data/outputs/Sickle_Torch_Customer_Dashboard.xlsx` |
| `invoice-generate` | Core pipeline: `backers.csv` → one PayPal invoice per row → invoices CSV (`--send` to also email in the same pass, `--dry-run` to simulate) |
| `invoice-send` | Delivers pay links via Mailgun from a generated invoices CSV, de-duped against a send-log CSV |
| `invoice-send-one` | One-off Mailgun send (edit the hardcoded recipient in the module) |
| `invoice-download` | Read-only: dumps every PayPal invoice to JSON + flattened CSV |
| `invoice-list-unpaid` | Read-only: dumps every PayPal invoice with status=SENT to a CSV |
| `invoice-send-reminders` | Emails a reminder (separate template) for each row in an unpaid-invoices CSV, de-duped against its own reminder-log CSV |
| `invoice-inspect` | Read-only: reports the stored `invoicer.business_name` per invoice |
| `invoice-rename` | Bulk-rewrites `invoicer.business_name` across invoices (dry-run by default, `--apply` to write) |

## Architecture

    src/invoicing/
    ├── io_csv.py         # Backer pydantic model + all CSV schemas (single source of truth), read/write helpers
    ├── paypal.py         # PayPal Invoicing v2 client: OAuth2, create/send/list/get/update invoice, retry/backoff
    ├── email_content.py  # subject lines, template names, and CSV-row -> template-variable mappings
    └── cli/               # one module per console-script command, each with argparse + main() -> int

The Mailgun client itself (`MailgunClient`/`MailgunConfig`/`MailgunError`) is **not** in this
package — it's imported from the sibling [`mailgun-client`](../mailgun-client/) workspace package,
shared with `digital-downloads` (`{ workspace = true }` in `[tool.uv.sources]`). `template`
is passed as an explicit argument to `send_template()`, not stored on the config — this app needs
two different templates (`INVOICE_TEMPLATE` for delivery, `REMINDER_TEMPLATE` for unpaid reminders)
from `email_content.py`. See that package's CLAUDE.md for the client itself, including why template
variables are sent as `v:<name>` fields rather than `h:X-Mailgun-Variables`.

Data flow: `invoice-build-csv` / `invoice-build-dashboard` turn the raw BackerKit export in `data/inputs/raw/` into the billing-schema `data/inputs/backers.csv` (validated by the `Backer` model in `io_csv.py`). `invoice-generate` reads that, creates+activates a PayPal invoice per backer (silently — `send_to_recipient=false`), and writes `data/outputs/invoices_<date>.csv`. `invoice-send` reads that CSV and emails the pay link via Mailgun, writing/de-duping against `data/outputs/send_log_<date>.csv`. `invoice-download` / `invoice-inspect` / `invoice-rename` operate directly against the live PayPal account, independent of the CSV pipeline. `invoice-list-unpaid` pulls unpaid (status=SENT) invoices to a CSV; `invoice-send-reminders` emails each one a reminder via a separate template, deduped against its own reminder-log CSV.

Config is env-var based via `python-dotenv`: every live-mode script calls `load_dotenv(APP_ROOT / ".env")` then builds `PayPalConfig.from_env()` / `MailgunConfig.from_env()` (plain dataclasses, not pydantic settings) — both raise on missing required vars. `APP_ROOT` (and `DATA_DIR`/`INPUTS_DIR`/`OUTPUTS_DIR`) is defined once in `src/invoicing/__init__.py` and imported everywhere rather than recomputed.

### Things worth knowing before changing this code

- **No dedup on invoice creation.** PayPal auto-assigns invoice numbers (the code never sets `detail.invoice_number`, to avoid `DUPLICATE_INVOICE_NUMBER` on re-issue). Re-running `invoice-generate` always creates new invoices — run it deliberately, never in a retry loop.
- **Email sending IS de-duped**, via the send-log CSV keyed by `invoice_id` (or email) — see `dedup_key()` in `cli/send_emails.py`. Safe to re-run.
- **Mutating PayPal-account scripts default to dry-run.** `invoice-rename` requires `--apply` to actually write; `invoice-generate`/`invoice-send` accept `--dry-run` to simulate. Preserve this "safe by default" pattern in any new script that writes to PayPal or sends email.
- **Two different `backers.csv` files coexist on purpose:** `data/inputs/backers.csv` (billing schema, matches the `Backer` model) vs `data/inputs/raw/backers.csv` (raw BackerKit export, different columns). Don't merge or rename these.
- **PayPal invoice updates are a full-object replace.** `rename_invoicer.py` GETs the canonical invoice before PUTting it back with one field changed, stripping server-managed fields (`READ_ONLY_TOP`) — any new PayPal-mutating script must follow the same GET-then-PUT shape.
- Country codes must be ISO-2 for PayPal; `build_invoicing_csv.py` maintains a manual `COUNTRY_TO_ISO2` map and flags unknown countries rather than guessing.
- Never commit `.env` (a real Mailgun key was previously committed and had to be rotated — see git history/README) — secrets belong only in the gitignored `.env`.
