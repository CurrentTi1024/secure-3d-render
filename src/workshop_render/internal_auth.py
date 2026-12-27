"""Configuration and constant-time private render authentication."""

import os
import re
import secrets
from collections.abc import Sequence

_STRONG_KEY = re.compile(r"[A-Za-z0-9_-]{32,512}", re.ASCII)


def configured_api_key() -> str:
    """No implicit test key or production fallback to former bearer credentials."""
    environment = os.getenv("WORKSHOP_ENV", "production")
    if environment not in {"development", "production"}:
        raise RuntimeError("WORKSHOP_ENV must be development or production")
    key = os.getenv("WORKSHOP_INTERNAL_API_KEY", "")
    if environment == "development" and key == "test-internal":
        return key
    if not _STRONG_KEY.fullmatch(key):
        raise RuntimeError("Set WORKSHOP_INTERNAL_API_KEY (32–512 URL-safe ASCII characters)")
    return key


def key_matches(supplied: Sequence[str], expected: str) -> bool:
    """Reject absent, duplicated, merged, malformed or incorrect X-API-Key."""
    if len(supplied) != 1:
        return False
    key = supplied[0]
    return (
        len(key) <= 512
        and (key == "test-internal" or _STRONG_KEY.fullmatch(key) is not None)
        and secrets.compare_digest(key, expected)
    )
