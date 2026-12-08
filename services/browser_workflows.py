"""Authorized browser workflow (Playwright) for PUBLIC job pages the user supplies.

Allowed: opening one public URL the user pasted, waiting for JavaScript to render, reading the page text/JSON-LD.
NOT implemented on purpose: logging in, cookies/sessions, CAPTCHA solving, LinkedIn or any blocked domain,
clicking/applying/messaging on behalf of an account, crawling beyond the supplied URL.
"""
from __future__ import annotations

from backend.schemas import JobIn
from config.logging_config import get_logger
from integrations.job_source_adapters import assert_url_allowed
from services.job_discovery import JobFetchError, parse_job_html

log = get_logger(__name__)
LOGIN_HINTS = ("sign in", "log in", "login to continue", "captcha", "verify you are human", "unusual traffic")


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def render_public_page(url: str, timeout_ms: int = 25000) -> str:
    """Return rendered HTML of ONE public page. Raises JobFetchError with a user-friendly message."""
    assert_url_allowed(url)
    if not playwright_available():
        raise JobFetchError("Playwright is not installed. Run: pip install playwright && python -m playwright install chromium")
    from playwright.sync_api import Error as PWError
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_context(java_script_enabled=True).new_page()
                resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except PWError:
                    pass
                if resp is not None and resp.status in (401, 403, 429):
                    raise JobFetchError("The site refused automated access. Copy the job text manually instead.")
                html = page.content()
            finally:
                browser.close()
    except PWError as exc:
        log.error("Playwright error: %s", exc)
        raise JobFetchError("Could not render that page (browser not installed or page unreachable). "
                            "Run: python -m playwright install chromium") from exc
    low = html.lower()
    if any(h in low[:20000] for h in LOGIN_HINTS) and "jobposting" not in low:
        raise JobFetchError("The page requires login or shows a verification challenge. This tool never bypasses those; paste the job text manually.")
    return html


def fetch_job_with_browser(url: str) -> JobIn:
    return parse_job_html(render_public_page(url), url)
