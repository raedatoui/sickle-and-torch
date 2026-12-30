# mailgun-client

Shared Mailgun HTTP client for the Lore Play Press / Sickle & Torch fulfillment apps
(`invoicing`, `digital-downloads`). Retries on 429/5xx, sends template variables via
`v:<name>` form fields (the mechanism confirmed to substitute into a stored template's
`{{ variable }}` placeholders).

Consumed as a workspace member (`{ workspace = true }`) by sibling packages in this uv workspace —
not published anywhere.

```bash
uv sync
uv run ruff check .
```

## Usage

```python
import httpx
from mailgun_client import MailgunClient, MailgunConfig, MailgunError, MAILGUN_BASE

cfg = MailgunConfig.from_env()  # MAILGUN_DOMAIN, MAILGUN_API_KEY, MAILGUN_FROM, MAILGUN_REPLY_TO(optional)
# Or construct MailgunConfig(...) directly if a caller sources from/domain elsewhere (CLI flags, etc).

with httpx.Client(base_url=MAILGUN_BASE, timeout=httpx.Timeout(30.0, connect=10.0)) as http:
    client = MailgunClient(http, cfg)
    try:
        message_id = client.send_template(
            to_name="Jane Backer",
            to_email="jane@example.com",
            subject="Your stuff is ready",
            template="your-mailgun-template-name",
            variables={"name": "Jane", "download_link": "https://..."},
        )
    except MailgunError as e:
        ...  # non-retryable failure after 3 retries
```
