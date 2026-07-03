# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Shared Mailgun HTTP client extracted from `invoicing` and `send-digital-downloads`, which had
independently implemented near-identical send-with-retry logic. Consumed as a local `uv` path
dependency (`{ path = "../mailgun-client", editable = true }`) by sibling apps in this workspace —
this repo has no remote and isn't published anywhere; it only works because those apps are always
checked out as siblings under `apps/`.

## Commands

```bash
uv sync
uv run ruff check .
```

No test suite. There's no `.env` here either — callers own their own Mailgun credentials and pass
them into `MailgunConfig`.

## Architecture

One module, `src/mailgun_client/client.py`:

- `MailgunConfig` — plain dataclass (`domain`, `api_key`, `from_addr`, `reply_to`). `.from_env()`
  reads `MAILGUN_DOMAIN`/`MAILGUN_API_KEY`/`MAILGUN_FROM` (required) and `MAILGUN_REPLY_TO`
  (optional), raising `ValueError` on anything required-but-missing. Callers that source
  `from_addr`/`domain` from CLI flags instead of env vars (see `send-digital-downloads`) construct
  `MailgunConfig(...)` directly rather than via `from_env()`.
- `MailgunClient` — takes a caller-owned `httpx.Client` (so callers control the lifecycle /
  `base_url=MAILGUN_BASE` / timeout) plus a `MailgunConfig`. `send_template()` is the only public
  method: sends one templated message to one recipient, retrying on 429/5xx with exponential
  backoff (honoring `Retry-After` when present), and raises `MailgunError` on final failure.
- **Template variables are passed as `v:<name>` form fields, not `h:X-Mailgun-Variables`.** This
  was a real, live discrepancy between the two apps this was extracted from — `invoicing` used
  `h:X-Mailgun-Variables` and `send-digital-downloads` used `v:`, and only the latter was confirmed
  (by direct observation of delivered emails) to actually substitute into the template body.
  `h:X-Mailgun-Variables` becomes message metadata but does not render into `{{ variable }}`
  placeholders. Don't reintroduce it without re-verifying against a real send — Mailgun happily
  returns 200 either way, so a broken mechanism fails silently (literal `{{name}}` in the email).
  Mailgun's current docs describe a third mechanism, `t:variables` — untested here; if you touch
  variable substitution, verify with a real delivered email, not just a 200 response.
- **`template` is a per-call argument, not part of `MailgunConfig`.** `invoicing` needs two
  different templates (invoice-delivery vs. unpaid-invoice reminder) from otherwise-identical
  config; passing `template` explicitly to `send_template()` avoids mutating a config object
  between calls.

## Conventions

Matches the sibling Python apps in this workspace: `uv`, `ruff` (same `select` rules, `E501`
excluded), `src/` layout, hatchling build backend.
