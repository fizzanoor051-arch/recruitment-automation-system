
"""Authorized job-source adapters.

Supported sources:
- User-provided CSV exports
- User-provided JSON exports
- Authorized JSON APIs and feeds

Security:
- HTTP(S) only
- Rejects localhost/private-network destinations
- Rejects LinkedIn automated access
- No login automation, cookie harvesting, CAPTCHA bypass or private-page scraping
- API secrets are never logged
"""
from __future__ import annotations

import ipaddress
import json
import socket
from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import urlparse

import requests

from backend.schemas import JobIn
from config.logging_config import get_logger
from services.job_importer import ImportReport, _build, import_csv_text, import_json_text

log = get_logger(__name__)

BLOCKED_DOMAINS = ("linkedin.com",)
MAX_FEED_BYTES = 8_000_000
DEFAULT_TIMEOUT = 25
MAX_TIMEOUT = 60


class SourceNotAllowedError(Exception):
    """Raised when a requested source is outside the supported access policy."""


def _is_public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.is_global


def assert_url_allowed(url: str) -> None:
    """Validate URL scheme, host, LinkedIn policy and public DNS resolution."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("A source URL is required.")

    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("Only http:// and https:// source URLs are supported.")
    if not parsed.hostname:
        raise ValueError("The source URL must contain a hostname.")
    if parsed.username or parsed.password:
        raise SourceNotAllowedError(
            "Do not put credentials inside a URL. Use an authorization header instead."
        )

    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise SourceNotAllowedError("Localhost and local network URLs are not allowed.")

    if any(host == domain or host.endswith("." + domain) for domain in BLOCKED_DOMAINS):
        raise SourceNotAllowedError(
            "Automated LinkedIn access is not supported. Use a permitted export or an officially authorized API."
        )

    # Reject direct IPs that are not globally routable.
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise SourceNotAllowedError("Private, local and reserved IP addresses are not allowed.")
        return
    except ValueError:
        pass

    # Resolve DNS and reject hosts resolving to private/local/reserved addresses.
    try:
        records = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError("The source hostname could not be resolved.") from exc

    addresses = {record[4][0] for record in records}
    if not addresses or any(not _is_public_ip(address) for address in addresses):
        raise SourceNotAllowedError(
            "The source hostname resolves to a private or non-public network address."
        )


class JobSourceAdapter(ABC):
    name = "base"

    @abstractmethod
    def fetch(self, **kwargs: Any) -> ImportReport:
        """Fetch and normalize jobs from the source."""


class CSVFileAdapter(JobSourceAdapter):
    name = "csv"

    def fetch(self, text: str = "", **_: Any) -> ImportReport:
        return import_csv_text(text, "csv_import")


class JSONFileAdapter(JobSourceAdapter):
    name = "json"

    def fetch(self, text: str = "", **_: Any) -> ImportReport:
        return import_json_text(text, "json_import")


class JSONFeedAdapter(JobSourceAdapter):
    """Generic authorized JSON API/feed adapter.

    Args:
        url: Public API/feed endpoint.
        headers: Optional API authorization headers.
        params: Optional query parameters.
        source_name: Source label stored with imported jobs.
        timeout: Request timeout in seconds.
        field_map: Mapping from source field name to normalized field name.
                   Example: {"position": "title", "publishedAt": "date_posted"}.
    """

    name = "json_feed"

    def __init__(
        self,
        url: str,
        headers: dict | None = None,
        params: dict | None = None,
        source_name: str = "json_feed",
        timeout: int = DEFAULT_TIMEOUT,
        field_map: dict | None = None,
    ):
        self.url = (url or "").strip()
        self.headers = dict(headers or {})
        self.params = dict(params or {})
        self.source_name = source_name or "json_feed"
        self.timeout = max(1, min(int(timeout), MAX_TIMEOUT))
        self.field_map = dict(field_map or {})

    def _safe_headers(self) -> dict:
        """Build headers without exposing secrets in logs or errors."""
        headers = {
            "Accept": "application/json",
            "User-Agent": "RecruitmentAutomation/2.0",
        }
        for key, value in self.headers.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise ValueError("API header names and values must be text.")
            if "\r" in key or "\n" in key or "\r" in value or "\n" in value:
                raise ValueError("Invalid line break in API header.")
            if key.lower() in ("host", "content-length", "connection"):
                raise ValueError(f"The {key} header cannot be overridden.")
            headers[key] = value
        return headers

    def _map_fields(self, rows: list[dict]) -> list[dict]:
        mapped: list[dict] = []
        for item in rows:
            row = dict(item)
            for source_key, target_key in self.field_map.items():
                if source_key in item and target_key:
                    row[target_key] = item[source_key]
            mapped.append(row)
        return mapped

    @staticmethod
    def _extract_rows(payload: Any) -> list[dict]:
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, dict):
            rows = None
            for key in ("jobs", "results", "data", "items", "records"):
                value = payload.get(key)
                if isinstance(value, list):
                    rows = value
                    break
                if isinstance(value, dict):
                    for nested_key in ("jobs", "results", "items", "records"):
                        if isinstance(value.get(nested_key), list):
                            rows = value[nested_key]
                            break
                    if rows is not None:
                        break
            if rows is None:
                # A single job object is accepted only if it resembles a job record.
                if any(key in payload for key in ("title", "job_title", "position")):
                    rows = [payload]
                else:
                    raise ValueError(
                        "API response must be a list or contain jobs/results/data/items."
                    )
        else:
            raise ValueError("API response must be a JSON list or object.")

        return [row for row in rows if isinstance(row, dict)]

    def fetch(self, **_: Any) -> ImportReport:
        report = ImportReport()

        try:
            assert_url_allowed(self.url)
            headers = self._safe_headers()

            # Redirects are deliberately disabled. A redirect must be reviewed and
            # submitted as a new source URL to avoid redirect-based SSRF.
            with requests.get(
                self.url,
                headers=headers,
                params=self.params,
                timeout=(5, self.timeout),
                allow_redirects=False,
                stream=True,
            ) as response:
                if response.is_redirect or response.is_permanent_redirect:
                    report.errors.append(
                        "The API returned a redirect. Review its destination and enter the approved final URL."
                    )
                    return report

                response.raise_for_status()

                content_type = response.headers.get("Content-Type", "").lower()
                if content_type and "json" not in content_type:
                    report.errors.append("The API did not return a JSON response.")
                    return report

                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_FEED_BYTES:
                        report.errors.append("The API response exceeded the 8 MB safety limit.")
                        return report
                    chunks.append(chunk)

                raw = b"".join(chunks)

            try:
                payload = json.loads(raw.decode("utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                report.errors.append("The API did not return valid UTF-8 JSON.")
                return report

            rows = self._extract_rows(payload)
            rows = self._map_fields(rows)
            report = _build(rows, self.source_name)

            if not report.jobs and not report.errors:
                report.warnings.append("The API returned no usable job records.")

            return report

        except SourceNotAllowedError as exc:
            report.errors.append(str(exc))
        except (ValueError, TypeError) as exc:
            report.errors.append(str(exc))
        except requests.Timeout:
            report.errors.append("The API request timed out. Try again or increase the timeout.")
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            report.errors.append(
                f"The API returned HTTP {status}. Check the endpoint and your API permissions."
            )
        except requests.RequestException as exc:
            log.warning("Authorized job feed request failed (%s).", type(exc).__name__)
            report.errors.append(
                "Could not retrieve the authorized job feed. Check network access, URL and API credentials."
            )
        except Exception as exc:
            log.exception("Unexpected job feed adapter error.")
            report.errors.append(f"Unexpected feed processing error: {type(exc).__name__}")

        return report


ADAPTERS: dict[str, type[JobSourceAdapter]] = {
    "csv": CSVFileAdapter,
    "json": JSONFileAdapter,
    "json_feed": JSONFeedAdapter,
}
