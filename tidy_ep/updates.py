"""Check GitHub Releases for a newer tidy-ep (standard library only).

The app asks https://api.github.com/repos/ioannisgalbos/tidy-ep/releases/latest at most once per
day / week / month (the user's choice) and only tells the user when a newer release exists.
Nothing is sent except the request itself, with a User-Agent naming the app and its version.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from . import __version__
from .net import ssl_context

RELEASES_API_URL = "https://api.github.com/repos/ioannisgalbos/tidy-ep/releases/latest"
RELEASES_PAGE_URL = "https://github.com/ioannisgalbos/tidy-ep/releases"
INSTALL_SCRIPT_URL = "https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh"
UPDATE_COMMAND = "curl -fsSL " + INSTALL_SCRIPT_URL + " | sh"
# GUI apps started from Finder/Dock get only the minimal system PATH
MACOS_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")
UPDATE_FREQUENCIES = ("daily", "weekly", "monthly", "never")
DEFAULT_FREQUENCY = "weekly"
FREQUENCY_LABELS = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "never": "Never"}
FREQUENCY_SECONDS = {"daily": 86_400, "weekly": 604_800, "monthly": 2_592_000}

DMG_UPDATE_NOTE = ("Download the latest .dmg from the GitHub Release page and drag tidy-ep.app to Applications.")


def is_frozen_app() -> bool:
    """True when tidy-ep runs from a frozen bundle (the standalone tidy-ep.app installed from the .dmg).

    Such a copy was not installed by install.sh, so it must not be updated by running install.sh.
    """
    return bool(getattr(sys, "frozen", False))


_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")


def normalize_frequency(value) -> str:
    """'Weekly' / 'weekly' -> 'weekly'; anything unknown -> 'weekly'."""
    v = str(value or "").strip().lower()
    return v if v in UPDATE_FREQUENCIES else DEFAULT_FREQUENCY


def parse_version(raw: str) -> tuple:
    """'v2.1.0' -> (2, 1, 0); 'V2.0' -> (2, 0); '2.1.0-beta.1' -> (2, 1, 0); '' -> (0,)."""
    s = str(raw or "").strip()
    if s[:1] in ("v", "V"):
        s = s[1:]
    m = _VERSION_RE.search(s)
    if not m:
        return (0,)
    return tuple(int(x) for x in m.group(0).split("."))


def is_newer_version(latest: str, current: str) -> bool:
    """True when *latest* is a strictly newer version than *current* (shorter tuples padded with 0)."""
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def should_check_for_updates(frequency: str, last_checked: float, now: float | None = None) -> bool:
    """Whether an automatic check is due for *frequency* given the time of the last check."""
    freq = str(frequency or "").strip().lower()
    if freq not in FREQUENCY_SECONDS:
        return False
    try:
        last = float(last_checked or 0)
    except (TypeError, ValueError):
        last = 0.0
    if last <= 0:
        return True
    now = time.time() if now is None else now
    if last > now + FREQUENCY_SECONDS[freq]:
        return True   # clock moved backwards a lot: do not wait forever
    return (now - last) >= FREQUENCY_SECONDS[freq]


@dataclass
class UpdateCheckResult:
    status: str                       # update_available | up_to_date | no_releases | error
    current_version: str
    latest_version: str = ""
    release_url: str = RELEASES_PAGE_URL
    release_notes: str = ""
    message: str = ""

    @property
    def reached_github(self) -> bool:
        """True when GitHub answered (even with 'no releases yet'), so the check counts as done."""
        return self.status in ("update_available", "up_to_date", "no_releases")


def _clean_tag(tag: str) -> str:
    tag = str(tag or "").strip()
    return tag[1:] if tag[:1] in ("v", "V") else tag


def check_for_updates(current_version: str = __version__, timeout: float = 5.0,
                      api_url: str = RELEASES_API_URL) -> UpdateCheckResult:
    """Ask GitHub for the latest release. Never raises: problems come back as status 'error'."""
    def result(status, **kw):
        return UpdateCheckResult(status=status, current_version=current_version, **kw)

    req = urllib.request.Request(api_url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "tidy-ep/%s (https://github.com/ioannisgalbos/tidy-ep)" % current_version,
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return result("no_releases", message="No releases have been published yet.")
        if e.code in (403, 429):
            return result("error", message="GitHub is limiting requests right now. Please try again later.")
        return result("error", message="GitHub answered with an error (HTTP %s). Please try again later." % e.code)
    except (socket.timeout, TimeoutError):
        return result("error", message="The update check timed out. Please check your internet connection.")
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
            return result("error", message="The update check timed out. Please check your internet connection.")
        return result("error", message="Could not reach GitHub. Please check your internet connection.")
    except (OSError, ValueError):
        return result("error", message="Could not reach GitHub. Please check your internet connection.")
    except Exception:   # pragma: no cover - defensive: an update check must never crash the app
        return result("error", message="The update check failed unexpectedly.")

    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        if not isinstance(data, dict):
            raise ValueError("unexpected response")
        tag = str(data.get("tag_name") or "").strip()
    except (ValueError, UnicodeDecodeError, AttributeError):
        return result("error", message="GitHub sent an answer tidy-ep could not read.")
    if not tag:
        return result("no_releases", message="No releases have been published yet.")
    latest = _clean_tag(tag)
    url = str(data.get("html_url") or RELEASES_PAGE_URL)
    notes = str(data.get("body") or "").strip()
    if is_newer_version(tag, current_version):
        return result("update_available", latest_version=latest, release_url=url, release_notes=notes,
                      message="Update available: tidy-ep %s is out (you have %s)." % (latest, current_version))
    return result("up_to_date", latest_version=latest, release_url=url, release_notes=notes,
                  message="You're up to date (version %s)." % current_version)


# --------------------------------------------------------------------------- one-click update
@dataclass
class UpdateInstallResult:
    ok: bool
    message: str
    output: str = ""
    returncode: int = 0


def update_environment(environ=None) -> dict:
    """A copy of the environment whose PATH also has Homebrew, /usr/local/bin and this Python's folder.

    tidy-ep.app started from Finder or the Dock inherits PATH=/usr/bin:/bin:/usr/sbin:/sbin, so
    install.sh would not find a Homebrew / python.org python3 or git without this."""
    env = dict(os.environ if environ is None else environ)
    parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    extra = list(MACOS_TOOL_DIRS) + [os.path.dirname(sys.executable or "")]
    prepend = [d for d in extra if d and d not in parts and d not in extra[:extra.index(d)]]
    env["PATH"] = os.pathsep.join(prepend + parts)
    return env


def run_self_update(install_url: str = INSTALL_SCRIPT_URL, timeout: float = 300.0,
                    on_line: Optional[Callable[[str], None]] = None) -> UpdateInstallResult:
    """Download install.sh and run it with sh (the same thing the one-line Terminal command does).

    Never raises: problems come back as UpdateInstallResult(ok=False, ...)."""
    def say(line):
        if on_line is not None:
            try:
                on_line(line)
            except Exception:
                pass

    tmp_path = ""
    try:
        req = urllib.request.Request(install_url, headers={
            "Accept": "text/plain, */*",
            "User-Agent": "tidy-ep/%s (https://github.com/ioannisgalbos/tidy-ep)" % __version__,
        })
        try:
            with urllib.request.urlopen(req, timeout=15.0, context=ssl_context()) as resp:
                script = resp.read()
        except Exception as e:   # network, HTTP, timeout ...
            return UpdateInstallResult(False, "Could not download the installer from GitHub (%s). "
                                       "Please check your internet connection and try again." % _short_error(e),
                                       returncode=-1)
        if not script or not script.lstrip().startswith(b"#!"):
            return UpdateInstallResult(False, "The downloaded installer does not look like install.sh. "
                                       "Please try again later.", returncode=-1)
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".sh", delete=False) as fh:
            tmp_path = fh.name
            fh.write(script)
        say("Downloaded the installer. Installing\u2026")
        try:
            # stdin from nowhere: install.sh must never wait for an answer
            proc = subprocess.Popen(["sh", tmp_path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace",
                                    env=update_environment())
        except OSError as e:
            return UpdateInstallResult(False, "Could not start the installer (%s)." % e, returncode=-1)
        timed_out = []

        def kill():
            timed_out.append(True)
            try:
                proc.kill()
            except OSError:
                pass
        watchdog = threading.Timer(timeout, kill)
        watchdog.daemon = True
        watchdog.start()
        lines: List[str] = []
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                lines.append(line)
                say(line)
            rc = proc.wait()
        finally:
            watchdog.cancel()
            try:
                proc.stdout.close()
            except Exception:
                pass
        output = "\n".join(lines)
        if timed_out:
            return UpdateInstallResult(False, "The update took longer than %d seconds and was stopped." % int(timeout),
                                       output, rc if rc is not None else -1)
        if rc == 0:
            return UpdateInstallResult(True, "Update installed! Restart tidy-ep to use the new version.", output, 0)
        return UpdateInstallResult(False, "The installer stopped with an error (exit code %s)." % rc, output, rc)
    except Exception as e:   # pragma: no cover - defensive
        return UpdateInstallResult(False, "The update failed unexpectedly (%s)." % e, returncode=-1)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _short_error(e) -> str:
    reason = getattr(e, "reason", None) or e
    text = str(reason).strip() or e.__class__.__name__
    return text[:120]


def relaunch_command() -> list:
    """How to start a fresh tidy-ep: the installed .app on macOS, otherwise this Python running the GUI."""
    if sys.platform == "darwin":
        if is_frozen_app():
            exe = Path(sys.executable or "").resolve()
            for parent in exe.parents:
                if parent.suffix == ".app":
                    return ["open", "-n", str(parent)]
        app_path = Path.home() / "Applications" / "tidy-ep.app"
        if app_path.exists():
            return ["open", "-n", str(app_path)]
    return [sys.executable, "-m", "tidy_ep.gui"]


def relaunch_app() -> bool:
    """Start a new tidy-ep in its own session. True if it was launched, False otherwise."""
    try:
        subprocess.Popen(relaunch_command(), start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False
