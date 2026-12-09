"""
Download Worker - Background thread for downloading chapters using API
"""

import sys
import time
from pathlib import Path
from PyQt6.QtCore import QThread, pyqtSignal

# Add parent directory to path to import src modules
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR))

from config import get_config
from src.scraper import Series, Book
from src.scraper.api_downloader import APIChapterDownloader
from src.scraper import rate_limit
from src.scraper.browser_session import ChallengeTimeout
from src.scraper.download_report import DownloadRun


class DownloadWorker(QThread):
    """Background worker for downloading chapters using API (sequential)"""
    
    # Signals
    progress = pyqtSignal(float, int, str)  # current, total, message
    chapterComplete = pyqtSignal(str, bool)  # chapter_number, success
    finished = pyqtSignal(int, int)  # success_count, total_count
    error = pyqtSignal(str)
    
    def __init__(self, series: Series, chapters: list[Book], parent=None):
        super().__init__(parent)
        self.series = series
        self.chapters = chapters
        self._stop_requested = False
    
    def run(self):
        """Run the download in background thread using the API directly.

        Each chapter's result is labelled (OK / FAILED [reason] / SKIPPED) in
        the status line and the log file, and a JSON report is written at the end.
        """
        config = get_config()
        downloader = None
        run = None
        
        try:
            rate_limit.configure(config.request_delay)
            download_dir = Path(config.download_directory)
            
            downloader = APIChapterDownloader(
                download_dir=download_dir,
                max_concurrent_images=config.max_concurrent_images,
                max_retries=config.max_retries
            )
            
            total = len(self.chapters)
            
            def echo(result):
                self.chapterComplete.emit(result.chapter_no, result.ok)
                print(result.label(), flush=True)
                if not result.ok:
                    self.progress.emit(len(run.results), total, result.label())
            
            run = DownloadRun(self.series, download_dir, echo=echo)
            
            # Process chapters sequentially
            for idx, book in enumerate(self.chapters):
                if self._stop_requested:
                    run.skip_remaining(self.chapters[idx:], "stopped", "stopped by user")
                    break
                
                if idx > 0 and config.chapter_delay > 0:
                    self.progress.emit(idx, total, f"Waiting {config.chapter_delay:g}s before next chapter...")
                    time.sleep(config.chapter_delay)
                    if self._stop_requested:
                        run.skip_remaining(self.chapters[idx:], "stopped", "stopped by user")
                        break
                
                self.progress.emit(idx, total, f"Loading Chapter {book.chapter_no}...")
                
                def on_image_progress(done: int, n: int, chapter_no: str = book.chapter_no, idx: int = idx):
                    self.progress.emit(idx + done / max(n, 1), total, f"Ch.{chapter_no}: {done}/{n} images...")
                
                try:
                    run.download_chapter(downloader, book, config.download_format,
                                         config.keep_images, on_image_progress)
                except ChallengeTimeout:
                    run.skip_remaining(self.chapters[idx + 1:], "cloudflare_check",
                                       "skipped because the Cloudflare check was not completed")
                    break
            
            report_path = run.write_report()
            for line in run.summary_lines():
                print(line, flush=True)
            print(f"Report: {report_path}", flush=True)
            
            self.finished.emit(len(run.succeeded), total)
            
        except Exception as e:
            self.error.emit(str(e))
        finally:
            if downloader:
                downloader.close()
    
    def stop(self):
        """Request stop"""
        self._stop_requested = True
        self.terminate()
