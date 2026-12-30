from invoicing import email_content


def test_invoice_email_falls_back_to_the_shipping_cost():
    assert email_content.template_vars({"shipping_cost": "7.50"})["amount"] == "7.50"
    assert email_content.template_vars({"amount": "8.00", "shipping_cost": "7.50"})["amount"] == "8.00"


def test_reminder_asks_for_what_is_still_due():
    row = {"amount": "20.00", "due_amount": "5.00", "pay_url": "https://example.com/pay", "due_date": "2001-01-01"}
    variables = email_content.reminder_template_vars(row)
    assert (variables["amount"], variables["pay_url"], variables["due_date"]) == (
        "5.00",
        row["pay_url"],
        row["due_date"],
    )
    assert email_content.reminder_template_vars({"amount": "20.00", "due_amount": ""})["amount"] == "20.00"
