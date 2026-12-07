"""Authorized job-source adapters.

POLICY: no LinkedIn scraping, no CAPTCHA bypass, no cookie/session harvesting, no automated account
interaction. Only (a) files the user exports/imports, (b) public pages the user supplies by URL,
(c) official APIs/feeds the user has credentials for.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import urlparse

import requests

from backend.schemas import JobIn
from config.logging_config import get_logger
from services.job_importer import ImportReport, _build, import_csv_text, import_json_text

log = get_logger(__name__)

BLOCKED_DOMAINS = ("linkedin.com",)  # automated access not permitted by their ToS


class SourceNotAllowedError(Exception):
    pass


def assert_url_allowed(url: str) -> None:
    host = (urlparse(url).hostname or "").lower()
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("Only http(s) URLs are supported")
    if any(host == d or host.endswith("." + d) for d in BLOCKED_DOMAINS):
        raise SourceNotAllowedError(
            "Automated access to LinkedIn is not permitted. Export jobs manually (CSV/JSON) or paste the job details.")


class JobSourceAdapter(ABC):
    name = "base"

    @abstractmethod
    def fetch(self, **kwargs: Any) -> ImportReport: ...


class CSVFileAdapter(JobSourceAdapter):
    name = "csv"

    def fetch(self, text: str = "", **_: Any) -> ImportReport:
        return import_csv_text(text, "csv_import")


class JSONFeedAdapter(JobSourceAdapter):
    """Generic authorized JSON feed/API. Provide URL (+ optional headers/params, e.g. API key in header)."""
    name = "json_feed"

    def __init__(self, url: str, headers: dict | None = None, params: dict | None = None, source_name: str = "json_feed",
                 timeout: int = 30, field_map: dict | None = None):
        self.url, self.headers, self.params = url, headers or {}, params or {}
        self.source_name, self.timeout, self.field_map = source_name, timeout, field_map or {}

    def fetch(self, **_: Any) -> ImportReport:
        assert_url_allowed(self.url)
        rep = ImportReport()
        try:
            resp = requests.get(self.url, headers=self.headers, params=self.params, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            log.error("Feed request failed: %s", exc)
            rep.errors.append("Could not retrieve the job feed (network/API error). Check URL and credentials.")
            return rep
        except json.JSONDecodeError:
            rep.errors.append("Feed did not return valid JSON")
            return rep
        if isinstance(data, dict):
            data = data.get("jobs") or data.get("results") or data.get("data") or []
        rows = []
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict):
                row = dict(item)
                for src_key, dst_key in self.field_map.items():
                    if src_key in item:
                        row[dst_key] = item[src_key]
                rows.append(row)
        return _build(rows, self.source_name)


ADAPTERS: dict[str, type[JobSourceAdapter]] = {"csv": CSVFileAdapter, "json_feed": JSONFeedAdapter}
