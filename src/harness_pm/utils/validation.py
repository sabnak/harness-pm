"""
Stateless identifier validation and URL sanitization helpers.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit


_SCP_CREDENTIAL_PATTERN = re.compile(r"^([^/@\\:]+):([^/@\\]+)@([^/@\\]+:.*)$")
_EMBEDDED_URL_PATTERN = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^\s/@'\"]+)(@)")
_EMBEDDED_SCP_PATTERN = re.compile(
    r"(^|[\s'\"])([^\s/@\\'\":]+):([^\s/@\\'\"]+)@([^\s/@\\'\"]+:)"
)


def validate_safe_name(value: Any, field_name: str) -> str:
    """
    Validate that a value is a non-empty, filesystem-safe identifier

    :param value:
        Raw value to validate
    :param field_name:
        Field label used in error messages
    :return:
        Validated identifier string
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    if value != value.strip():
        raise ValueError(
            f"{field_name} must not have leading or trailing whitespace: {value!r}"
        )
    forbidden = ("/", "\\", "\x00")
    if value in (".", "..") or any(token in value for token in forbidden):
        raise ValueError(f"{field_name} contains unsafe path characters: {value!r}")
    return value


def sanitize_url(url: str) -> str:
    """
    Strip embedded userinfo credentials from HTTP, HTTPS, or SSH URLs

    :param url:
        Raw URL string
    :return:
        URL string with userinfo removed
    """
    if "://" in url:
        parts = urlsplit(url)
        if parts.scheme and parts.netloc and "@" in parts.netloc:
            _, _, hostport = parts.netloc.rpartition("@")
            return urlunsplit(
                (parts.scheme, hostport, parts.path, parts.query, parts.fragment)
            )
        return url
    scp_match = _SCP_CREDENTIAL_PATTERN.match(url)
    if scp_match is not None:
        return scp_match.group(3)
    return url


def sanitize_text_credentials(text: str) -> str:
    """
    Redact embedded URL userinfo tokens from free-form command output text

    :param text:
        Raw log or subprocess output text
    :return:
        Text with URL userinfo tokens removed
    """
    redacted = _EMBEDDED_URL_PATTERN.sub(r"\1", text)
    return _EMBEDDED_SCP_PATTERN.sub(r"\1\4", redacted)
