from urllib.parse import parse_qs

import httpx
import pytest

from mailgun_client import MAILGUN_BASE, MailgunClient, MailgunConfig, MailgunError
from mailgun_client import client as module

CONFIG = MailgunConfig(domain="mg.example.com", api_key="invented-key", from_addr="Sender <sender@example.com>")


def client(handler, config=CONFIG):
    """A MailgunClient whose requests are answered by `handler` and never leave the process."""
    return MailgunClient(httpx.Client(base_url=MAILGUN_BASE, transport=httpx.MockTransport(handler)), config)


def send(mailgun, to_name="Person A"):
    return mailgun.send_template(
        to_name=to_name, to_email="owner@example.com", subject="Hello", template="invoice", variables={"amount": 7}
    )


def test_posts_the_template_with_its_variables():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"id": "<1@mg.example.com>"})

    assert send(client(handler)) == "<1@mg.example.com>"
    [request] = seen
    assert (request.method, str(request.url)) == ("POST", f"{MAILGUN_BASE}/v3/mg.example.com/messages")
    assert request.headers["Authorization"].startswith("Basic ")
    form = {k: v for k, [v] in parse_qs(request.content.decode()).items()}
    assert form == {
        "from": CONFIG.from_addr,
        "to": "Person A <owner@example.com>",
        "subject": "Hello",
        "template": "invoice",
        "v:amount": "7",
    }


def test_adds_reply_to_and_sends_a_bare_address_without_a_name():
    forms = []

    def handler(request):
        forms.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"id": "1"})

    config = MailgunConfig(**{**vars(CONFIG), "reply_to": "reply@example.com"})
    send(client(handler, config), to_name="")
    assert forms[0]["to"] == ["owner@example.com"]
    assert forms[0]["h:Reply-To"] == ["reply@example.com"]


def test_retries_a_busy_server_and_waits_as_told(monkeypatch):
    waits = []
    monkeypatch.setattr(module.time, "sleep", waits.append)
    answers = iter(
        [httpx.Response(429, headers={"Retry-After": "5"}), httpx.Response(503), httpx.Response(200, json={"id": "1"})]
    )
    assert send(client(lambda request: next(answers))) == "1"
    assert waits == [5.0, 2.0]


@pytest.mark.parametrize(("status", "calls"), [(401, 1), (500, 4)])
def test_gives_up(monkeypatch, status, calls):
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, text="no")

    with pytest.raises(MailgunError, match=str(status)):
        send(client(handler))
    assert len(seen) == calls


def test_names_the_missing_setting(monkeypatch):
    monkeypatch.setenv("MAILGUN_DOMAIN", "mg.example.com")
    monkeypatch.delenv("MAILGUN_API_KEY", raising=False)
    with pytest.raises(ValueError, match="MAILGUN_API_KEY"):
        MailgunConfig.from_env()
