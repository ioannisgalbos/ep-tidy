"""AcoustID audio fingerprinting: identify tracks by what they sound like.

Optional, and only used as a fallback for releases that the normal Discogs / MusicBrainz lookup
could not identify (or whose names and tags are missing or generic, like "Track 01").

How it works:
  1. Chromaprint's fpcalc command computes a fingerprint of the audio itself,
  2. the fingerprint is looked up at https://api.acoustid.org/v2/lookup, which answers with
     MusicBrainz recording and release IDs,
  3. the chosen MusicBrainz release ID is handed to tidy-ep's existing MusicBrainz release fetch,
     so artist, album, label, catno, year, genre, tracklist and Cover Art Archive artwork flow
     through exactly the same pipeline as a normal MusicBrainz match.

Only the Python standard library is used (urllib, subprocess). Fingerprints and lookup answers are
cached in the tidy-ep cache folder, keyed by the file's path, modification time and size, so a Dry
Run followed by the real run neither re-fingerprints nor asks AcoustID again. Lookups are POSTed
(long fingerprints would overflow a URL), spaced at least ~0.35 s apart (AcoustID allows 3 requests
per second) and retried on 429/5xx. The AcoustID API key is sent only in the POST body; it is never
written to logs, notes, error messages or the cache.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .metadata import USER_AGENT, FetchError
from .net import ssl_context

ACOUSTID_URL = "https://api.acoustid.org/v2/lookup"
ACOUSTID_META = "recordings+releases+releasegroups+compress"
MIN_INTERVAL = 0.35                 # AcoustID allows 3 requests per second
MIN_SCORE = 0.5                     # ignore AcoustID matches below this confidence
MAX_TRACKS = 3                      # fingerprints per release folder (first, middle, last)
FPCALC_TIMEOUT = 30
COMMON_FPCALC = ("/opt/homebrew/bin/fpcalc", "/usr/local/bin/fpcalc", "/usr/bin/fpcalc")
FPCALC_INSTALL_HINT = ("install it with 'brew install chromaprint' (macOS) or "
                       "'sudo apt install libchromaprint-tools' (Linux)")
CACHE_TTL = 90 * 24 * 3600
CACHE_SUBDIR = "acoustid"

# tidy-ep's registered open-source AcoustID Application API key (the "Application API key" listed for
# tidy-ep at https://acoustid.org/my-applications). AcoustID intends application keys to ship inside
# lookup clients like this one, so users do not each have to register an application. Anyone can
# override it with their own key: --acoustid-key, the ACOUSTID_API_KEY environment variable, or the
# AcoustID API key field in the app / config.json. (This is not a personal AcoustID account key.)
DEFAULT_ACOUSTID_API_KEY = "EbRN5rnsBC"


# ------------------------------------------------------------------ fpcalc
def _executable(p: str) -> bool:
    return bool(p) and os.path.isfile(p) and os.access(p, os.X_OK)


def find_fpcalc() -> Optional[str]:
    """Where Chromaprint's fpcalc is, or None.

    Order: bundled in the frozen app (sys._MEIPASS), then PATH, then the usual Homebrew / system
    folders. The last step matters for the macOS .app, which is started with a minimal PATH that
    does not include /opt/homebrew/bin or /usr/local/bin.
    """
    names = ("fpcalc.exe", "fpcalc") if os.name == "nt" else ("fpcalc",)
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None)
        if base:
            for n in names:
                p = os.path.join(base, n)
                if _executable(p):
                    return p
    found = shutil.which("fpcalc")
    if found:
        return found
    for p in COMMON_FPCALC:
        if _executable(p):
            return p
    return None


def parse_fpcalc_output(text: str) -> Optional[Tuple[int, str]]:
    """Parse fpcalc output, JSON (fpcalc -json) or plain 'DURATION=' / 'FINGERPRINT=' lines."""
    text = (text or "").strip()
    if not text:
        return None
    duration, fp = None, ""
    if text.startswith("{"):
        try:
            d = json.loads(text)
            duration, fp = d.get("duration"), str(d.get("fingerprint") or "")
        except (ValueError, AttributeError):
            return None
    else:
        for line in text.splitlines():
            k, _, v = line.partition("=")
            k = k.strip().upper()
            if k == "DURATION":
                duration = v.strip()
            elif k == "FINGERPRINT":
                fp = v.strip()
    try:
        secs = int(round(float(duration)))
    except (TypeError, ValueError):
        return None
    if secs <= 0 or not fp:
        return None
    return secs, fp


def fingerprint_file(path, fpcalc_path: Optional[str] = None,
                     timeout: int = FPCALC_TIMEOUT) -> Optional[Tuple[int, str]]:
    """(duration_seconds, fingerprint) of an audio file, or None (never raises)."""
    exe = fpcalc_path or find_fpcalc()
    if not exe:
        return None
    path = str(path)
    for args in ([exe, "-json", path], [exe, path]):
        try:
            r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return None
        out = (r.stdout or b"").decode("utf-8", "replace")
        # fpcalc can exit non-zero after a harmless decode warning (e.g. a damaged MP3 frame) while
        # still printing a complete fingerprint on stdout: trust a valid stdout, not the exit code.
        got = parse_fpcalc_output(out)
        if got:
            return got
        if "-json" not in args:
            break
        # an older fpcalc may not know -json: try the plain output once
    return None


# ------------------------------------------------------------------ http
def _default_poster(url: str, data: bytes, headers: Dict[str, str], timeout: float):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
            return r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        except Exception:
            body = b""
        return e.code, dict(e.headers.items()) if e.headers else {}, body


@dataclass
class AcoustIDMatch:
    """What AcoustID recognised."""
    release_id: str = ""                 # MusicBrainz release ID ("" when none is attached)
    score: float = 0.0
    recording_id: str = ""
    recording_title: str = ""
    recording_artist: str = ""
    votes: int = 0                       # how many fingerprinted tracks pointed at this release
    tracks: int = 0                      # how many tracks were fingerprinted


def _artist_credit(artists) -> str:
    out = []
    for a in artists or []:
        if isinstance(a, dict):
            out.append((a.get("name") or "") + (a.get("joinphrase") or ""))
    return "".join(out).strip()


def release_candidates(data: dict) -> List[Tuple[float, List[str], dict]]:
    """[(score, [musicbrainz release ids], recording dict)] from an AcoustID lookup answer,
    best score first, low-confidence results (< MIN_SCORE) dropped."""
    res = []
    for r in (data or {}).get("results") or []:
        try:
            score = float(r.get("score") or 0)
        except (TypeError, ValueError):
            continue
        if score < MIN_SCORE:
            continue
        for rec in r.get("recordings") or []:
            if not isinstance(rec, dict):
                continue
            ids: List[str] = []
            groups = [rec] + [g for g in rec.get("releasegroups") or [] if isinstance(g, dict)]
            for g in groups:
                for rel in g.get("releases") or []:
                    if isinstance(rel, dict) and rel.get("id") and rel["id"] not in ids:
                        ids.append(rel["id"])
            res.append((score, ids, rec))
    res.sort(key=lambda x: -x[0])
    return res


def choose_release(per_track: Sequence[Optional[dict]]) -> Optional[AcoustIDMatch]:
    """Pick one MusicBrainz release for a release (one or more fingerprinted tracks).

    Each track votes for every release its confident AcoustID results list, weighted by the score.
    The release with the most votes wins; ties go to the higher total score. A single track simply
    gets its best-scoring release. When no release is attached at all, the best recording's title
    and artist are returned instead.
    """
    votes: Dict[str, float] = defaultdict(float)
    count: Dict[str, int] = defaultdict(int)
    best_rec: Optional[Tuple[float, dict]] = None
    best_with_release: Dict[str, Tuple[float, dict]] = {}
    n = 0
    for data in per_track:
        if data is None:
            continue
        n += 1
        seen = set()
        for score, ids, rec in release_candidates(data):
            if best_rec is None or score > best_rec[0]:
                best_rec = (score, rec)
            for rid in ids:
                if rid in seen:
                    continue          # one vote per track per release
                seen.add(rid)
                votes[rid] += score
                count[rid] += 1
                if rid not in best_with_release or score > best_with_release[rid][0]:
                    best_with_release[rid] = (score, rec)
    if n == 0:
        return None
    if votes:
        rid = max(sorted(votes), key=lambda k: (count[k], votes[k]))
        rec = best_with_release[rid][1]
        return AcoustIDMatch(release_id=rid, score=round(votes[rid] / count[rid], 3),
                             recording_id=rec.get("id", "") or "", recording_title=rec.get("title", "") or "",
                             recording_artist=_artist_credit(rec.get("artists")), votes=count[rid], tracks=n)
    if best_rec and (best_rec[1].get("title") or best_rec[1].get("artists")):
        rec = best_rec[1]
        return AcoustIDMatch(score=round(best_rec[0], 3), recording_id=rec.get("id", "") or "",
                             recording_title=rec.get("title", "") or "",
                             recording_artist=_artist_credit(rec.get("artists")), tracks=n)
    return None


def representative(paths: Sequence[str], limit: int = MAX_TRACKS) -> List[str]:
    """Up to 'limit' tracks spread over the release: first, middle and last."""
    paths = list(paths)
    if len(paths) <= limit:
        return paths
    if limit <= 1:
        return paths[:1]
    idx = sorted({int(round(i * (len(paths) - 1) / (limit - 1))) for i in range(limit)})
    return [paths[i] for i in idx]


class AcoustIDClient:
    """Looks fingerprints up at AcoustID, politely and with a disk cache.

    poster(url, data, headers, timeout) -> (status, headers, body) can be replaced in tests.
    fingerprinter(path) -> (duration, fingerprint) | None too.
    """

    def __init__(self, api_key: str, cache_dir: Optional[str] = None, poster: Optional[Callable] = None,
                 fingerprinter: Optional[Callable] = None, fpcalc_path: Optional[str] = None,
                 sleep: Callable = time.sleep, clock: Callable = time.monotonic,
                 timeout: float = 20.0, retries: int = 2, cancelled: Optional[Callable[[], bool]] = None):
        self.api_key = (api_key or "").strip()
        self.cache_dir = os.path.join(cache_dir, CACHE_SUBDIR) if cache_dir else None
        self.poster = poster or _default_poster
        self.fpcalc_path = fpcalc_path
        self.fingerprinter = fingerprinter
        self.sleep = sleep
        self.clock = clock
        self.timeout = timeout
        self.retries = retries
        self.cancelled = cancelled
        self._last: Optional[float] = None
        self._lock = threading.Lock()
        self.requests = 0            # AcoustID requests actually sent
        self.fingerprints = 0        # fpcalc runs
        if self.cache_dir:
            try:
                os.makedirs(self.cache_dir, exist_ok=True)
            except OSError:
                self.cache_dir = None

    # -------------------------------------------------------------- cache
    def _cache_file(self, key: str) -> Optional[str]:
        if not self.cache_dir:
            return None
        h = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return os.path.join(self.cache_dir, h[:2], h + ".json")

    def _cache_get(self, key: str):
        p = self._cache_file(key)
        if not p or not os.path.exists(p):
            return None
        try:
            if time.time() - os.path.getmtime(p) > CACHE_TTL:
                return None
            with open(p, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return None

    def _cache_put(self, key: str, value) -> None:
        p = self._cache_file(key)
        if not p:
            return
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp%d" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(value, fh)
            os.replace(tmp, p)
        except Exception:
            pass

    @staticmethod
    def file_key(path: str) -> str:
        st = os.stat(path)
        return "fp|%s|%d|%d" % (os.path.abspath(path), st.st_mtime_ns, st.st_size)

    # -------------------------------------------------------------- fingerprint
    def fingerprint(self, path: str) -> Optional[Tuple[int, str]]:
        try:
            key = self.file_key(path)
        except OSError:
            return None
        hit = self._cache_get(key)
        if isinstance(hit, dict) and "fingerprint" in hit:
            try:
                secs = int(hit.get("duration") or 0)
            except (TypeError, ValueError):
                secs = 0
            if hit["fingerprint"] and secs > 0:
                return secs, hit["fingerprint"]
            # an empty entry is a failure cached by older versions: ignore it and try again
        if self.fingerprinter is not None:
            got = self.fingerprinter(path)
        else:
            self.fpcalc_path = self.fpcalc_path or find_fpcalc()
            got = fingerprint_file(path, self.fpcalc_path) if self.fpcalc_path else None
        self.fingerprints += 1
        # only successful fingerprints are cached: a failure may be temporary (fpcalc missing or
        # busy), so the next run should try again
        if got:
            self._cache_put(key, {"duration": got[0], "fingerprint": got[1]})
        return tuple(got) if got else None

    # -------------------------------------------------------------- lookup
    def redact(self, msg: str) -> str:
        return msg.replace(self.api_key, "***") if self.api_key else msg

    def _cancelled(self) -> bool:
        try:
            return bool(self.cancelled and self.cancelled())
        except Exception:
            return False

    def _wait(self) -> None:
        with self._lock:
            if self._last is not None:
                delay = self._last + MIN_INTERVAL - self.clock()
                if delay > 0:
                    self.sleep(delay)
            self._last = self.clock()

    def lookup(self, duration: int, fingerprint: str) -> Optional[dict]:
        """The AcoustID answer for one fingerprint (cached). None when nothing could be looked up.
        Raises FetchError on a refused key or repeated failure (callers treat it as a note)."""
        if not self.api_key or not fingerprint:
            return None
        key = "lookup|%d|%s" % (int(duration), hashlib.sha1(fingerprint.encode("ascii", "ignore")).hexdigest())
        hit = self._cache_get(key)
        if isinstance(hit, dict):
            return hit
        body = urllib.parse.urlencode({"client": self.api_key, "duration": int(duration), "fingerprint": fingerprint,
                                       "meta": ACOUSTID_META}).encode("ascii")
        headers = {"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded",
                   "Accept": "application/json"}
        last_err = "no response"
        for attempt in range(self.retries + 1):
            if self._cancelled():
                raise FetchError("cancelled")
            self._wait()
            try:
                self.requests += 1
                status, rh, data = self.poster(ACOUSTID_URL, body, headers, self.timeout)
            except urllib.error.URLError as e:
                # e.g. "URLError: [SSL: CERTIFICATE_VERIFY_FAILED] ..." or a DNS / timeout reason
                reason = str(getattr(e, "reason", "") or "").strip()
                last_err = self.redact("%s: %s" % (e.__class__.__name__, reason) if reason else e.__class__.__name__)
                if attempt < self.retries:
                    self.sleep(1.0 * (2 ** attempt))
                continue
            except Exception as e:
                last_err = e.__class__.__name__
                if attempt < self.retries:
                    self.sleep(1.0 * (2 ** attempt))
                continue
            try:
                parsed = json.loads((data or b"").decode("utf-8"))
            except Exception:
                parsed = None
            if status == 200 and isinstance(parsed, dict):
                if parsed.get("status") == "error":
                    err = parsed.get("error") or {}
                    raise FetchError(self.redact("AcoustID error: %s" % (err.get("message") or "unknown")))
                self._cache_put(key, parsed)
                return parsed
            if status in (429, 500, 502, 503, 504):
                last_err = "HTTP %d" % status
                if attempt < self.retries:
                    self.sleep(min(1.0 * (2 ** attempt), 10.0))
                continue
            if status in (400, 401, 403):
                msg = ""
                if isinstance(parsed, dict):
                    msg = ((parsed.get("error") or {}).get("message") or "")
                raise FetchError(self.redact("AcoustID refused the request (HTTP %d%s) - check your AcoustID API key"
                                             % (status, (": " + msg) if msg else "")))
            last_err = "HTTP %d" % status
            break
        raise FetchError("AcoustID did not answer (%s)" % last_err)

    # -------------------------------------------------------------- identify
    def identify(self, paths: Sequence[str]) -> Tuple[Optional[AcoustIDMatch], List[str]]:
        """Fingerprint up to MAX_TRACKS of the given audio files and choose a release. Never raises
        (except FetchError('cancelled'))."""
        notes: List[str] = []
        answers: List[Optional[dict]] = []
        failed_fp = 0
        for p in representative(paths):
            fp = self.fingerprint(p)
            if not fp:
                failed_fp += 1
                continue
            try:
                answers.append(self.lookup(fp[0], fp[1]))
            except FetchError as e:
                if str(e) == "cancelled":
                    raise
                notes.append("acoustid: lookup failed: %s" % self.redact(str(e)))
                break
        if failed_fp and not answers:
            notes.append("acoustid: could not fingerprint the audio (%d file%s)" % (failed_fp, "" if failed_fp == 1 else "s"))
        return choose_release(answers), notes


# ------------------------------------------------------------------ API key
def resolve_api_key(cli_key: Optional[str] = None, config_key: str = "") -> Tuple[str, str]:
    """Which AcoustID application key to use, and where it came from.

    Precedence: --acoustid-key (cli_key) -> ACOUSTID_API_KEY in the environment -> the key saved in
    config.json (config_key) -> DEFAULT_ACOUSTID_API_KEY. Returns (key, source), where source is one
    of "cli", "env", "config" or "default".
    """
    if (cli_key or "").strip():
        return cli_key.strip(), "cli"
    env = os.environ.get("ACOUSTID_API_KEY", "").strip()
    if env:
        return env, "env"
    if (config_key or "").strip():
        return config_key.strip(), "config"
    return DEFAULT_ACOUSTID_API_KEY, "default"
