"""GUI state and logic, kept apart from the Tk widgets so it can be tested without a screen."""
from __future__ import annotations

import os
import queue
import threading
import time
from typing import Callable, List, Optional, Tuple

from . import config as cfg
from .formats import (FIELDS, HIERARCHY_FIELDS, RELEASE_FIELDS, TRACK_FIELDS, PRESETS, Token, tokenize, join_tokens,
                      validate, render, render_hierarchy, release_values, parse_hierarchy, hierarchy_text,
                      template_fields)

SEPARATORS = [(" - ", "dash  ( - )"), (" ", "space"), (" _ ", "underscore ( _ )"), (". ", "dot ( . )"), (", ", "comma ( , )")]
GROUPS = [("[<label> <catno>]", "[label catno]"), ("(<year>)", "(year)"), ("[<catno>]", "[catno]"), ("(<label>)", "(label)")]

HELP_TEXT = """How tidy-ep works

1. Folders - choose your music folder. tidy-ep can organise it in place, or copy / move
   everything into a new target folder (copy leaves your originals untouched).
2. Layout - pick a preset or build your own with the field chips: click a chip to select it,
   use the arrows to move it, Swap to exchange two selected chips, x to remove it and + to add
   fields, separators or [bracket] groups. The preview on the right updates as you go.
   Artwork and the info file are named after the release folder ('<release> front.jpg',
   '<release> back.jpg', '<release> info.txt'), or with short player names (cover.jpg, back.jpg,
   artwork-02.jpg, info.txt). "Remove extra non-audio files" drops .pdf, .nfo, .cue ... files: they
   go to the undo stash (or are simply not copied), never deleted.
3. Metadata (optional) - switch on online lookups to fill missing label, catalogue number, year
   or genre from Discogs or MusicBrainz, download cover art when a release has none and write an
   info file.
4. Press "Preview (Dry Run)". Nothing is changed; the log shows every planned move.
   When it looks right, press "Organise now".

Every real run writes an undo log: "Undo last run" puts the files back where they were.
(Changes to tags are not undone.)

Large collections take time: reading thousands of files can take minutes, and online lookups are
limited to about one per second, so tens of thousands of releases can take hours. You can cancel
at any time - tidy-ep always finishes the release it is working on first, so nothing is left
half-done - and simply run it again later: releases that are already in place are skipped.
"""

LARGE_NOTE = ("Large collections can take a long time (hours for tens of thousands of tracks, longer with online "
              "metadata). Start with a Dry Run; you can cancel any time and undo afterwards.")

# extra files of the first sample release: (before name, role) - role as in engine.artwork_name, or 'drop'
SAMPLE_EXTRAS = [("front.jpg", "front"), ("back.jpg", "back"), ("release.nfo", "drop")]

# sample releases for the live preview: (before path, release values, tracks [(before, disc, track, artist, title)])
SAMPLES = [
    ("The Velvet Owls - Midnight Harbour (Moonfield 12) VINYL 2019",
     dict(artist="The Velvet Owls", release="Midnight Harbour", label="Moonfield", catno="MF012", year="2019", genre="Jazz"),
     [("A1 the velvet owls - lantern (feat june ray).flac", "", "A1", "The Velvet Owls feat. June Ray", "Lantern", ".flac"),
      ("B1 the velvet owls - midnight harbour.flac", "", "B1", "The Velvet Owls", "Midnight Harbour", ".flac")]),
    ("VA_-_Winter_Sessions_9-WEB-2008",
     dict(artist="VA", release="Winter Sessions 9", label="Northgate", catno="NG100", year="2008", genre="Electronic", va=True),
     [("CD1/01-artist_one-opening.mp3", "1", "01", "Artist One", "Opening", ".mp3"),
      ("CD2/01-artist_two-finale.mp3", "2", "01", "Artist Two", "Finale", ".mp3")]),
    ("june harrow - dreamer.mp3  (a loose track)",
     dict(artist="June Harrow", release="Dreamer", label="", catno="", year="", genre="Folk"),
     [("june harrow - dreamer.mp3", "", "01", "June Harrow", "Dreamer", ".mp3")]),
]


class ChipRow:
    """One editable format, shown as chips. kind: 'hierarchy', 'release' or 'track'."""

    def __init__(self, kind: str, template: str = "", on_change: Optional[Callable[[], None]] = None):
        self.kind = kind
        self.tokens: List[Token] = []
        self.selected: List[int] = []
        self.on_change = on_change
        self.set_template(template, notify=False)

    # ---- fields allowed in this row
    @property
    def allowed(self):
        return {"hierarchy": HIERARCHY_FIELDS, "release": RELEASE_FIELDS, "track": TRACK_FIELDS}[self.kind]

    def template(self) -> str:
        if self.kind == "hierarchy":
            return hierarchy_text([t.template() for t in self.tokens])
        return join_tokens(self.tokens)

    def set_template(self, text: str, notify: bool = True):
        if self.kind == "hierarchy":
            self.tokens = [tokenize(seg)[0] if len(tokenize(seg)) == 1 else Token("text", seg) for seg in parse_hierarchy(text)]
        else:
            self.tokens = tokenize(text or "")
        self.selected = []
        if notify:
            self._changed()

    def labels(self) -> List[str]:
        if self.kind == "hierarchy":
            return [t.value if t.kind == "field" else t.template() for t in self.tokens]
        return [t.label() for t in self.tokens]

    def problem(self) -> Optional[str]:
        if self.kind == "hierarchy":
            for i, t in enumerate(self.tokens, 1):
                e = validate(t.template(), self.allowed, "folder level %d" % i)
                if e:
                    return e
            return None
        return validate(self.template(), self.allowed, {"release": "release folder name", "track": "track file name"}[self.kind])

    def _changed(self):
        if self.on_change:
            self.on_change()

    # ---- selection
    def select(self, i: int, add: bool = False):
        """Click selects one chip; add=True (shift-click) keeps up to two selected, for Swap."""
        if not 0 <= i < len(self.tokens):
            return
        if add:
            if i in self.selected:
                self.selected.remove(i)
            else:
                self.selected = (self.selected + [i])[-2:]
        else:
            self.selected = [] if self.selected == [i] else [i]

    # ---- edits
    def move(self, delta: int) -> bool:
        if len(self.selected) != 1:
            return False
        i = self.selected[0]
        j = i + delta
        if self.tokens[i].kind != "text":
            # fields and groups hop over separators, which stay where they are
            while 0 <= j < len(self.tokens) and self.tokens[j].kind == "text":
                j += delta
        if not 0 <= j < len(self.tokens):
            return False
        self.tokens[i], self.tokens[j] = self.tokens[j], self.tokens[i]
        self.selected = [j]
        self._changed()
        return True

    def swap(self, i: Optional[int] = None, j: Optional[int] = None) -> bool:
        if i is None or j is None:
            if len(self.selected) != 2:
                return False
            i, j = self.selected
        if not (0 <= i < len(self.tokens) and 0 <= j < len(self.tokens)) or i == j:
            return False
        self.tokens[i], self.tokens[j] = self.tokens[j], self.tokens[i]
        self.selected = [j, i] if self.selected else []
        self._changed()
        return True

    def remove(self) -> bool:
        if not self.selected:
            return False
        for i in sorted(self.selected, reverse=True):
            del self.tokens[i]
            if self.kind != "hierarchy":
                self._tidy_separators()
        self.selected = []
        self._changed()
        return True

    def _tidy_separators(self):
        """No separator at the start or end, and never two in a row."""
        res: List[Token] = []
        for t in self.tokens:
            if t.kind == "text" and (not res or res[-1].kind == "text"):
                if res and res[-1].kind == "text":
                    continue
                if not res:
                    continue
            res.append(t)
        while res and res[-1].kind == "text":
            res.pop()
        self.tokens = res

    def _insert_at(self) -> int:
        return self.selected[-1] + 1 if self.selected else len(self.tokens)

    def add_field(self, name: str, sep: str = " - ") -> bool:
        if name not in self.allowed:
            return False
        at = self._insert_at()
        new = [Token("field", name)]
        if self.kind != "hierarchy" and self.tokens:
            if at >= len(self.tokens):
                new = [Token("text", sep)] + new if self.tokens[-1].kind != "text" else new
            elif at == 0:
                new = new + [Token("text", sep)]
            else:
                if self.tokens[at - 1].kind != "text":
                    new = [Token("text", sep)] + new
                if self.tokens[at].kind != "text":
                    new = new + [Token("text", sep)]
        self.tokens[at:at] = new
        self.selected = [at + (1 if new[0].kind == "text" else 0)]
        self._changed()
        return True

    def add_separator(self, sep: str) -> bool:
        if self.kind == "hierarchy":
            return False
        at = self._insert_at()
        self.tokens[at:at] = [Token("text", sep)]
        self.selected = [at]
        self._changed()
        return True

    def add_group(self, template: str) -> bool:
        if self.kind == "hierarchy":
            return False
        t = tokenize(template)
        if len(t) != 1 or t[0].kind != "group":
            return False
        at = self._insert_at()
        new = [t[0]]
        if self.tokens and at > 0 and self.tokens[at - 1].kind != "text":
            new = [Token("text", " ")] + new
        if at < len(self.tokens) and self.tokens[at].kind != "text":
            new = new + [Token("text", " ")]
        self.tokens[at:at] = new
        self.selected = [at + (1 if new[0].kind == "text" else 0)]
        self._changed()
        return True


FLAT_EXAMPLE = "(directly inside your music folder)"


def layout_examples(hierarchy: str, release_format: str, track_format: str, lowercase: bool = False) -> dict:
    """Live 'Example: ...' line for each of the three Layout formats.

    Uses the first preview sample release (The Velvet Owls - Midnight Harbour) and the real rendering
    engine, so the examples match the Preview pane and follow the 'all lowercase' toggle.
    Returns {kind: (text, is_error)} for kind in 'hierarchy', 'release', 'track'. When a format is
    invalid the text is a short problem description and is_error is True. Never raises.
    """
    _, vals, tracks = SAMPLES[0]
    v = release_values(vals["artist"], vals["release"], vals["label"], vals["catno"], vals["year"], vals["genre"],
                       vals.get("va", False))
    out = {}

    # folders
    try:
        segs = parse_hierarchy(hierarchy)
        prob = None
        for i, seg in enumerate(segs, 1):
            prob = validate(seg, HIERARCHY_FIELDS, "folder level %d" % i)
            if prob:
                break
        if prob:
            out["hierarchy"] = (prob, True)
        elif not segs:
            out["hierarchy"] = ("Example: " + FLAT_EXAMPLE, False)
        else:
            out["hierarchy"] = ("Example: " + "/".join(render_hierarchy(segs, v, lowercase)) + "/", False)
    except Exception as e:  # never crash the window over a half-typed format
        out["hierarchy"] = ("folders: cannot show an example (%s)" % e, True)

    # release folder
    try:
        prob = validate(release_format or "", RELEASE_FIELDS, "release folder name")
        if prob:
            out["release"] = (prob, True)
        else:
            out["release"] = ("Example: " + (render(release_format, v, lowercase) or "unknown release"), False)
    except Exception as e:
        out["release"] = ("release folder name: cannot show an example (%s)" % e, True)

    # track file
    try:
        tpl = track_format or ""
        prob = validate(tpl, TRACK_FIELDS, "track file name")
        if not prob:
            fs = template_fields(tpl)
            if "track" not in fs and "title" not in fs:
                prob = "track file name: include <track> or <title>, or every track would get the same name"
        if prob:
            out["track"] = (prob, True)
        else:
            _, disc, trk, art, title, ext = tracks[0]
            tv = dict(v, disc=disc, track=trk.lower() if lowercase else trk, artist=art, title=title)
            out["track"] = ("Example: " + render(tpl, tv, lowercase) + ext, False)
    except Exception as e:
        out["track"] = ("track file name: cannot show an example (%s)" % e, True)
    return out


def tree_lines(entries: List[Tuple[List[str], List[str]]], root_label: str = "<music>") -> List[str]:
    """Draw folders/files as a tree. entries: (folder path parts, files)."""
    tree: dict = {}
    for parts, files in entries:
        node = tree
        for p in parts:
            node = node.setdefault(p + "/", {})
        for f in files:
            node.setdefault(f, None)
    lines = [root_label]
    def walk(node, prefix):
        keys = list(node.keys())
        for i, k in enumerate(keys):
            last = i == len(keys) - 1
            lines.append(prefix + ("└── " if last else "├── ") + k)
            if node[k]:
                walk(node[k], prefix + ("    " if last else "│   "))
    walk(tree, "")
    return lines


class AppController:
    """Everything the window does, without the window."""

    def __init__(self, settings: Optional[cfg.Settings] = None, conf_path: str = "", conf_dir: Optional[str] = None):
        self.conf_path = conf_path
        self.conf_dir = conf_dir
        self.s = settings or cfg.load(conf_path)
        self.listeners: List[Callable[[], None]] = []
        self.rows = {
            "hierarchy": ChipRow("hierarchy", self.s.hierarchy, self._row_changed),
            "release": ChipRow("release", self.s.release_format, self._row_changed),
            "track": ChipRow("track", self.s.track_format, self._row_changed),
        }
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.worker: Optional[threading.Thread] = None
        self.cancel_event = threading.Event()
        self.started = 0.0
        self.last_result = None

    # ---- formats
    def _row_changed(self):
        self.s.hierarchy = self.rows["hierarchy"].template()
        self.s.release_format = self.rows["release"].template()
        self.s.track_format = self.rows["track"].template()
        self.s.preset = self._matching_preset()
        for fn in self.listeners:
            fn()

    def _matching_preset(self) -> str:
        for k, p in PRESETS.items():
            if (parse_hierarchy(self.s.hierarchy) == list(p.hierarchy) and self.s.release_format == p.release_format
                    and self.s.track_format == p.track_format):
                return k
        return "custom"

    def apply_preset(self, key: str):
        self.s.apply_preset(key)
        for name, tpl in (("hierarchy", self.s.hierarchy), ("release", self.s.release_format), ("track", self.s.track_format)):
            self.rows[name].set_template(tpl, notify=False)
        self._row_changed()

    def problems(self) -> List[str]:
        res = [p for p in (r.problem() for r in self.rows.values()) if p]
        res += [p for p in self.s.formats().problems() if p not in res]
        if not self.s.source:
            res.append("Choose your music folder (step 1).")
        elif not os.path.isdir(os.path.expanduser(self.s.source)):
            res.append("The music folder does not exist: %s" % self.s.source)
        if self.s.mode != "inplace" and not self.s.target:
            res.append("Choose a target folder, or pick 'Organise in place'.")
        if self.s.metadata_enabled and self.s.provider == "discogs" and not (self.s.discogs_token or os.environ.get("DISCOGS_TOKEN")):
            res.append("Discogs only needs a Discogs token (or pick MusicBrainz).")
        return res

    def layout_examples(self) -> dict:
        """{kind: (text, is_error)} for the live example line under each Layout format box."""
        return layout_examples(self.rows["hierarchy"].template(), self.rows["release"].template(),
                               self.rows["track"].template(), self.s.lowercase)

    # ---- preview
    def preview(self) -> Tuple[str, str]:
        """(before, after) text for the live preview, from built-in sample releases."""
        f = self.s.formats()
        before = ["<music>"]
        after_entries = []
        for i, (folder, vals, tracks) in enumerate(SAMPLES):
            last = i == len(SAMPLES) - 1
            before.append(("└── " if last else "├── ") + folder)
            names = [tr[0] for tr in tracks] + ([x[0] for x in SAMPLE_EXTRAS] if i == 0 else [])
            for j, name in enumerate(names):
                if "loose" in folder:
                    break
                before.append(("    " if last else "│   ") + ("└── " if j == len(names) - 1 else "├── ") + name)
            v = release_values(vals["artist"], vals["release"], vals["label"], vals["catno"], vals["year"], vals["genre"], vals.get("va", False))
            if f.lowercase and v["artist"] == "VA":
                v["artist"] = "va"
            if f.problems():
                continue
            segs = render_hierarchy(f.hierarchy, v, f.lowercase)
            rname = render(f.release_format, v, f.lowercase) or "unknown release"
            files = []
            for _, disc, trk, art, title, ext in tracks:
                tv = dict(v, disc=disc, track=trk.lower() if f.lowercase else trk, artist=art, title=title)
                name = render(f.track_format, tv, f.lowercase) + ext
                sub = ("cd%s/" % disc if f.lowercase else "CD%s/" % disc) if disc else ""
                files.append(sub + name)
            if i == 0:
                from .engine import artwork_name
                naming = self.s.artwork_naming if self.s.artwork_naming in cfg.ARTWORK_NAMINGS else "release"
                for name, role in SAMPLE_EXTRAS:
                    ext = os.path.splitext(name)[1]
                    if role in ("front", "back"):
                        files.append(artwork_name(naming, rname, role, ext))
                    elif not self.s.keep_only_essential:
                        files.append(rname + ext)
                if self.s.metadata_enabled and self.s.write_info:
                    files.append(artwork_name(naming, rname, "info"))
            after_entries.append((segs + [rname], files))
        if f.problems():
            return "\n".join(before), "Fix the format first:\n" + "\n".join(f.problems())
        return "\n".join(before), "\n".join(tree_lines(after_entries))

    # ---- running
    @property
    def running(self) -> bool:
        return bool(self.worker and self.worker.is_alive())

    def save(self):
        try:
            cfg.save(self.s, self.conf_path)
        except OSError as e:
            self.events.put(("log", "! could not save settings: %s" % e))

    def start(self, dry_run: bool, http=None) -> bool:
        """Start a run in a background thread. Results arrive as events: log, progress, done, error."""
        if self.running:
            return False
        probs = self.problems()
        if probs:
            self.events.put(("error", "\n".join(probs)))
            return False
        self.save()
        from .cli import options_from_settings
        from .engine import Organizer
        opts = options_from_settings(self.s, dry_run)
        self.cancel_event = threading.Event()
        self.started = time.monotonic()
        def log(line=""):
            self.events.put(("log", line))
        def progress(done, total, label):
            self.events.put(("progress", done, total, label))
        def work():
            try:
                res = Organizer(opts, log=log, progress=progress, cancel=self.cancel_event, conf_dir=self.conf_dir, http=http).run()
                self.last_result = res
                self.events.put(("done", res))
            except Exception as e:   # shown to the user, never a crash
                self.events.put(("error", "%s: %s" % (e.__class__.__name__, e)))
        self.worker = threading.Thread(target=work, name="tidy-ep-run", daemon=True)
        self.worker.start()
        return True

    def cancel(self):
        self.cancel_event.set()

    def undo_last(self) -> int:
        if self.running:
            return 1
        from .engine import undo
        lines: List[str] = []
        try:
            rc = undo("last", False, log=lambda s="": (lines.append(s), self.events.put(("log", s))), conf_dir=self.conf_dir)
        except Exception as e:
            self.events.put(("error", "Undo failed: %s" % e))
            return 1
        self.events.put(("undone", rc))
        return rc

    def eta_text(self, done: int, total: int, now: Optional[float] = None) -> str:
        now = time.monotonic() if now is None else now
        if not total:
            return ""
        if done <= 0:
            return "%d releases found - starting ..." % total
        el = max(0.0, now - self.started)
        rest = el / done * (total - done)
        return "%d of %d releases (%d%%) - about %s left" % (done, total, 100 * done // total, human_time(rest))

    def drain(self, limit: int = 500) -> List[tuple]:
        out = []
        try:
            while len(out) < limit:
                out.append(self.events.get_nowait())
        except queue.Empty:
            pass
        return out


def human_time(sec: float) -> str:
    sec = int(sec)
    if sec < 60:
        return "%d s" % max(sec, 1)
    if sec < 3600:
        return "%d min" % round(sec / 60)
    return "%d h %02d min" % (sec // 3600, (sec % 3600) // 60)
