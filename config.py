"""
Configuration management for Kagane Downloader
"""

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Literal


CONFIG_FILE = Path("config.json")


@dataclass
class Config:
    """Application configuration settings"""
    
    # Download format: images, pdf, cbz
    download_format: Literal["images", "pdf", "cbz"] = "images"
    
    # Keep original images after PDF/CBZ conversion
    keep_images: bool = False
    
    # Max concurrent chapter downloads (using browser tabs)
    max_concurrent_chapters: int = 3
    
    # Max concurrent image downloads per chapter
    max_concurrent_images: int = 5
    
    # Max chapters to display (0 = show all)
    max_display_chapters: int = 0
    
    # Download directory path
    download_directory: str = "downloads"
    
    # Enable/disable logging
    enable_logs: bool = False
    
    # Delay for chapter images to load (seconds)
    image_load_delay: int = 15
    
    # Max retries for failed image downloads
    max_retries: int = 3

    # Minimum seconds between requests to the same server (all threads combined)
    request_delay: float = 0.5

    # Seconds to wait between chapters
    chapter_delay: float = 3.0

    # Run browser in headless mode (hidden) or visible
    headless_mode: bool = False

    # Use legacy headless mode (--headless) instead of new (--headless=new)
    use_legacy_headless: bool = False

    # HTTP download server (server.py). Env vars KAGANE_SERVER_HOST,
    # KAGANE_SERVER_PORT and KAGANE_API_KEY override these.
    server_host: str = "127.0.0.1"
    server_port: int = 8765
    server_api_key: str = ""

    def save(self) -> None:
        """Save configuration to file"""
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2)
    
    @classmethod
    def load(cls) -> "Config":
        """Load configuration from file, or create default if not exists"""
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return cls(**data)
            except (json.JSONDecodeError, TypeError):
                # Return default config if file is corrupted
                return cls()
        return cls()


def get_config() -> Config:
    """Get the current configuration"""
    return Config.load()


def save_config(config: Config) -> None:
    """Save the configuration"""
    config.save()


def get_server_settings(config: Config | None = None) -> tuple[str, int, str]:
    """Return (host, port, api_key) for the server, applying env var overrides.

    Overrides are not written back to config.json.
    """
    config = config or get_config()
    host = os.environ.get("KAGANE_SERVER_HOST") or config.server_host
    port = int(os.environ.get("KAGANE_SERVER_PORT") or config.server_port)
    api_key = os.environ.get("KAGANE_API_KEY", config.server_api_key)
    return host, port, api_key
