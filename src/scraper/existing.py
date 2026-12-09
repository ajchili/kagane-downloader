"""
Detect chapters that are already downloaded, so a series can be re-requested
to fetch only what is new.

A chapter counts as downloaded when:
    pdf / cbz  the converted file <chapter folder>.pdf / .cbz exists
    images     the chapter folder holds at least as many images as the chapter
               has pages (any images, if the page count is unknown), and the
               series' most recent report does not list the chapter as failed

A chapter whose images were saved but never converted (a failed run) is not
counted, so it is downloaded again.
"""

import json
from pathlib import Path

from .api_models import Book, Series
from .download_report import chapter_folder, series_folder

IMAGE_SUFFIXES = {".webp", ".jpg", ".jpeg", ".png", ".gif", ".avif"}


def _last_report_failures(download_dir: Path, series: Series) -> set[str]:
    reports = sorted(series_folder(download_dir, series).glob("download-report-*.json"))
    if not reports:
        return set()
    try:
        data = json.loads(reports[-1].read_text(encoding="utf-8"))
        return {str(c) for c in data.get("failed_chapters", [])}
    except (OSError, ValueError):
        return set()


def is_downloaded(download_dir: Path, series: Series, book: Book, download_format: str,
                  failed_last_run: set[str] | None = None) -> bool:
    folder = chapter_folder(download_dir, series, book)
    if download_format in ("pdf", "cbz"):
        # Append rather than with_suffix(): names like "Chapter_12.5_x" contain dots.
        return Path(f"{folder}.{download_format}").is_file()

    if not folder.is_dir():
        return False
    images = sum(1 for p in folder.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    if images == 0 or images < (book.page_count or 0):
        return False
    if failed_last_run is None:
        failed_last_run = _last_report_failures(download_dir, series)
    return book.chapter_no not in failed_last_run


def missing_books(download_dir: Path, series: Series, books: list[Book],
                  download_format: str) -> list[Book]:
    """Return the books from `books` that are not downloaded yet, in order."""
    download_dir = Path(download_dir)
    failed = _last_report_failures(download_dir, series)
    return [b for b in books
            if not is_downloaded(download_dir, series, b, download_format, failed)]
