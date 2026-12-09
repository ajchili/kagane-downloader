"""
Kagane API Client
Handles all HTTP communication with the Kagane API
"""

import json

from curl_cffi import requests
from typing import Optional, Any
from dataclasses import dataclass

from . import browser_session


@dataclass
class APIConfig:
    """Configuration for the Kagane API"""
    base_url: str = "https://kagane.moe/api/v2"
    timeout: int = 30
    max_retries: int = 3


class KaganeAPIClient:
    """Low-level API client for Kagane"""
    
    def __init__(self, config: Optional[APIConfig] = None):
        self.config = config or APIConfig()
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "User-Agent": "KaganeDownloader/2.0"
        })
    
    # Set once any request hits a Cloudflare challenge; from then on all API
    # calls in this process go through the shared visible browser session.
    _use_browser = False

    def _request(self, method: str, url: str, headers: Optional[dict] = None,
                 data: Optional[str] = None, impersonate: str = "chrome") -> Any:
        """Make a request and return the parsed JSON body."""
        last_error: Optional[Exception] = None
        for attempt in range(self.config.max_retries):
            try:
                if not KaganeAPIClient._use_browser:
                    response = self.session.request(
                        method, url, headers=headers, data=data,
                        timeout=self.config.timeout, impersonate=impersonate
                    )
                    if browser_session.is_challenge_response(
                        response.status_code, response.headers, response.text
                    ):
                        KaganeAPIClient._use_browser = True
                    else:
                        response.raise_for_status()
                        return response.json()

                merged = {**self.session.headers, **(headers or {})}
                merged.pop("User-Agent", None)  # let the browser send its own
                status, text = browser_session.browser_fetch(
                    method, url, merged, data, timeout=self.config.timeout
                )
                if not 200 <= status < 300:
                    raise RuntimeError(f"HTTP Error {status} from {url}")
                return json.loads(text)
            except browser_session.ChallengeTimeout:
                raise
            except Exception as e:
                last_error = e
        raise last_error

    def _make_request(self, endpoint: str) -> dict:
        """Make a GET request to the API"""
        return self._request("GET", f"{self.config.base_url}/{endpoint}", impersonate="chrome110")
    
    def get_series(self, series_id: str) -> dict:
        """Get series information by ID"""
        return self._make_request(f"series/{series_id}")
    
    def get_books(self, series_id: str) -> dict:
        """Get the packed chapter list for a series"""
        return self._make_request(f"series/{series_id}/books/index?fields=List")
    
    def get_page_urls(self, book_id: str) -> list[str]:
        """Get ordered page image URLs for a chapter"""
        origin = self.config.base_url.replace("/api/v2", "")
        
        token = self._request("POST", f"{origin}/api/integrity")["token"]
        
        data = self._request(
            "POST",
            f"{self.config.base_url}/books/{book_id}?intent=Read",
            headers={
                "Content-Type": "application/json",
                "X-Integrity-Token": token
            },
            data="{}",
        )
        
        cache_url = data.get("cache_url") or "https://kstatic.to"
        access_token = data["access_token"]
        pages = sorted(data["manifest"]["pages"], key=lambda page: page["page_no"])
        return [
            f"{cache_url}/api/v2/books/page/{book_id}/{page['page_id']}.{page['ext']}?token={access_token}"
            for page in pages
        ]
    
    def close(self):
        """Close the session"""
        self.session.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
