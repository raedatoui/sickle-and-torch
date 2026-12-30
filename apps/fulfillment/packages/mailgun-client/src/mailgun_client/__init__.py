"""Shared Mailgun client for Lore Play Press / Sickle & Torch fulfillment apps."""

from mailgun_client.client import (
    MAILGUN_BASE,
    MailgunClient,
    MailgunConfig,
    MailgunError,
)

__all__ = ["MAILGUN_BASE", "MailgunClient", "MailgunConfig", "MailgunError"]
