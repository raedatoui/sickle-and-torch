import csv
from decimal import Decimal

import pytest

from invoicing import io_csv

ROW = {
    "name": " Person A ",
    "email": "owner@example.com",
    "product": "Full Bundle",
    "system": "DCC",
    "address_line_1": "1 Example Street",
    "address_line_2": "",
    "city": "Example City",
    "state": "",
    "postal_code": "00000",
    "country_code": "us",
    "shipping_cost": "7.5",
}


def write(path, *rows, fields=io_csv.BACKER_FIELDS):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def test_reads_and_normalizes_a_row(tmp_path):
    [backer] = io_csv.read_backers(write(tmp_path / "backers.csv", ROW))
    assert (backer.name, backer.country_code, backer.shipping_cost) == ("Person A", "US", Decimal("7.5"))
    assert backer.amount_str == "7.50"
    assert backer.to_csv_dict()["shipping_cost"] == "7.50"


@pytest.mark.parametrize(
    ("column", "value"),
    [("name", "  "), ("email", "nobody"), ("country_code", "USA"), ("shipping_cost", "0"), ("shipping_cost", "-1")],
)
def test_rejects_a_bad_row_and_names_it(tmp_path, column, value):
    path = write(tmp_path / "backers.csv", ROW, {**ROW, column: value})
    with pytest.raises(io_csv.BackerCSVError, match=rf"row 2 \[{column}\]"):
        io_csv.read_backers(path)


def test_rejects_a_missing_column(tmp_path):
    fields = [f for f in io_csv.BACKER_FIELDS if f != "shipping_cost"]
    with pytest.raises(io_csv.BackerCSVError, match="missing required columns: shipping_cost"):
        io_csv.read_backers(write(tmp_path / "backers.csv", ROW, fields=fields))


def test_writes_the_invoice_columns_and_reads_them_back(tmp_path):
    path = tmp_path / "out" / "invoices.csv"
    io_csv.write_invoices(path, [{**ROW, "invoice_id": "INV-1", "not_a_column": "x"}])
    [back] = io_csv.read_invoice_rows(path)
    assert list(back) == io_csv.INVOICE_FIELDS
    assert (back["invoice_id"], back["pay_url"]) == ("INV-1", "")


def test_a_missing_send_log_is_empty(tmp_path):
    assert io_csv.read_send_log(tmp_path / "none.csv") == []
