import pytest

from invoicing.cli import send_one_email

FIELDS = {
    "email": "ada@example.com",
    "name": "Ada Example",
    "product": "Rulebook",
    "system": "5E",
    "amount": "7.50",
    "invoice_number": "ST-0001",
    "pay_url": "https://example.com/pay/#INV-1",
}


@pytest.fixture
def recipient(monkeypatch):
    for field, value in FIELDS.items():
        monkeypatch.setenv(f"RECIPIENT_{field.upper()}", value)


def test_reads_the_recipient_from_the_environment(recipient):
    assert send_one_email.recipient_from_env() == FIELDS


def test_names_the_missing_recipient_settings(recipient, monkeypatch):
    monkeypatch.delenv("RECIPIENT_EMAIL")
    monkeypatch.setenv("RECIPIENT_PAY_URL", " ")
    with pytest.raises(ValueError, match="RECIPIENT_EMAIL, RECIPIENT_PAY_URL"):
        send_one_email.recipient_from_env()
