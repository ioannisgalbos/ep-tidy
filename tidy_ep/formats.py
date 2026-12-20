"""Swappable naming formats: fields, templates, presets and the renderer.

A template is plain text with fields in angle brackets, e.g.

    <artist> - <release> [<label> <catno>] <year>

({field} works too, for compatibility with ep-tidy templates.) Text between fields is a
separator. When a field is empty, its separator disappears with it, and a [...] or (...)
group whose fields are all empty is dropped, so a name never ends up with "[]" or a
dangling " - ".

The folder hierarchy is a list of segments (one folder level each), e.g. ["<label>"] or
["<genre>", "<label>"]. A segment whose fields are all empty gets a placeholder such as
"unknown label" so releases are never dumped in an unnamed folder.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Fields a user can put in a format, with a short plain-English description.
FIELDS: Dict[str, str] = {
    "artist": "Artist (\"VA\" for compilations; the track artist in track names)",
    "release": "Release title (album / EP / single)",
    "label": "Record label",
    "catno": "Catalogue number",
    "year": "Release year",
    "genre": "Genre",
    "initial": "First letter of the artist (A, B, C ...)",
    "disc": "Disc number (only on multi-disc releases)",
    "track": "Track number or vinyl side (01, 02 ... or A1, B2)",
    "title": "Track title",
}
RELEASE_FIELDS = ("artist", "release", "label", "catno", "year", "genre", "initial")
TRACK_FIELDS = RELEASE_FIELDS + ("disc", "track", "title")
HIERARCHY_FIELDS = RELEASE_FIELDS

DEFAULT_RELEASE_FORMAT = "<artist> - <release> [<label> <catno>] <year>"
DEFAULT_TRACK_FORMAT = "<disc>-<track> - <artist> - <title>"

UNKNOWN = {"genre": "unknown genre", "label": "unknown label", "year": "unknown year",
           "artist": "unknown artist", "release": "unknown release", "catno": "unknown catno",
           "initial": "#"}


@dataclass(frozen=True)
class Preset:
    key: str
    name: str
    hierarchy: tuple
    release_format: str = DEFAULT_RELEASE_FORMAT
    track_format: str = DEFAULT_TRACK_FORMAT
    description: str = ""


PRESETS: Dict[str, Preset] = {p.key: p for p in [
    Preset("label", "By label", ("<label>",), description="<music>/<label>/<artist> - <release> [<label catno>] <year>"),
    Preset("genre", "By genre", ("<genre>",), description="<music>/<genre>/<artist> - <release> [<label catno>] <year>"),
    Preset("genre-label", "By genre, then label", ("<genre>", "<label>"),
           description="<music>/<genre>/<label>/<artist> - <release> [<label catno>] <year>"),
    Preset("artist", "By artist", ("<artist>",), "<year> - <release> [<label> <catno>]",
           description="<music>/<artist>/<year> - <release> [<label catno>]"),
    Preset("year", "By year", ("<year>",), description="<music>/<year>/<artist> - <release> [<label catno>] <year>"),
    Preset("initial", "A-Z by artist", ("<initial>", "<artist>"), "<year> - <release> [<label> <catno>]",
           description="<music>/<A-Z>/<artist>/<year> - <release> [<label catno>]"),
    Preset("flat", "Flat (all releases in one folder)", (), description="<music>/<artist> - <release> [<label catno>] <year>"),
]}

FIELD_RE = re.compile(r"<([a-z_]+)>|\{([a-z_]+)\}")


# ------------------------------------------------------------------ parsing
@dataclass
class Token:
    """One chip of a format: a field, a piece of separator text, or a bracket group."""
    kind: str            # "field" | "text" | "group"
    value: str = ""      # field name, literal text, or for a group its inner template
    open: str = ""       # group brackets
    close: str = ""

    def template(self) -> str:
        if self.kind == "field":
            return "<%s>" % self.value
        if self.kind == "group":
            return self.open + self.value + self.close
        return self.value

    def label(self) -> str:
        """Short text for a chip in the GUI."""
        if self.kind == "field":
            return self.value
        if self.kind == "group":
            return self.open + " ".join(FIELD_RE.sub(lambda m: m.group(1) or m.group(2), self.value).split()) + self.close
        return "␣" if self.value.strip() == "" else self.value.strip()   # a visible space

    def fields(self) -> List[str]:
        if self.kind == "field":
            return [self.value]
        if self.kind == "group":
            return [m.group(1) or m.group(2) for m in FIELD_RE.finditer(self.value)]
        return []


def tokenize(tpl: str) -> List[Token]:
    """Split a template into top-level tokens. Brackets that do not balance are kept as text."""
    toks: List[Token] = []
    i, n = 0, len(tpl)
    buf = ""
    def flush():
        nonlocal buf
        if buf:
            toks.append(Token("text", buf))
            buf = ""
    while i < n:
        ch = tpl[i]
        if ch in "[(":
            close = "]" if ch == "[" else ")"
            j = tpl.find(close, i + 1)
            inner = tpl[i + 1:j] if j != -1 else None
            if inner is not None and "[" not in inner and "(" not in inner:
                flush()
                toks.append(Token("group", inner, ch, close))
                i = j + 1
                continue
        m = FIELD_RE.match(tpl, i)
        if m:
            flush()
            toks.append(Token("field", m.group(1) or m.group(2)))
            i = m.end()
            continue
        buf += ch
        i += 1
    flush()
    return toks


def join_tokens(toks: List[Token]) -> str:
    return "".join(t.template() for t in toks)


def template_fields(tpl: str) -> List[str]:
    return [m.group(1) or m.group(2) for m in FIELD_RE.finditer(tpl)]


def validate(tpl: str, allowed=TRACK_FIELDS, what: str = "format") -> Optional[str]:
    """Return a plain-English problem description, or None when the template is fine."""
    bad = [f for f in template_fields(tpl) if f not in allowed]
    if bad:
        return "%s: unknown field %s (you can use: %s)" % (what, ", ".join("<%s>" % b for b in bad),
                                                          ", ".join("<%s>" % a for a in allowed))
    if tpl.count("[") != tpl.count("]") or tpl.count("(") != tpl.count(")"):
        return "%s: brackets do not match in %r" % (what, tpl)
    if "/" in tpl or "\\" in tpl:
        return "%s: use the folder levels for '/' (a name cannot contain a slash)" % what
    if not template_fields(tpl):
        return "%s: add at least one field" % what
    return None


# ------------------------------------------------------------------ rendering
def safe_text(s) -> str:
    """Filesystem-safe text: NFC, no slashes or colons, no control characters, single spaces."""
    s = unicodedata.normalize("NFC", str(s or "")).replace("\xa0", " ")
    s = s.replace("/", "-").replace(":", "-").replace("\\", "-")
    s = "".join(ch for ch in s if ch >= " " and ch != "\x7f")
    return re.sub(r"\s+", " ", s).strip()


def _render_seq(toks: List[Token], vals: Dict[str, str]) -> str:
    """Render tokens; a separator only survives between two non-empty parts."""
    out = ""
    pending: List[str] = []    # literals since the last non-empty part
    lead = ""                  # literals before the first part
    seen = False
    for t in toks:
        if t.kind == "text":
            if seen:
                pending.append(t.value)
            else:
                lead += t.value
            continue
        if t.kind == "field":
            v = vals.get(t.value, "")
        else:
            inner = _group_vals(t, vals)
            v = _render_seq(tokenize(t.value), inner)
            v = t.open + v + t.close if v.strip() else ""
        if not v.strip():
            continue
        if seen:
            # several separators around empty fields: keep the one closest to this part
            out += pending[-1] if pending else ""
        else:
            out += lead
        out += v
        pending = []
        seen = True
    if seen and pending and pending[-1].strip(" -_.,;"):
        out += "".join(pending)   # trailing text such as " EP" stays; a dangling " - " does not
    return out


def _group_vals(t: Token, vals: Dict[str, str]) -> Dict[str, str]:
    """Inside [<label> <catno>] drop the label when the catalogue number already starts with it."""
    fs = t.fields()
    if "label" in fs and "catno" in fs:
        lab, cat = vals.get("label", ""), vals.get("catno", "")
        if lab and cat and _norm(cat).startswith(_norm(lab)):
            vals = dict(vals, label="")
    return vals


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def render(tpl: str, vals: Dict[str, str], lowercase: bool = False) -> str:
    """Fill a template. Values are made filesystem-safe; empty fields vanish cleanly."""
    clean = {k: safe_text(v) for k, v in vals.items()}
    s = _render_seq(tokenize(tpl), clean)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s+([\]\)])", r"\1", s)
    s = re.sub(r"([\[\(])\s+", r"\1", s)
    s = re.sub(r"[\[\(][\]\)]", "", s)            # never an empty bracket pair
    s = re.sub(r"^[\s\-_.,;]+|[\s\-_,;]+$", "", s)  # no dangling separators at the ends
    s = safe_text(s).strip(". ")                   # no leading dot (hidden file) or trailing dot
    return s.lower() if lowercase else s


def render_segment(tpl: str, vals: Dict[str, str], lowercase: bool = False,
                   unknown: Optional[Dict[str, str]] = None) -> str:
    """One folder level. Empty fields get an 'unknown ...' placeholder instead of vanishing."""
    unk = dict(UNKNOWN, **(unknown or {}))
    filled = dict(vals)
    for f in template_fields(tpl):
        if not safe_text(filled.get(f, "")):
            filled[f] = unk.get(f, "unknown")
    s = render(tpl, filled, lowercase)
    return s or "unknown"


def render_hierarchy(segments, vals, lowercase=False, unknown=None) -> List[str]:
    return [render_segment(seg, vals, lowercase, unknown) for seg in segments if seg.strip()]


def initial_of(artist: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFD", safe_text(artist)) if not unicodedata.combining(c))
    s = re.sub(r"^(the|a)\s+(?=\S)", "", s, flags=re.I) if len(s.split()) > 1 else s
    for ch in s:
        if ch.isalpha():
            return ch.upper()
        if ch.isdigit():
            return "0-9"
    return ""


def parse_hierarchy(text: str) -> List[str]:
    """'<genre>/<label>' -> ['<genre>', '<label>'];  '' or 'flat' -> []."""
    text = (text or "").strip()
    if text.lower() in ("", "flat", "none", "-"):
        return []
    return [p.strip() for p in text.replace("\\", "/").split("/") if p.strip()]


def hierarchy_text(segments) -> str:
    return "/".join(segments) if segments else "flat"


@dataclass
class FormatSpec:
    """Everything that decides where a release ends up and what its files are called."""
    hierarchy: List[str] = field(default_factory=lambda: list(PRESETS["label"].hierarchy))
    release_format: str = DEFAULT_RELEASE_FORMAT
    track_format: str = DEFAULT_TRACK_FORMAT
    lowercase: bool = False

    @classmethod
    def from_preset(cls, key: str, lowercase: bool = False) -> "FormatSpec":
        p = PRESETS[key]
        return cls(list(p.hierarchy), p.release_format, p.track_format, lowercase)

    def problems(self) -> List[str]:
        res = []
        for i, seg in enumerate(self.hierarchy, 1):
            e = validate(seg, HIERARCHY_FIELDS, "folder level %d" % i)
            if e:
                res.append(e)
        for tpl, allowed, what in ((self.release_format, RELEASE_FIELDS, "release folder name"),
                                   (self.track_format, TRACK_FIELDS, "track file name")):
            e = validate(tpl, allowed, what)
            if e:
                res.append(e)
        if "track" not in template_fields(self.track_format) and "title" not in template_fields(self.track_format):
            res.append("track file name: include <track> or <title>, or every track would get the same name")
        return res


def release_values(artist="", release="", label="", catno="", year="", genre="", va=False) -> Dict[str, str]:
    a = "VA" if va else (artist or "")
    return dict(artist=a, release=release or "", label=label or "", catno=catno or "",
                year=str(year) if year else "", genre=genre or "", initial="VA" if va else initial_of(a))
