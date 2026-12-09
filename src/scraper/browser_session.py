"""
Shared visible-browser session for when kagane.moe serves a Cloudflare challenge.

The user completes the challenge themselves in a visible Chromium window; API
requests are then made from inside that page with fetch(), so they carry the
same session the user just established. One browser is shared by the whole
process and closed at exit (BrowserManager registers itself for cleanup).
"""

import threading
import time
from typing import Callable, Optional

from rich.console import Console

from .browser import BrowserManager

console = Console()

ORIGIN = "https://kagane.moe"
CHALLENGE_WAIT_SECONDS = 300

_lock = threading.RLock()


class ChallengeTimeout(RuntimeError):
    """The Cloudflare check was not completed in the browser window in time."""


_manager: Optional[BrowserManager] = None
_status_callback: Optional[Callable[[str], None]] = None


def set_status_callback(callback: Optional[Callable[[str], None]]) -> None:
    """Register a function that receives user-facing status messages (e.g. the GUI)."""
    global _status_callback
    _status_callback = callback


def _status(message: str, style: str) -> None:
    console.print(f"[{style}]{message}[/]")
    if _status_callback:
        try:
            _status_callback(message)
        except Exception:
            pass


def is_challenge_response(status: int, headers, text: str) -> bool:
    """True if a response is a Cloudflare challenge page rather than real data."""
    if status not in (403, 503):
        return False
    if (headers.get("cf-mitigated") or "").lower() == "challenge":
        return True
    return "<title>Just a moment...</title>" in (text or "")[:2000]


def _challenge_showing(driver) -> bool:
    try:
        title = driver.title or ""
    except Exception:
        return True
    return "just a moment" in title.lower() or title.strip() == ""


def _driver():
    """Return a browser that is on kagane.moe with the challenge passed."""
    global _manager
    if _manager is not None and _manager.driver is not None:
        try:
            _manager.driver.current_url  # raises if the window was closed
            return _manager.driver
        except Exception:
            _manager.close_browser()
            _manager = None

    _status("kagane.moe is showing a Cloudflare check. "
            "Complete it in the browser window that opens.", "yellow")
    _manager = BrowserManager()
    driver = _manager.init_browser(headless=False)
    _load_origin_and_wait(driver)
    return driver


def _load_origin_and_wait(driver) -> None:
    """Load kagane.moe and wait for the user to complete any challenge."""
    global _manager
    driver.get(ORIGIN + "/")
    deadline = time.time() + CHALLENGE_WAIT_SECONDS
    while _challenge_showing(driver):
        if time.time() > deadline:
            if _manager is not None:
                _manager.close_browser()
                _manager = None
            raise ChallengeTimeout(
                "Timed out waiting for the Cloudflare check to be completed in the browser window"
            )
        time.sleep(1)
    _status("Cloudflare check passed; continuing...", "green")


_FETCH_JS = """
const [method, url, headers, body, done] = arguments;
fetch(url, {method, headers, body, credentials: 'include'})
  .then(async r => done({status: r.status, text: await r.text(),
                         mitigated: r.headers.get('cf-mitigated') || '',
                         retryAfter: r.headers.get('retry-after')}))
  .catch(e => done({status: 0, text: String(e), mitigated: '', retryAfter: null}));
"""


def browser_fetch(method: str, url: str, headers: Optional[dict] = None,
                  body: Optional[str] = None, timeout: int = 60) -> tuple[int, str, Optional[str]]:
    """Run a request from inside the kagane.moe page.

    Returns (status, text, retry_after_header).

    If the session has expired and the challenge comes back, the page is
    reloaded so the user can complete it again, and the request is retried once.
    """
    with _lock:
        for attempt in range(2):
            driver = _driver()
            driver.set_script_timeout(timeout)
            result = driver.execute_async_script(_FETCH_JS, method, url, headers or {}, body)
            status, text = result["status"], result["text"]
            retry_after = result.get("retryAfter")
            hdrs = {"cf-mitigated": result["mitigated"]}
            if attempt == 0 and is_challenge_response(status, hdrs, text):
                _load_origin_and_wait(driver)
                continue
            return status, text, retry_after
        return status, text, retry_after
