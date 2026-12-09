"""
Download chapters without the interactive menu.

Usage (from the kagane-downloader directory):
    python download.py <series-url> [chapter ...]

With no chapter numbers, every chapter is downloaded. Output format and
directory come from config.json.

Each chapter is reported as OK / FAILED [reason] / SKIPPED [reason]. Results
are appended to <download dir>/kagane-downloader.log and written to a JSON
report in the series folder.

Exit codes: 0 = all chapters downloaded, 1 = some failed,
            3 = stopped because the Cloudflare check was not completed.
"""

import sys

from main import download_chapters_api
from config import get_config
from src.scraper import KaganeScraper
from src.scraper.browser_session import ChallengeTimeout


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__.strip())
        return 2

    url = sys.argv[1]
    wanted = set(sys.argv[2:])  # chapter numbers as strings, e.g. "1", "12.5"

    scraper = KaganeScraper()
    try:
        try:
            series = scraper.get_series(url)
        except ChallengeTimeout as e:
            print(f"FAILED [cloudflare_check] series: {e}")
            return 3
        books = [b for b in series.series_books if not wanted or b.chapter_no in wanted]
        if not books:
            print(f"No matching chapters. Available: {[b.chapter_no for b in series.series_books]}")
            return 1
        print(f"{series.title}: downloading chapters {[b.chapter_no for b in books]}")
        run = download_chapters_api(series, books, get_config())
    finally:
        scraper.close()
    # Exit codes: 0 all chapters ok, 1 some failed, 3 stopped by an
    # uncompleted Cloudflare check (worth retrying later).
    if not run.not_ok:
        return 0
    if any(r.reason == "cloudflare_check" for r in run.not_ok):
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
