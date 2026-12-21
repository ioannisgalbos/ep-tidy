"""Online release metadata: Discogs and MusicBrainz (+ Cover Art Archive).

Only the Python standard library is used (urllib). Every lookup is:
  * rate limited  (MusicBrainz ~1 request/second, Discogs 60/min with a token),
  * cached on disk, so a Dry Run followed by the real run does not fetch again,
  * retried on 429/503 with Retry-After, and
  * never fatal: a network problem is reported as a note and the run carries on.

The Discogs personal access token is sent only in the Authorization header. It is never
written to logs, error messages or the cache.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, asdict
from typing import Callable, Dict, List, Optional, Tuple

from . import __version__
from .net import ssl_context

USER_AGENT = "tidy-ep/%s ( https://github.com/ioannisgalbos/tidy-ep )" % __version__
MB_ROOT = "https://musicbrainz.org/ws/2"
CAA_ROOT = "https://coverartarchive.org"
DISCOGS_ROOT = "https://api.discogs.com"

PROVIDERS = {
    "both": "Discogs + MusicBrainz fallback",
    "musicbrainz": "MusicBrainz only (no token needed)",
    "discogs": "Discogs only (needs a Discogs token)",
}
TAG_FIELDS = ("artist", "release", "label", "catno", "year", "genre")
DEFAULT_TAG_FIELDS = ("label", "catno", "year", "genre")
MIN_CONFIDENCE = 0.75
CACHE_TTL = 30 * 24 * 3600


class FetchError(Exception):
    pass


@dataclass
class ReleaseInfo:
    """A release as found online, normalised across providers."""
    source: str                      # "discogs" | "musicbrainz"
    id: str
    url: str = ""
    artist: str = ""
    title: str = ""
    label: str = ""
    catno: str = ""
    year: int = 0
    genre: str = ""
    styles: List[str] = field(default_factory=list)
    country: str = ""
    format: str = ""
    tracklist: List[Tuple[str, str, str]] = field(default_factory=list)   # (position, title, duration)
    images: List[Tuple[str, str]] = field(default_factory=list)           # (url, kind) kind: front/back/other
    score: float = 0.0
    via: str = ""                    # "acoustid" when the audio fingerprint pointed at this release

    def to_dict(self):
        return asdict(self)


@dataclass
class Query:
    artist: str = ""
    title: str = ""
    label: str = ""
    catno: str = ""
    year: int = 0
    tracks: int = 0
    va: bool = False

    def key(self) -> str:
        return "|".join(str(x).lower() for x in (self.artist, self.title, self.label, self.catno, self.year, self.tracks, self.va))


# ------------------------------------------------------------------ http + cache
def _default_opener(url: str, headers: Dict[str, str], timeout: float):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
            return r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        except Exception:
            body = b""
        return e.code, dict(e.headers.items()) if e.headers else {}, body


class Http:
    """Polite HTTP client with per-host rate limiting, retries and a disk cache.

    opener(url, headers, timeout) -> (status, headers, body) can be replaced in tests.
    """
    def __init__(self, cache_dir: Optional[str] = None, opener: Optional[Callable] = None,
                 intervals: Optional[Dict[str, float]] = None, sleep: Callable = time.sleep,
                 timeout: float = 20.0, retries: int = 3, ttl: float = CACHE_TTL,
                 cancelled: Optional[Callable[[], bool]] = None):
        self.cache_dir = cache_dir
        self.opener = opener or _default_opener
        # MusicBrainz allows one request per second on average; 1.2 s leaves a margin for clock jitter.
        self.intervals = {"musicbrainz.org": 1.2, "api.discogs.com": 1.05, "coverartarchive.org": 0.5}
        self.intervals.update(intervals or {})
        self.sleep = sleep
        self.timeout = timeout
        self.retries = retries
        self.ttl = ttl
        self.cancelled = cancelled     # optional callable -> True when the user pressed Cancel
        self._last: Dict[str, float] = {}
        self._lock = threading.Lock()
        self.requests = 0          # network requests actually made (for tests and stats)
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)

    def _cache_path(self, url: str, kind: str) -> Optional[str]:
        if not self.cache_dir:
            return None
        h = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return os.path.join(self.cache_dir, h[:2], h + (".json" if kind == "json" else ".bin"))

    def _cache_get(self, url, kind):
        p = self._cache_path(url, kind)
        if not p or not os.path.exists(p):
            return None
        try:
            if time.time() - os.path.getmtime(p) > self.ttl:
                return None
            with open(p, "rb") as fh:
                data = fh.read()
            return json.loads(data.decode("utf-8")) if kind == "json" else data
        except Exception:
            return None

    def _cache_put(self, url, kind, value):
        p = self._cache_path(url, kind)
        if not p:
            return
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp%d" % os.getpid()
            with open(tmp, "wb") as fh:
                fh.write(json.dumps(value).encode("utf-8") if kind == "json" else value)
            os.replace(tmp, p)
        except Exception:
            pass

    def _is_cancelled(self) -> bool:
        try:
            return bool(self.cancelled and self.cancelled())
        except Exception:
            return False

    def _sleep(self, seconds: float):
        """Sleep, but stop early (within ~0.1 s) when the run is cancelled."""
        if seconds <= 0:
            return
        if self.cancelled is None or self.sleep is not time.sleep:
            # injected sleepers (tests) see the full duration in one call
            self.sleep(seconds)
            if self._is_cancelled():
                raise FetchError("cancelled")
            return
        end = time.monotonic() + seconds
        while True:
            if self._is_cancelled():
                raise FetchError("cancelled")
            left = end - time.monotonic()
            if left <= 0:
                return
            self.sleep(min(0.1, left))

    def _wait(self, host):
        iv = self.intervals.get(host, 0.0)
        with self._lock:
            last = self._last.get(host)
            if last is not None and iv:
                delay = last + iv - time.monotonic()
                if delay > 0:
                    self._sleep(delay)
            elif self._is_cancelled():
                raise FetchError("cancelled")
            # provisional: updated again when the response arrives, so spacing counts from the end
            self._last[host] = time.monotonic()

    def _done(self, host):
        with self._lock:
            self._last[host] = time.monotonic()

    @staticmethod
    def _backoff(attempt: int, headers) -> float:
        """Seconds to wait after a 429/5xx: Retry-After if the server sent one, else 1.5 / 3 / 6 s ..."""
        ra = {k.lower(): v for k, v in (headers or {}).items()}.get("retry-after")
        try:
            wait = float(ra) if ra is not None and str(ra).strip() else None
        except ValueError:
            wait = None          # HTTP-date form: fall back to our own backoff
        if wait is None or wait < 0:
            wait = 1.5 * (2 ** attempt)
        return min(wait, 60.0)

    def get(self, url: str, headers: Optional[Dict[str, str]] = None, kind: str = "json",
            cache: bool = True):
        """GET url; returns parsed JSON (kind="json") or bytes. None on 404. Raises FetchError."""
        if cache:
            hit = self._cache_get(url, kind)
            if hit is not None:
                return None if (kind == "json" and hit == {"__notfound__": True}) else hit
        h = {"User-Agent": USER_AGENT, "Accept": "application/json" if kind == "json" else "*/*"}
        h.update(headers or {})
        host = urllib.parse.urlparse(url).hostname or ""
        last_err = "no response"
        for attempt in range(self.retries + 1):
            if self._is_cancelled():
                raise FetchError("cancelled")
            self._wait(host)
            try:
                self.requests += 1
                status, rh, body = self.opener(url, h, self.timeout)
            except Exception as e:   # network down, DNS, timeout ...
                self._done(host)
                last_err = "%s" % e.__class__.__name__
                if attempt < self.retries:
                    self._sleep(min(1.5 * (2 ** attempt), 60.0))
                continue
            self._done(host)
            if status == 200:
                if kind == "json":
                    try:
                        data = json.loads(body.decode("utf-8"))
                    except Exception:
                        raise FetchError("invalid JSON from %s" % host)
                else:
                    data = body
                if cache:
                    self._cache_put(url, kind, data)
                return data
            if status == 404:
                if cache and kind == "json":
                    self._cache_put(url, kind, {"__notfound__": True})
                return None
            if status in (429, 500, 502, 503, 504):
                # transient: retried with backoff and never written to the cache
                last_err = "HTTP %d" % status
                if attempt < self.retries:
                    self._sleep(self._backoff(attempt, rh))
                continue
            if status in (401, 403):
                raise FetchError("%s refused the request (HTTP %d)%s" % (
                    host, status, " - check your Discogs token" if "discogs" in host else ""))
            raise FetchError("HTTP %d from %s" % (status, host))
        raise FetchError("%s did not answer (%s)" % (host, last_err))


# ------------------------------------------------------------------ matching
def _fold(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\(\d+\)$", "", s.strip())             # Discogs "Artist (2)"
    s = re.sub(r"\b(the|feat\.?|featuring|ft\.?)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _catno(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def similarity(a, b) -> float:
    a, b = _fold(a), _fold(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    if a in b or b in a:
        r = max(r, 0.85)
    return r


VA_RE = re.compile(r"^(va|v\.a\.|various|various artists)$", re.I)


def score(q: Query, r: ReleaseInfo) -> float:
    """0..1 confidence that r is the release described by q. Only evidence we have counts."""
    parts: List[Tuple[float, float]] = []   # (weight, value)
    if q.title:
        parts.append((0.40, similarity(q.title, r.title)))
    if q.artist or q.va:
        if q.va:
            parts.append((0.25, 1.0 if VA_RE.match((r.artist or "").strip()) else 0.4))
        else:
            parts.append((0.25, similarity(q.artist, r.artist)))
    if q.catno:
        parts.append((0.20, 1.0 if _catno(q.catno) and _catno(q.catno) == _catno(r.catno) else 0.0))
    if q.tracks and r.tracklist:
        n = len(r.tracklist)
        parts.append((0.10, 1.0 if n == q.tracks else max(0.0, 1 - abs(n - q.tracks) / max(n, q.tracks))))
    if q.year and r.year:
        parts.append((0.05, 1.0 if int(q.year) == int(r.year) else (0.5 if abs(int(q.year) - int(r.year)) <= 1 else 0.0)))
    if q.label and r.label:
        parts.append((0.05, similarity(q.label, r.label)))
    if not parts:
        return 0.0
    w = sum(p[0] for p in parts)
    s = sum(p[0] * p[1] for p in parts) / w
    # a title that does not match at all can never be a confident match
    if q.title and similarity(q.title, r.title) < 0.5:
        s = min(s, 0.4)
    return round(s, 3)


# ------------------------------------------------------------------ providers
def _year(s) -> int:
    m = re.match(r"^\s*(\d{4})", str(s or ""))
    return int(m.group(1)) if m else 0


class MusicBrainz:
    name = "musicbrainz"

    def __init__(self, http: Http):
        self.http = http

    def search(self, q: Query, limit: int = 5) -> List[ReleaseInfo]:
        terms = []
        def esc(s):
            return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", s)
        if q.title:
            terms.append('release:"%s"' % esc(q.title))
        if q.va:
            terms.append('artist:"Various Artists"')
        elif q.artist:
            terms.append('artist:"%s"' % esc(q.artist))
        if q.catno:
            terms.append('catno:"%s"' % esc(q.catno))
        if not terms:
            return []
        url = "%s/release/?%s" % (MB_ROOT, urllib.parse.urlencode({"query": " AND ".join(terms), "fmt": "json", "limit": limit}))
        data = self.http.get(url) or {}
        if not data.get("releases") and q.catno:
            # the catalogue number in the tags may be written differently: retry without it
            terms = [t for t in terms if not t.startswith("catno:")]
            url = "%s/release/?%s" % (MB_ROOT, urllib.parse.urlencode({"query": " AND ".join(terms), "fmt": "json", "limit": limit}))
            data = self.http.get(url) or {}
        return [self._from_json(r, brief=True) for r in data.get("releases", [])]

    def details(self, rid: str) -> Optional[ReleaseInfo]:
        url = "%s/release/%s?%s" % (MB_ROOT, rid, urllib.parse.urlencode(
            {"inc": "artist-credits labels recordings genres tags release-groups", "fmt": "json"}))
        data = self.http.get(url)
        return self._from_json(data) if data else None

    def images(self, info: ReleaseInfo) -> List[Tuple[str, str]]:
        data = self.http.get("%s/release/%s" % (CAA_ROOT, info.id))
        res = []
        for im in (data or {}).get("images", []):
            kind = "front" if im.get("front") else ("back" if im.get("back") else "other")
            url = (im.get("thumbnails") or {}).get("1200") or (im.get("thumbnails") or {}).get("large") or im.get("image")
            if url:
                res.append((url, kind))
        res.sort(key=lambda x: {"front": 0, "back": 1}.get(x[1], 2))
        return res

    def _from_json(self, r: dict, brief: bool = False) -> ReleaseInfo:
        credit = r.get("artist-credit") or []
        artist = "".join((c.get("name") or (c.get("artist") or {}).get("name", "")) + c.get("joinphrase", "") for c in credit)
        labels = r.get("label-info") or []
        label = ((labels[0].get("label") or {}).get("name") or "") if labels else ""
        catno = (labels[0].get("catalog-number") or "") if labels else ""
        genres = sorted(r.get("genres") or ((r.get("release-group") or {}).get("genres")) or [], key=lambda g: -g.get("count", 0))
        tags = sorted(r.get("tags") or ((r.get("release-group") or {}).get("tags")) or [], key=lambda g: -g.get("count", 0))
        genre_names = [g["name"] for g in genres if g.get("name")] or [t["name"] for t in tags if t.get("name")]
        tracklist, fmts = [], []
        for m in r.get("media") or []:
            if m.get("format"):
                fmts.append(m["format"])
            for t in m.get("tracks") or []:
                ms = t.get("length") or 0
                dur = "%d:%02d" % (ms // 60000, (ms // 1000) % 60) if ms else ""
                tracklist.append((str(t.get("number") or t.get("position") or ""), t.get("title", ""), dur))
        if brief and not tracklist:
            n = r.get("track-count") or sum((m.get("track-count") or 0) for m in r.get("media") or [])
            tracklist = [("", "", "")] * int(n or 0)
            fmts = [m.get("format") for m in r.get("media") or [] if m.get("format")]
        rid = r.get("id", "")
        return ReleaseInfo(source="musicbrainz", id=rid, url="https://musicbrainz.org/release/%s" % rid,
                           artist=artist, title=r.get("title", ""), label=label, catno=catno,
                           year=_year(r.get("date") or (r.get("release-group") or {}).get("first-release-date")),
                           genre=genre_names[0].title() if genre_names else "", styles=[g.title() for g in genre_names[1:4]],
                           country=r.get("country") or "", format=", ".join(dict.fromkeys(fmts)), tracklist=tracklist)


class Discogs:
    name = "discogs"

    def __init__(self, http: Http, token: str = ""):
        self.http = http
        self.token = (token or "").strip()

    @property
    def usable(self) -> bool:
        return bool(self.token)   # the Discogs database search needs authentication

    def _h(self):
        return {"Authorization": "Discogs token=%s" % self.token} if self.token else {}

    def search(self, q: Query, limit: int = 5) -> List[ReleaseInfo]:
        if not self.usable:
            return []
        p = {"type": "release", "per_page": limit}
        if q.title:
            p["release_title"] = q.title
        if q.artist and not q.va:
            p["artist"] = q.artist
        if q.catno:
            p["catno"] = q.catno
        url = "%s/database/search?%s" % (DISCOGS_ROOT, urllib.parse.urlencode(p))
        data = self.http.get(url, self._h()) or {}
        if not data.get("results") and q.catno:
            p.pop("catno")
            url = "%s/database/search?%s" % (DISCOGS_ROOT, urllib.parse.urlencode(p))
            data = self.http.get(url, self._h()) or {}
        res = []
        for r in data.get("results", []):
            t = r.get("title", "")
            art, _, title = t.partition(" - ")
            if not title:
                art, title = "", t
            res.append(ReleaseInfo(source="discogs", id=str(r.get("id", "")), url="https://www.discogs.com/release/%s" % r.get("id", ""),
                                   artist=art, title=title, label=(r.get("label") or [""])[0], catno=r.get("catno", ""),
                                   year=_year(r.get("year")), genre=(r.get("genre") or [""])[0], styles=r.get("style") or [],
                                   country=r.get("country", ""), format=", ".join(r.get("format") or [])))
        return res

    def details(self, rid: str) -> Optional[ReleaseInfo]:
        if not self.usable:
            return None
        data = self.http.get("%s/releases/%s" % (DISCOGS_ROOT, rid), self._h())
        if not data:
            return None
        artists = data.get("artists") or []
        artist = "".join(re.sub(r"\s*\(\d+\)$", "", a.get("name", "")) + ((" %s " % a["join"].strip()) if a.get("join", "").strip() not in ("", ",") else (", " if a.get("join", "").strip() == "," else ""))
                         for a in artists).strip()
        labels = data.get("labels") or []
        fmts = []
        for f in data.get("formats") or []:
            fmts.append(" ".join([f.get("name", "")] + (f.get("descriptions") or [])).strip())
        imgs = [(i.get("uri"), "front" if i.get("type") == "primary" else "other") for i in data.get("images") or [] if i.get("uri")]
        imgs.sort(key=lambda x: 0 if x[1] == "front" else 1)
        return ReleaseInfo(source="discogs", id=str(data.get("id", rid)), url=data.get("uri") or "https://www.discogs.com/release/%s" % rid,
                           artist=artist, title=data.get("title", ""),
                           label=re.sub(r"\s*\(\d+\)$", "", labels[0].get("name", "")) if labels else "",
                           catno=labels[0].get("catno", "") if labels else "", year=int(data.get("year") or 0) or _year(data.get("released")),
                           genre=(data.get("genres") or [""])[0], styles=data.get("styles") or [], country=data.get("country", ""),
                           format="; ".join(fmts),
                           tracklist=[(t.get("position", ""), t.get("title", ""), t.get("duration", ""))
                                      for t in data.get("tracklist") or [] if t.get("type_", "track") == "track"],
                           images=imgs)

    def images(self, info: ReleaseInfo) -> List[Tuple[str, str]]:
        return info.images


# ------------------------------------------------------------------ engine
@dataclass
class MetadataOptions:
    enabled: bool = False
    provider: str = "both"                 # both | musicbrainz | discogs
    discogs_token: str = ""
    fetch_tags: bool = True
    tag_fields: Tuple[str, ...] = DEFAULT_TAG_FIELDS
    overwrite_tags: bool = False           # replace existing tag values on a very confident match
    fetch_cover: bool = True
    extra_images: bool = False
    max_images: int = 6
    write_info: bool = True
    min_confidence: float = MIN_CONFIDENCE
    acoustid_enabled: bool = False         # fingerprint audio with AcoustID when the normal lookup finds nothing
    acoustid_api_key: str = ""


GENERIC_NAME_RE = re.compile(
    r"^(?:unknown(?:\s+(?:artist|album|title|release))?|untitled|no\s+(?:title|name)|track\s*\d*|"
    r"audio\s*track(?:\s*\d+)?|untitled\s*\d+|new\s+folder|music|downloads?)$", re.I)


def is_generic_name(s) -> bool:
    """'Track 01', 'Unknown Artist', 'Untitled' ... or nothing at all."""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return not s or bool(GENERIC_NAME_RE.match(s))


def missing_details(artist: str, release: str, track_titles: List[str] = ()) -> bool:
    """True when a release has missing or generic names: no (or generic) artist or release title,
    or most of its track titles are generic ('Track 01')."""
    if is_generic_name(artist) or is_generic_name(release):
        return True
    titles = [t for t in track_titles]
    return bool(titles) and sum(1 for t in titles if is_generic_name(t)) * 2 > len(titles)


class MetadataEngine:
    """Looks a release up and decides, field by field, what may be filled in."""

    def __init__(self, opts: MetadataOptions, cache_dir: Optional[str] = None, http: Optional[Http] = None,
                 log: Callable[[str], None] = lambda s: None):
        self.opts = opts
        self.http = http or Http(cache_dir)
        self.mb = MusicBrainz(self.http)
        self.dc = Discogs(self.http, opts.discogs_token)
        if not self.dc.usable:
            self.http.intervals["api.discogs.com"] = 2.5
        self.log = log
        self._warned = set()
        self._memo: Dict[str, Optional[ReleaseInfo]] = {}
        self.cache_dir = cache_dir
        self.acoustid = None               # AcoustIDClient, created on first use
        self._acoustid_checked = False

    def providers(self):
        p = self.opts.provider
        order = {"both": [self.dc, self.mb], "musicbrainz": [self.mb], "discogs": [self.dc]}.get(p, [self.dc, self.mb])
        res = []
        for prov in order:
            if prov is self.dc and not self.dc.usable:
                self._warn_once("discogs-token", "Discogs needs a personal access token (Settings > Metadata); "
                                + ("using MusicBrainz instead." if p == "both" else "no Discogs lookups will be made."))
                continue
            res.append(prov)
        return res

    def _warn_once(self, key, msg):
        if key not in self._warned:
            self._warned.add(key)
            self.log("note: " + msg)

    def _redact(self, msg: str) -> str:
        if self.opts.discogs_token:
            msg = msg.replace(self.opts.discogs_token, "***")
        if self.opts.acoustid_api_key:
            msg = msg.replace(self.opts.acoustid_api_key, "***")
        return msg

    # ---------------------------------------------------------- AcoustID fallback
    def acoustid_client(self):
        """The AcoustID client, or None (with one clear note) when it cannot be used."""
        if not self.opts.acoustid_enabled:
            return None
        if self._acoustid_checked:
            return self.acoustid
        self._acoustid_checked = True
        from . import acoustid as A
        if not self.opts.acoustid_api_key:
            self._warn_once("acoustid-key", "AcoustID audio fingerprinting is on, but no AcoustID API key is set "
                            "(get a free one at https://acoustid.org/new-application); continuing without it.")
            return None
        fpcalc = A.find_fpcalc()
        if not fpcalc:
            self._warn_once("acoustid-fpcalc", "AcoustID audio fingerprinting is on, but Chromaprint's fpcalc was not "
                            "found - %s; continuing without it." % A.FPCALC_INSTALL_HINT)
            return None
        self.acoustid = A.AcoustIDClient(self.opts.acoustid_api_key, self.cache_dir or self.http.cache_dir,
                                         fpcalc_path=fpcalc, sleep=self.http.sleep, cancelled=self.http.cancelled)
        return self.acoustid

    def acoustid_fallback(self, paths: List[str]) -> Tuple[Optional[ReleaseInfo], List[str]]:
        """Identify audio files by fingerprint and fetch the matching MusicBrainz release. Never raises
        (except when the run is cancelled)."""
        client = self.acoustid_client()
        if client is None or not paths:
            return None, []
        try:
            match, notes = client.identify(paths)
        except FetchError as e:
            if str(e) == "cancelled":
                raise
            return None, ["acoustid: lookup failed: %s" % self._redact(str(e))]
        except Exception as e:
            return None, ["acoustid: lookup failed (%s)" % e.__class__.__name__]
        if not match:
            return None, notes + ["acoustid: no confident fingerprint match"]
        if not match.release_id:
            # a recording without any release: at least its artist and title are known
            info = ReleaseInfo(source="acoustid", id=match.recording_id, url="https://acoustid.org/",
                               artist=match.recording_artist, title=match.recording_title,
                               score=match.score, via="acoustid")
            return info, notes + ["acoustid: fingerprint matched the recording '%s - %s', but no release is linked to it"
                                  % (match.recording_artist, match.recording_title)]
        try:
            info = self.mb.details(match.release_id)
        except FetchError as e:
            if str(e) == "cancelled":
                raise
            return None, notes + ["acoustid: could not fetch the MusicBrainz release (%s)" % self._redact(str(e))]
        except Exception as e:
            return None, notes + ["acoustid: could not fetch the MusicBrainz release (%s)" % e.__class__.__name__]
        if not info:
            return None, notes + ["acoustid: MusicBrainz has no release %s" % match.release_id]
        info.score = match.score
        info.via = "acoustid"
        if match.tracks > 1:
            notes.append("acoustid: %d of %d fingerprinted tracks point at this release" % (match.votes, match.tracks))
        return info, notes

    def lookup(self, q: Query) -> Tuple[Optional[ReleaseInfo], List[str]]:
        """Best confident match, plus notes. Never raises."""
        notes: List[str] = []
        if not (q.title or q.catno):
            return None, ["metadata: not enough information to search (no release title)"]
        k = q.key()
        if k in self._memo:
            return self._memo[k], notes
        best: Optional[ReleaseInfo] = None
        for prov in self.providers():
            try:
                cands = prov.search(q)
                for c in cands:
                    c.score = score(q, c)
                cands.sort(key=lambda c: -c.score)
                for c in cands[:2]:
                    if c.score < self.opts.min_confidence * 0.8:
                        continue
                    full = prov.details(c.id)
                    if not full:
                        continue
                    full.score = score(q, full)
                    if full.score >= self.opts.min_confidence and (best is None or full.score > best.score):
                        best = full
                    if best and best.score >= 0.95:
                        break
                if best is None and cands:
                    notes.append("metadata: best %s match '%s - %s' was not confident enough (%.0f%%), ignored" % (
                        prov.name, cands[0].artist, cands[0].title, 100 * cands[0].score))
            except FetchError as e:
                notes.append("metadata: %s lookup failed: %s" % (prov.name, self._redact(str(e))))
            except Exception as e:  # a provider bug or odd answer never stops the run
                notes.append("metadata: %s lookup failed (%s)" % (prov.name, e.__class__.__name__))
            if best:
                break
        if best is None and not notes:
            notes.append("metadata: no match found online")
        self._memo[k] = best
        return best, notes

    def images(self, info: ReleaseInfo) -> List[Tuple[str, str]]:
        try:
            prov = self.dc if info.source == "discogs" else self.mb
            return prov.images(info)
        except Exception as e:
            self.log("note: could not list artwork (%s)" % self._redact(str(e) or e.__class__.__name__))
            return []

    def download(self, url: str) -> Optional[bytes]:
        try:
            h = self.dc._h() if "discogs" in url else {}
            return self.http.get(url, h, kind="bytes")
        except Exception as e:
            self.log("note: could not download artwork (%s)" % self._redact(str(e) or e.__class__.__name__))
            return None

    def merge(self, current: Dict[str, str], info: ReleaseInfo) -> Dict[str, str]:
        """Return the tag fields to change. Fills missing values; overwrites only when allowed and very confident."""
        if not info:
            return {}
        generic_ok = info.via == "acoustid"
        if not self.opts.fetch_tags and not generic_ok:
            return {}
        fields = self.opts.tag_fields
        if generic_ok:
            # a fingerprint match may also replace placeholder names such as "Unknown Artist" / "Untitled"
            fields = tuple(dict.fromkeys(tuple(fields) + ("artist", "release")))
        online = dict(artist=info.artist, release=info.title, label=info.label, catno=info.catno,
                      year=str(info.year) if info.year else "", genre=info.genre)
        changes = {}
        for f in fields:
            new = (online.get(f) or "").strip()
            if not new:
                continue
            old = str(current.get(f) or "").strip()
            if not old or (generic_ok and is_generic_name(old) and not is_generic_name(new)):
                changes[f] = new
            elif self.opts.overwrite_tags and info.score >= 0.9 and _fold(old) != _fold(new):
                changes[f] = new
        return changes


def info_text(info: ReleaseInfo) -> str:
    """Contents of info.txt for a release."""
    lines = ["%s - %s" % (info.artist, info.title), ""]
    def row(k, v):
        if v:
            lines.append("%-9s %s" % (k + ":", v))
    row("Artist", info.artist)
    row("Title", info.title)
    row("Label", info.label)
    row("Cat. no.", info.catno)
    row("Year", info.year or "")
    row("Genre", info.genre)
    row("Styles", ", ".join(info.styles))
    row("Format", info.format)
    row("Country", info.country)
    if info.tracklist and any(t[1] for t in info.tracklist):
        lines += ["", "Tracklist:"]
        for pos, title, dur in info.tracklist:
            lines.append("  %-5s %s%s" % (pos, title, ("  (%s)" % dur) if dur else ""))
    lines += ["", "Source:   %s" % info.url, INFO_MARKER, ""]
    return "\n".join(lines)


INFO_MARKER = "-- written by tidy-ep"
