<p align="center">
  <img src="GUI.PNG" alt="Kagane Downloader" width="800"/>
</p>

<h1 align="center">🎴 Kagane Downloader</h1>

<p align="center">
  <b>A beautiful manga downloader for kagane.moe</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-blue?style=for-the-badge&logo=python&logoColor=white"/>
  <img src="https://img.shields.io/badge/PyQt6-QML-green?style=for-the-badge&logo=qt&logoColor=white"/>
  <img src="https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge"/>
  <a href="https://github.com/Yui007/kagane-extension"><img src="https://img.shields.io/badge/Chrome_Extension-Kagane_Extension-orange?style=for-the-badge&logo=googlechrome&logoColor=white"/></a>
</p>

---

> [!TIP]
> **Prefer a browser extension?**
> If you want a direct download method without setting up Python, check out the [Kagane Extension](https://github.com/Yui007/kagane-extension) to download manga chapters directly from your browser!


## ✨ Features

- 🖥️ **Modern GUI** - Dark themed PyQt6 + QML interface
- 💻 **CLI and scripting** - Interactive menu, plus `download.py` for non-interactive runs
- 📄 **Multiple Formats** - Save as images, PDF, or CBZ (with ComicInfo.xml)
- 📥 **Parallel image downloads** - Pages of a chapter download concurrently; chapters run one at a time
- 🐢 **Rate-limit friendly** - Requests are paced, and HTTP 429 responses are backed off automatically
- 🛡️ **Cloudflare fallback** - If kagane.moe shows a Cloudflare check, a browser window opens for you to complete it
- 🧾 **Clear failure reports** - Every chapter is labelled OK / FAILED / SKIPPED with a reason, in a log file and a JSON report

## 🚀 Installation

```bash
git clone https://github.com/ajchili/kagane-downloader.git
cd kagane-downloader
git checkout local-fixes

pip install -r requirements.txt
```

### System requirements

- **Python 3.10+**
- **Chromium or Chrome**, plus a matching **chromedriver** on your `PATH`. These are only
  used when kagane.moe shows a Cloudflare check (see [How it works](#-how-it-works)).
  If no chromedriver is found, an x86-64 one is downloaded automatically, so on ARM
  machines chromedriver must already be on `PATH`.
- **Qt runtime libraries** for PyQt6 (GUI only). These come with most desktop systems.
- **A display** for the GUI and for the Cloudflare browser window.

## 📖 Usage

### GUI
```bash
python gui/main.py
```
Paste a series URL (e.g. `https://kagane.moe/series/<name>-<id>`) and press **Enter** or **Fetch**,
select chapters, then download.

### Interactive CLI
```bash
python main.py
```
Choose **1** to download (paste a URL, then pick chapters) or **2** to change settings.

`python main.py info <url>` shows series information without downloading.

### Non-interactive download
```bash
python download.py "https://kagane.moe/series/..."          # all chapters
python download.py "https://kagane.moe/series/..." 1 2 12.5  # specific chapters
```
Chapter numbers are matched exactly as the site lists them. If none match, the available
numbers are printed. Run it from the repository folder.

| Exit code | Meaning |
|-----------|---------|
| `0` | All chapters downloaded |
| `1` | Some chapters failed (see the report) |
| `2` | Usage error (no URL given) |
| `3` | Stopped because the Cloudflare check was not completed; worth retrying later |

> **Note:** older versions documented `python main.py download --url ...`. That command no
> longer exists; use `download.py` instead.

## 🔍 How it works

1. **Series and chapter info** come from the kagane.moe API over plain HTTP.
2. **Page images** are downloaded over plain HTTP from `kstatic.to`, several at a time.
3. **Cloudflare check:** if kagane.moe answers with a Cloudflare challenge, a visible
   Chromium window opens on kagane.moe. The check often clears by itself within a few
   seconds; if it shows a checkbox, tick it. After that, the app's kagane.moe API calls run
   from inside that browser tab for the rest of the run (images are still plain HTTP).
   If the check isn't completed within **5 minutes**, the run stops and the remaining
   chapters are marked `SKIPPED [cloudflare_check]`.
4. **Rate limiting:** requests to each server are spaced at least `request_delay` seconds
   apart across all threads. On HTTP 429, every thread pauses for the server's
   `Retry-After` time, or for an increasing backoff (2s, 4s, 8s, … up to 2 minutes).
   There is also a `chapter_delay` pause between chapters.

## 🧾 Results, logs and reports

Each chapter ends in one of three states, printed as it finishes (in the GUI, failures
appear in the status line):

```
OK      Ch.1: 339/339 pages
FAILED  [rate_limited] Ch.2: 2/4 pages failed (2x rate_limited); images kept in folder, not converted
SKIPPED [cloudflare_check] Ch.7: skipped because the Cloudflare check was not completed
```

| Reason | Meaning |
|--------|---------|
| `cloudflare_check` | The Cloudflare check was not completed in the browser window |
| `rate_limited` | The server kept answering HTTP 429 after all backoff retries |
| `http_error` | The server returned another HTTP error (e.g. 404) |
| `timeout` / `network_error` | Requests timed out, or the connection failed |
| `no_pages` | The API returned no pages for the chapter |
| `conversion_failed` | Images downloaded, but PDF/CBZ conversion failed |
| `stopped` | The run was stopped |
| `error` | Anything unexpected |

A chapter with **any** missing page counts as failed. Its images are kept in its folder,
but it is not converted to PDF/CBZ.

Files written to the download directory:

- `kagane-downloader.log`: one timestamped line per chapter plus a summary; appended on every run.
- `<series>/download-report-<timestamp>.json`, one per run, containing:
  - totals and counts by reason
  - the list of failed chapters
  - per-chapter details, including per-page failure reasons
  - a `retry_command` that re-runs `download.py` for just the failed chapters

In the GUI, the **Stop** button ends the download thread immediately, so a stopped GUI run
writes no JSON report (the log still has the chapters that finished).

## ⚙️ Configuration

Settings live in `config.json` in the folder you run from (created by the settings menu).
Missing keys use the defaults below.

| Setting | Description | Default |
|---------|-------------|---------|
| `download_format` | `images`, `pdf` or `cbz` | `images` |
| `keep_images` | Keep the image files after PDF/CBZ conversion | `false` |
| `download_directory` | Where downloads, the log and reports go | `downloads` |
| `max_concurrent_images` | Pages downloaded in parallel within a chapter | `5` |
| `max_retries` | Retries for a failed request (429s are retried separately) | `3` |
| `request_delay` | Minimum seconds between requests to the same server | `0.5` |
| `chapter_delay` | Seconds to wait between chapters | `3.0` |
| `max_display_chapters` | Chapters listed in the CLI menu (`0` = all) | `0` |
| `enable_logs` | Show error details in the interactive CLI | `false` |

Getting `rate_limited` failures? Raise `request_delay` (e.g. to `1.0`). At the default,
a 300-page chapter takes about 2.5 minutes. Because the pacing is shared across threads,
raising `max_concurrent_images` won't speed things up much.

`max_concurrent_chapters`, `image_load_delay`, `headless_mode` and `use_legacy_headless`
still appear in the settings menu, but they come from the older browser-based downloader
and have no effect.

## 🐍 Using it from your own Python code

There is no installable package. Add the repository folder to `sys.path` (or vendor it as a
git submodule) and use the scraper classes directly:

```python
import sys
sys.path.insert(0, "/path/to/kagane-downloader")

from src.scraper import KaganeScraper, APIChapterDownloader
from src.scraper.download_report import DownloadRun
from src.scraper.browser_session import ChallengeTimeout
```

`main.download_chapters_api(series, books, config)` runs a full download and returns a
`DownloadRun` with per-chapter results. Pass a `config.Config(...)` you build yourself,
because `get_config()` reads `config.json` from the current working directory. The module
names `src`, `config` and `main` are generic, so avoid using the same names in your own package.

## 📁 Project Structure

```
kagane-downloader/
├── gui/                        # PyQt6 + QML GUI
│   ├── main.py                 # GUI entry point
│   ├── backend/                # Background workers
│   └── qml/                    # QML UI
├── src/
│   ├── scraper/
│   │   ├── api_client.py       # kagane.moe API calls (+ Cloudflare fallback)
│   │   ├── api_downloader.py   # Page image downloads
│   │   ├── browser_session.py  # Visible browser used for the Cloudflare check
│   │   ├── browser.py          # Chromium/chromedriver management
│   │   ├── rate_limit.py       # Request pacing and 429 backoff
│   │   └── download_report.py  # Per-chapter results, log file and JSON report
│   ├── converter/              # PDF & CBZ conversion
│   └── utils/
├── main.py                     # Interactive CLI
├── download.py                 # Non-interactive download script
└── config.py                   # Configuration
```

## 📝 License

MIT License - feel free to use and modify!

---

<p align="center">
  Made with ❤️ for manga lovers
</p>
