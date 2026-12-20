#!/usr/bin/env python3
"""Legacy engine of ep-tidy / ep-import (kept unchanged in behaviour; tidy-ep builds on it).

ep-tidy / ep-import: tag, lowercase-rename and tidy music release folders.

ep-tidy   renames releases IN PLACE (symlink to this script; the name selects the mode)
ep-import copies releases from an inbox or a folder into the library

Usage:
  ep-import [--dry-run]                                 process everything in the inbox
  ep-import --genre "jazz" [--a-class] [--dry-run] PATH...
  ep-import --show-config

Inbox layout:  <inbox>/<genre>/<release folder or loose tracks>
               <inbox>/<genre>/_A/<release folder or loose tracks>   (_A = your favourites)
In place:      ep-tidy [--dry-run] [PATH...]   (symlink: ln -s ep-import ep-tidy; see ep-tidy --help)
Config: ~/.config/ep-import/config.json   (or $EP_CONFIG)
Needs mutagen and mediafile (pip install mutagen mediafile). The ep-import / ep-tidy launcher
scripts re-run themselves with the interpreter named in $EP_PYTHON, "python" in the config, or
Homebrew's beets Python, if this Python lacks them.
"""
import argparse, datetime, difflib, json, os, re, shutil, subprocess, sys, unicodedata
from collections import Counter

CONF_PATH = os.path.expanduser(os.environ.get("EP_CONFIG") or "~/.config/ep-import/config.json")

try:
    import mutagen
    from mediafile import MediaFile
except ImportError:
    sys.exit("""ep-tidy: the Python modules 'mutagen' and/or 'mediafile' are missing for %s.

Install them for this Python, e.g.:
    python3 -m pip install --user mutagen mediafile
or in a virtual environment:
    python3 -m venv ~/.venvs/ep-tidy && ~/.venvs/ep-tidy/bin/pip install mutagen mediafile
then point the script at that Python:
    export EP_PYTHON=~/.venvs/ep-tidy/bin/python        (or set "python" in %s)
If you installed beets with Homebrew, its Python already has both; it is found automatically.
The easiest fix is the installer, which sets up its own Python environment: ./install.sh""" % (sys.executable, CONF_PATH))

try:   # invisible marker tag EPTIDY=1: "this file was named and tagged by ep-import/ep-tidy"
    from mediafile import MediaField, MP3DescStorageStyle, StorageStyle, MP4StorageStyle, ASFStorageStyle
    MediaFile.add_field("eptidy", MediaField(MP3DescStorageStyle("EPTIDY"), MP4StorageStyle("----:com.apple.iTunes:EPTIDY"),
                                             StorageStyle("EPTIDY"), ASFStorageStyle("EPTIDY")))
except Exception:
    pass
STASH_NAME = "removed"
DEFAULTS = {
    "inbox": "~/Music/_INBOX",
    "library": "~/Music",
    "beets_config": "~/.config/beets/config.yaml",
    "beet": "beet",
    "python": "",
    "register_in_beets": True,
    "library_root": "~/Music",
    "tidy_skip": ["MY MUSIC", "MIXES & LIVESETS", "_INBOX", "_processed"],
    "folder_format": "",
    "track_format": "",
    "lowercase": True,
    "layout": "",
    "genre_from_tags": False,
    "unknown_year": "unknown year",
    "unknown_label": "unknown label",
    "unknown_other": "unknown",
}
AUDIO_EXT = {".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".ape", ".ogg"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".gif"}
JUNK_NAMES = {".ds_store", "thumbs.db", "desktop.ini", ".directory", ".raidenftpd.acl"}
JUNK_EXT = {".m3u", ".m3u8", ".sfv", ".db", ".ini", ".acl", ".sfk"}
DISC_DIR = re.compile(r"^(cd|disc|disk)\s*\d+$", re.I)
FEAT_RE = re.compile(r"\b(?:featuring|feat\.?|ft\.?)\s+", re.I)
LABEL_KEYS = ["label", "organization", "publisher", "tpub", "txxx:label", "txxx:publisher",
              "discogs_label", "txxx:discogs_label"]
CAT_KEYS = ["catalognumber", "catalog #", "catalog number", "catalognum", "catalogue number",
            "discogs_catalog", "labelno", "txxx:catalognumber", "txxx:catalog #", "txxx:catalog number",
            "txxx:catalognum", "txxx:catalogue number", "txxx:discogs_catalog"]
SKIP_RAW = ("apic", "covr", "metadata_block_picture", "pic", "priv", "geob", "ufid")
VA_NAMES = {"va", "v.a.", "v-a", "various", "various artists"}

LOG = []
def out(msg=""):
    print(msg)
    LOG.append(msg)

def load_conf(cli_root=None, mode="tidy"):
    """Load the config and resolve the music folder (library root).

    Precedence: --root > $EP_TIDY_ROOT > config file > default (~/Music).
    ep-tidy uses library_root; ep-import uses library. When --root or EP_TIDY_ROOT is given it
    replaces both, and also the inbox if the inbox is the default one or sits inside the old root.
    """
    c = dict(DEFAULTS)
    fromfile = {}
    if os.path.exists(CONF_PATH):
        with open(CONF_PATH) as fh:
            fromfile = json.load(fh)
        c.update(fromfile)
    for k in ("inbox", "library", "beets_config", "beet", "library_root"):
        c[k] = os.path.expanduser(c[k])
    key = "library_root" if mode == "tidy" else "library"
    env_root = os.environ.get("EP_TIDY_ROOT")
    if cli_root:
        root, src = cli_root, "--root"
    elif env_root:
        root, src = env_root, "EP_TIDY_ROOT"
    else:
        root = c[key]
        src = "config (%s: %s)" % (CONF_PATH, key) if key in fromfile else "default"
    root = os.path.abspath(os.path.expanduser(root))
    if cli_root or env_root:
        old_roots = [c["library_root"], c["library"]]
        inbox = c["inbox"]
        if "inbox" not in fromfile or any(inbox == os.path.join(r, "_INBOX") or inbox.startswith(r.rstrip(os.sep) + os.sep) for r in old_roots):
            inbox = os.path.join(root, "_INBOX")
        c["inbox"] = inbox
        c["library_root"] = root
        c["library"] = root
    c["_root"] = root
    c["_root_source"] = src
    return c

def show_conf(conf):
    shown = {k: v for k, v in conf.items() if not k.startswith("_")}
    print(json.dumps(shown, indent=2))
    print("config file:", CONF_PATH)
    print("effective root: %s  (from %s)" % (conf["_root"], conf["_root_source"]))

def nfc(s):
    return unicodedata.normalize("NFC", str(s or "")).replace("\xa0", " ")

def clean(s):
    """Lowercase, single-spaced, filesystem-safe text."""
    s = nfc(s).replace("/", "-").replace(":", "-")
    s = "".join(ch for ch in s if ch >= " ")
    s = re.sub(r"\s+", " ", s).strip().lstrip(".").strip()
    s = FEAT_RE.sub("feat. ", s)
    return s.lower()

def mode(vals):
    vals = [v for v in vals if v]
    return Counter(vals).most_common(1)[0][0] if vals else ""

def related(a, b):
    a, b = clean(a), clean(b)
    if not a or not b or a in b or b in a:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.5

# ---------------------------------------------------------------- tags
def rawtags(path):
    res = {}
    try:
        f = mutagen.File(path)
    except Exception:
        return res
    if not f or f.tags is None:
        return res
    try:
        items = list(f.tags.items())
    except Exception:
        return res
    for k, v in items:
        key = str(k).lower()
        if key.startswith(SKIP_RAW):
            continue
        if key.startswith("----:com.apple.itunes:"):
            key = key.split(":", 2)[2]
        if hasattr(v, "text"):
            vals = [str(x) for x in v.text]
        elif isinstance(v, list):
            vals = [x.decode("utf-8", "ignore") if isinstance(x, bytes) else str(x) for x in v]
        else:
            vals = [v.decode("utf-8", "ignore") if isinstance(v, bytes) else str(v)]
        res.setdefault(key, []).extend(x for x in vals if x and x.strip())
    return res

def first(raw, keys):
    for k in keys:
        for v in raw.get(k, []):
            v = str(v).strip()
            if v and v.lower() not in ("none", "unknown"):
                return v
    return ""

SIDE_RE = re.compile(r"^(?:\[(aa\d{0,2}|[a-h]\d{0,2})\]\s*|(aa\d{0,2}|[a-h]\d{1,2})[\s._-]+|([a-h])\s+)", re.I)
NUM_RE = re.compile(r"^(?:(\d{1,2})[-.](\d{1,3})|(\d{1,3}))[\s._-]+")

def parse_filename(stem, tag_artist=""):
    s = re.sub(r"\s+", " ", nfc(stem).replace("_", " ")).strip()
    side = disc = num = None
    m = SIDE_RE.match(s)
    if m:
        cand = (m.group(1) or m.group(2) or m.group(3)).lower()
        rest = s[m.end():]
        ok = True
        if m.group(3):  # bare single letter, e.g. "a john keys - ..." (but not "a guy called gerald")
            ta = clean(tag_artist)
            if ta.startswith(cand + " ") or (" - " not in rest and "--" not in rest):
                ok = False
        if ok:
            side, s = cand, rest
    if side is None:
        m = NUM_RE.match(s)
        if m:
            if m.group(1):
                disc, num = int(m.group(1)), int(m.group(2))
            else:
                num = int(m.group(3))
            s = s[m.end():].lstrip("- ").strip()
    s = s.replace("--", " - ")
    parts = [p.strip() for p in re.split(r"\s+-\s+", s) if p.strip()]
    if len(parts) >= 2:
        artist, title = parts[0], " - ".join(parts[1:])
    else:
        artist, title = "", s
    return dict(side=side, disc=disc, num=num, artist=artist, title=title)

def read_track(path):
    t = dict(path=path, ext=os.path.splitext(path)[1].lower())
    raw = rawtags(path)
    mf = None
    try:
        mf = MediaFile(path)
    except Exception:
        pass
    def g(a):
        try:
            return getattr(mf, a) if mf else None
        except Exception:
            return None
    t["artist"] = (g("artist") or "").strip()
    t["albumartist"] = (g("albumartist") or "").strip()
    t["album"] = (g("album") or "").strip()
    t["title"] = (g("title") or "").strip()
    t["track"] = g("track") or 0
    t["disc"] = g("disc") or 0
    t["disctotal"] = g("disctotal") or 0
    y = g("year") or 0
    if not y:
        d = first(raw, ["date", "year", "tdrc", "tyer", "originaldate"])
        y = int(d[:4]) if re.match(r"^(19|20)\d\d", d) else 0
    t["year"] = y
    t["comp"] = bool(g("comp"))
    t["label"] = (g("label") or "").strip() or first(raw, LABEL_KEYS)
    t["catno"] = (g("catalognum") or "").strip() or first(raw, CAT_KEYS)
    rawtrk = first(raw, ["tracknumber", "trck"])
    m = re.match(r"^\s*(aa\d{0,2}|[a-h]\d{0,2})(?:\b|/)", rawtrk, re.I)
    t["tag_side"] = m.group(1).lower() if m else None
    t["fn"] = parse_filename(os.path.splitext(os.path.basename(path))[0], t["artist"] or t["albumartist"])
    t["genre_tag"] = (g("genre") or "").strip()
    t["marker"] = bool(first(raw, ["eptidy", "txxx:eptidy"]))
    t["has_tags"] = bool(t["artist"] or t["title"] or t["album"])
    return t

# ---------------------------------------------------------------- naming
def parse_folder(name):
    s = re.sub(r"\s+", " ", nfc(name).replace("-[", " [").replace("]-", "] ")).strip()
    m = re.match(r"^(.*?)\s+-\s+(.*)$", s)
    if m:
        artist, rest = m.group(1), m.group(2)
    elif s.lower().startswith(("va ", "[va] ")):
        artist, rest = "va", s.split(" ", 1)[1]
    else:
        artist, rest = "", s
    bracket, tail = None, ""
    b = re.search(r"\[([^\]]*)\]", rest)
    if b:
        bracket = b.group(1).strip() or None
        title, tail = rest[:b.start()].strip(), rest[b.end():]
        ym = re.search(r"\b(19\d\d|20\d\d)\b", tail)
    else:
        title = rest
        ym = re.search(r"\s(19\d\d|20\d\d)\s*$", title)
        if ym:
            title = title[:ym.start()]
    year = int(ym.group(1)) if ym else None
    title = re.sub(r"\s+(vinyl|cd|web)$", "", title.strip(), flags=re.I).strip()
    va = clean(artist).strip("[] ") in VA_NAMES
    return dict(artist=artist, title=title, bracket=bracket, year=year, va=va)

def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))

def norm_alnum(s):
    return re.sub(r"[^a-z0-9]", "", strip_accents(clean(s)))

def unbalanced(s):
    return s.count("(") != s.count(")") or s.count("[") != s.count("]")

def junk_title(s):
    return bool(re.search(r"_|\)\d+$|\bmix\d\b|\(eqd\)", s, re.I))

def pick_title(tag, fn):
    """Tag title is normally the cleanest; use the file name when the tag is download junk or only differs by punctuation."""
    cl = clean if FMT["lowercase"] else case_clean
    tag, fn = cl(tag), cl(fn)
    if not tag:
        return fn
    if not fn:
        return tag
    if norm_alnum(tag) == norm_alnum(fn):
        if not FMT["lowercase"] and tag.lower() == fn.lower():
            return tag   # keeping the case: the tag usually has the nicer capitalisation
        return tag if unbalanced(fn) else fn
    if junk_title(tag) and not junk_title(fn):
        return fn
    return tag

# DJ software (Mixed In Key, Rekordbox, Traktor ...) sometimes appends "<BPM> - <Camelot key>" to the title,
# e.g. "Juror No. 9 - 124 - 8A". Only a BPM of 50-220 paired with a Camelot key 1A-12B is removed.
_DJ_BPM = r"(?:5\d|[6-9]\d|1\d\d|2[01]\d|220)"
_DJ_KEY = r"(?:1[0-2]|[1-9])[ab]"
_DJ_SEP = r"\s*[-\u2013\u2014/]\s*"
DJ_SUFFIX_RE = re.compile(
    r"(?:"
    r"\s+[\(\[]\s*(?:" + _DJ_BPM + _DJ_SEP + _DJ_KEY + r"|" + _DJ_KEY + _DJ_SEP + _DJ_BPM + r")\s*[\)\]]"
    r"|\s+[\(\[]?\s*[-\u2013\u2014]\s*(?:" + _DJ_BPM + _DJ_SEP + _DJ_KEY + r"|" + _DJ_KEY + _DJ_SEP + _DJ_BPM + r")\s*[\)\]]?"
    r")\s*$", re.I)

def strip_dj_suffix(title):
    """Remove a trailing DJ BPM + Camelot key suffix; never returns an empty title."""
    t = str(title or "")
    m = DJ_SUFFIX_RE.search(t)
    if not m:
        return title
    rest = t[:m.start()].rstrip(" -\u2013\u2014").strip()
    return rest if rest else title

def fix_release_title(title):
    title = re.sub(r"\s*[\[\(]\s*(ep|lp|e\.p\.|single)\s*[\]\)]\s*$",
                   lambda m: " " + m.group(1).replace(".", ""), title, flags=re.I)
    return title.replace("[", "(").replace("]", ")").strip()

FEAT_IN_TITLE = re.compile(r"\s*[\(\[]\s*feat\.\s+([^\)\]]+?)\s*[\)\]]|\s+feat\.\s+([^\(\[]+?)(?=\s*$|\s*[\(\[])", re.I)

def pull_feat(title):
    m = FEAT_IN_TITLE.search(title)
    if not m:
        return title, None
    x = (m.group(1) or m.group(2)).strip()
    return (title[:m.start()] + title[m.end():]).strip(), x

def plan_release(tracks, folder_name, flags, ignore_album=False):
    fp = parse_folder(folder_name) if folder_name else dict(artist="", title="", bracket=None, year=None, va=False)
    raw_album = mode(t["album"] for t in tracks)
    album = "" if ignore_album else raw_album
    aart = mode(t["albumartist"] for t in tracks)
    arts = {clean(t["artist"]) for t in tracks if t["artist"]}
    if not aart and len(arts) == 1:
        aart = mode(t["artist"] for t in tracks)
    label = "" if ignore_album else mode(t["label"] for t in tracks)
    catno = "" if ignore_album else mode(t["catno"] for t in tracks)
    year = 0 if ignore_album else mode(t["year"] for t in tracks if t["year"])
    if ignore_album:
        flags.append("album tag '%s' does not match this track: folder named after the track itself (album label/catno/year not used)" % raw_album)
    use_folder = art_override = False
    if folder_name and album and not related(album, fp["title"]):
        use_folder = True
        flags.append("album tag '%s' looks like another release: used the folder name" % album)
    if (folder_name and not use_folder and fp["artist"] and not fp["va"] and aart
            and clean(aart) not in VA_NAMES and not related(aart, fp["artist"])):
        art_override = True
        flags.append("tag artist '%s' disagrees with folder artist '%s': used the folder name" % (clean(aart), clean(fp["artist"])))
    if folder_name:
        va = fp["va"] or (clean(aart) in VA_NAMES and not use_folder)
    else:
        va = clean(aart) in VA_NAMES or any(t["comp"] for t in tracks)
    if use_folder:
        artist, title, bracket, year = fp["artist"], fp["title"], fp["bracket"], fp["year"]
    else:
        t0 = tracks[0]
        artist = aart or fp["artist"] or t0["artist"] or t0["fn"]["artist"]
        if art_override:
            artist = fp["artist"]
        if folder_name and fp["artist"] and strip_accents(clean(artist)) == strip_accents(clean(fp["artist"])):
            artist = fp["artist"]
        title = album or fp["title"] or pick_title(t0["title"], t0["fn"]["title"])
        if not album and not ignore_album:
            flags.append("no album tag: title from %s" % ("folder name" if fp["title"] else "track title"))
        if label and catno:
            bracket = catno if clean(catno).startswith(clean(label)) else "%s %s" % (label, catno)
        elif fp["bracket"]:
            bracket = fp["bracket"]
            flags.append("label/catno not both in tags: used folder bracket [%s]" % clean(fp["bracket"]))
        else:
            bracket = label or catno or None
            if folder_name or bracket:
                flags.append("no label+catno anywhere: bracket %s" % ("[%s]" % clean(bracket) if bracket else "omitted"))
        year = year or fp["year"]
        if not year and not ignore_album:
            flags.append("no year: omitted")
    if va:
        artist = "va"
    title = fix_release_title(clean(title) if FMT["lowercase"] else case_clean(title))
    name = "%s - %s" % (clean(artist), title) if clean(artist) else title
    if bracket and clean(bracket).strip("[] "):
        name += " [%s]" % clean(bracket).replace("[", "(").replace("]", ")")
    if year:
        name += " %d" % int(year)
    info = dict(artist=artist, title=title, label=label, catno=catno, year=year, va=va, use_folder=use_folder,
                album_tag="" if ignore_album else raw_album, aart=aart, ignore_album=ignore_album,
                bracket=None if (label and catno and not use_folder) else bracket,
                tag_label=label, tag_catno=catno)
    if custom_folder_format() or not FMT["lowercase"]:
        name = custom_folder_name(info, FMT.get("_genre", ""), FMT.get("_fav", False))
    return name, info

def track_fields(t, idx, multi_disc, flags, info, folder_old):
    """Work out (prefix, artist, title, new_artist) for one track; prefix is a vinyl side or NN / D-NN."""
    fn = t["fn"]
    base = os.path.basename(t["path"])
    side = fn["side"] or t["tag_side"]
    if side:
        prefix = side
    else:
        num = t["track"] or fn["num"] or idx
        disc = (t["disc"] or fn["disc"] or 0) if multi_disc else 0
        prefix = "%d-%02d" % (disc, num) if disc else "%02d" % num
        if not (t["track"] or fn["num"]):
            flags.append("%s: no track number, used position %02d" % (base, idx))
    cl = clean if FMT["lowercase"] else case_clean
    tag_art = cl(t["artist"] or t["albumartist"])
    fa = cl(fn["artist"])
    artist = tag_art or fa
    if (tag_art and fa and len(fa) > 2 and not fa.isdigit() and not related(tag_art, fa)
            and norm_alnum(tag_art) != norm_alnum(fa)):
        flags.append("%s: tag artist '%s' differs from file name artist '%s': used the file name" % (base, tag_art, fa))
        artist = fa
    elif "feat. " in fa and artist and "feat. " not in artist and fa.startswith(artist.split(" feat. ")[0]):
        artist = fa
    rel = clean(info["artist"])
    if not info["va"] and rel and artist and artist != rel and strip_accents(artist) == strip_accents(rel):
        artist = rel
    if not info["va"] and rel and artist:
        # "a-inc." vs release artist "a-inc": keep folder and track file names consistent
        base, sep, feat = artist.partition(" feat. ")
        rel_base = rel.partition(" feat. ")[0]
        b_cmp, r_cmp = strip_accents(base).casefold(), strip_accents(rel_base).casefold()
        if b_cmp != r_cmp and b_cmp.endswith(".") != r_cmp.endswith(".") \
                and b_cmp.rstrip(".") == r_cmp.rstrip(".") and b_cmp.rstrip("."):
            # keep the track artist's own capitalisation, only add or drop the trailing dot
            base = base[:-1].rstrip() if b_cmp.endswith(".") else base + "."
            artist = base + sep + feat
    title = strip_dj_suffix(pick_title(t["title"], fn["title"]))
    if not FMT["lowercase"]:
        title = case_clean(title)
    title, x = pull_feat(title)
    if x and artist and "feat. " not in artist:
        artist = "%s feat. %s" % (artist, x)
    fl = clean(folder_old or "")
    if fl:
        ws, merged, k = title.split(" "), [], 0
        while k < len(ws):
            if k + 1 < len(ws) and len(ws[k].strip("(")) <= 3 and (ws[k] + "." + ws[k + 1]) in fl:
                merged.append(ws[k] + "." + ws[k + 1]); k += 2
            else:
                merged.append(ws[k]); k += 1
        title = " ".join(merged)
    if not t["has_tags"]:
        flags.append("%s: no tags, names from file name" % base)
    new_artist = artist if artist and norm_alnum(artist) != norm_alnum(t["artist"]) else None
    return prefix, artist, title, new_artist

def track_name(t, idx, multi_disc, flags, info, folder_old):
    prefix, artist, title, new_artist = track_fields(t, idx, multi_disc, flags, info, folder_old)
    name = "%s - %s - %s" % (prefix, artist, title) if artist else "%s - %s" % (prefix, title)
    name = name + t["ext"]
    if custom_track_format() or not FMT["lowercase"]:
        name = custom_track_name(name, t, prefix, artist, title, info, FMT.get("_genre", ""), FMT.get("_fav", False))
    return name, new_artist, title

EXTRA_KEYS = {"cover", "front", "back", "cd", "artwork", "proof", "inlay", "label", "booklet", "insert", "info",
              "tracklist", "inside", "sleeve"}

def extra_suffix(stem, folder_name):
    """Descriptive part of an extra file's old name: 'back', 'side a', 'cover front', 'cd', 'proof' ..."""
    s = nfc(stem).lower()
    fl = nfc(folder_name or "").lower()
    if "]" in s:
        s = s.rsplit("]", 1)[1]
    elif fl and s.startswith(fl):
        s = s[len(fl):]
    toks = re.findall(r"[a-z0-9]+", s)
    res, i = [], 0
    while i < len(toks):
        tk = toks[i]
        if tk == "side" and i + 1 < len(toks) and re.fullmatch(r"[a-h]", toks[i + 1]):
            res.append("side " + toks[i + 1]); i += 2; continue
        if tk in EXTRA_KEYS and tk not in res:
            res.append(tk)
        i += 1
    return " ".join(res)

def pick_cover(imgs, folder_name):
    best, bs = None, 0
    fold = clean(folder_name) if folder_name else None
    for p in imgs:
        st = clean(os.path.splitext(os.path.basename(p))[0])
        if st in ("cover", "folder", "front", "cover front", "cover-front"):
            s = 100
        elif re.search(r"\b(cover front|front cover)\b", st):
            s = 90
        elif re.search(r"\bfront\b", st) and "back" not in st:
            s = 80
        elif re.search(r"\bcover\b", st) and "back" not in st:
            s = 70
        elif fold and st == fold:
            s = 60
        elif "artwork" in st:
            s = 50
        elif re.search(r"\b(back|side|cd|proof|inlay|label|vinyl|disc)\b", st):
            s = 0
        else:
            s = 10
        if s > bs:
            best, bs = p, s
    return best

# ---------------------------------------------------------------- discovery
def is_audio(p):
    return os.path.isfile(p) and os.path.splitext(p)[1].lower() in AUDIO_EXT

def has_audio_deep(d):
    for root, _, files in os.walk(d):
        if any(os.path.splitext(f)[1].lower() in AUDIO_EXT for f in files):
            return True
    return False

def classify(d):
    kids = [os.path.join(d, k) for k in os.listdir(d)]
    direct = any(is_audio(k) for k in kids)
    subs = [k for k in kids if os.path.isdir(k) and not k.lower().endswith(".rtfd") and has_audio_deep(k)]
    non_disc = [k for k in subs if not DISC_DIR.match(os.path.basename(k))]
    if direct and not non_disc:
        return "release"
    if not direct and subs and not non_disc:
        return "release"
    if not direct and not subs:
        return "empty"
    return "container"

def jobs_from_container(d, genre, aclass):
    jobs, loose = [], []
    for k in sorted(os.listdir(d)):
        p = os.path.join(d, k)
        if k.startswith(".") or k == "_processed":
            continue
        if os.path.isdir(p):
            if k == "_A":
                jobs += jobs_from_container(p, genre, True)
                continue
            c = classify(p)
            if c == "release":
                jobs.append(dict(kind="release", src=p, genre=genre, aclass=aclass, origins=[p]))
            elif c == "container":
                out("  ! skipped nested folder (not a release): %s" % p)
            else:
                out("  ! skipped folder with no audio: %s" % p)
        elif is_audio(p):
            loose.append(p)
    jobs += group_loose(loose, genre, aclass)
    return jobs

# Album names that belong to a collection rather than to the track's own EP/single.
COMPILATION_ALBUM_RE = re.compile(
    r"\b(compilation|compilations|compiled|various|best of|greatest hits|hits|collection|anthology|"
    r"dj[- ]mix|mixed by|mixtape|sampler|promo cd|podcast|essentials|classics)\b|^va\b", re.I)

def loose_album_mismatch(t):
    """True when a single loose track's album tag looks like another release (a compilation it was ripped from).

    A remix or EP title rarely shares words with its track titles ("Marek Stolpert From Karaoke To Stardom
    Remix" on "Impulsion Parasite Remixes Part 2"), so an unrelated album name alone is not enough: the album
    is only distrusted when it looks like a compilation, the album artist is Various Artists or someone else,
    or the compilation flag is set.
    """
    alb = clean(t["album"])
    cands = [clean(t["title"]), clean(t["fn"]["title"]), clean(os.path.splitext(os.path.basename(t["path"]))[0])]
    if any(related(alb, c) for c in cands if c):
        return False
    if COMPILATION_ALBUM_RE.search(alb) or t.get("comp"):
        return True
    aart = clean(t["albumartist"])
    if aart:
        if aart in VA_NAMES:
            return True
        art = clean(t["artist"] or t["fn"]["artist"])
        if art and not related(aart, art.split(" feat. ")[0]):
            return True
        return False
    return False

def group_loose(paths, genre, aclass):
    """Loose tracks get their own release folder; tracks share one only if their tags name the same release."""
    groups = {}
    for p in paths:
        t = read_track(p)
        if t["album"]:
            key = (clean(t["albumartist"] or t["artist"]), clean(t["album"]), clean(t["catno"]))
        else:
            key = ("__single__", p)
        groups.setdefault(key, []).append(t)
    jobs = []
    for ts in groups.values():
        ignore = False
        if len(ts) == 1 and ts[0]["album"]:
            ignore = loose_album_mismatch(ts[0])
        jobs.append(dict(kind="loose", src=None, tracks=ts, genre=genre, aclass=aclass,
                         origins=[t["path"] for t in ts], ignore_album=ignore))
    return jobs

def genre_dir(lib, genre):
    g = clean(genre)
    if os.path.isdir(lib):
        for e in os.listdir(lib):
            if e.lower() == g and os.path.isdir(os.path.join(lib, e)):
                return os.path.join(lib, e)
    return os.path.join(lib, g)

# ---------------------------------------------------------------- run
def copy_to(src, dst, dry, written):
    if os.path.exists(dst) or dst in written:
        if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src):
            return dst, "exists, skipped"
        b, e = os.path.splitext(dst)
        n = 2
        while os.path.exists("%s (%d)%s" % (b, n, e)) or "%s (%d)%s" % (b, n, e) in written:
            n += 1
        dst = "%s (%d)%s" % (b, n, e)
    written.add(dst)
    if not dry:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    return dst, None

def write_tags(path, info, tinfo, genre, flags, keep_genre_case=False):
    try:
        mf = MediaFile(path)
        if info["use_folder"] or not info["album_tag"]:
            mf.album = cased(info["title"])
        if info["va"]:
            mf.albumartist = "Various Artists"
            mf.comp = True
        elif not info["aart"]:
            mf.albumartist = info["artist"]
        if info.get("ignore_album"):
            mf.label = None
            mf.catalognum = None
            mf.year = None
        if info["label"]:
            mf.label = info["label"]
        if info["catno"]:
            mf.catalognum = info["catno"]
        if info["year"]:
            mf.year = int(info["year"])
        if genre:
            mf.genre = case_clean(genre) if keep_genre_case else clean(genre)
        try:
            mf.eptidy = "1"
        except Exception:
            pass
        if tinfo.get("new_artist"):
            mf.artist = tinfo["new_artist"]
        if not mf.title:
            mf.title = tinfo["title"]
        if not mf.track and tinfo.get("num"):
            mf.track = tinfo["num"]
        mf.save()
    except Exception as e:
        flags.append("could not write tags to %s (%s)" % (os.path.basename(path), e.__class__.__name__))

def run_job(job, conf, dry, stats):
    flags = []
    if job["kind"] == "release":
        root = job["src"]
        folder_name = os.path.basename(root.rstrip("/"))
        audio, extras = [], []
        for r, dirs, files in os.walk(root):
            dirs.sort()
            for f in sorted(files):
                p = os.path.join(r, f)
                ext = os.path.splitext(f)[1].lower()
                if f.lower() in JUNK_NAMES or ext in JUNK_EXT or f.startswith("._"):
                    continue
                (audio if ext in AUDIO_EXT else extras).append(p)
        tracks = [read_track(p) for p in audio]
    else:
        root, folder_name, extras, tracks = None, None, [], job["tracks"]
    if not tracks:
        out("  ! no audio in %s" % job.get("src"))
        stats["failed"] += 1
        return False
    set_ctx(job["genre"], job["aclass"])
    name, info = plan_release(tracks, folder_name, flags, job.get("ignore_album", False))
    gdir = genre_dir(conf["library"], job["genre"])
    dest = os.path.join(gdir, "_A", name) if job["aclass"] else os.path.join(gdir, name)
    src_label = folder_name if folder_name else "loose: " + ", ".join(os.path.basename(t["path"]) for t in tracks)
    out("")
    out(src_label)
    out("  -> %s/" % os.path.relpath(dest, conf["library"]))
    multi = any((t["disc"] or 0) > 1 or (t["disctotal"] or 0) > 1 or (t["fn"]["disc"] or 0) > 1 for t in tracks)
    written = set()
    tracks.sort(key=lambda t: t["path"])
    for i, t in enumerate(tracks, 1):
        newname, new_artist, title = track_name(t, i, multi, flags, info, folder_name)
        sub = ""
        if root:
            reldir = os.path.relpath(os.path.dirname(t["path"]), root)
            sub = "" if reldir == "." else "/".join(clean(x) for x in reldir.split(os.sep))
        dst = os.path.join(dest, sub, newname)
        dst, note = copy_to(t["path"], dst, dry, written)
        out("     %-45s -> %s%s" % (os.path.basename(t["path"])[:45], os.path.relpath(dst, dest), "  (" + note + ")" if note else ""))
        stats["tracks"] += 1
        if not dry and not note:
            write_tags(dst, info, dict(new_artist=new_artist, title=title, num=t["fn"]["num"]), job["genre"], flags)
    imgs = [p for p in extras if os.path.splitext(p)[1].lower() in IMG_EXT]
    cover = pick_cover(imgs, folder_name)
    for p in extras:
        parts = os.path.relpath(p, root).split(os.sep)
        dirs = [clean(x) for x in parts[:-1]]
        ext = os.path.splitext(p)[1].lower().replace(".jpeg", ".jpg")
        if p == cover:
            fname = "cover" + ext
        else:
            suf = extra_suffix(os.path.splitext(parts[-1])[0], folder_name)
            fname = name + (" " + suf if suf else "") + ext
        target, note = copy_to(p, os.path.join(dest, *dirs, fname), dry, written)
        out("     %-45s -> %s%s" % (os.path.basename(p)[:45], os.path.relpath(target, dest), "  (" + note + ")" if note else ""))
        stats["extras"] += 1
    if not cover and imgs:
        flags.append("no clear front cover among %d images: none named cover.jpg" % len(imgs))
    if not imgs and folder_name:
        flags.append("no artwork in folder")
    for f in flags:
        out("     note: " + f)
    stats["flagged"] += 1 if flags else 0
    stats["releases"] += 1
    beet_bin = shutil.which(conf["beet"]) if conf.get("beet") else None
    if not dry and conf.get("register_in_beets") and beet_bin:
        base = [beet_bin] + (["-c", conf["beets_config"]] if os.path.exists(conf["beets_config"]) else [])
        subprocess.run(base + ["remove", "-f", "path:" + dest], capture_output=True, text=True)
        cmd = base + ["import", "-A", "-C", "-q", "--set", "genre=" + clean(job["genre"])]
        if job["aclass"]:
            cmd += ["--set", "aclass=1"]
        r = subprocess.run(cmd + [dest], capture_output=True, text=True)
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip().splitlines()
            out("     ! beets registration failed: " + (msg[-1][:200] if msg else "unknown error"))
            stats["beets_failed"] += 1
    return True

# ---------------------------------------------------------------- templates and layout
FMT = dict(folder_format=None, track_format=None, lowercase=True, layout="", genre_from_tags=False,
           unknown_year="unknown year", unknown_label="unknown label", unknown_other="unknown")
DEFAULT_FOLDER_FORMAT = "{artist} - {title} [{label} {catno}] {year}"
DEFAULT_TRACK_FORMAT = "{prefix} - {artist} - {title}"
PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
FORMAT_KEYS = ("folder_format", "track_format", "lowercase", "layout", "genre_from_tags",
               "unknown_year", "unknown_label", "unknown_other")

def setup_formats(conf, a=None):
    for k in FORMAT_KEYS:
        if k in conf:
            FMT[k] = conf[k]
    if a is not None:
        for k in ("folder_format", "track_format", "layout"):
            v = getattr(a, k, None)
            if v:
                FMT[k] = v
        if getattr(a, "no_lowercase", False):
            FMT["lowercase"] = False
    FMT["lowercase"] = bool(FMT["lowercase"])

def custom_folder_format():
    return bool(FMT["folder_format"]) and FMT["folder_format"] != DEFAULT_FOLDER_FORMAT

def custom_track_format():
    return bool(FMT["track_format"]) and FMT["track_format"] != DEFAULT_TRACK_FORMAT

def sanitize(s):
    s = nfc(s).replace("/", "-").replace(":", "-").replace("\\", "-")
    s = "".join(ch for ch in s if ch >= " " and ch != "\x7f")
    return re.sub(r"\s+", " ", s).strip()

def case_clean(s):
    """Like clean(), but keeps the original case."""
    s = sanitize(s).lstrip(".").strip()
    return FEAT_RE.sub("feat. ", s)

def cased(s):
    return clean(s) if FMT["lowercase"] else case_clean(s)

def render_template(tpl, vals):
    """Fill {placeholders}. A [...] or (...) group whose placeholders are all empty is dropped,
    empty placeholders disappear, and leftover double spaces are collapsed."""
    def group(m):
        inner = m.group(2)
        keys = PLACEHOLDER_RE.findall(inner)
        if keys and not any(str(vals.get(k, "")).strip() for k in keys):
            return ""
        return m.group(1) + PLACEHOLDER_RE.sub(lambda p: str(vals.get(p.group(1), "")), inner) + m.group(3)
    s = re.sub(r"(\[)([^\[\]]*)(\])|(\()([^()]*)(\))", lambda m: group(_Norm(m)), tpl)
    s = PLACEHOLDER_RE.sub(lambda p: str(vals.get(p.group(1), "")), s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s+([\]\)])", r"\1", s)
    s = re.sub(r"([\[\(])\s+", r"\1", s)
    return s

class _Norm:
    """Normalise the two alternatives of the group regex to (open, inner, close)."""
    def __init__(self, m):
        if m.group(1) is not None:
            self._g = (m.group(1), m.group(2), m.group(3))
        else:
            self._g = (m.group(4), m.group(5), m.group(6))
    def group(self, i):
        return self._g[i - 1]

def check_template(tpl, allowed, what):
    bad = [k for k in PLACEHOLDER_RE.findall(tpl) if k not in allowed]
    if bad:
        raise ValueError("unknown placeholder %s in %s %r (known: %s)" % (", ".join("{%s}" % b for b in bad), what, tpl, ", ".join(sorted(allowed))))
    if tpl.count("[") != tpl.count("]") or tpl.count("(") != tpl.count(")"):
        raise ValueError("unbalanced brackets in %s %r" % (what, tpl))

FOLDER_FIELDS = {"artist", "albumartist", "title", "label", "catno", "year", "genre", "initial", "favourite"}
TRACK_FIELDS = FOLDER_FIELDS | {"side", "nn", "disc", "prefix", "trackartist", "tracktitle"}
LAYOUT_FIELDS = FOLDER_FIELDS | {"release"}

def initial_of(artist):
    s = strip_accents(cased(artist)).strip()
    return s[0].lower() if s and FMT["lowercase"] else (s[0].upper() if s else "")

def folder_values(info, genre, favourite):
    artist = cased(info["artist"]) if not info.get("va") else ("va" if FMT["lowercase"] else "VA")
    if info.get("va"):
        artist = cased("va")
    label, catno = cased(info.get("label") or ""), cased(info.get("catno") or "")
    if not label and not catno and info.get("bracket"):
        label = cased(info["bracket"])
    year = str(int(info["year"])) if info.get("year") else ""
    return dict(artist=artist, albumartist=cased(info.get("aart") or info["artist"]), title=cased(info["title"]),
                label=label, catno=catno, year=year, genre=cased(genre or ""), initial=initial_of(info["artist"]),
                favourite="_A" if favourite else "")

def custom_folder_name(info, genre, favourite):
    vals = folder_values(info, genre, favourite)
    name = render_template(FMT["folder_format"] or DEFAULT_FOLDER_FORMAT, vals)
    return sanitize(name).strip(". ") or cased(info["title"]) or "untitled"

def custom_track_name(default_name, t, prefix, artist, title, info, genre, favourite):
    ext = t["ext"]
    vals = folder_values(info, genre, favourite)
    side = prefix if re.match(r"^[a-h]", prefix) else ""
    m = re.match(r"^(?:(\d+)-)?(\d+)$", prefix)
    vals.update(side=side, nn=m.group(2) if m else "", disc=(m.group(1) or "") if m else "", prefix=prefix,
                trackartist=artist if FMT["lowercase"] else case_clean(artist), tracktitle=title if FMT["lowercase"] else case_clean(title),
                artist=artist if FMT["lowercase"] else case_clean(artist), title=title if FMT["lowercase"] else case_clean(title))
    if not artist:
        vals["artist"] = ""
    name = sanitize(render_template(FMT["track_format"] or DEFAULT_TRACK_FORMAT, vals)).strip(". ")
    return (name or os.path.splitext(default_name)[0]) + ext

def layout_segments(layout, info, genre, favourite, release_name):
    vals = folder_values(info, genre, favourite)
    vals["release"] = release_name
    segs = []
    for raw in layout.replace("\\", "/").split("/"):
        raw = raw.strip()
        if not raw:
            continue
        keys = PLACEHOLDER_RE.findall(raw)
        if keys == ["favourite"] and not vals["favourite"]:
            continue
        def fill(p):
            k = p.group(1)
            v = str(vals.get(k, "")).strip()
            if v:
                return v
            if k == "favourite":
                return ""
            return FMT.get("unknown_" + k) or FMT["unknown_other"]
        seg = PLACEHOLDER_RE.sub(fill, raw)
        # a group like [{label}] is left as written; just clean up
        seg = sanitize(seg).strip(". ")
        if not seg:
            seg = FMT["unknown_other"]
        if seg in (".", ".."):
            seg = FMT["unknown_other"]
        segs.append(seg)
    return segs

# ---------------------------------------------------------------- ep-tidy (in place)
STRICT_FOLDER = re.compile(r"^[^\[\]]+?(?: \[[^\[\]]+\])?(?: (?:19|20)\d\d)?$")
STRICT_TRACK = re.compile(r"^(?:[a-h]{1,2}\d{0,2}|\d{1,3}(?:-\d{2,3})?) - .+\.[a-z0-9]+$")
UNDO_DIR = os.path.join(os.path.dirname(CONF_PATH), "undo")

def strict_folder(name):
    return name == clean(name) and bool(STRICT_FOLDER.match(name))

def strict_track(base):
    return base == nfc(base) and base == base.lower() and bool(STRICT_TRACK.match(base))

def ino(p):
    try:
        st = os.stat(p)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None

def same_entry(a, b):
    """True when two paths are the same filesystem entry (case-only / Unicode-form aliases on APFS)."""
    ia, ib = ino(a), ino(b)
    return ia is not None and ia == ib

def ensure_dir(d, ops):
    if os.path.isdir(d):
        return
    ensure_dir(os.path.dirname(d), ops)
    os.mkdir(d)
    ops.append(dict(op="mkdir", path=d))

def move_safely(old, new, tmpname=None):
    """Rename via a temp name, so case-only and NFD->NFC renames work on case-insensitive volumes."""
    tmp = os.path.join(os.path.dirname(old), tmpname or ".eptidy-tmp-%d" % os.getpid())
    os.rename(old, tmp)
    try:
        os.rename(tmp, new)
    except Exception:
        os.rename(tmp, old)
        raise

def rename_many(pairs, ops):
    """Two-phase: everything goes to a temp name first, so swaps, case-only changes and vacated names are safe."""
    pairs = [(o, n) for o, n in pairs if o != n]
    tmps = []
    try:
        for i, (o, n) in enumerate(pairs):
            tmp = os.path.join(os.path.dirname(o), ".eptidy-tmp-%d-%d" % (os.getpid(), i))
            os.rename(o, tmp)
            tmps.append(tmp)
    except Exception:
        for (o, n), tmp in zip(pairs, tmps):
            if os.path.lexists(tmp):
                os.rename(tmp, o)
        raise
    for (o, n), tmp in zip(pairs, tmps):
        ensure_dir(os.path.dirname(n), ops)
        os.rename(tmp, n)
        ops.append(dict(op="rename", old=o, new=n))

def resolve(target, taken, src_inos, folder=False):
    """Pick a free path for target, adding ' (2)' on a clash. Entries that are about to be renamed away are not clashes."""
    base, ext = (target, "") if folder else os.path.splitext(target)
    cand, n = target, 1
    while True:
        e = ino(cand)
        if not (cand in taken or (e is not None and e not in src_inos)):
            break
        n += 1
        cand = "%s (%d)%s" % (base, n, ext)
    taken.add(cand)
    return cand

def undo_write(ops, conf_dir=None):
    os.makedirs(UNDO_DIR, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    p, n = os.path.join(UNDO_DIR, stamp + ".json"), 1
    while os.path.exists(p) or os.path.exists(p + ".undone"):   # two runs in the same second
        n += 1
        p = os.path.join(UNDO_DIR, "%s_%02d.json" % (stamp, n))
    with open(p, "w") as fh:
        json.dump(dict(created=datetime.datetime.now().isoformat(timespec="seconds"), tool="ep-tidy",
                       note="renames only; tag changes cannot be undone", ops=ops), fh, indent=1, ensure_ascii=False)
    return p

def set_ctx(genre, favourite):
    FMT["_genre"], FMT["_fav"] = genre, favourite

def path_favourite(path, root):
    try:
        parts = os.path.relpath(path, root).split(os.sep)
    except ValueError:
        return False
    return any(x.upper() == "_A" for x in parts[:-1])

def tidy_release(rd, genre, conf, a, ops, taken_dirs, stats):
    flags = []
    set_ctx(genre, path_favourite(rd, conf["_root"]) or bool(getattr(a, "a_class", False)))
    folder_name = os.path.basename(rd)
    parent = os.path.dirname(rd)
    audio, extras, junk, subdirs = [], [], [], []
    for r, dirs, files in os.walk(rd):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not d.lower().endswith(".rtfd"))
        subdirs += [os.path.join(r, d) for d in dirs]
        for f in sorted(files):
            p = os.path.join(r, f)
            ext = os.path.splitext(f)[1].lower()
            if f.lower() in JUNK_NAMES or f.startswith("._") or ext in JUNK_EXT:
                junk.append(p)
            elif f.startswith("."):
                continue
            else:
                (audio if ext in AUDIO_EXT else extras).append(p)
    tracks = [read_track(p) for p in audio]
    if not tracks:
        out("  ! no audio in %s" % rd)
        stats["failed"] += 1
        return
    tracks.sort(key=lambda t: t["path"])
    name, info = plan_release(tracks, folder_name, flags)
    all_marked = all(t["marker"] for t in tracks)
    keep_folder = strict_folder(folder_name) and (all_marked or folder_name == name)
    final_name = folder_name if keep_folder else name
    multi = any((t["disc"] or 0) > 1 or (t["disctotal"] or 0) > 1 or (t["fn"]["disc"] or 0) > 1 for t in tracks)
    src_inos = {ino(p) for p in audio + extras}
    taken = set()
    items = []            # (kind, old, wanted_target, tinfo)
    def newdir(path):
        rel = os.path.relpath(os.path.dirname(path), rd)
        return [] if rel == "." else [clean(x) for x in rel.split(os.sep)]
    for i, t in enumerate(tracks, 1):
        base = os.path.basename(t["path"])
        if t["marker"] and strict_track(base) and not (custom_track_format() or not FMT["lowercase"]):
            items.append(("track", t, os.path.join(rd, *newdir(t["path"]), base), None))
            continue
        newname, new_artist, title = track_name(t, i, multi, flags, info, folder_name)
        if t["marker"] and newname == base and (custom_track_format() or not FMT["lowercase"]):
            items.append(("track", t, os.path.join(rd, *newdir(t["path"]), base), None))
            continue
        items.append(("track", t, os.path.join(rd, *newdir(t["path"]), newname),
                      dict(new_artist=new_artist, title=title, num=t["fn"]["num"])))
    imgs = [p for p in extras if os.path.splitext(p)[1].lower() in IMG_EXT]
    cover = pick_cover(imgs, folder_name)
    for p in extras:
        ext = os.path.splitext(p)[1].lower().replace(".jpeg", ".jpg")
        if p == cover:
            fname = "cover" + ext
        else:
            suf = extra_suffix(os.path.splitext(os.path.basename(p))[0], folder_name)
            fname = final_name + (" " + suf if suf else "") + ext
        items.append(("extra", p, os.path.join(rd, *newdir(p), fname), None))
    # entries that already have their wanted name are placed first, so a rerun never swaps two names
    def key(it):
        old = it[1]["path"] if it[0] == "track" else it[1]
        return 0 if old == it[2] else 1
    items.sort(key=key)
    plan = []
    for kind, o, want, ti in items:
        old = o["path"] if kind == "track" else o
        plan.append((kind, o, old, resolve(want, taken, src_inos), ti))
    # sub folders (cd1, covers ...): lowercase / NFC
    dir_pairs = []
    for d in sorted(subdirs, key=lambda x: x.count(os.sep)):
        rel = os.path.relpath(d, rd).split(os.sep)
        newrel = [clean(x) for x in rel]
        if newrel != rel:
            dir_pairs.append((rel, newrel))
    # final folder
    new_rd = rd
    if final_name != folder_name:
        new_rd = resolve(os.path.join(parent, final_name), taken_dirs, {ino(rd)}, folder=True)
    else:
        taken_dirs.add(rd)
    folder_changed = new_rd != rd
    file_changes = [(k, old, new) for k, o, old, new, ti in plan if old != new]
    need_tags = [(o, ti, new) for k, o, old, new, ti in plan if k == "track" and ti is not None]
    junk_todo = junk if a.clean else []
    changed = bool(file_changes or dir_pairs or folder_changed or junk_todo)
    label = folder_name
    if not changed and not need_tags:
        stats["unchanged"] += 1
        if a.verbose:
            out("= %s" % folder_name)
        return
    out("")
    out(label)
    shown = os.path.relpath(parent, conf["_root"])
    out("  -> %s/%s" % (shown if not shown.startswith("..") else parent, os.path.basename(new_rd)) if folder_changed
        else "  (folder name unchanged)")
    for rel, newrel in dir_pairs:
        out("     [dir] %-40s -> %s" % ("/".join(rel)[:40], "/".join(newrel)))
    for k, old, new in file_changes:
        out("     %-45s -> %s" % (os.path.relpath(old, rd)[:45], os.path.relpath(new, rd)))
    for j in junk_todo:
        out("     %-45s -> (moved to the undo stash, --clean)" % os.path.relpath(j, rd)[:45])
    if not file_changes and not dir_pairs and not folder_changed and not junk_todo:
        out("     names already right; only tags updated (adopted: %d tracks)" % len(need_tags))
    if not cover and imgs:
        flags.append("no clear front cover among %d images: none named cover.jpg" % len(imgs))
    if not imgs:
        flags.append("no artwork in folder")
    for f in flags:
        out("     note: " + f)
    stats["flagged"] += 1 if flags else 0
    stats["changed"] += 1
    stats["folders_renamed"] += 1 if folder_changed else 0
    stats["tracks_renamed"] += sum(1 for k, o, n in file_changes if k == "track")
    stats["extras_renamed"] += sum(1 for k, o, n in file_changes if k == "extra")
    if a.dry_run:
        return
    # ---- real run
    for j in junk_todo:
        stash_junk(j, ops)
    for depth in range(1, 1 + max([len(r) for r, n in dir_pairs] or [0])):
        pairs = []
        for rel, newrel in dir_pairs:
            if len(rel) == depth:
                pairs.append((os.path.join(rd, *newrel[:-1], rel[-1]), os.path.join(rd, *newrel)))
        rename_many(pairs, ops)
    def mapped(old):
        rel = os.path.relpath(old, rd).split(os.sep)
        return os.path.join(rd, *[clean(x) for x in rel[:-1]], rel[-1])
    rename_many([(mapped(old), new) for k, old, new in file_changes], ops)
    if folder_changed:
        rename_many([(rd, new_rd)], ops)
    stats["tags"] += len(need_tags)
    for o, ti, new in need_tags:
        final = os.path.join(new_rd, os.path.relpath(new, rd))
        write_tags(final, info, ti, genre, flags)
        ops.append(dict(op="tagged", path=final))
    for f in flags:
        if f.startswith("could not write"):
            out("     ! " + f)

def stash_junk(p, ops):
    os.makedirs(UNDO_DIR, exist_ok=True)
    stash = os.path.join(UNDO_DIR, STASH_NAME)
    os.makedirs(stash, exist_ok=True)
    n = len(os.listdir(stash)) + 1
    dst = os.path.join(stash, "%05d_%s" % (n, os.path.basename(p)))
    shutil.move(p, dst)
    ops.append(dict(op="rename", old=p, new=dst))

def tidy_loose(job, genre, conf, a, ops, stats):
    flags = []
    set_ctx(genre, path_favourite(os.path.join(job["parent"], "x"), conf["_root"]) or bool(getattr(a, "a_class", False)))
    parent = job["parent"]
    tracks = sorted(job["tracks"], key=lambda t: t["path"])
    name, info = plan_release(tracks, None, flags, job.get("ignore_album", False))
    dest = os.path.join(parent, name)
    multi = any((t["disc"] or 0) > 1 or (t["disctotal"] or 0) > 1 or (t["fn"]["disc"] or 0) > 1 for t in tracks)
    src_inos = {ino(t["path"]) for t in tracks}
    taken, plan = set(), []
    out("")
    out("loose: " + ", ".join(os.path.basename(t["path"]) for t in tracks))
    out("  -> %s/  (new folder next to the file)" % name)
    for i, t in enumerate(tracks, 1):
        newname, new_artist, title = track_name(t, i, multi, flags, info, None)
        new = resolve(os.path.join(dest, newname), taken, src_inos)
        plan.append((t, new, dict(new_artist=new_artist, title=title, num=t["fn"]["num"])))
        out("     %-45s -> %s" % (os.path.basename(t["path"])[:45], os.path.basename(new)))
    for f in flags:
        out("     note: " + f)
    stats["flagged"] += 1 if flags else 0
    stats["changed"] += 1
    stats["loose"] += len(tracks)
    stats["tracks_renamed"] += len(tracks)
    if a.dry_run:
        return
    rename_many([(t["path"], new) for t, new, ti in plan], ops)
    stats["tags"] += len(plan)
    for t, new, ti in plan:
        write_tags(new, info, ti, genre, flags)
        ops.append(dict(op="tagged", path=new))
    for f in flags:
        if f.startswith("could not write"):
            out("     ! " + f)

def tidy_collect(path, root, a, conf, jobs):
    """Turn one PATH argument into jobs. Returns False when refused."""
    rp, rr = os.path.realpath(path), os.path.realpath(root)
    inside = rp == rr or rp.startswith(rr + os.sep)
    if not inside and not a.force:
        out("REFUSED: %s is outside the library root (%s). Use --force to override." % (path, root))
        return False
    parts = [] if (rp == rr or not inside) else os.path.relpath(rp, rr).split(os.sep)
    aclass = a.a_class or any(x.upper() == "_A" for x in parts)
    tagmode = bool(FMT["layout"]) or bool(FMT["genre_from_tags"])
    skip = {x.casefold() for x in conf["tidy_skip"]}
    def tag_genre(p, fallback):
        """When a layout is configured the path is not genre-first: use --genre, else the genre tag, else the path."""
        if not tagmode or a.genre:
            return fallback
        audio = []
        if os.path.isdir(p):
            for r, dirs, files in os.walk(p):
                audio += [os.path.join(r, f) for f in files if os.path.splitext(f)[1].lower() in AUDIO_EXT]
        else:
            audio = [p]
        g = genre_from_tags([read_track(x) for x in sorted(audio)[:20]])
        return g or ""   # no genre tag: leave the genre tag of the files as it is
    def genre_of(depth_parts, is_dir):
        if a.genre:
            return clean(a.genre)
        need = 1 if is_dir else 2
        return clean(depth_parts[0]) if len(depth_parts) >= need else None
    def walk(d, genre, ac):
        loose = []
        for k in sorted(os.listdir(d)):
            p = os.path.join(d, k)
            if os.path.isdir(p):
                if k.startswith(".") or k.lower().endswith(".rtfd"):
                    continue
                if k.casefold() in skip:
                    out("  - skipped (configured tidy_skip): %s" % p)
                    continue
                g = a.genre and clean(a.genre) or genre or clean(k)
                c = classify(p)
                if c == "release":
                    if not (a.genre or genre) and not tagmode:
                        out("  ! release outside any genre folder, skipped (use --genre): %s" % p)
                    else:
                        jobs.append(dict(kind="release", src=p, genre=tag_genre(p, g)))
                elif c == "container":
                    if any(is_audio(os.path.join(p, x)) for x in os.listdir(p)) and " - " in k:
                        out("  ! folder looks like a release but holds several releases, skipped: %s" % p)
                    else:
                        walk(p, genre if (genre or a.genre) else clean(k), ac or k.upper() == "_A")
            elif is_audio(p):
                loose.append(p)
            elif a.clean and (k.lower() in JUNK_NAMES or k.startswith("._")):
                jobs.append(dict(kind="junk", src=p, genre=genre))
        if loose:
            if not genre and not tagmode:
                out("  ! loose tracks outside any genre folder, skipped (use --genre): %s" % d)
            else:
                for j in group_loose(loose, genre, ac):
                    j["parent"] = d
                    if tagmode and not a.genre:
                        j["genre"] = genre_from_tags(j["tracks"]) or ""
                    jobs.append(j)
    if os.path.isdir(path):
        c = classify(path)
        if c == "release":
            g = genre_of(parts, False)
            if not g and not tagmode:
                out("  ! cannot infer a genre for %s (not below a genre folder); use --genre" % path)
                return True
            jobs.append(dict(kind="release", src=path, genre=tag_genre(path, g or "")))
        elif c == "container":
            if any(is_audio(os.path.join(path, x)) for x in os.listdir(path)) and " - " in os.path.basename(path):
                out("  ! folder looks like a release but holds several releases, skipped: %s" % path)
            else:
                walk(path, genre_of(parts, True), aclass)
        else:
            out("  - no audio in %s" % path)
    elif is_audio(path):
        g = genre_of(parts, False)
        if not g and not tagmode:
            out("  ! cannot infer a genre for %s (not below a genre folder); use --genre" % path)
        else:
            for j in group_loose([path], g or "", aclass):
                j["parent"] = os.path.dirname(path)
                if tagmode and not a.genre:
                    j["genre"] = genre_from_tags(j["tracks"]) or ""
                jobs.append(j)
    else:
        out("  ! not found or not audio: %s" % path)
    return True

# ---------------------------------------------------------------- arrange (move releases into a layout tree)
def genre_from_tags(tracks):
    g = mode(t.get("genre_tag") for t in tracks)
    return clean(g) if g else ""

def collect_releases(d, root, skip, found, loose, skipped_multi):
    for k in sorted(os.listdir(d)):
        p = os.path.join(d, k)
        if os.path.isdir(p):
            if k.startswith(".") or k.lower().endswith(".rtfd"):
                continue
            if k.casefold() in skip:
                continue
            c = classify(p)
            if c == "release":
                found.append(p)
            elif c == "container":
                if any(is_audio(os.path.join(p, x)) for x in os.listdir(p)) and " - " in k:
                    skipped_multi.append(p)
                else:
                    collect_releases(p, root, skip, found, loose, skipped_multi)
        elif is_audio(p):
            loose.append(p)

def arrange(paths, conf, a):
    root = conf["_root"]
    layout = FMT["layout"]
    if not layout:
        out("no layout configured: set \"layout\" in %s or use --layout TEMPLATE, e.g. --layout '{year}/{label}/{release}'" % CONF_PATH)
        return 1
    try:
        check_template(layout, LAYOUT_FIELDS, "layout")
    except ValueError as e:
        out("! %s" % e); return 1
    out("ep-tidy ARRANGE %s(%s)" % ("DRY RUN - nothing will be changed " if a.dry_run else "", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
    out("library root: %s  (from %s)" % (root, conf["_root_source"]))
    out("layout: %s" % layout)
    skip = {x.casefold() for x in conf["tidy_skip"]}
    releases, loose, multi = [], [], []
    for p in (paths or [root]):
        p = os.path.abspath(os.path.expanduser(p))
        rp, rr = os.path.realpath(p), os.path.realpath(root)
        if not (rp == rr or rp.startswith(rr + os.sep)) and not a.force:
            out("REFUSED: %s is outside the library root (%s). Use --force to override." % (p, root)); return 2
        if os.path.isdir(p):
            if classify(p) == "release":
                releases.append(p)
            else:
                collect_releases(p, root, skip, releases, loose, multi)
        else:
            out("  ! not a folder: %s" % p)
    for m in multi:
        out("  ! folder looks like a release but holds several releases, skipped: %s" % m)
    if loose:
        out("  ! %d loose track(s) not in a release folder, left alone (run ep-tidy first): %s" % (len(loose), os.path.dirname(loose[0])))
    ops, stats = [], Counter()
    planned = set()      # targets already claimed in this run
    moved_away = set()   # sources that will be moved
    plans = []
    for rd in releases:
        folder_name = os.path.basename(rd)
        audio = []
        for r, dirs, files in os.walk(rd):
            for f in files:
                if os.path.splitext(f)[1].lower() in AUDIO_EXT:
                    audio.append(os.path.join(r, f))
        if not audio:
            continue
        tracks = sorted((read_track(x) for x in audio), key=lambda t: t["path"])
        genre = clean(a.genre) if a.genre else genre_from_tags(tracks)
        fav = path_favourite(rd, root) or bool(a.a_class)
        set_ctx(genre, fav)
        flags = []
        name, info = plan_release(tracks, folder_name, flags)
        release_name = name          # {release} = folder_format result
        segs = layout_segments(layout, info, genre, fav, release_name)
        target = os.path.join(root, *segs)
        plans.append((rd, target, genre))
    # decide
    for rd, target, genre in plans:
        if os.path.normpath(rd) == os.path.normpath(target):
            stats["unchanged"] += 1
            if a.verbose:
                out("= %s" % os.path.relpath(rd, root))
            continue
        # already placed with a clash suffix?
        tb, te = target, ""
        if os.path.dirname(rd) == os.path.dirname(target) and re.fullmatch(re.escape(os.path.basename(target)) + r" \(\d+\)", os.path.basename(rd)):
            stats["unchanged"] += 1
            continue
        final = target
        n = 1
        while (final in planned) or (os.path.lexists(final) and not same_entry(final, rd) and final not in moved_away):
            n += 1
            final = "%s (%d)" % (target, n)
        planned.add(final)
        moved_away.add(rd)
        stats["moved"] += 1
        out("")
        out(os.path.relpath(rd, root))
        out("  -> %s/" % os.path.relpath(final, root))
        if a.dry_run:
            continue
        # create missing parents, logging them
        need = []
        d = os.path.dirname(final)
        while d and not os.path.isdir(d) and d != root:
            need.append(d); d = os.path.dirname(d)
        for d in reversed(need):
            os.mkdir(d)
            ops.append(dict(op="mkdir", path=d))
        os.rename(rd, final)
        ops.append(dict(op="rename", old=rd, new=final))
        # remove folders left empty (never the root), logging them so undo recreates them
        parent = os.path.dirname(rd)
        while parent != root and parent.startswith(root + os.sep) and os.path.isdir(parent):
            if os.listdir(parent):
                break
            os.rmdir(parent)
            ops.append(dict(op="rmdir", path=parent))
            parent = os.path.dirname(parent)
    undo_file = undo_write(ops) if (ops and not a.dry_run) else None
    out("")
    out("summary: %d moved, %d already in place, %d skipped" % (stats["moved"], stats["unchanged"], len(multi)))
    if undo_file:
        out("undo log: %s   (reverse with: ep-tidy --undo %s)" % (undo_file, undo_file))
    return 0

def tidy_undo(spec, dry):
    if spec == "last":
        logs = sorted(f for f in os.listdir(UNDO_DIR) if f.endswith(".json")) if os.path.isdir(UNDO_DIR) else []
        if not logs:
            out("no undo logs in %s" % UNDO_DIR); return 1
        spec = os.path.join(UNDO_DIR, logs[-1])
    spec = os.path.expanduser(spec)
    with open(spec) as fh:
        data = json.load(fh)
    out("ep-tidy UNDO %s(%s)" % ("DRY RUN " if dry else "", spec))
    bad, n = 0, 0
    if dry:
        for op in reversed(data["ops"]):
            if op["op"] == "rename":
                out("  %s -> %s" % (op["new"], op["old"])); n += 1
            elif op["op"] == "rmdir":
                out("  mkdir %s (recreate folder removed by arrange)" % op["path"])
            elif op["op"] == "mkdir":
                out("  rmdir %s (if empty)" % op["path"])
        out("would reverse %d renames (conflicts, if any, are reported on the real undo). Tags are NOT reverted." % n)
        return 0
    for op in reversed(data["ops"]):
        if op["op"] == "rename":
            o, nw = op["old"], op["new"]
            if not os.path.lexists(nw):
                out("  ! missing, skipped: %s" % nw); bad += 1; continue
            if os.path.lexists(o) and not same_entry(o, nw):
                out("  ! target already exists, skipped: %s" % o); bad += 1; continue
            out("  %s -> %s" % (nw, o))
            if not dry:
                os.makedirs(os.path.dirname(o), exist_ok=True)
                if same_entry(o, nw) or os.path.dirname(o) == os.path.dirname(nw):
                    move_safely(nw, o)
                else:
                    shutil.move(nw, o)
            n += 1
        elif op["op"] == "tagged":
            try:   # forget the "done" marker, so a later ep-tidy run treats the files as not yet tidied
                mf = MediaFile(op["path"]); mf.eptidy = None; mf.save()
            except Exception:
                pass
        elif op["op"] == "rmdir":
            d = op["path"]
            if not os.path.isdir(d):
                out("  mkdir %s" % d)
                if not dry:
                    os.makedirs(d)
        elif op["op"] == "mkdir":
            d = op["path"]
            if os.path.isdir(d) and not os.listdir(d):
                out("  rmdir %s" % d)
                if not dry:
                    os.rmdir(d)
            elif os.path.isdir(d):
                out("  ! folder not empty, left: %s" % d); bad += 1
    out("undone: %d renames, %d problems. Tag changes (genre, album artist, label, ...) are NOT reverted." % (n, bad))
    if not dry and not bad:
        os.rename(spec, spec + ".undone")
    return 1 if bad else 0

def main_tidy(argv):
    ap = argparse.ArgumentParser(prog="ep-tidy", description="Tidy music releases IN PLACE under your library root: rename "
                                 "folders/tracks/extras to the standard format and write tags. Never moves a release to another folder.")
    ap.add_argument("paths", nargs="*", help="library root, genre/_A/bucket folder, a release folder or a loose track (default: current folder)")
    ap.add_argument("--dry-run", "-n", action="store_true", help="only show the plan")
    ap.add_argument("--genre", help="override the genre inferred from the path")
    ap.add_argument("--a-class", action="store_true", help="override: treat as favourites/_A (normally any _A folder in the path)")
    ap.add_argument("--clean", action="store_true", help="also move junk files (.DS_Store, Thumbs.db, desktop.ini, .directory) to the undo stash")
    ap.add_argument("--force", action="store_true", help="allow paths outside library_root")
    ap.add_argument("--undo", metavar="FILE", help="reverse the renames of an undo log (FILE or 'last')")
    ap.add_argument("--verbose", "-v", action="store_true", help="also list releases that are already fine")
    ap.add_argument("--arrange", action="store_true", help="move releases into the folder tree given by the layout template")
    ap.add_argument("--layout", metavar="TEMPLATE", help="layout template for --arrange, e.g. '{year}/{label}/{release}'")
    ap.add_argument("--folder-format", metavar="TEMPLATE", help="release folder name template")
    ap.add_argument("--track-format", metavar="TEMPLATE", help="track file name template")
    ap.add_argument("--no-lowercase", action="store_true", help="keep the original case of names")
    ap.add_argument("--root", metavar="DIR", help="your music folder (library root); overrides EP_TIDY_ROOT and the config")
    ap.add_argument("--show-config", action="store_true", help="print the effective configuration and where the root comes from")
    a = ap.parse_args(argv)
    conf = load_conf(a.root, "tidy")
    try:
        setup_formats(conf, a)
        check_template(FMT["folder_format"] or DEFAULT_FOLDER_FORMAT, FOLDER_FIELDS, "folder_format")
        check_template(FMT["track_format"] or DEFAULT_TRACK_FORMAT, TRACK_FIELDS, "track_format")
    except ValueError as e:
        print("ep-tidy: %s" % e); return 1
    if a.show_config:
        show_conf(conf); return 0
    if a.undo:
        return tidy_undo(a.undo, a.dry_run)
    if a.arrange or a.layout:
        return arrange(a.paths, conf, a)
    root = conf["_root"]
    out("ep-tidy %s(%s)" % ("DRY RUN - nothing will be changed " if a.dry_run else "", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
    out("library root: %s  (from %s)" % (root, conf["_root_source"]))
    if not os.path.isdir(root) and not a.force:
        out("library root does not exist: %s (set library_root in %s)" % (root, CONF_PATH)); return 1
    jobs = []
    for p in (a.paths or ["."]):
        p = os.path.abspath(os.path.expanduser(p))
        if not tidy_collect(p, root, a, conf, jobs):
            return 2
    stats, ops, taken_dirs = Counter(), [], set()
    global STASH_NAME
    STASH_NAME = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".removed"
    try:
        for j in jobs:
            try:
                if j["kind"] == "release":
                    tidy_release(j["src"], j["genre"], conf, a, ops, taken_dirs, stats)
                elif j["kind"] == "loose":
                    tidy_loose(j, j["genre"], conf, a, ops, stats)
                elif j["kind"] == "junk":
                    out("  junk: %s -> undo stash" % j["src"])
                    if not a.dry_run:
                        stash_junk(j["src"], ops)
            except Exception as e:
                out("  ! FAILED %s: %s: %s" % (j.get("src") or j.get("origins"), e.__class__.__name__, e)); stats["failed"] += 1
    finally:
        undo_file = undo_write(ops) if (ops and not a.dry_run) else None
    out("")
    out("summary: %d changed, %d already fine, %d folders renamed, %d tracks renamed, %d extra files renamed, "
        "%d loose tracks given a folder, %d with notes, %d failed" % (
            stats["changed"], stats["unchanged"], stats["folders_renamed"], stats["tracks_renamed"],
            stats["extras_renamed"], stats["loose"], stats["flagged"], stats["failed"]))
    if undo_file:
        out("undo log: %s   (reverse with: ep-tidy --undo %s ; tag changes cannot be undone)" % (undo_file, undo_file))
    if not a.dry_run and stats["changed"]:
        os.makedirs(os.path.dirname(CONF_PATH), exist_ok=True)
        with open(os.path.join(os.path.dirname(CONF_PATH), "ep-import.log"), "a") as fh:
            fh.write("\n".join(LOG) + "\n\n")
    return 1 if stats["failed"] else 0

def main():
    if os.path.basename(sys.argv[0]).startswith("ep-tidy") or "--tidy" in sys.argv[1:]:
        return main_tidy([x for x in sys.argv[1:] if x != "--tidy"])
    ap = argparse.ArgumentParser(prog="ep-import", description="Tag, lowercase-rename and file music releases.")
    ap.add_argument("paths", nargs="*", help="release folders, loose tracks, or a folder of releases")
    ap.add_argument("--genre", help="genre folder to file into (required with PATHs)")
    ap.add_argument("--a-class", action="store_true", help="file under the genre's _A (favourites) folder")
    ap.add_argument("--dry-run", "-n", action="store_true", help="only show what would happen")
    ap.add_argument("--no-beets", action="store_true", help="do not register in the beets database")
    ap.add_argument("--folder-format", metavar="TEMPLATE", help="release folder name template")
    ap.add_argument("--track-format", metavar="TEMPLATE", help="track file name template")
    ap.add_argument("--no-lowercase", action="store_true", help="keep the original case of names")
    ap.add_argument("--root", metavar="DIR", help="your music folder (the library copies are filed into); overrides EP_TIDY_ROOT and the config")
    ap.add_argument("--show-config", action="store_true", help="print the effective configuration and where the root comes from")
    a = ap.parse_args()
    conf = load_conf(a.root, "import")
    try:
        setup_formats(conf, a)
        check_template(FMT["folder_format"] or DEFAULT_FOLDER_FORMAT, FOLDER_FIELDS, "folder_format")
        check_template(FMT["track_format"] or DEFAULT_TRACK_FORMAT, TRACK_FIELDS, "track_format")
    except ValueError as e:
        print("ep-import: %s" % e); return 1
    if a.no_beets:
        conf["register_in_beets"] = False
    if a.show_config:
        show_conf(conf); return 0
    dry = a.dry_run
    out("ep-import %s(%s)" % ("DRY RUN - nothing will be changed " if dry else "", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
    out("library: %s" % conf["library"])
    jobs, inbox_mode = [], not a.paths
    if inbox_mode:
        inbox = conf["inbox"]
        out("inbox:   %s" % inbox)
        if not os.path.isdir(inbox):
            out("inbox does not exist; create it with: mkdir -p '%s/<genre>'" % inbox); return 1
        for g in sorted(os.listdir(inbox)):
            gp = os.path.join(inbox, g)
            if g.startswith((".", "_")) or not os.path.isdir(gp):
                continue
            jobs += jobs_from_container(gp, g, False)
    else:
        if not a.genre:
            ap.error("--genre is required when you give paths")
        for p in a.paths:
            p = os.path.abspath(os.path.expanduser(p))
            if os.path.isdir(p):
                c = classify(p)
                if c == "release":
                    jobs.append(dict(kind="release", src=p, genre=a.genre, aclass=a.a_class, origins=[p]))
                elif c == "container":
                    jobs += jobs_from_container(p, a.genre, a.a_class)
                else:
                    out("  ! no audio in %s" % p)
            elif is_audio(p):
                jobs += group_loose([p], a.genre, a.a_class)
            else:
                out("  ! not found or not audio: %s" % p)
    stats = Counter()
    done_dir = os.path.join(conf["inbox"], "_processed", datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    for j in jobs:
        try:
            ok = run_job(j, conf, dry, stats)
        except Exception as e:
            out("  ! FAILED %s: %s: %s" % (j.get("src") or j["origins"], e.__class__.__name__, e)); stats["failed"] += 1
            continue
        if ok and inbox_mode and not dry:
            for o in j["origins"]:
                tgt = os.path.join(done_dir, os.path.relpath(o, conf["inbox"]))
                os.makedirs(os.path.dirname(tgt), exist_ok=True)
                if os.path.exists(o):
                    shutil.move(o, tgt)
    out("")
    out("summary: %d releases, %d tracks, %d extra files, %d with notes, %d failed, %d beets errors%s" % (
        stats["releases"], stats["tracks"], stats["extras"], stats["flagged"], stats["failed"], stats["beets_failed"],
        "" if dry or not inbox_mode else "; inbox originals moved to " + done_dir))
    if not dry:
        os.makedirs(os.path.dirname(CONF_PATH), exist_ok=True)
        with open(os.path.join(os.path.dirname(CONF_PATH), "ep-import.log"), "a") as fh:
            fh.write("\n".join(LOG) + "\n\n")
    return 1 if stats["failed"] else 0

if __name__ == "__main__":
    sys.exit(main())
