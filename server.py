"""
Run the download server.

Usage (from the kagane-downloader directory):
    python server.py

Host, port and API key come from config.json (server_host, server_port,
server_api_key) or the env vars KAGANE_SERVER_HOST, KAGANE_SERVER_PORT and
KAGANE_API_KEY. The server refuses to listen on a non-loopback address
without an API key.

Queue a series:
    curl -X POST http://127.0.0.1:8765/jobs -H "X-API-Key: $KAGANE_API_KEY" \\
         -H "Content-Type: application/json" \\
         -d '{"url": "https://kagane.moe/series/<slug>-<uuid>"}'

Downloads run one at a time on this machine. If kagane.moe shows a
Cloudflare check, a Chrome window opens here for you to complete it.
"""

import ipaddress
import sys

import uvicorn

from config import get_config, get_server_settings
from src.server.app import create_app


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main() -> int:
    config = get_config()
    host, port, api_key = get_server_settings(config)
    if not api_key and not _is_loopback(host):
        print(f"Refusing to listen on {host} without an API key. Set server_api_key "
              "in config.json or the KAGANE_API_KEY env var.")
        return 2
    if not api_key:
        print("No API key set; accepting requests from this machine only.", flush=True)

    app = create_app(config.download_directory, api_key=api_key)
    print(f"Kagane download server on http://{host}:{port}  (jobs: {config.download_directory})", flush=True)
    uvicorn.run(app, host=host, port=port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
