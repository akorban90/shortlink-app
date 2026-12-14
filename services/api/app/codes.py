"""Short-code generation and URL validation: pure functions, easy to unit test."""

import secrets
import string
from urllib.parse import urlparse

ALPHABET = string.ascii_letters + string.digits  # base62
CODE_LENGTH = 7  # 62^7 ≈ 3.5 trillion combinations
MAX_URL_LENGTH = 2048


def generate_code(length: int = CODE_LENGTH) -> str:
    """Return a random, URL-safe short code.

    `secrets` (not `random`) so codes cannot be predicted and enumerated.
    """
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def is_valid_code(code: str) -> bool:
    return 1 <= len(code) <= 32 and all(c in ALPHABET for c in code)


def validate_url(url: str) -> str:
    """Return the URL if it is an absolute http(s) URL, else raise ValueError."""
    url = url.strip()
    if not url or len(url) > MAX_URL_LENGTH:
        raise ValueError("url must be 1-2048 characters")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("url must be an absolute http(s) URL")
    return url
