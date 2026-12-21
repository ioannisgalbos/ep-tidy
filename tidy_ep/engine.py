"""The tidy-ep organiser: one engine shared by the command line and the GUI.

For every release it finds under the source folder it
  1. reads the tags and works out artist, release, label, catno, year and genre, using the
     proven ep-tidy rules (vinyl sides, feat. artists, folder-name fallbacks, loose tracks ...),
  2. optionally asks Discogs / MusicBrainz to fill gaps (never overwriting good tags with a
     doubtful match),
  3. renders the folder levels, release folder name and track names from the chosen formats,
  4. then (unless it is a dry run) moves or copies the files there, writes tags, saves artwork
     and info.txt, and records every change in an undo log.

A run never stops because of one bad release or a network problem; it is reported and the run
moves on. Cancelling stops between releases, so no release is left half-moved.
"""
from __future__ import annotations

import datetime
import errno
import json
import os
import re
import shutil
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from . import core
from .config import config_dir, ARTWORK_NAMINGS
from .formats import FormatSpec, render, render_hierarchy, release_values, safe_text, initial_of
from .metadata import MetadataEngine, MetadataOptions, Query, ReleaseInfo, info_text, INFO_MARKER, missing_details

ENGINE_LOCK = threading.Lock()   # the tag/naming helpers in core use module-level settings
JUNK_NAMES = core.JUNK_NAMES
# folders that belong to apps or music projects, never to a record collection
APP_BUNDLE_EXT = (".rtfd", ".logicx", ".band", ".musiclibrary", ".photoslibrary", ".tvlibrary", ".app", ".bundle", ".component", ".vst", ".vst3")
APP_MARKERS = {"ableton project info", "itunes library.itl", "itunes music library.xml", "music library.musiclibrary", "media.localized"}
PROJECT_EXT = (".als", ".flp", ".ptx", ".cpr", ".rpp", ".logic", ".song", ".bwproject", ".aup3", ".reason")
# images a release may keep (also the ones tidy-ep renames as artwork)
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
INFO_EXT = ".txt"


def artwork_name(naming: str, rname: str, role: str, ext: str = "", n: int = 0, suffix: str = "") -> str:
    """File name for an image or the release info file inside a release folder.

    role: 'front' (the cover), 'back', 'other' (a scan with a descriptive suffix such as 'side a',
    or a generic one numbered n), 'extra' (downloaded artwork number n) or 'info' (the info .txt).
      naming 'release': '<release> front.jpg', '<release> back.jpg', '<release> side a.jpg',
                        '<release> 02.jpg', '<release> info.txt'
      naming 'short':   'cover.jpg', 'back.jpg', 'side a.jpg', 'artwork-02.jpg', 'info.txt'
    """
    if role == "info":
        ext = INFO_EXT
    fixed = {"front": ("front", "cover"), "back": ("back", "back"), "info": ("info", "info")}.get(role)
    if naming == "short":
        base = fixed[1] if fixed else (suffix if role == "other" and suffix else "artwork-%02d" % n)
        return base + ext
    base = fixed[0] if fixed else (suffix if role == "other" and suffix else "%02d" % n)
    return "%s %s%s" % (rname, base, ext)


def image_role(stem: str, folder_name: Optional[str]) -> Tuple[str, str]:
    """('back', '') for a back cover, ('other', 'side a') for a described scan, ('other', '') for a generic one.

    The front cover is chosen separately (core.pick_cover); words that only say 'this is artwork'
    (cover, front, artwork) are dropped, so 'cover back' is just the back and 'artwork-02' is generic."""
    suf = core.extra_suffix(stem, folder_name or "")
    words = [w for w in suf.split() if w not in ("cover", "front", "artwork")]
    suf = " ".join(words)
    return ("back", "") if suf == "back" else ("other", suf)


def is_essential(path: str) -> bool:
    """Audio, an image or a .txt (release info) file: what 'keep only essential files' keeps."""
    ext = os.path.splitext(path)[1].lower()
    return ext in core.AUDIO_EXT or ext in IMAGE_EXT or ext == INFO_EXT


@dataclass
class Options:
    source: str
    target: str = ""                    # destination music folder ("" = organise in place)
    mode: str = "inplace"               # inplace | copy | move
    formats: FormatSpec = field(default_factory=FormatSpec)
    skip: List[str] = field(default_factory=list)
    dry_run: bool = True
    write_tags: bool = True
    clean_junk: bool = False
    keep_only_essential: bool = False   # remove non-audio extras (.pdf, .nfo, .cue ...): stashed, or not copied
    artwork_naming: str = "release"     # release | short
    metadata: MetadataOptions = field(default_factory=MetadataOptions)

    @property
    def dest_root(self) -> str:
        return os.path.abspath(os.path.expanduser(self.target if self.mode != "inplace" and self.target else self.source))


@dataclass
class RunResult:
    stats: Counter
    undo_file: Optional[str] = None
    cancelled: bool = False
    errors: List[str] = field(default_factory=list)
    previews: List[dict] = field(default_factory=list)   # one per release: source, dest, files


class OptionsError(ValueError):
    pass


def check_options(o: Options) -> List[str]:
    """Plain-English problems that stop a run before it starts."""
    probs = []
    src = os.path.abspath(os.path.expanduser(o.source or ""))
    if not o.source:
        probs.append("Choose the music folder to organise.")
    elif not os.path.isdir(src):
        probs.append("The music folder does not exist: %s" % src)
    if o.mode not in ("inplace", "copy", "move"):
        probs.append("Unknown mode %r (use inplace, copy or move)." % o.mode)
    if o.mode in ("copy", "move"):
        if not o.target:
            probs.append("Choose a target folder to %s the music into." % o.mode)
        else:
            dst = os.path.abspath(os.path.expanduser(o.target))
            if os.path.realpath(dst) == os.path.realpath(src):
                probs.append("The target folder is the same as the music folder: choose 'Organise in place' instead.")
    if o.artwork_naming not in ARTWORK_NAMINGS:
        probs.append("Unknown artwork naming %r (use %s)." % (o.artwork_naming, " or ".join(ARTWORK_NAMINGS)))
    probs += o.formats.problems()
    return probs


# ------------------------------------------------------------------ discovery
def discover(source: str, skip: List[str], exclude: List[str], log: Callable[[str], None]) -> List[dict]:
    """Find release folders and loose tracks below source."""
    skipset = {s.casefold() for s in skip if s}
    excl = {os.path.realpath(e) for e in exclude if e}
    jobs: List[dict] = []

    def walk(d):
        loose = []
        try:
            names = sorted(os.listdir(d))
        except OSError as e:
            log("  ! cannot read %s (%s)" % (d, e.strerror or e))
            return
        for k in names:
            p = os.path.join(d, k)
            if os.path.isdir(p):
                if k.startswith("."):
                    continue
                if os.path.realpath(p) in excl:
                    continue
                if k.casefold() in skipset:
                    log("  - skipped (skip list): %s" % p)
                    continue
                if _is_app_or_project(p):
                    log("  - skipped (app library or music project, not a release): %s" % p)
                    continue
                c = core.classify(p)
                if c == "release" and _is_bucket(p):
                    loose_here = sorted(os.path.join(p, x) for x in os.listdir(p) if core.is_audio(os.path.join(p, x)))
                    for j in core.group_loose(loose_here, "", False):
                        jobs.append(dict(kind="loose", src=None, parent=p, tracks=j["tracks"], ignore_album=j["ignore_album"]))
                elif c == "release":
                    jobs.append(dict(kind="release", src=p))
                elif c == "container":
                    if any(core.is_audio(os.path.join(p, x)) for x in os.listdir(p)) and " - " in k:
                        log("  ! folder looks like a release but holds several releases, skipped: %s" % p)
                    else:
                        walk(p)
            elif core.is_audio(p):
                loose.append(p)
        if loose:
            for j in core.group_loose(loose, "", False):
                jobs.append(dict(kind="loose", src=None, parent=d, tracks=j["tracks"], ignore_album=j["ignore_album"]))

    src = os.path.abspath(os.path.expanduser(source))
    if _is_app_or_project(src):
        log("  ! %s looks like an app library or music project; nothing to do" % src)
        return jobs
    if core.classify(src) == "release":
        jobs.append(dict(kind="release", src=src))
    else:
        walk(src)
    return jobs


# ------------------------------------------------------------------ helpers
def split_bracket(b: str) -> Tuple[str, str]:
    """'Fernwood 004' -> ('Fernwood', '004'); 'MF012' -> ('', 'MF012'); 'Moonfield' -> ('Moonfield', '')."""
    b = (b or "").strip()
    if not b:
        return "", ""
    parts = b.split()
    if len(parts) == 1:
        return ("", b) if re.search(r"\d", b) else (b, "")
    if re.search(r"\d", parts[-1]):
        # 'Northgate CD 100' -> label Northgate, catno 'CD 100' when the middle word is a short code
        i = len(parts) - 1
        while i > 1 and re.fullmatch(r"[A-Za-z]{1,4}\d*", parts[i - 1]) and parts[i - 1].isupper():
            i -= 1
        return " ".join(parts[:i]), " ".join(parts[i:])
    return b, ""


def _is_app_or_project(d: str) -> bool:
    """Apple Music / GarageBand / Logic libraries and DAW project folders (Ableton, FL, Pro Tools ...) are left alone."""
    name = os.path.basename(d).lower()
    if name.endswith(APP_BUNDLE_EXT) or name in APP_MARKERS:
        return True
    try:
        kids = [k.lower() for k in os.listdir(d)]
    except OSError:
        return True
    return any(k in APP_MARKERS or k.endswith(PROJECT_EXT) or k.endswith(".musiclibrary") for k in kids)


def _is_bucket(d: str) -> bool:
    """A folder like 'Folk' holding loose single tracks (no album tags, no 'artist - title' name) is not a release."""
    name = os.path.basename(d)
    if " - " in name or re.search(r"\b(19|20)\d\d\b|\[", name):
        return False
    kids = os.listdir(d)
    if any(os.path.isdir(os.path.join(d, k)) and not k.startswith(".") for k in kids):
        return False
    audio = sorted(os.path.join(d, k) for k in kids if core.is_audio(os.path.join(d, k)))
    return bool(audio) and not any(core.read_track(p)["album"] for p in audio[:20])


def _is_junk(name: str) -> bool:
    return name.lower() in JUNK_NAMES or name.startswith("._") or os.path.splitext(name)[1].lower() in core.JUNK_EXT


def _same(a: str, b: str) -> bool:
    return core.same_entry(a, b)


class Organizer:
    def __init__(self, opts: Options, log: Callable[[str], None] = print,
                 progress: Callable[[int, int, str], None] = lambda done, total, label: None,
                 cancel: Optional[threading.Event] = None, conf_dir: Optional[str] = None,
                 http=None):
        self.o = opts
        self._lines: List[str] = []
        def _log(s=""):
            self._lines.append(s)
            log(s)
        self.log = _log
        self.progress = progress
        self.cancel = cancel or threading.Event()
        self.conf_dir = conf_dir or config_dir()
        self.undo_dir = os.path.join(self.conf_dir, "undo")
        self.meta: Optional[MetadataEngine] = None
        if opts.metadata.enabled:
            self.meta = MetadataEngine(opts.metadata, os.path.join(self.conf_dir, "cache"), http=http, log=log)
            if self.meta.http.cancelled is None:
                self.meta.http.cancelled = self.cancel.is_set   # Cancel also cuts short rate-limit / retry waits
        self.ops: List[dict] = []
        self.stats: Counter = Counter()
        self.taken_dirs: set = set()
        self.previews: List[dict] = []
        self._stash = None
        self._touched: set = set()   # source folders that may be left empty after moves

    # ------------------------------------------------------------- run
    def run(self) -> RunResult:
        probs = check_options(self.o)
        if probs:
            raise OptionsError("\n".join(probs))
        o = self.o
        src = os.path.abspath(os.path.expanduser(o.source))
        root = o.dest_root
        f = o.formats
        what = {"inplace": "organise in place", "copy": "copy into target", "move": "move into target"}[o.mode]
        self.log("tidy-ep %s(%s)" % ("DRY RUN - nothing will be changed " if o.dry_run else "",
                                     datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
        self.log("music folder: %s" % src)
        if o.mode != "inplace":
            self.log("target:       %s  (%s)" % (root, what))
        else:
            self.log("mode:         %s" % what)
        self.log("layout:       %s" % "/".join(["<music>"] + list(f.hierarchy) + [f.release_format]))
        self.log("track names:  %s" % f.track_format)
        if self.meta:
            self.log("metadata:     on (%s)" % o.metadata.provider)
            if o.metadata.acoustid_enabled:
                self.meta.acoustid_client()   # one clear note now if the API key or fpcalc is missing
                if self.meta.acoustid:
                    self.log("acoustid:     on (fingerprint fallback for releases the lookup cannot identify)")
        self.log("finding releases ...")
        exclude = [root] if o.mode != "inplace" else []
        exclude.append(self.conf_dir)
        jobs = discover(src, o.skip, exclude, self.log)
        total = len(jobs)
        self.log("found %d release%s to check" % (total, "" if total == 1 else "s"))
        self.progress(0, total, "")
        cancelled = False
        saved = {k: core.FMT.get(k) for k in ("lowercase", "folder_format", "track_format")}
        with ENGINE_LOCK:
            core.FMT.update(lowercase=False, folder_format=None, track_format=None)
            try:
                for i, job in enumerate(jobs, 1):
                    if self.cancel.is_set():
                        cancelled = True
                        self.log("")
                        self.log("cancelled by you after %d of %d releases (nothing half-done)." % (i - 1, total))
                        break
                    label = os.path.relpath(job["src"], src) if job.get("src") else "loose tracks in %s" % os.path.relpath(job["parent"], src)
                    self.progress(i - 1, total, label)
                    try:
                        self.process(job, i, total, src, root)
                    except Exception as e:
                        self.stats["failed"] += 1
                        self.log("  ! FAILED %s: %s: %s" % (label, e.__class__.__name__, self._redact(str(e))))
                    self.progress(i, total, label)
                if not o.dry_run and o.mode != "copy":
                    for d in sorted(self._touched, key=lambda x: -x.count(os.sep)):
                        try:
                            self._remove_empty(d, src)
                        except OSError as e:
                            self.log("  ! could not remove empty folder %s (%s)" % (d, e.strerror or e))
            finally:
                core.FMT.update(saved)
                undo_file = self._write_undo() if (self.ops and not o.dry_run) else None
        s = self.stats
        self.log("")
        self.log("summary: %d releases %s, %d already in place, %d tracks, %d extra files, %d downloads, "
                 "%d metadata matches, %d with notes, %d failed%s" % (
                     s["changed"], "to change" if o.dry_run else "changed", s["unchanged"], s["tracks"], s["extras"],
                     s["downloads"], s["matched"], s["flagged"], s["failed"], " (cancelled)" if cancelled else ""))
        if o.keep_only_essential:
            self.log("removed:  %d extra file%s (not audio, release images or info .txt)%s" % (
                s["removed"], "" if s["removed"] == 1 else "s",
                "" if not s["removed"] else (" - left out of the copy" if o.mode == "copy" else " - in the undo stash")))
        if undo_file:
            self.log("undo log: %s   (reverse with: tidy-ep --undo last, or 'Undo last run' in the app)" % undo_file)
            self._append_runlog()
        if o.dry_run:
            self.log("This was a dry run. Nothing was changed.")
        return RunResult(stats=s, undo_file=undo_file, cancelled=cancelled, previews=self.previews)

    def _redact(self, msg):
        t = self.o.metadata.discogs_token
        return msg.replace(t, "***") if t else msg

    # ------------------------------------------------------------- one release
    def process(self, job: dict, idx: int, total: int, src_root: str, root: str):
        o, f = self.o, self.o.formats
        flags: List[str] = []
        if job["kind"] == "release":
            rd = job["src"]
            folder_name = os.path.basename(rd.rstrip(os.sep))
            audio, extras, junk = [], [], []
            for r, dirs, files in os.walk(rd):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not d.lower().endswith(".rtfd"))
                for fn in sorted(files):
                    p = os.path.join(r, fn)
                    ext = os.path.splitext(fn)[1].lower()
                    if _is_junk(fn):
                        junk.append(p)
                    elif fn.startswith("."):
                        continue
                    else:
                        (audio if ext in core.AUDIO_EXT else extras).append(p)
            tracks = [core.read_track(p) for p in audio]
            ignore_album = False
            base_dir = rd
        else:
            rd, folder_name, extras, junk = None, None, [], []
            tracks = job["tracks"]
            ignore_album = job.get("ignore_album", False)
            base_dir = job["parent"]
        if not tracks:
            self.stats["failed"] += 1
            self.log("  ! no audio in %s" % rd)
            return
        tracks.sort(key=lambda t: t["path"])
        if all(t["marker"] for t in tracks) and all(t["album"] for t in tracks):
            # tidied before: our own tags are complete, so the (user-formatted) names are not parsed again
            for t in tracks:
                t["fn"] = dict(t["fn"], artist="", title="")
            _, info = core.plan_release(tracks, None, flags, False)
        else:
            _, info = core.plan_release(tracks, folder_name, flags, ignore_album)
        flags = [x for x in flags if not x.startswith(("no album tag", "no year", "no label+catno", "label/catno not both"))]

        # ---- release values
        label, catno = info.get("label") or "", info.get("catno") or ""
        if not (label or catno) and info.get("bracket"):
            label, catno = split_bracket(core.case_clean(info["bracket"]))
        genre = core.mode(t.get("genre_tag") for t in tracks)
        artist = core.case_clean(info["artist"]) if not info["va"] else "VA"
        cur = dict(artist=artist, release=core.case_clean(info["title"]), label=core.case_clean(label),
                   catno=core.case_clean(catno), year=str(int(info["year"])) if info.get("year") else "",
                   genre=core.case_clean(genre))

        # ---- metadata
        online: Optional[ReleaseInfo] = None
        changes: Dict[str, str] = {}
        if self.meta:
            q = Query(artist="" if info["va"] else cur["artist"], title=cur["release"], label=cur["label"],
                      catno=cur["catno"], year=int(cur["year"] or 0), tracks=len(tracks), va=bool(info["va"]))
            online, notes = self.meta.lookup(q)
            flags += notes
            if self.meta.opts.acoustid_enabled and (online is None or missing_details(
                    cur["artist"] if not info["va"] else "VA", cur["release"],
                    [t["title"] or t["fn"].get("title", "") for t in tracks])):
                # fallback: identify the audio itself (also works when Discogs is the chosen source,
                # because AcoustID answers with MusicBrainz release IDs)
                fp_info, fp_notes = self.meta.acoustid_fallback([t["path"] for t in tracks])
                if fp_info:
                    online = fp_info
                    # the fingerprint found it, so "no match found online" is no longer true
                    flags = [x for x in flags if x != "metadata: no match found online"]
                flags += fp_notes
            if online:
                self.stats["matched"] += 1
                changes = self.meta.merge(cur, online)
                if info["va"]:
                    changes.pop("artist", None)
                cur.update(changes)
        vals = release_values(cur["artist"], cur["release"], cur["label"], cur["catno"], cur["year"], cur["genre"], info["va"])
        if f.lowercase and vals["artist"] == "VA":
            vals["artist"] = "va"
        segs = render_hierarchy(f.hierarchy, vals, f.lowercase)
        rname = render(f.release_format, vals, f.lowercase) or ("unknown release" if f.lowercase else "Unknown release")
        want_dir = os.path.join(root, *segs, rname)
        multi = any((t["disc"] or 0) > 1 or (t["disctotal"] or 0) > 1 or (t["fn"]["disc"] or 0) > 1 for t in tracks)

        # ---- track names
        planned: List[Tuple[str, str, str, Optional[dict]]] = []   # (kind, src, rel target, tag info)
        def subdirs(p):
            if not rd:
                return []
            rel = os.path.relpath(os.path.dirname(p), rd)
            if rel == ".":
                return []
            return [(safe_text(x).lower() if f.lowercase else safe_text(x)) or "_" for x in rel.split(os.sep)]
        for i, t in enumerate(tracks, 1):
            prefix, tartist, ttitle, new_artist = core.track_fields(t, i, multi, flags, info, folder_name)
            m = re.match(r"^(?:(\d+)-)?(\d+)$", prefix)
            if m:
                disc, num = m.group(1) or "", m.group(2)
            else:
                disc, num = "", prefix if f.lowercase else prefix.upper()
            tv = dict(vals, artist=tartist or vals["artist"], title=ttitle, track=num, disc=disc)
            name = render(f.track_format, tv, f.lowercase) or os.path.splitext(os.path.basename(t["path"]))[0]
            planned.append(("track", t["path"], os.path.join(*(subdirs(t["path"]) + [name + t["ext"]])),
                            dict(new_artist=new_artist, title=ttitle, num=t["fn"]["num"], marker=t["marker"])))
        # ---- extras: images and the info file follow the chosen artwork naming
        naming = o.artwork_naming if o.artwork_naming in ARTWORK_NAMINGS else "release"
        removed: List[str] = []
        if o.keep_only_essential:
            removed = [p for p in extras if not is_essential(p)]
            extras = [p for p in extras if is_essential(p)]
        imgs = [p for p in extras if os.path.splitext(p)[1].lower() in IMAGE_EXT]
        cover = core.pick_cover(imgs, folder_name)
        has_cover = cover is not None
        roles = {p: (("front", "") if p == cover else image_role(os.path.splitext(os.path.basename(p))[0], folder_name))
                 for p in imgs}
        generic = sorted((p for p in imgs if roles[p] == ("other", "")), key=lambda p: (os.path.basename(p).casefold(), p))
        numbers = {p: i for i, p in enumerate(generic, 2)}
        next_art = len(generic) + 2
        for p in extras:
            base = os.path.basename(p)
            ext = os.path.splitext(p)[1].lower().replace(".jpeg", ".jpg")
            if p in roles:
                role, suf = roles[p]
                fname = artwork_name(naming, rname, role, ext, numbers.get(p, 0), suf)
            elif ext == INFO_EXT and _is_our_info(p):
                fname = artwork_name(naming, rname, "info")
            else:
                suf = core.extra_suffix(os.path.splitext(base)[0], folder_name)
                fname = rname + (" " + suf if suf else "") + ext
            planned.append(("extra", p, os.path.join(*(subdirs(p) + [fname])), None))
        if o.mode != "copy" and not (o.clean_junk or o.keep_only_essential):
            for p in junk:
                planned.append(("junk", p, os.path.join(*(subdirs(p) + [os.path.basename(p)])), None))

        # ---- pick the release folder (clash-safe)
        sources = [p for k, p, rel, ti in planned]
        dest_dir = self._release_dir(want_dir, rd, planned, sources)
        copy_skip = o.mode == "copy" and os.path.isdir(dest_dir)

        # ---- resolve file targets
        taken: set = set()
        src_inos = {core.ino(p) for p in sources}
        moves = []   # (kind, src, dst, tinfo, note)
        for kind, p, rel, ti in sorted(planned, key=lambda x: 0 if os.path.join(dest_dir, x[2]) == x[1] else 1):
            dst = os.path.join(dest_dir, rel)
            note = None
            if o.mode == "copy":
                if os.path.lexists(dst) or dst in taken:
                    if os.path.lexists(dst):
                        note = "already there, skipped"
                    else:
                        dst = core.resolve(dst, taken, set())
                else:
                    taken.add(dst)
            else:
                dst = core.resolve(dst, taken, src_inos)
            moves.append((kind, p, dst, ti, note))

        # ---- downloads and the info file
        downloads: List[Tuple[str, str, str]] = []   # (url, dst, what)
        info_dst, info_body = None, None
        art_note = None
        if online and self.meta:
            mo = o.metadata
            if mo.fetch_cover or mo.extra_images:
                front_stem = os.path.splitext(artwork_name(naming, rname, "front", ".jpg"))[0]
                cover_exists = has_cover or any(os.path.exists(os.path.join(dest_dir, b + e))
                                                for b in (front_stem, "cover") for e in (".jpg", ".jpeg", ".png"))
                has_art = cover_exists or bool(imgs)
                # never pile online scans on top of artwork the release already has
                want_front = mo.fetch_cover and not cover_exists
                want_extra = mo.extra_images and not has_art
                if mo.extra_images and has_art:
                    art_note = "artwork already in the folder: no extra images downloaded"
                want_imgs = self.meta.images(online) if (want_front or want_extra) else []
                n = next_art
                front_done = back_done = False
                for url, kind in want_imgs:
                    ext = os.path.splitext(url.split("?")[0])[1].lower().replace(".jpeg", ".jpg")
                    ext = ext if ext in (".jpg", ".png", ".gif") else ".jpg"
                    if kind == "front" and not front_done:
                        front_done = True   # the front image is the cover, never an extra
                        if want_front:
                            downloads.append((url, os.path.join(dest_dir, artwork_name(naming, rname, "front", ext)), "cover"))
                    elif want_extra and n - next_art < mo.max_images:
                        if kind == "back" and not back_done:
                            back_done = True
                            p = os.path.join(dest_dir, artwork_name(naming, rname, "back", ext))
                        else:
                            p = os.path.join(dest_dir, artwork_name(naming, rname, "extra", ext, n))
                            n += 1
                        if not os.path.exists(p):
                            downloads.append((url, p, "artwork"))
            if mo.write_info:
                body = info_text(online)
                info_name = artwork_name(naming, rname, "info")
                p = os.path.join(dest_dir, info_name)
                planned_info = any(os.path.normcase(m[2]) == os.path.normcase(p) for m in moves)
                if os.path.exists(p) and not _is_our_info(p):
                    flags.append("%s already exists and is not from tidy-ep: left alone" % info_name)
                elif planned_info and not any(_is_our_info(m[1]) and m[2] == p for m in moves):
                    flags.append("%s name already used: not written" % info_name)
                else:
                    old = None
                    src_info = next((m[1] for m in moves if m[2] == p), p)
                    if os.path.exists(src_info):
                        try:
                            with open(src_info, encoding="utf-8") as fh:
                                old = fh.read()
                        except OSError:
                            pass
                    if old != body:
                        info_dst, info_body = p, body

        # ---- decide whether anything changes
        file_moves = [m for m in moves if m[4] is None and (o.mode == "copy" or m[1] != m[2])]
        need_tags = []
        if o.write_tags:
            for kind, p, dst, ti, note in moves:
                if kind == "track" and note is None and (o.mode == "copy" or not ti["marker"] or changes or p != dst):
                    need_tags.append((dst, ti))
        junk_todo = junk if ((o.clean_junk or o.keep_only_essential) and o.mode != "copy") else []
        removed_todo = removed if o.mode != "copy" else []   # copy mode: simply not copied
        changed = bool(file_moves or downloads or info_dst or junk_todo or removed_todo or need_tags)
        rel_dest = os.path.relpath(dest_dir, root)
        self.previews.append(dict(source=rd or "loose", dest=dest_dir, files=[(m[1], m[2]) for m in moves],
                                  downloads=[d[1] for d in downloads], info=info_dst, changes=changes,
                                  removed=list(removed)))
        if not changed:
            self.stats["unchanged"] += 1
            return
        self.stats["changed"] += 1
        self.stats["tracks"] += sum(1 for m in file_moves if m[0] == "track")
        self.stats["extras"] += sum(1 for m in file_moves if m[0] == "extra")
        self.stats["downloads"] += len(downloads)
        self.stats["removed"] += len(removed)
        srclabel = os.path.relpath(rd, src_root) if rd else "loose: " + ", ".join(os.path.basename(t["path"]) for t in tracks)
        self.log("")
        self.log("[%d/%d] %s" % (idx, total, srclabel))
        self.log("  -> %s/%s" % (rel_dest, "   (already copied, only missing files)" if copy_skip else ""))
        for kind, p, dst, ti, note in moves:
            if kind == "junk":
                continue
            sp = os.path.relpath(p, rd) if rd else os.path.basename(p)
            if note:
                continue
            if p == dst and o.mode != "copy":
                continue
            self.log("     %-45s -> %s" % (sp[:45], os.path.relpath(dst, dest_dir)))
        for url, dst, what in downloads:
            self.log("     + %-43s (%s from %s)" % (os.path.basename(dst), what, "Discogs" if online.source == "discogs" else "Cover Art Archive"))
        if info_dst:
            self.log("     + %s%s" % (os.path.basename(info_dst), "" if not os.path.exists(info_dst) else " (updated)"))
        if art_note:
            self.log("     " + art_note)
        for j in junk_todo:
            self.log("     %-45s -> (moved to the undo stash)" % os.path.basename(j))
        for j in removed:
            sp = os.path.relpath(j, rd) if rd else os.path.basename(j)
            self.log("     %-45s -> %s" % (sp[:45], "(removed: not copied, original untouched)" if o.mode == "copy"
                                           else "(removed: moved to the undo stash)"))
        if online:
            src_name = "Discogs" if online.source == "discogs" else "MusicBrainz"
            if online.via == "acoustid":
                src_name = "AcoustID fingerprint -> " + (src_name if online.source != "acoustid" else "recording")
            self.log("     metadata: %s match %.0f%% (%s)%s" % (src_name, online.score * 100, online.url,
                     ("; filled: " + ", ".join("%s=%s" % kv for kv in changes.items())) if changes else ""))
        if need_tags and not file_moves and not downloads and not info_dst:
            self.log("     names already right; tags updated")
        for x in flags:
            self.log("     note: " + x)
        if flags:
            self.stats["flagged"] += 1
        if o.dry_run:
            return

        # ---- apply
        for j in junk_todo + removed_todo:
            self._stash_junk(j)   # never deleted: 'Undo last run' puts them back
        self._ensure_dir(dest_dir)
        if o.mode == "copy":
            for kind, p, dst, ti, note in file_moves:
                self._ensure_dir(os.path.dirname(dst))
                shutil.copy2(p, dst)
                self.ops.append(dict(op="copy", path=dst, src=p))
        else:
            self._rename_many([(p, dst) for kind, p, dst, ti, note in file_moves])
        tag_info = dict(info, label=cur["label"], catno=cur["catno"], title=cur["release"],
                        year=int(cur["year"]) if str(cur["year"]).isdigit() else info.get("year"))
        if changes.get("release") and not info.get("album_tag"):
            tag_info["use_folder"] = True
        if changes.get("artist") and not info.get("va"):
            tag_info["artist"] = cur["artist"]
            tag_info["aart"] = ""
        tag_genre = cur["genre"]
        for dst, ti in need_tags:
            core.write_tags(dst, tag_info, ti, tag_genre, flags, keep_genre_case=not f.lowercase)
            self.ops.append(dict(op="tagged", path=dst))
        self.stats["tagged"] += len(need_tags)
        for url, dst, what in downloads:
            data = self.meta.download(url)
            if data and len(data) > 100:
                self._write_new(dst, data)
            else:
                self.log("     ! could not download %s" % os.path.basename(dst))
        if info_dst:
            self._write_new(info_dst, info_body.encode("utf-8"))
        if rd and o.mode != "copy" and dest_dir != rd and _same(dest_dir, rd):
            # same folder, only the case or Unicode form of its name differs (APFS): rename it safely
            core.move_safely(rd, dest_dir, ".tidyep-tmp-dir-%d" % os.getpid())
            self.ops.append(dict(op="rename", old=rd, new=dest_dir))
        elif rd and o.mode != "copy":
            self._remove_empty(rd, src_root)
        if o.mode != "copy":
            self._touched.add(os.path.dirname(rd) if rd else base_dir)
        for x in flags:
            if x.startswith("could not write"):
                self.log("     ! " + x)

    def _release_dir(self, want: str, rd: Optional[str], planned, sources) -> str:
        """Pick the folder for this release; a different release already there gets ' (2)'."""
        cand, n = want, 1
        names = [os.path.basename(x[2]) for x in planned if x[0] == "track"]
        while True:
            ok = cand not in self.taken_dirs
            if ok and os.path.lexists(cand):
                if rd and _same(cand, rd):
                    ok = True
                elif self.o.mode == "copy":
                    # a copy made by an earlier run: same track names inside
                    ok = all(os.path.exists(os.path.join(cand, *x[2].split(os.sep))) for x in planned if x[0] == "track") or \
                         self._owned_by(cand, sources)
                else:
                    ok = self._owned_by(cand, sources)
            if ok:
                break
            n += 1
            cand = "%s (%d)" % (want, n)
        self.taken_dirs.add(cand)
        return cand

    def _owned_by(self, d: str, sources) -> bool:
        """True when every file in folder d is one of this release's own files (e.g. loose tracks re-run)."""
        if not os.path.isdir(d):
            return False
        srcset = {os.path.realpath(s) for s in sources}
        for r, dirs, files in os.walk(d):
            for fn in files:
                if _is_junk(fn):
                    continue
                if os.path.realpath(os.path.join(r, fn)) not in srcset:
                    return False
        return True

    # ------------------------------------------------------------- file operations (all logged for undo)
    def _ensure_dir(self, d: str):
        if self.o.dry_run:
            return
        if os.path.isdir(d):
            # On case-insensitive volumes (macOS APFS) "jazz" counts as existing when "Jazz" is there:
            # rename such folders to exactly the requested spelling.
            self._match_dir_spelling(d)
            return
        self._ensure_dir(os.path.dirname(d))
        os.mkdir(d)
        self.ops.append(dict(op="mkdir", path=d))

    def _match_dir_spelling(self, d: str):
        """Rename folders inside the music folder whose on-disk name differs from *d* only by case
        or Unicode form, so e.g. Jazz -> jazz really happens on case-insensitive APFS. Two-step
        renames (via a temp name) keep this safe there; every rename is logged for undo."""
        root = os.path.abspath(self.o.dest_root)
        d = os.path.abspath(d)
        if not d.startswith(root.rstrip(os.sep) + os.sep):
            return   # never touch the music folder itself or anything outside it
        rel = os.path.relpath(d, root)
        parent = root
        for name in rel.split(os.sep):
            if name in ("", "."):
                continue
            want = os.path.join(parent, name)
            if not os.path.isdir(want):
                return
            try:
                names = os.listdir(parent)
            except OSError:
                return
            if name not in names:
                for n in names:
                    p = os.path.join(parent, n)
                    if os.path.isdir(p) and core.same_entry(p, want):
                        old = p
                        core.move_safely(old, want, ".tidyep-tmp-case-%d" % os.getpid())
                        self.ops.append(dict(op="rename", old=old, new=want))
                        break
            parent = want

    def _move(self, a: str, b: str):
        try:
            os.rename(a, b)
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            shutil.move(a, b)   # another disk: copy, then remove the original

    def _rename_many(self, pairs):
        """Two-phase rename through temporary names, so swaps and case-only changes are safe on APFS."""
        pairs = [(a, b) for a, b in pairs if a != b]
        tmps = []
        try:
            for i, (a, b) in enumerate(pairs):
                tmp = os.path.join(os.path.dirname(a), ".tidyep-tmp-%d-%d" % (os.getpid(), i))
                os.rename(a, tmp)
                tmps.append(tmp)
        except Exception:
            for (a, b), tmp in zip(pairs, tmps):
                if os.path.lexists(tmp):
                    os.rename(tmp, a)
            raise
        for (a, b), tmp in zip(pairs, tmps):
            self._ensure_dir(os.path.dirname(b))
            self._move(tmp, b)
            self.ops.append(dict(op="rename", old=a, new=b))

    def _write_new(self, path: str, data: bytes):
        existed = os.path.exists(path)
        if existed:
            bak = self._stash_path(os.path.basename(path))
            shutil.move(path, bak)
            self.ops.append(dict(op="rename", old=path, new=bak))
        tmp = path + ".tidyep-part"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        self.ops.append(dict(op="create", path=path))

    def _stash_path(self, name: str) -> str:
        if not self._stash:
            self._stash = os.path.join(self.undo_dir, datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".removed")
        os.makedirs(self._stash, exist_ok=True)
        n = len(os.listdir(self._stash)) + 1
        return os.path.join(self._stash, "%05d_%s" % (n, name))

    def _stash_junk(self, p: str):
        dst = self._stash_path(os.path.basename(p))
        shutil.move(p, dst)
        self.ops.append(dict(op="rename", old=p, new=dst))

    def _remove_empty(self, d: str, stop: str):
        """Remove folders left empty by a move (never the music folder itself); junk files go to the stash."""
        stop = os.path.abspath(stop)
        root = self.o.dest_root
        # first the sub folders of the release (cd1, scans ...), deepest first
        for r, dirs, files in sorted(os.walk(d), key=lambda x: -x[0].count(os.sep)):
            if os.path.abspath(r) == os.path.abspath(d) or any(t == r or t.startswith(r + os.sep) for t in self.taken_dirs):
                continue
            if os.path.isdir(r) and not os.listdir(r) or all(_is_junk(n) and os.path.isfile(os.path.join(r, n)) for n in os.listdir(r)):
                for n in os.listdir(r):
                    self._stash_junk(os.path.join(r, n))
                os.rmdir(r)
                self.ops.append(dict(op="rmdir", path=r))
        while d and os.path.abspath(d) != stop and os.path.abspath(d).startswith(stop + os.sep) and os.path.isdir(d):
            if os.path.abspath(d) in (root,) or any(t == d or t.startswith(d + os.sep) for t in self.taken_dirs):
                break
            names = os.listdir(d)
            if any(not _is_junk(n) for n in names):
                break
            for n in names:
                p = os.path.join(d, n)
                if os.path.isdir(p):
                    return
            for n in names:
                self._stash_junk(os.path.join(d, n))
            os.rmdir(d)
            self.ops.append(dict(op="rmdir", path=d))
            d = os.path.dirname(d)

    def _write_undo(self) -> str:
        os.makedirs(self.undo_dir, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        p, n = os.path.join(self.undo_dir, stamp + ".json"), 1
        while os.path.exists(p) or os.path.exists(p + ".undone"):
            n += 1
            p = os.path.join(self.undo_dir, "%s_%02d.json" % (stamp, n))
        with open(p, "w") as fh:
            json.dump(dict(created=datetime.datetime.now().isoformat(timespec="seconds"), tool="tidy-ep",
                           mode=self.o.mode, note="file moves, copies, downloads and folders; tag changes cannot be undone",
                           ops=self.ops), fh, indent=1, ensure_ascii=False)
        return p

    def _append_runlog(self):
        try:
            os.makedirs(self.conf_dir, exist_ok=True)
            with open(os.path.join(self.conf_dir, "tidy-ep.log"), "a", encoding="utf-8") as fh:
                fh.write("\n".join(self._lines) + "\n\n")
        except OSError:
            pass


def _is_our_info(p: str) -> bool:
    try:
        with open(p, encoding="utf-8", errors="ignore") as fh:
            return INFO_MARKER in fh.read(200000)
    except OSError:
        return False


# ------------------------------------------------------------------ undo
def undo_logs(conf_dir: Optional[str] = None) -> List[str]:
    d = os.path.join(conf_dir or config_dir(), "undo")
    if not os.path.isdir(d):
        return []
    return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".json")]


def undo(spec: str = "last", dry: bool = False, log: Callable[[str], None] = print,
         conf_dir: Optional[str] = None) -> int:
    """Reverse a run from its undo log. Returns 0 when everything was reversed."""
    if spec == "last":
        logs = undo_logs(conf_dir)
        if not logs:
            log("nothing to undo (no undo logs in %s)" % os.path.join(conf_dir or config_dir(), "undo"))
            return 1
        spec = logs[-1]
    spec = os.path.expanduser(spec)
    with open(spec) as fh:
        data = json.load(fh)
    log("tidy-ep UNDO %s(%s)" % ("DRY RUN " if dry else "", spec))
    ops = data.get("ops", [])
    copied = {op["path"] for op in ops if op.get("op") in ("copy", "create")}
    bad = n = 0
    for op in reversed(ops):
        kind = op.get("op")
        if kind == "rename":
            old, new = op["old"], op["new"]
            if not os.path.lexists(new):
                log("  ! missing, skipped: %s" % new); bad += 1; continue
            if os.path.lexists(old) and not _same(old, new):
                log("  ! something else is already at %s, skipped" % old); bad += 1; continue
            log("  %s -> %s" % (new, old))
            if not dry:
                os.makedirs(os.path.dirname(old), exist_ok=True)
                if _same(old, new) or os.path.dirname(old) == os.path.dirname(new):
                    core.move_safely(new, old, ".tidyep-undo-%d" % os.getpid())
                else:
                    shutil.move(new, old)
            n += 1
        elif kind in ("copy", "create"):
            p = op["path"]
            if os.path.lexists(p):
                log("  remove %s" % p)
                if not dry:
                    os.remove(p)
                n += 1
        elif kind == "tagged":
            if op["path"] in copied or dry:
                continue
            try:   # forget the "done" marker so a later run treats the file as not yet tidied
                mf = core.MediaFile(op["path"]); mf.eptidy = None; mf.save()
            except Exception:
                pass
        elif kind == "rmdir":
            d = op["path"]
            if not os.path.isdir(d):
                log("  mkdir %s" % d)
                if not dry:
                    os.makedirs(d)
        elif kind == "mkdir":
            d = op["path"]
            if dry:
                log("  rmdir %s (if empty)" % d)
            elif os.path.isdir(d) and not [x for x in os.listdir(d) if not _is_junk(x)]:
                for x in os.listdir(d):
                    os.remove(os.path.join(d, x))
                os.rmdir(d)
                log("  rmdir %s" % d)
            elif os.path.isdir(d):
                log("  ! folder not empty, left: %s" % d); bad += 1
    log("undone: %d changes, %d problems. Tag changes are NOT reverted." % (n, bad) if not dry
        else "would reverse %d changes. Tags are NOT reverted." % n)
    if not dry and not bad:
        os.rename(spec, spec + ".undone")
    return 1 if bad else 0
