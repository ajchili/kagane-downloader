"""
Background worker that runs queued download jobs one at a time.

Jobs run serially because the Cloudflare browser session is shared by the
whole process. For each job the worker fetches the series, skips chapters
already on disk, and downloads the rest with download_chapters_api.

On shutdown the worker stops between chapters and puts the running job back
in the queue, so it resumes (skipping what finished) on the next start.
"""

import logging
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from config import get_config
from src.scraper import KaganeScraper
from src.scraper import browser_session
from src.scraper.browser_session import ChallengeTimeout
from src.scraper.existing import missing_books

from .store import JobStore

log = logging.getLogger("kagane.server")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Worker:
    def __init__(self, store: JobStore):
        self.store = store
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="download-worker", daemon=True)
        self._current_job: str | None = None

    def start(self) -> None:
        browser_session.set_status_callback(self._browser_status)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Ask the worker to stop after the current chapter.

        Does not wait for a long chapter: a job still running when the
        process exits is re-queued by the store on the next start.
        """
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout)
        browser_session.set_status_callback(None)

    def notify(self) -> None:
        """Wake the worker because a job was queued."""
        self._wake.set()

    def _browser_status(self, message: str) -> None:
        # Surface "complete the Cloudflare check" prompts on the running job.
        if self._current_job:
            self.store.update(self._current_job, message=message)

    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self.store.claim_next()
            if job is None:
                self._wake.wait(timeout=30)
                self._wake.clear()
                continue
            self._current_job = job["id"]
            try:
                self.run_job(job)
            except Exception as e:  # never let one job kill the worker
                log.exception("job %s crashed", job["id"])
                self._finish(job["id"], "failed", "error", f"{type(e).__name__}: {e}")
            finally:
                self._current_job = None

    def _finish(self, job_id: str, status: str, reason: str | None, message: str, **fields) -> None:
        self.store.update(job_id, status=status, reason=reason, message=message,
                          finished_at=_now(), **fields)

    def run_job(self, job: dict) -> None:
        from main import download_chapters_api  # heavy import (typer, rich UI)

        job_id = job["id"]
        config = get_config()  # re-read so config.json edits apply to new jobs
        download_dir = Path(config.download_directory)

        scraper = KaganeScraper()
        try:
            try:
                series = scraper.get_series(job["url"])
            except ChallengeTimeout as e:
                return self._finish(job_id, "failed", "cloudflare_check", str(e))
            except ValueError as e:
                return self._finish(job_id, "failed", "invalid_url", str(e))
            except Exception as e:
                return self._finish(job_id, "failed", "series_fetch_failed",
                                    f"{type(e).__name__}: {e}")

            books = list(series.series_books)
            pending = missing_books(download_dir, series, books, config.download_format)
            self.store.update(job_id, title=series.title, total_chapters=len(books),
                              already_downloaded=len(books) - len(pending),
                              to_download=len(pending), message="")
            if not pending:
                return self._finish(job_id, "done", None, "0 new chapters")

            run = download_chapters_api(
                series, pending, config, show_progress=False,
                on_result=lambda r: self.store.add_chapter_result(job_id, asdict(r)),
                should_stop=self._stop.is_set,
            )
        finally:
            scraper.close()

        report = str(run.report_path) if run.report_path else None
        if self._stop.is_set() and any(r.reason == "stopped" for r in run.not_ok):
            # Resume on next start; finished chapters will be skipped then.
            self.store.update(job_id, status="queued", started_at=None, report_path=report,
                              message="stopped by server shutdown; will resume")
            return

        ok, total = len(run.succeeded), len(run.results)
        message = f"{ok}/{total} new chapters downloaded"
        if not run.not_ok:
            return self._finish(job_id, "done", None, message, report_path=report)
        reasons = ",".join(sorted({r.reason for r in run.not_ok}))
        status = "partial" if ok else "failed"
        self._finish(job_id, status, reasons, message, report_path=report)
