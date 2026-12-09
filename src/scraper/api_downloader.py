"""
API-based Chapter Downloader
Captures image URLs from network requests and downloads them directly
"""

import re
import json
import time
from curl_cffi import requests
from pathlib import Path
from typing import Callable, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from . import rate_limit
from .api_client import KaganeAPIClient
from .api_models import Book, Series


@dataclass
class DownloadResult:
    """Result of a chapter download"""
    book: Book
    success: bool
    chapter_dir: Path
    pages_downloaded: int
    error: Optional[str] = None


class APIChapterDownloader:
    """
    Downloads chapter images directly through the Kagane API.
    
    The approach:
    1. Request a short-lived chapter access token from the API
    2. Build the ordered page image URLs
    3. Download images concurrently
    """
    
    IMAGE_URL_PATTERN = "kstatic.to/api/v2/books/page/"
    
    def __init__(
        self,
        download_dir: Path,
        max_concurrent_images: int = 10,
        max_retries: int = 3,
        request_timeout: int = 30
    ):
        self.download_dir = download_dir
        self.max_concurrent_images = max_concurrent_images
        self.max_retries = max_retries
        self.request_timeout = request_timeout
        
        # Create a session for downloading
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            "Referer": "https://kagane.moe/",
            "Origin": "https://kagane.moe",
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "no-cors",
            "Sec-Fetch-Dest": "image"
        })
        self.api = KaganeAPIClient()
    
    def get_page_urls(self, book_id: str) -> list[str]:
        """Fetch ordered page image URLs for a chapter from the API"""
        return self.api.get_page_urls(book_id)
    
    @staticmethod
    def sanitize_filename(name: str, max_length: int = 80) -> str:
        """Sanitize a string to be safe for Windows filenames"""
        sanitized = re.sub(r'[<>:"/\\|?*~\[\]{}]', '_', name)
        sanitized = re.sub(r'_+', '_', sanitized)
        sanitized = sanitized.strip(' _')
        if len(sanitized) > max_length:
            sanitized = sanitized[:max_length].rstrip(' _')
        return sanitized
    
    def download_image(self, url: str, output_path: Path) -> bool:
        """Download a single image, pacing requests and backing off on HTTP 429"""
        return self._fetch_image(url, output_path) is None

    def _fetch_image(self, url: str, output_path: Path) -> Optional[str]:
        """Download a single image. Returns None on success, else a failure reason.

        Reasons: "rate_limited", "cloudflare_check", "http_<status>", "timeout",
        "network_error".
        """
        limiter = rate_limit.for_url(url)
        errors = 0
        rate_limited = 0
        reason = "network_error"
        while errors < self.max_retries:
            try:
                limiter.wait()
                response = self.session.get(url, timeout=self.request_timeout, stream=True, impersonate="chrome")
                if response.status_code == 429:
                    if rate_limited >= rate_limit.MAX_RATE_LIMIT_RETRIES:
                        return "rate_limited"
                    delay = rate_limit.backoff_delay(
                        rate_limited,
                        rate_limit.parse_retry_after(response.headers.get("retry-after")),
                    )
                    rate_limited += 1
                    limiter.pause(delay)  # slows every thread hitting this host
                    continue
                if response.status_code >= 400:
                    if (response.headers.get("cf-mitigated") or "").lower() == "challenge":
                        reason = "cloudflare_check"
                    else:
                        reason = f"http_{response.status_code}"
                    raise RuntimeError(reason)
                
                # Determine file extension from content-type or URL
                content_type = response.headers.get('content-type', '')
                if 'webp' in content_type:
                    ext = '.webp'
                elif 'jpeg' in content_type or 'jpg' in content_type:
                    ext = '.jpg'
                elif 'png' in content_type:
                    ext = '.png'
                else:
                    # Try to get from URL
                    if '.webp' in url.lower():
                        ext = '.webp'
                    elif '.jpg' in url.lower() or '.jpeg' in url.lower():
                        ext = '.jpg'
                    elif '.png' in url.lower():
                        ext = '.png'
                    else:
                        ext = '.webp'  # Default to webp
                
                # Update path with correct extension
                final_path = output_path.with_suffix(ext)
                
                with open(final_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)
                
                return None
                
            except Exception as e:
                if not str(e).startswith(("http_", "cloudflare_check")):
                    reason = "timeout" if "timeout" in type(e).__name__.lower() or "timed out" in str(e).lower() else "network_error"
                errors += 1
                if errors < self.max_retries:
                    time.sleep(1)

        return reason
    
    def download_from_urls(
        self,
        image_urls: list[str],
        output_dir: Path,
        progress_callback: Optional[Callable[[int, int], None]] = None
    ) -> int:
        """
        Download images from a list of URLs.
        
        Args:
            image_urls: List of image URLs to download
            output_dir: Directory to save images
            progress_callback: Optional callback(current, total)
        
        Returns:
            Number of successfully downloaded images. Failed pages and their
            reasons are left in `self.last_page_failures` ({page_no: reason}).
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        total = len(image_urls)
        downloaded = 0
        self.last_page_failures: dict[int, str] = {}
        
        # Sort URLs to maintain page order
        sorted_urls = image_urls
        
        with ThreadPoolExecutor(max_workers=self.max_concurrent_images) as executor:
            futures = {}
            
            for idx, url in enumerate(sorted_urls, 1):
                output_path = output_dir / f"{idx:03d}"
                future = executor.submit(self._fetch_image, url, output_path)
                futures[future] = idx
            
            for future in as_completed(futures):
                reason = future.result()
                if reason is not None:
                    self.last_page_failures[futures[future]] = reason
                else:
                    downloaded += 1
                    if progress_callback:
                        progress_callback(downloaded, total)
        
        return downloaded
    
    def close(self):
        """Close the sessions"""
        self.api.close()
        self.session.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def get_reader_url(series_id: str, book_id: str) -> str:
    """Generate the reader URL for a book"""
    return f"https://kagane.moe/series/{series_id}/reader/{book_id}"


def get_image_urls_from_browser(
    driver,
    series_id: str,
    book_id: str,
    wait_time: int = 15
) -> list[str]:
    """
    Capture image URLs from browser network logs.
    
    Args:
        driver: Selenium webdriver with Network logging enabled
        series_id: Series UUID
        book_id: Book UUID
        wait_time: Time to wait for images to load
    
    Returns:
        List of image URLs
    """
    reader_url = get_reader_url(series_id, book_id)
    
    # Navigate to reader
    driver.get(reader_url)
    
    # Wait for images to load
    time.sleep(wait_time)
    
    # Get network logs
    logs = driver.get_log("performance")
    
    image_urls = set()
    
    for entry in logs:
        try:
            log = json.loads(entry["message"])["message"]
            
            if log["method"] == "Network.requestWillBeSent":
                url = log["params"]["request"]["url"]
                
                if APIChapterDownloader.IMAGE_URL_PATTERN in url:
                    image_urls.add(url)
        except (json.JSONDecodeError, KeyError):
            continue
    
    return list(image_urls)
