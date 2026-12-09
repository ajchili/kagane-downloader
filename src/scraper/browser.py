"""
Browser management using undetected-chromedriver
"""

import time
import subprocess
import re
import os
import signal
import atexit
import shutil
import undetected_chromedriver as uc
from rich.console import Console

console = Console()

# Track all browser instances for cleanup
_active_browsers: list["BrowserManager"] = []


class _SafeChrome(uc.Chrome):
    """uc.Chrome calls quit() again from __del__ at shutdown, which can raise OSError."""

    def __del__(self):
        try:
            super().__del__()
        except Exception:
            pass


def _cleanup_all_browsers():
    """Cleanup function called on program exit"""
    for browser in _active_browsers[:]:
        try:
            browser.close_browser()
        except Exception:
            pass


# Register cleanup on program exit
atexit.register(_cleanup_all_browsers)


# Command names looked up on PATH, then fixed install locations, in order of
# preference. The first one found is both launched and used for version
# detection, so the downloaded chromedriver always matches the browser.
_BROWSER_COMMANDS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")
_BROWSER_PATHS = (
    # macOS
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "~/Applications/Chromium.app/Contents/MacOS/Chromium",
    # Windows
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


def find_browser() -> str | None:
    """Path of the Chrome/Chromium executable to use, or None if not found."""
    for name in _BROWSER_COMMANDS:
        path = shutil.which(name)
        if path:
            return path
    for path in _BROWSER_PATHS:
        path = os.path.expanduser(path)
        if os.path.isfile(path):
            return path
    return None


def get_chrome_version() -> int | None:
    """Major version of the installed Chrome/Chromium (the one find_browser() picks)."""
    # Windows: read the registry; chrome.exe --version doesn't print there
    try:
        import winreg
        for reg_path in [
            r"SOFTWARE\Google\Chrome\BLBeacon",
            r"SOFTWARE\WOW6432Node\Google\Chrome\BLBeacon",
        ]:
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path)
                version, _ = winreg.QueryValueEx(key, "version")
                winreg.CloseKey(key)
                return int(version.split(".")[0])
            except (FileNotFoundError, OSError):
                continue
    except ImportError:
        pass

    # macOS / Linux: ask the browser itself
    browser = find_browser()
    return _major_version([browser, "--version"]) if browser else None


def _major_version(command: list[str]) -> int | None:
    """Run e.g. `chrome --version` and return the major version number."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"(\d+)\.\d+", result.stdout)
    return int(match.group(1)) if result.returncode == 0 and match else None


def _system_driver_kwargs() -> dict:
    """Prefer a system-installed chromedriver/browser when present.

    undetected-chromedriver otherwise downloads Google's chromedriver, which
    only ships x86-64 Linux builds and so fails on ARM. The system driver is
    copied to a user-writable location because uc patches the binary in place.
    """
    kwargs = {}
    browser = find_browser()
    if browser:
        kwargs["browser_executable_path"] = browser
    driver = shutil.which("chromedriver")
    if driver:
        driver_major = _major_version([driver, "--version"])
        browser_major = get_chrome_version()
        if driver_major and browser_major and driver_major != browser_major:
            console.print(
                f"[yellow]Ignoring {driver}: it is chromedriver {driver_major} but the browser is "
                f"{browser_major}. A matching chromedriver will be downloaded instead.[/]"
            )
            driver = None
    if driver:
        dest_dir = os.path.join(os.path.expanduser("~"), ".local", "share", "kagane-downloader")
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, "chromedriver")
        if not os.path.exists(dest) or os.path.getmtime(dest) < os.path.getmtime(driver):
            shutil.copy2(driver, dest)
        kwargs["driver_executable_path"] = dest
    return kwargs


class BrowserManager:
    """Manages browser instance using undetected-chromedriver"""
    
    def __init__(self):
        self.driver = None
        self._browser_pid = None
        self._chromedriver_pid = None
    
    def init_browser(self, headless: bool = True, enable_network_logs: bool = False) -> uc.Chrome:
        """Initialize browser with undetected-chromedriver
        
        Args:
            headless: Run browser in headless mode
            enable_network_logs: Enable performance logs for capturing network requests
        """
        # Close any existing browser first
        if self.driver:
            self.close_browser()
        
        # Determine headless flag
        headless_flag = "--headless=new"
        try:
            from config import get_config
            if get_config().use_legacy_headless:
                headless_flag = "--headless"
        except ImportError:
            pass

        # Auto-detect Chrome version for compatibility
        chrome_version = get_chrome_version()
        
        # Retry loop for browser initialization
        max_attempts = 3
        for attempt in range(max_attempts):
            try:
                # Recreate ChromeOptions each attempt to avoid reuse errors
                options = uc.ChromeOptions()
                options.add_argument('--no-sandbox')
                options.add_argument('--disable-dev-shm-usage')
                options.add_argument('--window-size=1920,1080')
                if headless:
                    options.add_argument(headless_flag)
                
                # Enable performance logs for network capture
                if enable_network_logs:
                    options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
                
                # On attempt 2, run without subprocess to bypass socket connection blocks
                use_sub = False if attempt == 2 else True

                # Attempt 0: Try detected version with subprocess
                # Attempt 1: Try without forcing version, auto-detect (fixes new Chrome version mismatches)
                # Attempt 2: Try without subprocess
                if chrome_version and attempt == 0:
                    console.print(f"[dim]Detected Chrome version: {chrome_version}[/]")
                    self.driver = _SafeChrome(
                        options=options,
                        use_subprocess=use_sub,
                        version_main=chrome_version,
                        headless=headless,
                        **_system_driver_kwargs()
                    )
                else:
                    self.driver = _SafeChrome(
                        options=options,
                        use_subprocess=use_sub,
                        headless=headless,
                        **_system_driver_kwargs()
                    )
                
                # CRITICAL: Wait for browser to stabilize and switch to first handle
                # Fixes NoSuchWindowException reported by users
                time.sleep(1.0)
                if self.driver.window_handles:
                    self.driver.switch_to.window(self.driver.window_handles[0])
                
                # If we got here, it succeeded
                break
            except Exception as e:
                console.print(f"[yellow][!] Browser initialization attempt {attempt + 1} failed: {e}[/]")
                if attempt == max_attempts - 1:
                    console.print("[red][X] All browser initialization attempts failed.[/]")
                    raise e
                
                if attempt == 0 and chrome_version:
                    console.print("[dim]Retrying without forcing Chrome version...[/]")
                elif attempt == 1:
                    console.print("[dim]Retrying with use_subprocess=False...[/]")
                
                time.sleep(2)
        
        # Track PIDs for cleanup
        try:
            if hasattr(self.driver, 'browser_pid'):
                self._browser_pid = self.driver.browser_pid
            if hasattr(self.driver, 'service') and hasattr(self.driver.service, 'process'):
                self._chromedriver_pid = self.driver.service.process.pid
        except Exception:
            pass
        
        # Register this browser for cleanup
        if self not in _active_browsers:
            _active_browsers.append(self)
        
        return self.driver
    
    def close_browser(self) -> None:
        """Close browser safely with forceful cleanup"""
        if not self.driver:
            return
        
        # Step 1: Try graceful quit
        try:
            self.driver.quit()
        except Exception:
            pass
        
        # Step 2: Forcefully kill browser process if still running
        if self._browser_pid:
            self._kill_process_tree(self._browser_pid)
        
        # Step 3: Forcefully kill chromedriver process if still running
        if self._chromedriver_pid:
            self._kill_process_tree(self._chromedriver_pid)
        
        # Reset state
        self.driver = None
        self._browser_pid = None
        self._chromedriver_pid = None
        
        # Unregister from active browsers
        if self in _active_browsers:
            _active_browsers.remove(self)
    
    def _kill_process_tree(self, pid: int) -> None:
        """Kill a process and all its children"""
        try:
            if os.name == 'nt':  # Windows
                # Use taskkill to kill process tree
                subprocess.run(
                    ['taskkill', '/F', '/T', '/PID', str(pid)],
                    capture_output=True,
                    timeout=5
                )
            else:  # Unix/Linux/Mac
                # Kill process group, but never our own: chromedriver is
                # started in this process's group, so killpg would kill us too.
                try:
                    pgid = os.getpgid(pid)
                    if pgid != os.getpgid(0):
                        os.killpg(pgid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
                try:
                    os.kill(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        except Exception:
            pass
    
    def get_driver(self) -> uc.Chrome:
        """Get the current driver instance"""
        if not self.driver:
            return self.init_browser()
        return self.driver
    
    def close_ad_tabs(self) -> None:
        """Close any tabs that are not kagane.moe (ad tabs)"""
        if not self.driver:
            return

        original_window = self.driver.current_window_handle

        for handle in self.driver.window_handles[:]:
            try:
                self.driver.switch_to.window(handle)
                current_url = self.driver.current_url

                # Close if not kagane.moe
                if 'kagane.moe' not in current_url:
                    self.driver.close()
            except Exception:
                pass

        # Switch back to original window
        try:
            self.driver.switch_to.window(original_window)
        except Exception:
            pass
    
    def __enter__(self):
        """Context manager entry"""
        self.init_browser()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit"""
        self.close_browser()
        return False
