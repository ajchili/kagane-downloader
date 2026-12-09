"""
Download chapters without the interactive menu.

Usage (from the kagane-downloader directory):
    python download.py <series-url> [chapter ...]
    python download.py --csv <file.csv>

Chapters can be single numbers ("12", "12.5") or inclusive ranges ("1-10").
With no chapters, every chapter is downloaded. Output format and directory
come from config.json.

CSV input has a header row with a `url` column and an optional `chapters`
column (same chapter syntax, separated by spaces, commas or semicolons; empty
means all chapters). Blank rows and rows whose url starts with "#" are
ignored. Series are downloaded one after another.

Each chapter is reported as OK / FAILED [reason] / SKIPPED [reason]. Results
are appended to <download dir>/kagane-downloader.log and written to a JSON
report in each series folder. A CSV run also writes, in the download dir:
    bulk-report-<timestamp>.json   per-row outcome and per-series report paths
    bulk-retry-<timestamp>.csv     only the failed chapters, in the input format

Exit codes: 0 = everything downloaded, 1 = some chapters or rows failed,
            2 = usage or CSV error,
            3 = stopped because the Cloudflare check was not completed.
"""

import argparse
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from main import download_chapters_api
from config import get_config
from src.scraper import KaganeScraper
from src.scraper.browser_session import ChallengeTimeout
from src.scraper.download_report import LOG_FILE_NAME, _file_logger

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_CLOUDFLARE = 0, 1, 2, 3


# -- chapter selection ------------------------------------------------------

def parse_chapter_spec(tokens) -> list[str]:
    """Split chapter tokens on whitespace, commas and semicolons."""
    out = []
    for token in tokens:
        out.extend(t for t in re.split(r"[\s,;]+", token or "") if t)
    return out


def _as_number(value: str):
    try:
        return float(value)
    except ValueError:
        return None


def select_books(series, spec: list[str]):
    """Return (books, unmatched_tokens) for a chapter spec. Empty spec = all."""
    if not spec:
        return list(series.series_books), []
    selected, unmatched = set(), []
    for token in spec:
        hit = False
        m = re.fullmatch(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", token)
        if m:
            lo, hi = sorted((float(m.group(1)), float(m.group(2))))
            for i, b in enumerate(series.series_books):
                n = _as_number(b.chapter_no)
                if n is not None and lo <= n <= hi:
                    selected.add(i); hit = True
        else:
            for i, b in enumerate(series.series_books):
                if b.chapter_no == token or (
                    _as_number(token) is not None and _as_number(b.chapter_no) == _as_number(token)
                ):
                    selected.add(i); hit = True
        if not hit:
            unmatched.append(token)
    return [b for i, b in enumerate(series.series_books) if i in selected], unmatched


def exit_code_for(run) -> int:
    if not run.not_ok:
        return EXIT_OK
    if any(r.reason == "cloudflare_check" for r in run.not_ok):
        return EXIT_CLOUDFLARE
    return EXIT_FAILED


# -- single series ----------------------------------------------------------

def download_one(url: str, chapter_tokens: list[str]) -> int:
    scraper = KaganeScraper()
    try:
        try:
            series = scraper.get_series(url)
        except ChallengeTimeout as e:
            print(f"FAILED [cloudflare_check] series: {e}")
            return EXIT_CLOUDFLARE
        books, unmatched = select_books(series, parse_chapter_spec(chapter_tokens))
        if unmatched:
            print(f"Warning: no chapters match {unmatched}")
        if not books:
            print(f"No matching chapters. Available: {[b.chapter_no for b in series.series_books]}")
            return EXIT_FAILED
        print(f"{series.title}: downloading chapters {[b.chapter_no for b in books]}")
        run = download_chapters_api(series, books, get_config())
    finally:
        scraper.close()
    return exit_code_for(run)


# -- CSV bulk mode -----------------------------------------------------------

def read_csv_rows(path: Path) -> list[dict]:
    """Read (line_no, url, chapters) rows. Raises ValueError on a bad file."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV file is empty")
        columns = {name.strip().lower(): name for name in reader.fieldnames if name}
        if "url" not in columns:
            raise ValueError(f"CSV needs a 'url' header column; found {reader.fieldnames}")
        rows = []
        for record in reader:
            url = (record.get(columns["url"]) or "").strip()
            if not url or url.startswith("#"):
                continue
            chapters = (record.get(columns["chapters"]) or "").strip() if "chapters" in columns else ""
            rows.append({"line": reader.line_num, "url": url, "chapters": chapters})
        return rows


def download_csv(csv_path: Path) -> int:
    try:
        rows = read_csv_rows(csv_path)
    except (OSError, ValueError, csv.Error) as e:
        print(f"CSV error: {e}")
        return EXIT_USAGE
    if not rows:
        print("CSV has no rows to download.")
        return EXIT_USAGE

    config = get_config()
    download_dir = Path(config.download_directory)
    download_dir.mkdir(parents=True, exist_ok=True)
    log = _file_logger(download_dir / LOG_FILE_NAME)
    started = datetime.now()
    log.info("BULK START csv=%s rows=%d", csv_path, len(rows))

    outcomes, retry_rows = [], []
    scraper = KaganeScraper()
    stopped_by_check = False

    def finish(row, status, reason=None, message="", **extra):
        outcome = {"line": row["line"], "url": row["url"], "chapters": row["chapters"],
                   "status": status, "reason": reason, "message": message, **extra}
        outcomes.append(outcome)
        tag = {"ok": "OK     ", "failed": "FAILED ", "partial": "PARTIAL", "skipped": "SKIPPED"}[status]
        label = f"{tag} line {row['line']}" + (f" [{reason}]" if reason else "") + f": {message}"
        print(label)
        (log.info if status == "ok" else log.warning)("BULK %s", label)

    stopped_by_user = False
    try:
        for i, row in enumerate(rows, 1):
            if stopped_by_user:
                finish(row, "skipped", "stopped", "stopped by user")
                retry_rows.append({"url": row["url"], "chapters": row["chapters"]})
                continue
            if stopped_by_check:
                finish(row, "skipped", "cloudflare_check",
                       "skipped because the Cloudflare check was not completed")
                retry_rows.append({"url": row["url"], "chapters": row["chapters"]})
                continue

            print(f"\n=== [{i}/{len(rows)}] {row['url']} {row['chapters']}".rstrip())
            try:
                series = scraper.get_series(row["url"])
            except KeyboardInterrupt:
                stopped_by_user = True
                finish(row, "skipped", "stopped", "stopped by user")
                retry_rows.append({"url": row["url"], "chapters": row["chapters"]})
                continue
            except ChallengeTimeout as e:
                stopped_by_check = True
                finish(row, "failed", "cloudflare_check", str(e))
                retry_rows.append({"url": row["url"], "chapters": row["chapters"]})
                continue
            except ValueError as e:
                finish(row, "failed", "invalid_url", str(e))
                continue
            except Exception as e:
                finish(row, "failed", "series_fetch_failed", f"{type(e).__name__}: {e}")
                retry_rows.append({"url": row["url"], "chapters": row["chapters"]})
                continue

            books, unmatched = select_books(series, parse_chapter_spec([row["chapters"]]))
            if not books:
                finish(row, "failed", "no_matching_chapters",
                       f"{series.title}: none of {unmatched} match; available: "
                       f"{[b.chapter_no for b in series.series_books]}",
                       series=series.title)
                continue

            run = download_chapters_api(series, books, config)
            if any(r.reason == "stopped" for r in run.not_ok):
                stopped_by_user = True
            failed = [r.chapter_no for r in run.not_ok]
            summary = f"{series.title}: {len(run.succeeded)}/{len(run.results)} chapters"
            if unmatched:
                summary += f" (no match for {unmatched})"
            extra = {"series": series.title, "series_id": series.series_id,
                     "ok_chapters": len(run.succeeded), "total_chapters": len(run.results),
                     "failed_chapters": failed, "unmatched_chapters": unmatched,
                     "report": str(getattr(run, "report_path", "") or "")}
            if failed:
                retry_rows.append({"url": f"https://kagane.moe/series/{series.series_id}",
                                   "chapters": " ".join(failed)})
                reasons = sorted({r.reason for r in run.not_ok})
                status = "partial" if run.succeeded else "failed"
                finish(row, status, ",".join(reasons), summary, **extra)
                if "cloudflare_check" in reasons:
                    stopped_by_check = True
            else:
                finish(row, "ok", None, summary, **extra)
    finally:
        scraper.close()

    # Write the bulk report and retry CSV
    stamp = f"{started:%Y%m%d-%H%M%S}"
    retry_path = None
    if retry_rows:
        retry_path = download_dir / f"bulk-retry-{stamp}.csv"
        with open(retry_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["url", "chapters"])
            writer.writeheader()
            writer.writerows(retry_rows)

    counts = {s: sum(o["status"] == s for o in outcomes) for s in ("ok", "partial", "failed", "skipped")}
    report_path = download_dir / f"bulk-report-{stamp}.json"
    report_path.write_text(json.dumps({
        "csv": str(csv_path),
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now().isoformat(timespec="seconds"),
        "summary": {"rows": len(outcomes), **counts},
        "retry_csv": str(retry_path) if retry_path else None,
        "rows": outcomes,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("BULK SUMMARY rows=%d ok=%d partial=%d failed=%d skipped=%d",
             len(outcomes), *counts.values())
    log.info("BULK REPORT %s", report_path)

    print("\n=== Bulk summary")
    print(f"{counts['ok']}/{len(outcomes)} rows fully downloaded "
          f"(partial {counts['partial']}, failed {counts['failed']}, skipped {counts['skipped']})")
    print(f"Report: {report_path}")
    if retry_path:
        print(f"Retry:  python download.py --csv \"{retry_path}\"")

    if stopped_by_check:
        return EXIT_CLOUDFLARE
    if stopped_by_user:
        return EXIT_FAILED
    return EXIT_OK if counts["ok"] == len(outcomes) else EXIT_FAILED


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download kagane.moe chapters without the interactive menu.",
        epilog="Chapters: numbers like 12 or 12.5, or ranges like 1-10. Exit codes: "
               "0 all ok, 1 some failed, 2 usage/CSV error, 3 Cloudflare check not completed.",
    )
    parser.add_argument("url", nargs="?", help="series URL or ID")
    parser.add_argument("chapters", nargs="*", help="chapters to download (default: all)")
    parser.add_argument("--csv", type=Path, metavar="FILE",
                        help="CSV with 'url' and optional 'chapters' columns")
    args = parser.parse_args()

    if args.csv:
        if args.url:
            parser.error("use either a URL or --csv, not both")
        return download_csv(args.csv)
    if not args.url:
        parser.print_help()
        return EXIT_USAGE
    return download_one(args.url, args.chapters)


if __name__ == "__main__":
    sys.exit(main())
