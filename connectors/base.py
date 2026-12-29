"""Shared connector helpers: resilient HTTP access and fixture loading."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import requests

LOGGER = logging.getLogger(__name__)

#: Query parameters whose values must never reach a log file.
CREDENTIAL_PARAMS = ("api_key", "apikey", "access_token", "token", "key")

_CREDENTIAL_PATTERN = re.compile(
    r"(?i)\b(" + "|".join(CREDENTIAL_PARAMS) + r")=([^&\s\"']+)"
)


class RedactCredentials(logging.Filter):
    """Keep API keys and tokens out of the logs.

    The FRED API takes its key as a query parameter, so a verbose run prints
    the whole request URL - key included - at DEBUG level.  This filter
    replaces the value of every credential-bearing parameter with ``***``
    before the record reaches a handler.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - a broken record must not break logging
            return True
        redacted = _CREDENTIAL_PATTERN.sub(r"\1=***", message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def install_credential_filter() -> None:
    """Attach the redaction filter to every handler of the root logger."""
    root = logging.getLogger()
    for handler in root.handlers:
        if not any(isinstance(f, RedactCredentials) for f in handler.filters):
            handler.addFilter(RedactCredentials())


class HttpClient:
    """A very small retrying HTTP client used by every connector.

    Every method returns ``None`` instead of raising so a single failing
    upstream can never take the hub down.
    """

    def __init__(
        self,
        *,
        timeout: float = 30.0,
        retries: int = 3,
        user_agent: str = "EconomistHub/1.0",
        session: requests.Session | None = None,
        backoff: float = 1.5,
    ) -> None:
        self.timeout = timeout
        self.retries = max(1, int(retries))
        self.user_agent = user_agent
        self.backoff = backoff
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": user_agent})

    # ------------------------------------------------------------------
    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        data: Any = None,
        headers: dict[str, str] | None = None,
    ) -> requests.Response | None:
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    data=data,
                    headers=headers,
                    timeout=self.timeout,
                )
                if response.status_code >= 500:
                    raise requests.HTTPError(
                        f"HTTP {response.status_code} for {url}", response=response
                    )
                return response
            except Exception as exc:  # noqa: BLE001 - connectors must never crash
                last_error = exc
                if attempt < self.retries:
                    time.sleep(self.backoff * attempt)
        LOGGER.warning("Request failed: %s (%s)", url, last_error)
        return None

    # ------------------------------------------------------------------
    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any | None:
        response = self.request("GET", url, params=params, headers=headers)
        if response is None or response.status_code != 200:
            if response is not None:
                LOGGER.warning("GET %s -> HTTP %s", url, response.status_code)
            return None
        try:
            return response.json()
        except Exception:  # noqa: BLE001
            LOGGER.warning("GET %s -> invalid JSON payload", url)
            return None

    def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> str | None:
        response = self.request("GET", url, params=params, headers=headers)
        if response is None or response.status_code != 200:
            if response is not None:
                LOGGER.warning("GET %s -> HTTP %s", url, response.status_code)
            return None
        return response.text

    def post_json(
        self,
        url: str,
        *,
        json_body: Any = None,
        data: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any | None:
        response = self.request(
            "POST", url, params=params, json_body=json_body, data=data, headers=headers
        )
        if response is None:
            return None
        if response.status_code >= 400:
            LOGGER.warning("POST %s -> HTTP %s", url, response.status_code)
            return None
        try:
            return response.json()
        except Exception:  # noqa: BLE001
            return response.text


def load_json_file(path: str | Path) -> Any | None:
    """Load a JSON document, returning ``None`` when it is missing/broken."""
    file_path = Path(path)
    if not file_path.exists():
        LOGGER.warning("Fixture not found: %s", file_path)
        return None
    try:
        return json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("Could not parse fixture %s: %s", file_path, exc)
        return None


def browser_headers(reference: str = "https://www.investing.com/") -> dict[str, str]:
    """Headers that make a plain HTTP request look like a browser visit."""
    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": reference,
    }
