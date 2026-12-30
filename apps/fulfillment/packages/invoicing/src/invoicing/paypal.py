#!/usr/bin/env python3
"""
paypal.py
=========
Thin PayPal REST Invoicing v2 client for the billing pipeline.

What it does:
  - OAuth2 client_credentials token, cached in-process.
  - Create a *draft* invoice for one backer.
  - Send it with `send_to_recipient=false` / `send_to_invoicer=false` — the key
    move: PayPal stores+activates the invoice but emails nobody, and the send
    response hands back the `payer-view` URL we embed in our own Mailgun email.

Retries with exponential backoff on 429 / 5xx (3 retries).

Invoice numbers are left to PayPal — we don't set `detail.invoice_number`, so
PayPal auto-assigns a unique sequential number. That avoids the
DUPLICATE_INVOICE_NUMBER 422 you hit when reusing a number (PayPal keeps a
number reserved even after the invoice is cancelled). The trade-off: there's no
built-in dedup, so re-running creates new invoices — run it deliberately.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

import httpx

from invoicing.io_csv import Backer

PAYPAL_BASES = {
    "sandbox": "https://api-m.sandbox.paypal.com",
    "live": "https://api-m.paypal.com",
}

# Statuses worth retrying — transient rate-limit / server errors.
RETRY_STATUS = {429, 500, 502, 503, 504}


def _parse_retry_after(header: str | None, fallback: float) -> float:
    """Seconds to honor a Retry-After header. PayPal sends delta-seconds;
    anything non-numeric (e.g. an RFC-7231 HTTP-date) falls back to our backoff
    delay so the retry loop never crashes on the header value."""
    if not header:
        return fallback
    try:
        return max(0.0, float(header))
    except ValueError:
        return fallback


@dataclass
class PayPalConfig:
    env: str
    client_id: str
    client_secret: str
    invoicer_email: str
    invoicer_name: str

    @property
    def base_url(self) -> str:
        try:
            return PAYPAL_BASES[self.env]
        except KeyError:
            raise ValueError(
                f"PAYPAL_ENV must be 'sandbox' or 'live', got {self.env!r}"
            ) from None

    @classmethod
    def from_env(cls) -> PayPalConfig:
        def need(key: str) -> str:
            val = os.environ.get(key, "").strip()
            if not val:
                raise ValueError(f"missing required env var: {key}")
            return val

        return cls(
            env=os.environ.get("PAYPAL_ENV", "sandbox").strip() or "sandbox",
            client_id=need("PAYPAL_CLIENT_ID"),
            client_secret=need("PAYPAL_CLIENT_SECRET"),
            # Optional: PayPal derives the invoicer from the credentials. Only
            # set this to OVERRIDE, and it must match the account behind the
            # creds (e.g. your sandbox business account) or PayPal 422s with
            # USER_NOT_FOUND. Leave blank to just use the credentialed account.
            invoicer_email=os.environ.get("PAYPAL_INVOICER_EMAIL", "").strip(),
            invoicer_name=os.environ.get("PAYPAL_INVOICER_NAME", "Sickle & Torch").strip(),
        )


@dataclass
class InvoiceResult:
    invoice_id: str
    invoice_number: str
    pay_url: str


def split_name(full_name: str) -> tuple[str, str]:
    """Split a full name into (given_name, surname) for PayPal's name object.
    PayPal requires both, so a single-token name reuses itself as surname."""
    parts = full_name.split()
    if not parts:
        return ("", "")
    if len(parts) == 1:
        return (parts[0], parts[0])
    return (parts[0], " ".join(parts[1:]))


class PayPalError(RuntimeError):
    """Raised for non-retryable PayPal API failures (message includes the
    PayPal error body when available)."""


class PayPalClient:
    def __init__(self, http: httpx.Client, cfg: PayPalConfig, debug: bool = False):
        self._http = http          # base_url == cfg.base_url, set by caller
        self._cfg = cfg
        self._token: str | None = None
        self._debug = debug

    # -- HTTP with retry/backoff --------------------------------------------

    def _request(self, method: str, url: str, *, retries: int = 3, **kw) -> httpx.Response:
        if self._debug:
            line = f"\n>>> {method} {self._http.base_url}{url}"
            if kw.get("json") is not None:
                line += "\n" + json.dumps(kw["json"], indent=2, default=str)
            print(line)
        delay = 1.0
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = self._http.request(method, url, **kw)
            except httpx.TransportError as e:
                # Network blip — treat like a retryable error.
                last_exc = e
                if attempt >= retries:
                    raise PayPalError(f"{method} {url} failed: {e}") from e
                time.sleep(delay)
                delay *= 2
                continue

            if resp.status_code < 400:
                return resp
            if resp.status_code in RETRY_STATUS and attempt < retries:
                time.sleep(_parse_retry_after(resp.headers.get("Retry-After"), delay))
                delay *= 2
                continue
            raise PayPalError(
                f"{method} {url} -> {resp.status_code}: {resp.text[:500]}"
            )
        # Loop only exits via return/raise above; this guards the type checker.
        raise PayPalError(f"{method} {url} failed: {last_exc}")

    # -- Auth ---------------------------------------------------------------

    def _get_token(self) -> str:
        if self._token:
            return self._token
        resp = self._request(
            "POST",
            "/v1/oauth2/token",
            auth=(self._cfg.client_id, self._cfg.client_secret),
            data={"grant_type": "client_credentials"},
            headers={"Accept": "application/json", "Accept-Language": "en_US"},
        )
        self._token = resp.json()["access_token"]
        return self._token

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._get_token()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    # -- Invoice lifecycle --------------------------------------------------

    def create_invoice(self, backer: Backer, invoice_date: str) -> str:
        """POST a draft invoice; return its PayPal invoice id. We deliberately
        do NOT set detail.invoice_number — PayPal auto-assigns a unique one, so
        there's never a duplicate-number conflict (e.g. re-issuing after a
        cancellation)."""
        given, surname = split_name(backer.name)
        # Only include email_address when explicitly configured — otherwise
        # PayPal uses the account the credentials belong to (avoids the
        # USER_NOT_FOUND 422 when a configured email doesn't match that account).
        # business_name goes directly on invoicer (the "Invoicing Business name"
        # field). Nesting it under invoicer.name is silently ignored by PayPal,
        # which then falls back to the account's legal business name.
        invoicer: dict = {"business_name": self._cfg.invoicer_name}
        if self._cfg.invoicer_email:
            invoicer["email_address"] = self._cfg.invoicer_email
        # Only country_code is required by PayPal; include the rest when present
        # so we never send empty strings (some intl rows lack state/city).
        address: dict = {"country_code": backer.country_code}
        for key, val in (
            ("address_line_1", backer.address_line_1),
            ("address_line_2", backer.address_line_2),
            ("admin_area_2", backer.city),
            ("admin_area_1", backer.state),
            ("postal_code", backer.postal_code),
        ):
            if val and val.strip():
                address[key] = val
        body = {
            "detail": {
                "currency_code": "USD",
                "invoice_date": invoice_date,
                "note": (
                    "Thank you for backing Sickle & Torch on Kickstarter! "
                    "This invoice covers shipping for your reward."
                ),
                "payment_term": {"term_type": "NET_30"},
            },
            "invoicer": invoicer,
            "primary_recipients": [
                {
                    "billing_info": {
                        "name": {"given_name": given, "surname": surname},
                        "email_address": backer.email,
                        "address": address,
                    }
                }
            ],
            "items": [
                {
                    "name": backer.product,
                    "description": f"Game system: {backer.system}",
                    "quantity": "1",
                    "unit_amount": {
                        "currency_code": "USD",
                        "value": backer.amount_str,
                    },
                    "unit_of_measure": "QUANTITY",
                }
            ],
        }
        resp = self._request("POST", "/v2/invoicing/invoices",
                             headers=self._auth_headers(), json=body)
        return _extract_invoice_id(resp.json())

    def send_invoice(self, invoice_id: str) -> str:
        """POST .../send with send_to_recipient=false; return the payer-view URL.

        Note: PayPal does NOT email anyone here; it just activates the invoice
        and hands back the payer-view link (rel=payer-view) — the public pay
        page we put in our own email."""
        resp = self._request(
            "POST",
            f"/v2/invoicing/invoices/{invoice_id}/send",
            headers=self._auth_headers(),
            json={"send_to_recipient": False, "send_to_invoicer": False},
        )
        # A 200 with an empty body can happen; guard it.
        data = resp.json() if resp.content else {}
        return _extract_payer_view(data)

    def create_and_send(self, backer: Backer, invoice_date: str) -> InvoiceResult:
        """Create a fresh invoice (PayPal auto-numbers it) and send it with
        send_to_recipient=false. Returns id, PayPal's number, and pay_url.

        Note: there's no dedup here — re-running creates a new invoice each
        time. The caller decides when to run."""
        invoice_id = self.create_invoice(backer, invoice_date)
        pay_url = self.send_invoice(invoice_id)
        return InvoiceResult(
            invoice_id=invoice_id,
            invoice_number=self._fetch_invoice_number(invoice_id),
            pay_url=pay_url,
        )

    def _fetch_invoice_number(self, invoice_id: str) -> str:
        """Best-effort read of PayPal's auto-assigned invoice number (for the
        output CSV). Never fails the row — returns '' if the lookup errors."""
        try:
            resp = self._request("GET", f"/v2/invoicing/invoices/{invoice_id}",
                                 headers=self._auth_headers())
            return str((resp.json().get("detail") or {}).get("invoice_number", "") or "")
        except PayPalError:
            return ""

    # -- Bulk read / update (used by rename_invoicer.py) --------------------

    def list_invoices(self, page_size: int = 100) -> list[dict]:
        """Return every invoice on the account as a list of raw invoice dicts,
        paging through /v2/invoicing/invoices until total_pages is exhausted."""
        out: list[dict] = []
        page = 1
        while True:
            resp = self._request(
                "GET",
                f"/v2/invoicing/invoices?total_required=true&page={page}&page_size={page_size}",
                headers=self._auth_headers(),
            )
            data = resp.json()
            items = data.get("items") or []
            out.extend(items)
            total_pages = int(data.get("total_pages") or 1)
            if page >= total_pages or not items:
                break
            page += 1
        return out

    def get_invoice(self, invoice_id: str) -> dict:
        """GET the full, canonical invoice object (needed before a PUT, which is
        a full replace)."""
        resp = self._request("GET", f"/v2/invoicing/invoices/{invoice_id}",
                             headers=self._auth_headers())
        return resp.json()

    def update_invoice(self, invoice_id: str, body: dict) -> dict:
        """PUT a full invoice object back. PayPal does NOT notify the recipient
        on update. Only works for editable statuses (draft/sent); paid or
        cancelled invoices 4xx."""
        resp = self._request("PUT", f"/v2/invoicing/invoices/{invoice_id}",
                             headers=self._auth_headers(), json=body)
        return resp.json() if resp.content else {}


# ---------------------------------------------------------------------------
# Response parsing — PayPal's create/send bodies vary by API version, so we
# probe a few shapes rather than assume one.
# ---------------------------------------------------------------------------

def _extract_invoice_id(data: dict) -> str:
    """Pull the invoice id out of a create-invoice response.

    Newer responses include `id`; older ones return only a self `href`
    (`.../invoices/INV2-XXXX-...`), so fall back to the last path segment."""
    if isinstance(data, dict):
        if data.get("id"):
            return str(data["id"])
        href = data.get("href")
        if href:
            return href.rstrip("/").rsplit("/", 1)[-1]
        for link in data.get("links", []):
            if link.get("rel") == "self" and link.get("href"):
                return link["href"].rstrip("/").rsplit("/", 1)[-1]
    raise PayPalError(f"could not extract invoice id from response: {data!r}")


def _extract_payer_view(data: dict) -> str:
    """Find the rel=payer-view href in a send response.

    The live PayPal send (202) returns a BARE link object —
    {"href": ".../invoice/p#INV2-...", "rel": "payer-view", "method": "GET"} —
    not a wrapped `links` array, so check that shape first and fall back to a
    links[] array for forward-compat."""
    if isinstance(data, dict):
        if data.get("rel") == "payer-view" and data.get("href"):
            return data["href"]
        for link in data.get("links", []):
            if link.get("rel") == "payer-view" and link.get("href"):
                return link["href"]
    raise PayPalError(f"no payer-view link in send response: {data!r}")
