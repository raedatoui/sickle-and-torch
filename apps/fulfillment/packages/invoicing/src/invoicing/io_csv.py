#!/usr/bin/env python3
"""
io_csv.py
=========
Typed CSV read/write for the invoicing pipeline.

- `Backer` is a pydantic model for one input row of backers.csv. We validate
  every row up front so a malformed file fails fast instead of half-billing.
- The output ("invoices") CSV is all input columns plus the invoice fields the
  generate step produces. The send step reads that CSV back as plain dict rows
  (it's our own output, so no re-validation) and writes a small send-log CSV.

Column orders live here as the single source of truth so both scripts agree on
the schema.
"""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

# ---------------------------------------------------------------------------
# Column schemas — keep both scripts in lockstep.
# ---------------------------------------------------------------------------

BACKER_FIELDS = [
    "name",
    "email",
    "product",
    "system",
    "address_line_1",
    "address_line_2",
    "city",
    "state",
    "postal_code",
    "country_code",
    "shipping_cost",
]

# Extra columns generate_invoices.py appends to each backer row.
INVOICE_EXTRA_FIELDS = [
    "invoice_id",
    "invoice_number",
    "pay_url",
    "amount",
    "status",
    "error",
]

INVOICE_FIELDS = BACKER_FIELDS + INVOICE_EXTRA_FIELDS

SEND_LOG_FIELDS = ["email", "invoice_id", "mailgun_id", "status", "error"]

# Columns for the unpaid-invoices CSV written by list_unpaid_invoices.py.
UNPAID_INVOICE_FIELDS = [
    "invoice_id",
    "invoice_number",
    "status",
    "name",
    "email",
    "product",
    "system",
    "amount",
    "due_amount",
    "currency",
    "due_date",
    "pay_url",
]


# ---------------------------------------------------------------------------
# Backer model
# ---------------------------------------------------------------------------

class Backer(BaseModel):
    """One row of backers.csv. Spec says assume clean+complete; we still
    validate so a bad export is caught before any invoice is created."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str
    email: str
    product: str
    system: str           # game system / edition, e.g. "Shadowdark", "5E", "DCC"
    address_line_1: str
    address_line_2: str = ""
    city: str
    state: str
    postal_code: str
    country_code: str
    shipping_cost: Decimal

    # Address fields are NOT required to be non-empty: international addresses
    # vary wildly (no state/province, sometimes no city or postal code), and
    # PayPal only mandates country_code (validated separately below). We only
    # insist on the non-address essentials here.
    @field_validator("name", "email", "product", "system")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("must not be blank")
        return v

    @field_validator("email")
    @classmethod
    def _looks_like_email(cls, v: str) -> str:
        # Cheap sanity check only — not a full RFC validator (keeps us off the
        # email-validator dependency). Spec assumes the export is clean.
        if "@" not in v or v.startswith("@") or v.endswith("@"):
            raise ValueError(f"not a valid email: {v!r}")
        return v

    @field_validator("country_code")
    @classmethod
    def _iso2(cls, v: str) -> str:
        v = v.strip().upper()
        if len(v) != 2 or not v.isalpha():
            raise ValueError(f"country_code must be ISO-2 alpha, got {v!r}")
        return v

    @field_validator("shipping_cost")
    @classmethod
    def _positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError(f"shipping_cost must be > 0, got {v}")
        return v

    @property
    def amount_str(self) -> str:
        """Currency-formatted shipping cost, e.g. '12.00'."""
        return f"{self.shipping_cost:.2f}"

    def to_csv_dict(self) -> dict[str, str]:
        """Render back to the original input columns (for the output CSV)."""
        d = self.model_dump()
        d["shipping_cost"] = self.amount_str
        return {k: str(d[k]) for k in BACKER_FIELDS}


# ---------------------------------------------------------------------------
# Reading / writing
# ---------------------------------------------------------------------------

class BackerCSVError(ValueError):
    """Raised when backers.csv is missing columns or has invalid rows."""


def read_backers(path: Path) -> list[Backer]:
    """Load and validate every row. Raises BackerCSVError on the first bad
    file (collecting all row errors) so we fail fast before any API calls."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        missing = [c for c in BACKER_FIELDS if c not in header]
        if missing:
            raise BackerCSVError(
                f"{path}: missing required columns: {', '.join(missing)}"
            )
        rows = list(reader)

    backers: list[Backer] = []
    errors: list[str] = []
    for i, row in enumerate(rows, start=1):
        try:
            backers.append(Backer.model_validate(row))
        except ValidationError as e:
            for err in e.errors():
                loc = ".".join(str(p) for p in err["loc"]) or "(row)"
                errors.append(f"  row {i} [{loc}]: {err['msg']}")

    if errors:
        raise BackerCSVError(
            f"{path}: {len(errors)} validation error(s):\n" + "\n".join(errors)
        )
    return backers


def write_invoices(path: Path, records: list[dict]) -> None:
    """Write the invoices output CSV (BACKER_FIELDS + INVOICE_EXTRA_FIELDS)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=INVOICE_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow({k: r.get(k, "") for k in INVOICE_FIELDS})


def write_unpaid_invoices(path: Path, records: list[dict]) -> None:
    """Write the unpaid-invoices CSV (UNPAID_INVOICE_FIELDS) produced by
    list_unpaid_invoices.py. Read back with read_invoice_rows() — same
    plain-dict-rows shape as the invoices CSV, no new reader needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=UNPAID_INVOICE_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow({k: r.get(k, "") for k in UNPAID_INVOICE_FIELDS})


def read_invoice_rows(path: Path) -> list[dict]:
    """Read the invoices CSV produced by generate_invoices.py as dict rows."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_send_log(path: Path, records: list[dict]) -> None:
    """Write the send-log CSV (SEND_LOG_FIELDS)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SEND_LOG_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow({k: r.get(k, "") for k in SEND_LOG_FIELDS})


def read_send_log(path: Path) -> list[dict]:
    """Read an existing send log for de-dup. Returns [] if it doesn't exist."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))
