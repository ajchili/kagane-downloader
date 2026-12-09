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
- 💻 **CLI and scripting** - Interactive menu, plus `download.py` for non-interactive and CSV bulk downloads
- 🌐 **Download server** - `server.py` queues whole series over HTTP and skips chapters already downloaded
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
python download.py "https://kagane.moe/series/..."               # all chapters
python download.py "https://kagane.moe/series/..." 1 2 12.5       # specific chapters
python download.py "https://kagane.moe/series/..." 1-10 15        # ranges are inclusive
```
Chapters are numbers as the site lists them (`12`, `12.5`) or numeric ranges (`1-10`, which
also includes decimal chapters like `2.5`). Unmatched chapters are reported, along with the
available numbers if nothing matches. Run it from the repository folder.

### Bulk download from a CSV
```bash
python download.py --csv list.csv
```
The CSV needs a header row with a `url` column and an optional `chapters` column. Chapters
use the same syntax as above, separated by spaces, commas or semicolons. An empty
`chapters` cell means all chapters. Blank rows and rows whose `url` starts with `#` are ignored.

```csv
url,chapters
https://kagane.moe/series/series-one-...,1-20
https://kagane.moe/series/series-two-...,"3, 7, 12.5"
https://kagane.moe/series/series-three-...,
# https://kagane.moe/series/later-...,
```

Series are downloaded one after another and share the browser session and rate limits.
Each row ends as `OK`, `PARTIAL` (some chapters failed), `FAILED` or `SKIPPED`, with a
reason. Row-level reasons are `invalid_url`, `series_fetch_failed` and
`no_matching_chapters`, plus the chapter reasons [below](#-results-logs-and-reports).
Each row is labelled with its line number in the CSV. A failing row doesn't stop the
batch, except an uncompleted Cloudflare check, after which the remaining rows are skipped.

Besides each series' own report, a CSV run writes to the download directory:
- `bulk-report-<timestamp>.json`: each row's outcome, failed chapters and the path to its series report.
- `bulk-retry-<timestamp>.csv`, written only if something failed: the failed chapters
  in the same CSV format, ready for `python download.py --csv bulk-retry-....csv`.
  Rows that would fail the same way again (invalid URL, no matching chapters) are left out.

| Exit code | Meaning |
|-----------|---------|
| `0` | Everything downloaded |
| `1` | Some chapters or rows failed (see the reports) |
| `2` | Usage or CSV error (no URL, missing file, no `url` column) |
| `3` | Stopped because the Cloudflare check was not completed; worth retrying later |

> **Note:** older versions documented `python main.py download --url ...`. That command no
> longer exists; use `download.py` instead.

### Download server
```bash
python server.py
```
Runs an HTTP server (default `http://127.0.0.1:8765`) that queues whole series for download.
Open `/` in a browser for a small page with a URL box and a live job list, or use the API
from scripts, iOS Shortcuts, Home Assistant and so on. Interactive API docs are at `/docs`.

```bash
# Queue a series (every chapter not already downloaded)
curl -X POST http://127.0.0.1:8765/jobs -H "X-API-Key: $KAGANE_API_KEY" \
     -H "Content-Type: application/json" \
     -d '{"url": "https://kagane.moe/series/<name>-<id>"}'

curl http://127.0.0.1:8765/jobs -H "X-API-Key: $KAGANE_API_KEY"          # recent jobs
curl http://127.0.0.1:8765/jobs/<job-id> -H "X-API-Key: $KAGANE_API_KEY" # one job
```

| Route | Description |
|-------|-------------|
| `POST /jobs` | Body `{"url": "..."}` (series URL or ID). `201` with a new job, or `200` with the job already queued or running for that series. `422` if it isn't a series URL. |
| `GET /jobs` | Recent jobs, newest first. Optional `?status=` and `?limit=` (default 50). |
| `GET /jobs/{id}` | One job: status, counts, message and per-chapter results. |
| `GET /health` | Liveness check; no API key needed. |

- **Job status** goes `queued` → `running` → `done`, `partial` (some chapters failed) or
  `failed`, with a `reason` using the codes [below](#-results-logs-and-reports), plus
  `invalid_url` and `series_fetch_failed`.
- **Already-downloaded chapters are skipped.** For `pdf`/`cbz`, a chapter counts as
  downloaded when its `.pdf`/`.cbz` exists. For `images`, its folder must have a full set of
  images and the latest report must not list it as failed. Re-posting a series therefore
  fetches only new or previously failed chapters.
- **One job at a time**, in the order queued. Jobs are kept in
  `<download directory>/server-jobs.db`, so the queue survives a restart. Stopping the server
  (Ctrl-C) re-queues the running job, which resumes on the next start.
- **Cloudflare:** run the server on a machine with a display. If kagane.moe shows a check,
  the Chrome window opens there, and the running job's `message` says so. If the check isn't
  completed within 5 minutes, the job fails with `cloudflare_check` and the next job starts.
- **Access:** set `server_api_key` (or `KAGANE_API_KEY`) and send it in an `X-API-Key`
  header. The server refuses to listen on a non-loopback address (e.g. `0.0.0.0` for LAN
  access) without a key. The web page asks for the key once and remembers it in the browser.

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
| `server_host` | Address `server.py` listens on (env `KAGANE_SERVER_HOST`) | `127.0.0.1` |
| `server_port` | Port `server.py` listens on (env `KAGANE_SERVER_PORT`) | `8765` |
| `server_api_key` | Required `X-API-Key` value; empty = no key (env `KAGANE_API_KEY`) | `""` |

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
│   │   ├── download_report.py  # Per-chapter results, log file and JSON report
│   │   └── existing.py         # Detects chapters already downloaded
│   ├── server/                 # Download server: FastAPI app, job store, worker, web page
│   ├── converter/              # PDF & CBZ conversion
│   └── utils/
├── main.py                     # Interactive CLI
├── download.py                 # Non-interactive and CSV bulk downloads
├── server.py                   # HTTP download server
└── config.py                   # Configuration
```

## 📝 License

MIT License - feel free to use and modify!

---

<p align="center">
  Made with ❤️ for manga lovers
</p>
