"""
Per-chapter download runner with labelled failures, a log file and a JSON report.

Every chapter ends up with a status ("ok", "failed" or "skipped") and, if it
did not succeed, a reason from REASONS. Each result is written to the log file
as it happens, and the whole run is written to a JSON report at the end.

Files (inside the configured download directory):
    kagane-downloader.log                         appended, one line per event
    <series>/download-report-<timestamp>.json     one per run
"""

import json
import logging
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import browser_session, rate_limit
from .api_models import Book, Series

# Why a chapter did not succeed.
REASONS = {
    "cloudflare_check": "Cloudflare check was not completed in the browser window",
    "rate_limited": "server kept answering HTTP 429 (too many requests)",
    "http_error": "server returned an HTTP error",
    "timeout": "requests timed out",
    "network_error": "network error",
    "no_pages": "API returned no pages for the chapter",
    "conversion_failed": "images downloaded but PDF/CBZ conversion failed",
    "stopped": "download was stopped",
    "error": "unexpected error",
}

LOG_FILE_NAME = "kagane-downloader.log"


@dataclass
class ChapterResult:
    chapter_no: str
    title: str
    book_id: str
    status: str = "ok"                  # ok | failed | skipped
    reason: Optional[str] = None        # key of REASONS when not ok
    message: str = ""
    pages_expected: int = 0
    pages_downloaded: int = 0
    page_failures: dict = field(default_factory=dict)   # reason -> count
    chapter_dir: str = ""
    output_file: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def label(self) -> str:
        """One-line, clearly labelled summary for logs and the console."""
        name = f"Ch.{self.chapter_no}"
        if self.ok:
            return f"OK      {name}: {self.pages_downloaded}/{self.pages_expected} pages"
        tag = "FAILED " if self.status == "failed" else "SKIPPED"
        return f"{tag} [{self.reason}] {name}: {self.message}"


def classify_exception(exc: Exception) -> tuple[str, str]:
    """Map an exception from the API/browser layer to (reason, message)."""
    if isinstance(exc, browser_session.ChallengeTimeout):
        return "cloudflare_check", str(exc)
    if isinstance(exc, rate_limit.RateLimited):
        return "rate_limited", str(exc)
    text = str(exc)
    if "HTTP Error" in text:
        return "http_error", text
    name = type(exc).__name__.lower()
    if "timeout" in name or "timed out" in text.lower():
        return "timeout", text
    if "connection" in name or "resolve" in text.lower():
        return "network_error", text
    return "error", f"{type(exc).__name__}: {text}"


def _page_reason_category(page_reason: str) -> str:
    return "http_error" if page_reason.startswith("http_") else page_reason


def series_folder(download_dir: Path, series: Series) -> Path:
    """Folder a series is downloaded into."""
    from .api_downloader import APIChapterDownloader
    name = APIChapterDownloader.sanitize_filename(series.title, max_length=50)
    return Path(download_dir) / (name or "series")


def chapter_folder(download_dir: Path, series: Series, book: Book) -> Path:
    """Folder a chapter's images are downloaded into. A converted chapter is
    written next to it as <folder>.cbz or <folder>.pdf."""
    from .api_downloader import APIChapterDownloader
    name = APIChapterDownloader.sanitize_filename(
        f"Chapter_{book.chapter_no}_{book.title}", max_length=80)
    return series_folder(download_dir, series) / name


class DownloadRun:
    """Collects chapter results for one run and writes the log + report."""

    def __init__(self, series: Series, download_dir: Path,
                 echo: Optional[Callable[[ChapterResult], None]] = None):
        self.series = series
        self.download_dir = Path(download_dir)
        self.echo = echo
        self.started = datetime.now()
        self.results: list[ChapterResult] = []
        self.report_path: Optional[Path] = None
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.log = _file_logger(self.download_dir / LOG_FILE_NAME)
        self.log.info("START series=%r id=%s", series.title, series.series_id)

    # -- recording -------------------------------------------------------

    def record(self, result: ChapterResult) -> ChapterResult:
        self.results.append(result)
        line = result.label()
        if result.ok:
            self.log.info(line)
        else:
            self.log.warning(line)
        if self.echo:
            self.echo(result)
        return result

    def skip_remaining(self, books: list[Book], reason: str, message: str) -> None:
        for book in books:
            self.record(ChapterResult(
                chapter_no=book.chapter_no, title=book.title, book_id=book.book_id,
                status="skipped", reason=reason, message=message,
                pages_expected=book.page_count or 0,
            ))

    # -- the per-chapter job ----------------------------------------------

    def download_chapter(self, downloader, book: Book, download_format: str,
                         keep_images: bool,
                         on_image_progress: Optional[Callable[[int, int], None]] = None
                         ) -> ChapterResult:
        """Download (and convert) one chapter. Never raises, except for a
        Cloudflare check timeout, which the caller should treat as fatal for
        the rest of the run."""
        from ..converter import create_cbz, create_pdf

        chapter_dir = chapter_folder(self.download_dir, self.series, book)
        chapter_dir.mkdir(parents=True, exist_ok=True)

        result = ChapterResult(chapter_no=book.chapter_no, title=book.title,
                               book_id=book.book_id, chapter_dir=str(chapter_dir))
        try:
            urls = downloader.get_page_urls(book.book_id)
        except browser_session.ChallengeTimeout as e:
            result.status, result.reason, result.message = "failed", "cloudflare_check", str(e)
            self.record(result)
            raise
        except Exception as e:
            result.status = "failed"
            result.reason, result.message = classify_exception(e)
            return self.record(result)

        result.pages_expected = len(urls)
        if not urls:
            result.status, result.reason = "failed", "no_pages"
            result.message = REASONS["no_pages"]
            return self.record(result)

        result.pages_downloaded = downloader.download_from_urls(urls, chapter_dir, on_image_progress)
        failures = getattr(downloader, "last_page_failures", {}) or {}
        if failures:
            counts = Counter(failures.values())
            result.page_failures = dict(counts)
            dominant = counts.most_common(1)[0][0]
            result.status = "failed"
            result.reason = _page_reason_category(dominant)
            detail = ", ".join(f"{n}x {r}" for r, n in counts.most_common())
            result.message = (f"{len(failures)}/{len(urls)} pages failed ({detail}); "
                              f"images kept in folder, not converted")
            return self.record(result)

        if download_format in ("pdf", "cbz"):
            try:
                if download_format == "pdf":
                    out = create_pdf(chapter_dir, delete_images=not keep_images)
                else:
                    out = create_cbz(chapter_dir, series=self.series, book=book,
                                     delete_images=not keep_images)
                result.output_file = str(out) if out else None
            except Exception as e:
                result.status, result.reason = "failed", "conversion_failed"
                result.message = f"{type(e).__name__}: {e}"
                return self.record(result)

        return self.record(result)

    # -- summary / report -------------------------------------------------

    @property
    def succeeded(self) -> list[ChapterResult]:
        return [r for r in self.results if r.ok]

    @property
    def not_ok(self) -> list[ChapterResult]:
        return [r for r in self.results if not r.ok]

    def summary_lines(self) -> list[str]:
        lines = [f"{len(self.succeeded)}/{len(self.results)} chapters downloaded"]
        by_reason = Counter(r.reason for r in self.not_ok)
        for reason, n in by_reason.most_common():
            chapters = [r.chapter_no for r in self.not_ok if r.reason == reason]
            lines.append(f"  {n} not downloaded [{reason}] ({REASONS.get(reason, reason)}): "
                         f"Ch. {', '.join(chapters)}")
        return lines

    def retry_command(self) -> Optional[str]:
        if not self.not_ok:
            return None
        url = f"https://kagane.moe/series/{self.series.series_id}"
        chapters = " ".join(r.chapter_no for r in self.not_ok)
        return f'python download.py "{url}" {chapters}'

    def write_report(self) -> Path:
        finished = datetime.now()
        report_dir = series_folder(self.download_dir, self.series)
        report_dir.mkdir(parents=True, exist_ok=True)
        path = report_dir / f"download-report-{self.started:%Y%m%d-%H%M%S}.json"
        report = {
            "series": {"title": self.series.title, "id": self.series.series_id},
            "started": self.started.isoformat(timespec="seconds"),
            "finished": finished.isoformat(timespec="seconds"),
            "summary": {
                "total": len(self.results),
                "ok": len(self.succeeded),
                "failed": sum(r.status == "failed" for r in self.results),
                "skipped": sum(r.status == "skipped" for r in self.results),
                "by_reason": dict(Counter(r.reason for r in self.not_ok)),
            },
            "failed_chapters": [r.chapter_no for r in self.not_ok],
            "retry_command": self.retry_command(),
            "reasons": {k: v for k, v in REASONS.items()
                        if any(r.reason == k for r in self.not_ok)},
            "chapters": [asdict(r) for r in self.results],
        }
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        self.report_path = path
        for line in self.summary_lines():
            self.log.info("SUMMARY %s", line.strip())
        self.log.info("REPORT %s", path)
        return path


def _file_logger(path: Path) -> logging.Logger:
    logger = logging.getLogger(f"kagane.download.{path}")
    if not logger.handlers:
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger
