"""
Download chapters without the interactive menu.

Usage (from the kagane-downloader directory):
    python download.py <series-url> [chapter ...]

With no chapter numbers, every chapter is downloaded. Output format and
directory come from config.json.
"""

import sys

from main import download_chapters_api
from config import get_config
from src.scraper import KaganeScraper


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__.strip())
        return 2

    url = sys.argv[1]
    wanted = set(sys.argv[2:])  # chapter numbers as strings, e.g. "1", "12.5"

    scraper = KaganeScraper()
    try:
        series = scraper.get_series(url)
        books = [b for b in series.series_books if not wanted or b.chapter_no in wanted]
        if not books:
            print(f"No matching chapters. Available: {[b.chapter_no for b in series.series_books]}")
            return 1
        print(f"{series.title}: downloading chapters {[b.chapter_no for b in books]}")
        download_chapters_api(series, books, get_config())
    finally:
        scraper.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
