"""
email_content.py
=================
Subject lines, template names, and CSV-row -> template-variable mappings for
the emails this app sends. The Mailgun client itself lives in the shared
`mailgun-client` package (see pyproject.toml); this module is just content.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Shipping-invoice delivery email — shared by send_emails.py and the combined
# --send path in generate_invoices.py.
# ---------------------------------------------------------------------------

INVOICE_TEMPLATE = "invoice"
SUBJECT = "Your Sickle & Torch shipping invoice"


def template_vars(row: dict) -> dict:
    """Map an invoices-CSV row to the variables the `invoice` template renders
    (its CTA points at {{pay_url}})."""
    return {
        "name": row.get("name", ""),
        "product": row.get("product", ""),
        "system": row.get("system", ""),
        "amount": row.get("amount", "") or row.get("shipping_cost", ""),
        "pay_url": row.get("pay_url", ""),
        "invoice_number": row.get("invoice_number", ""),
    }


# ---------------------------------------------------------------------------
# Unpaid-invoice reminder email — shared by send_reminders.py. Uses a SEPARATE
# Mailgun template from the invoice-delivery one above.
# ---------------------------------------------------------------------------

REMINDER_TEMPLATE = "shipping-invoice-reminder"
REMINDER_SUBJECT = "Action Required: Shipping Invoice for Sickle & Torch"


def reminder_template_vars(row: dict) -> dict:
    """Map an unpaid-invoices CSV row (from list_unpaid_invoices.py) to the
    variables the reminder template renders."""
    return {
        "name": row.get("name", ""),
        "product": row.get("product", ""),
        "system": row.get("system", ""),
        "amount": row.get("due_amount") or row.get("amount", ""),
        "pay_url": row.get("pay_url", ""),
        "invoice_number": row.get("invoice_number", ""),
        "due_date": row.get("due_date", ""),
    }
