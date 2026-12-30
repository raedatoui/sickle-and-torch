import pandas as pd
import pytest

from invoicing.cli import build_invoicing_csv as build

BACKER = {
    "Has Address": "Yes",
    "Ship Country": "Canada",
    "Name": "Person",
    "Ship Name": "",
    "Reward Title": "Invented Tier",
    "System": "",
    "Ship Address 1": "1 Example Street",
    "Ship Address 2": "",
    "Ship City": "Example City",
    "Ship State": "",
    "Ship Postal": "00000",
}


@pytest.mark.parametrize(
    ("bundle", "system"),
    [
        ("", ""),
        ("Books - DCC.zip", "DCC"),
        ("Books - 5E.zip", "5E"),
        ("Books - Shadowdark.zip", "Shadowdark"),
        ("Books - all.zip", "ALL_SYSTEMS"),
        ("Books - DCC + 5E.zip", "ALL_SYSTEMS"),
        ("Books.zip", ""),
    ],
)
def test_infers_the_system_from_the_bundle_name(bundle, system):
    assert build.infer_system_from_bundle(bundle) == system


def test_charges_each_backer_who_has_an_address_and_a_shipping_row(tmp_path, monkeypatch, capsys):
    charges = {
        # email, country, charge as the sheet writes it
        "shipping_full_bundle.csv": [
            (" A@Example.com ", "Canada", "$1,012.50"),
            ("d@example.com", "No Address", "$5.00"),
        ],
        "shipping_rulebook.csv": [("b@example.com", "Canada", "$4.00"), ("c@example.com", "Canada", "to be decided")],
        "shipping_retailer.csv": [("e@example.com", "Atlantis", "6 x $7.23 ($43.38)")],
    }
    for name in build.SHIPPING_FILES.values():
        rows = [dict(zip(("Email", "Country", "Shipping Charge"), r, strict=True)) for r in charges.get(name, [])]
        pd.DataFrame(rows, columns=["Email", "Country", "Shipping Charge"]).to_csv(tmp_path / name, index=False)
    backers = [{**BACKER, "Email": f"{who}@example.com"} for who in "abcde"]
    backers[1]["Has Address"] = "No"
    backers[4]["Ship Country"] = "Atlantis"
    pd.DataFrame(backers).to_csv(tmp_path / "backers.csv", index=False)
    pd.DataFrame([{"Email": "a@example.com", "Zip filename": "Books - 5E.zip"}]).to_csv(
        tmp_path / "digital_bundles.csv", index=False
    )
    out = tmp_path / "out" / "paypal_invoices.csv"
    monkeypatch.setattr(build, "DATA", tmp_path)
    monkeypatch.setattr(build, "OUT", out)

    assert build.main() == 0

    rows = pd.read_csv(out, dtype=str).fillna("")
    assert rows["email"].tolist() == ["a@example.com", "e@example.com"]
    assert rows["shipping_cost"].tolist() == ["1012.50", "43.38"]  # the retailer's total, not the unit price
    assert rows["country_code"].tolist() == ["CA", "Atlantis"]  # an unknown country stays visible
    assert rows["system"].tolist() == ["5E", ""]
    assert rows["product"][0] == "Invented Tier — shipping (Full Bundle)"
    assert "Total shipping to invoice: $1055.88" in capsys.readouterr().out
