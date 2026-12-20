"""Shared helpers for the tidy-ep unit tests: tiny silent audio files with tags."""
import json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TEMPLATES = {}


def have_ffmpeg():
    return bool(shutil.which("ffmpeg"))


def _template(ext):
    if ext not in _TEMPLATES:
        d = tempfile.mkdtemp(prefix="tidy-ep-tpl-")
        p = os.path.join(d, "t" + ext)
        args = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono", "-t", "0.2"]
        if ext == ".mp3":
            args += ["-q:a", "9"]
        subprocess.run(args + [p], check=True)
        _TEMPLATES[ext] = p
    return _TEMPLATES[ext]


def mk(path, **tags):
    """Create a silent .mp3/.flac at path with the given mediafile tags."""
    from mediafile import MediaFile
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ext = ".flac" if path.lower().endswith(".flac") else ".mp3"
    shutil.copy(_template(ext), path)
    if tags:
        mf = MediaFile(path)
        for k, v in tags.items():
            setattr(mf, k, v)
        mf.save()
    return path


def touch(path, data="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(data)
    return path


def listing(root):
    out = []
    for r, dirs, files in os.walk(root):
        for n in dirs + files:
            out.append(os.path.relpath(os.path.join(r, n), root))
    return sorted(out)


def tags(path):
    from mediafile import MediaFile
    mf = MediaFile(path)
    return dict(artist=mf.artist, album=mf.album, albumartist=mf.albumartist, label=mf.label, catno=mf.catalognum,
                year=mf.year, genre=mf.genre, title=mf.title)


def small_library(base):
    """Three releases in genre folders plus a loose track; all fictional."""
    lib = os.path.join(base, "music")
    a = os.path.join(lib, "Jazz", "The Velvet Owls - Midnight Harbour (Moonfield 12) VINYL 2019")
    mk(os.path.join(a, "A1 the velvet owls - lantern (feat june ray).mp3"), artist="The Velvet Owls", albumartist="The Velvet Owls",
       album="Midnight Harbour", title="Lantern (feat. June Ray)", label="Moonfield", catalognum="MF012", year=2019, genre="Jazz")
    mk(os.path.join(a, "B1 the velvet owls - midnight harbour.mp3"), artist="The Velvet Owls", albumartist="The Velvet Owls",
       album="Midnight Harbour", title="Midnight Harbour", label="Moonfield", catalognum="MF012", year=2019, genre="Jazz")
    touch(os.path.join(a, "front.jpg"))
    touch(os.path.join(a, ".DS_Store"))
    b = os.path.join(lib, "Electronic", "Copper Lanterns - Hollow Pines")
    mk(os.path.join(b, "01 - Copper Lanterns - Hollow Pines.mp3"), artist="Copper Lanterns", title="Hollow Pines", album="Hollow Pines", genre="Electronic")
    mk(os.path.join(b, "02 - Copper Lanterns - Quiet Roads.mp3"), artist="Copper Lanterns", title="Quiet Roads", album="Hollow Pines", genre="Electronic")
    c = os.path.join(lib, "Electronic", "VA - Winter Sessions 9 [Northgate NG100] 2008")
    for cd in (1, 2):
        mk(os.path.join(c, "CD%d" % cd, "01 - Artist%d - Tune.mp3" % cd), artist="Artist%d" % cd, album="Winter Sessions 9",
           albumartist="Various Artists", title="Tune", track=1, disc=cd, disctotal=2, label="Northgate", catalognum="NG100",
           year=2008, comp=True, genre="Electronic")
    mk(os.path.join(lib, "Folk", "June Harrow - Dreamer.mp3"), artist="June Harrow", title="Dreamer", genre="Folk")
    os.makedirs(os.path.join(lib, "_INBOX", "Whatever - X"))
    mk(os.path.join(lib, "_INBOX", "Whatever - X", "01 x.mp3"), artist="Whatever", title="X")
    return lib


EP_STEM = "A-Inc - Iron EP [Material 012] vinyl 2009"


def ep_library(base):
    """One vinyl EP laid out like a real collection: release-named front/back scans, other scans,
    a PDF, an .nfo, a .cue and the owner's own tracklist .txt."""
    lib = os.path.join(base, "music")
    d = os.path.join(lib, "Minimal", EP_STEM)
    common = dict(artist="A-Inc", albumartist="A-Inc", album="Iron EP", label="Material Series", catalognum="MATERIAL012",
                  year=2009, genre="Minimal")
    mk(os.path.join(d, "A1 a-inc - iron.mp3"), title="Iron", **common)
    mk(os.path.join(d, "B2 a-inc - folk.mp3"), title="Folk", **common)
    touch(os.path.join(d, EP_STEM + " front.jpg"), "front")
    touch(os.path.join(d, EP_STEM + " back.jpg"), "back")
    touch(os.path.join(d, "side a.jpeg"), "side a")
    touch(os.path.join(d, "scan.png"), "scan")
    touch(os.path.join(d, EP_STEM + ".pdf"), "pdf")
    touch(os.path.join(d, "release.nfo"), "nfo")
    touch(os.path.join(d, "iron.cue"), "cue")
    touch(os.path.join(d, "tracklist.txt"), "my tracklist")
    return lib, d


class FakeWeb:
    """A fake opener for tidy_ep.metadata.Http: routes URL substrings to (status, headers, body)."""

    def __init__(self, routes=None):
        self.routes = list(routes or [])
        self.calls = []

    def add(self, needle, status=200, body=None, headers=None, times=None):
        self.routes.append([needle, status, body, headers or {}, times])

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        for r in self.routes:
            needle, status, body, h, times = r
            if needle in url:
                if times is not None:
                    if times <= 0:
                        continue
                    r[4] = times - 1
                if isinstance(body, Exception):
                    raise body
                data = body if isinstance(body, bytes) else json.dumps(body if body is not None else {}).encode()
                return status, h, data
        return 404, {}, b"{}"
