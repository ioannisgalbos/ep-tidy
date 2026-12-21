"""Check GitHub Releases for a newer tidy-ep (standard library only).

The app asks https://api.github.com/repos/ioannisgalbos/tidy-ep/releases/latest at most once per
day / week / month (the user's choice) and only tells the user when a newer release exists.
Nothing is sent except the request itself, with a User-Agent naming the app and its version.
"""
from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__

RELEASES_API_URL = "https://api.github.com/repos/ioannisgalbos/tidy-ep/releases/latest"
RELEASES_PAGE_URL = "https://github.com/ioannisgalbos/tidy-ep/releases"
UPDATE_COMMAND = "curl -fsSL https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh | sh"
UPDATE_FREQUENCIES = ("daily", "weekly", "monthly", "never")
DEFAULT_FREQUENCY = "weekly"
FREQUENCY_LABELS = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "never": "Never"}
FREQUENCY_SECONDS = {"daily": 86_400, "weekly": 604_800, "monthly": 2_592_000}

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
        with urllib.request.urlopen(req, timeout=timeout) as resp:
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
