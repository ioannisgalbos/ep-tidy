#!/usr/bin/env python3
"""Build a fake music library that mimics real release folder names, for the tests.

    python3 tests/gen_tree.py [BASE]      BASE defaults to a new temporary folder

Creates BASE/EPs (the fake library), BASE/outside (a release outside the library root),
and BASE/home/.config/ep-import/config.json pointing at them. Audio files are 0.3 s of
silence made with ffmpeg. Needs ffmpeg and mediafile.
"""
import os, shutil, subprocess, sys, tempfile, unicodedata

try:
    from mediafile import MediaFile
except ImportError:
    sys.exit("gen_tree.py needs mediafile: pip install mediafile mutagen")

def build(T):
    shutil.rmtree(T, ignore_errors=True)
    os.makedirs(T + "/home/.config/ep-import")
    R = T + "/EPs"
    os.makedirs(R)
    with open(T + "/home/.config/ep-import/config.json", "w") as fh:
        fh.write('{"library_root": "%s", "inbox": "%s/inbox", "library": "%s/lib", "register_in_beets": false}' % (R, T, T))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono", "-t", "0.3", "-q:a", "9", T + "/b.mp3"], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono", "-t", "0.3", T + "/b.flac"], check=True)

    def mk(path, **tags):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        ext = os.path.splitext(path)[1].lower()
        shutil.copy(T + "/b" + (".flac" if ext == ".flac" else ".mp3"), path)
        if tags:
            mf = MediaFile(path)
            for k, v in tags.items():
                setattr(mf, k, v)
            mf.save()

    def touch(path, data="x"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(data)

    def D(*p):
        return os.path.join(R, *p)

    g = D("TECHNO")
    # vinyl sides, feat. in the title
    a = g + "/ARK - Arkpocalypse Now [Perlon 79] VINYL 2010"
    mk(a + "/A1 ark - puince (feat lippie).mp3", artist="ark", albumartist="ark", album="Arkpocalypse Now", title="Puince (feat. Lippie)", label="Perlon", catalognum="PERL79CD", year=2010)
    mk(a + "/B1 ark - arkpocalypse now.mp3", artist="ark", albumartist="ark", album="Arkpocalypse Now", title="Arkpocalypse Now", label="Perlon", catalognum="PERL79CD", year=2010)
    touch(a + "/ark - arkpocalypse now [perlon 79] vinyl 2010.jpg")
    touch(a + "/ark - arkpocalypse now [perlon 79] vinyl 2010 back.jpg")
    touch(a + "/info.txt")
    touch(a + "/.DS_Store")
    # no label tags: bracket from the folder name
    r = g + "/Robag Wruhme - Wuppdeckmischmampflux [Pampa 004] 2008"
    mk(r + "/01 - Robag Wruhme - Wuppdeckmischmampflux.mp3", artist="Robag Wruhme", title="Wuppdeckmischmampflux", album="Wuppdeckmischmampflux")
    mk(r + "/02 - Robag Wruhme - Kleine Kaiser.mp3", artist="Robag Wruhme", title="Kleine Kaiser", album="Wuppdeckmischmampflux")
    touch(r + "/Cover.JPG")
    touch(r + "/Thumbs.db")
    # feat. artist and an NFD folder name
    pn = unicodedata.normalize("NFD", "Prompt feat Onuba - Albaic\u00edn [7noise 04] VINYL 2008")
    p = g + "/" + pn
    mk(p + "/A1 prompt - albaicin.flac", artist="Prompt feat. Onuba", album="Albaic\u00edn", title="Albaic\u00edn", year=2008, label="7noise", catalognum="7NOISE04")
    mk(p + "/B1 prompt - albaicin (dub).flac", artist="Prompt feat. Onuba", album="Albaic\u00edn", title="Albaic\u00edn (Dub)", year=2008, label="7noise", catalognum="7NOISE04")
    touch(p + "/" + pn + " back.jpg")
    touch(p + "/" + pn + " cover back.jpg")
    touch(p + "/" + pn + ".jpg")
    # apostrophe and question mark
    f = g + "/Roman Fl\u00fcgel - Geht's Noch? [Playhouse 100] 2010"
    mk(f + "/01 Roman Fl\u00fcgel - Gehts noch ?.mp3", artist="Roman Fl\u00fcgel", albumartist="Roman Fl\u00fcgel", album="Geht's Noch?", title="Gehts noch ?", label="Playhouse", catalognum="PLAY 100", year=2010)
    touch(f + "/folder.jpg")
    # loose files
    mk(g + "/Alex Smoke - Dreamer.mp3", artist="Alex Smoke", title="Dreamer", album="Some Other Compilation", year=2005)
    mk(g + "/mystery track.flac")
    # various artists, multi disc
    k = g + "/VA - Kompakt Total 9 [Kompakt 100] 2008"
    for cd in (1, 2):
        for n in (1, 2):
            mk(k + "/CD%d/%02d - Artist%d - Tune %d.mp3" % (cd, n, cd, n), artist="Artist%d" % cd, album="Total 9", albumartist="Various Artists",
               title="Tune %d" % n, track=n, disc=cd, disctotal=2, label="Kompakt", catalognum="KOMPAKT CD 100", year=2008, comp=True)
    touch(k + "/CD1/CD1.JPG")
    # _A folder and an A bucket
    mk(D("DEEP HOUSE", "_A", "Lawrence - Lowlights [Dial 12] 2009", "01 Lawrence - Friday's Child.mp3"), artist="Lawrence", albumartist="Lawrence", album="Lowlights", title="Friday's Child", label="Dial", catalognum="Dial 12", year=2009)
    mk(D("DEEP HOUSE", "A", "Somebody - Else [X 1] 2001", "01 - Somebody - Else.mp3"), artist="Somebody", album="Else", title="Else", label="X", catalognum="X 1", year=2001)
    h = D("HOUSE")
    # already formatted
    af = h + "/ark - arkpocalypse now [perlon perl79cd] 2010"
    mk(af + "/a1 - ark feat. lippie - puince.mp3", artist="ark feat. lippie", albumartist="ark", album="arkpocalypse now", title="puince", label="perlon", catalognum="perl79cd", year=2010)
    mk(af + "/b1 - ark - arkpocalypse now.mp3", artist="ark", albumartist="ark", album="arkpocalypse now", title="arkpocalypse now", label="perlon", catalognum="perl79cd", year=2010)
    touch(af + "/cover.jpg")
    touch(af + "/ark - arkpocalypse now [perlon perl79cd] 2010 back.jpg")
    # old lowercase name without label: still upgraded
    mk(h + "/chymera - perception 2021/01 chymera - perception.mp3", artist="Chymera", albumartist="Chymera", album="Perception", title="Perception", label="Aiu", catalognum="AIU 1", year=2021)
    # case-only rename (folder and files)
    mk(h + "/Foo - Bar [Lab 1] 2001/01 - Foo - Bar.MP3", artist="Foo", albumartist="Foo", album="Bar", title="Bar", label="Lab", catalognum="Lab 1", year=2001)
    touch(h + "/Foo - Bar [Lab 1] 2001/COVER.JPG")
    # name clash: two folders end up with the same release name
    for nm in ("Dup - One (copy)", "Dup - One"):
        mk(h + "/" + nm + "/01 - Dup - One.mp3", artist="Dup", albumartist="Dup", album="One", title="One", label="Lab", catalognum="L 2", year=2000)
    # a folder named like a release that holds several releases
    mk(h + "/Various - Pack - Part 1/01 - a.mp3", artist="x", title="a")
    mk(h + "/Various - Pack - Part 1/Sub One/01 - b.mp3", artist="y", title="b")
    mk(h + "/Various - Pack - Part 1/Sub Two/01 - c.mp3", artist="z", title="c")
    # skipped by tidy_skip
    mk(D("MY MUSIC", "Project - Demo/01 demo.mp3"), artist="me", title="demo")
    mk(D("_INBOX", "House", "Whatever - X/01 x.mp3"), artist="w", title="x")
    touch(h + "/.DS_Store")
    touch(R + "/.DS_Store")
    # outside the library root
    mk(T + "/outside/Someone - Else [A 1] 2000/01 - Someone - Else.mp3", artist="Someone", album="Else", title="Else")
    return T

if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="ep-tidy-tree-")
    build(os.path.abspath(base))
    print("fake library built in", os.path.abspath(base))
