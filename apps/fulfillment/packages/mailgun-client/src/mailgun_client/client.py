"""
client.py
=========
Thin Mailgun HTTP client shared by the Lore Play Press / Sickle & Torch
fulfillment apps. Retries with exponential backoff on 429 / 5xx (3 retries).

Template variables are passed as `v:<name>` form fields. This is the
mechanism confirmed (in production, by send-digital-downloads) to actually
substitute into a stored template's `{{ variable }}` placeholders —
`h:X-Mailgun-Variables` only attaches the JSON as message metadata and does
not render into the template body.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import httpx

MAILGUN_BASE = "https://api.mailgun.net"

RETRY_STATUS = {429, 500, 502, 503, 504}


def _parse_retry_after(header: str | None, fallback: float) -> float:
    """Seconds to honor a Retry-After header. Mailgun sends delta-seconds;
    anything non-numeric (e.g. an RFC-7231 HTTP-date) falls back to our backoff
    delay so the retry loop never crashes on the header value."""
    if not header:
        return fallback
    try:
        return max(0.0, float(header))
    except ValueError:
        return fallback


@dataclass
class MailgunConfig:
    domain: str
    api_key: str
    from_addr: str
    reply_to: str = ""

    @classmethod
    def from_env(cls) -> MailgunConfig:
        def need(key: str) -> str:
            val = os.environ.get(key, "").strip()
            if not val:
                raise ValueError(f"missing required env var: {key}")
            return val

        return cls(
            domain=need("MAILGUN_DOMAIN"),
            api_key=need("MAILGUN_API_KEY"),
            from_addr=need("MAILGUN_FROM"),
            reply_to=os.environ.get("MAILGUN_REPLY_TO", "").strip(),
        )


class MailgunError(RuntimeError):
    """Raised for non-retryable Mailgun API failures."""


class MailgunClient:
    def __init__(self, http: httpx.Client, cfg: MailgunConfig):
        self._http = http          # base_url == MAILGUN_BASE, set by caller
        self._cfg = cfg

    def _request(self, method: str, url: str, *, retries: int = 3, **kw) -> httpx.Response:
        delay = 1.0
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = self._http.request(method, url, **kw)
            except httpx.TransportError as e:
                last_exc = e
                if attempt >= retries:
                    raise MailgunError(f"{method} {url} failed: {e}") from e
                time.sleep(delay)
                delay *= 2
                continue

            if resp.status_code < 400:
                return resp
            if resp.status_code in RETRY_STATUS and attempt < retries:
                time.sleep(_parse_retry_after(resp.headers.get("Retry-After"), delay))
                delay *= 2
                continue
            raise MailgunError(
                f"{method} {url} -> {resp.status_code}: {resp.text[:500]}"
            )
        raise MailgunError(f"{method} {url} failed: {last_exc}")

    def send_template(self, *, to_name: str, to_email: str, subject: str,
                       template: str, variables: dict) -> str:
        """Send `template` to one recipient, with `variables` substituted via
        `v:<name>` fields. Returns the Mailgun message id."""
        data = {
            "from": self._cfg.from_addr,
            "to": f"{to_name} <{to_email}>" if to_name else to_email,
            "subject": subject,
            "template": template,
        }
        for k, v in variables.items():
            data[f"v:{k}"] = str(v)
        if self._cfg.reply_to:
            data["h:Reply-To"] = self._cfg.reply_to

        resp = self._request(
            "POST",
            f"/v3/{self._cfg.domain}/messages",
            auth=("api", self._cfg.api_key),
            data=data,
        )
        return resp.json().get("id", "")
