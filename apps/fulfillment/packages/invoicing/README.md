# invoicing

PayPal invoicing + Mailgun delivery for **Sickle & Torch** post-campaign shipping.

Backers are billed for shipping by creating one PayPal invoice each, *sent* with
`send_to_recipient=false` so PayPal emails nobody — we keep the returned payer-view link and
deliver it ourselves through a branded Mailgun template.

## Layout

```
src/invoicing/
├── io_csv.py / email_content.py / paypal.py   # library: CSV I/O, email content/templates, PayPal client
├── assets/invoice.html                        # reference copy of the email design (Mailgun hosts the live one)
├── assets/reminder.html                       # reference copy of the unpaid-invoice reminder design (Mailgun hosts the live one)
└── cli/                                       # command modules, one per console script
data/
├── inputs/         # backers.csv, paypal_invoices.csv, done.csv, sent.csv
│   └── raw/        # raw BackerKit export + shipping tabs (build-csv / build-dashboard read these)
└── outputs/        # generated invoices/send-logs/xlsx (gitignored)
```

The Mailgun client itself lives in the sibling [`mailgun-client`](../mailgun-client/) package (a
local `uv` path dependency, shared with `send-digital-downloads`).

## Setup

```bash
uv sync                 # create .venv and install deps
cp .env.example .env    # then fill in PayPal + Mailgun credentials
```

## Commands

Run via `uv run <command>` (defined in `pyproject.toml`):

| Command | What it does |
|---|---|
| `invoice-build-csv` | Build `data/inputs/paypal_invoices.csv` from the raw export + shipping tabs |
| `invoice-build-dashboard` | Build the customer dashboard xlsx in `data/outputs/` |
| `invoice-generate` | Create one PayPal invoice per row (`--send` to also email; `--dry-run` to simulate) |
| `invoice-send` | Deliver pay links via Mailgun from a generated invoices CSV |
| `invoice-send-one` | One-off Mailgun send (edit the recipient block at the top of the module) |
| `invoice-download` | Read-only: dump every PayPal invoice to JSON + flattened CSV |
| `invoice-list-unpaid` | Read-only: pull every PayPal invoice with status=SENT to a CSV |
| `invoice-send-reminders` | Email a reminder for each row in an unpaid-invoices CSV, via a separate Mailgun template |
| `invoice-inspect` | Read-only: report the stored business name on each invoice |
| `invoice-rename` | Bulk-set `invoicer.business_name` (dry-run by default; `--apply` to write) |

Typical end-to-end run:

```bash
uv run invoice-generate \
    --input data/inputs/backers.csv \
    --output data/outputs/invoices_$(date +%F).csv --send
uv run invoice-send \
    --input data/outputs/invoices_$(date +%F).csv \
    --log data/outputs/send_log_$(date +%F).csv
```

## Notes

- **Rotate the Mailgun API key.** A real key was previously committed in `.env.example`; it has
  been blanked. Rotate it in Mailgun and put the new value only in `.env` (gitignored).
- `data/inputs/backers.csv` (billing-schema sample) and `data/inputs/raw/backers.csv` (raw
  BackerKit export) are different files with different schemas — kept both intentionally.
- Lint: `uv run ruff check .`
