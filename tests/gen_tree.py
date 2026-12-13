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

    g = D("JAZZ")
    # vinyl sides, feat. in the title
    a = g + "/The Velvet Owls - Midnight Harbour [Moonfield 12] VINYL 2019"
    mk(a + "/A1 the velvet owls - lantern (feat june ray).mp3", artist="the velvet owls", albumartist="the velvet owls", album="Midnight Harbour", title="Lantern (feat. June Ray)", label="Moonfield", catalognum="MF012", year=2019)
    mk(a + "/B1 the velvet owls - midnight harbour.mp3", artist="the velvet owls", albumartist="the velvet owls", album="Midnight Harbour", title="Midnight Harbour", label="Moonfield", catalognum="MF012", year=2019)
    touch(a + "/the velvet owls - midnight harbour [moonfield 12] vinyl 2019.jpg")
    touch(a + "/the velvet owls - midnight harbour [moonfield 12] vinyl 2019 back.jpg")
    touch(a + "/info.txt")
    touch(a + "/.DS_Store")
    # no label tags: bracket from the folder name
    r = g + "/Copper Lanterns - Hollow Pines [Fernwood 004] 2008"
    mk(r + "/01 - Copper Lanterns - Hollow Pines.mp3", artist="Copper Lanterns", title="Hollow Pines", album="Hollow Pines")
    mk(r + "/02 - Copper Lanterns - Quiet Roads.mp3", artist="Copper Lanterns", title="Quiet Roads", album="Hollow Pines")
    touch(r + "/Cover.JPG")
    touch(r + "/Thumbs.db")
    # feat. artist and an NFD folder name
    pn = unicodedata.normalize("NFD", "Marigold Lane feat Sable Wren - Alameda [tideglass 04] VINYL 2008")
    p = g + "/" + pn
    mk(p + "/A1 marigold lane - alameda.flac", artist="Marigold Lane feat. Sable Wren", album="Alameda", title="Alameda", year=2008, label="tideglass", catalognum="TG04")
    mk(p + "/B1 marigold lane - alameda (dub).flac", artist="Marigold Lane feat. Sable Wren", album="Alameda", title="Alameda (Dub)", year=2008, label="tideglass", catalognum="TG04")
    touch(p + "/" + pn + " back.jpg")
    touch(p + "/" + pn + " cover back.jpg")
    touch(p + "/" + pn + ".jpg")
    # apostrophe and question mark
    f = g + "/The Paper Kites - Where's the Moon? [Lanternglass 100] 2010"
    mk(f + "/01 The Paper Kites - Wheres the moon ?.mp3", artist="The Paper Kites", albumartist="The Paper Kites", album="Where's the Moon?", title="Wheres the moon ?", label="Lanternglass", catalognum="LG 100", year=2010)
    touch(f + "/folder.jpg")
    # loose files
    mk(g + "/June Harrow - Dreamer.mp3", artist="June Harrow", title="Dreamer", album="Some Other Compilation", year=2005)
    mk(g + "/mystery track.flac")
    # various artists, multi disc
    k = g + "/VA - Winter Sessions 9 [Northgate 100] 2008"
    for cd in (1, 2):
        for n in (1, 2):
            mk(k + "/CD%d/%02d - Artist%d - Tune %d.mp3" % (cd, n, cd, n), artist="Artist%d" % cd, album="Winter Sessions 9", albumartist="Various Artists",
               title="Tune %d" % n, track=n, disc=cd, disctotal=2, label="Northgate", catalognum="NORTHGATE CD 100", year=2008, comp=True)
    touch(k + "/CD1/CD1.JPG")
    # _A folder and an A bucket
    mk(D("CLASSICAL", "_A", "Hazel Quartet - Winter Rooms [Cedar 12] 2009", "01 Hazel Quartet - Friday Letters.mp3"), artist="Hazel Quartet", albumartist="Hazel Quartet", album="Winter Rooms", title="Friday Letters", label="Cedar", catalognum="Cedar 12", year=2009)
    mk(D("CLASSICAL", "A", "Somebody - Else [X 1] 2001", "01 - Somebody - Else.mp3"), artist="Somebody", album="Else", title="Else", label="X", catalognum="X 1", year=2001)
    h = D("ROCK")
    # already formatted
    af = h + "/the velvet owls - midnight harbour [moonfield mf012] 2019"
    mk(af + "/a1 - the velvet owls feat. june ray - lantern.mp3", artist="the velvet owls feat. june ray", albumartist="the velvet owls", album="midnight harbour", title="lantern", label="moonfield", catalognum="mf012", year=2019)
    mk(af + "/b1 - the velvet owls - midnight harbour.mp3", artist="the velvet owls", albumartist="the velvet owls", album="midnight harbour", title="midnight harbour", label="moonfield", catalognum="mf012", year=2019)
    touch(af + "/cover.jpg")
    touch(af + "/the velvet owls - midnight harbour [moonfield mf012] 2019 back.jpg")
    # old lowercase name without label: still upgraded
    mk(h + "/silver arcade - night drive 2021/01 silver arcade - night drive.mp3", artist="Silver Arcade", albumartist="Silver Arcade", album="Night Drive", title="Night Drive", label="Glasshouse", catalognum="GLH 1", year=2021)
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
    mk(D("_INBOX", "Jazz", "Whatever - X/01 x.mp3"), artist="w", title="x")
    touch(h + "/.DS_Store")
    touch(R + "/.DS_Store")
    # outside the library root
    mk(T + "/outside/Someone - Else [A 1] 2000/01 - Someone - Else.mp3", artist="Someone", album="Else", title="Else")
    return T

if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="ep-tidy-tree-")
    build(os.path.abspath(base))
    print("fake library built in", os.path.abspath(base))
