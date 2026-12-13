#!/usr/bin/env python3
"""Test suite for ep-tidy / ep-import.

Builds a fake music library with tests/gen_tree.py (tiny silent mp3/flac files with tags),
then runs dry run, real run, second run and undo, plus checks for --clean, refusal outside
library_root, the ep-import copy and inbox modes, and the missing-dependency message.

    python3 tests/run_tests.py            # uses the scripts in the repository root
    EP_PYTHON=/path/to/python python3 tests/run_tests.py

Needs: python3 with mutagen and mediafile, and ffmpeg (to make the silent test files).
Everything happens in a temporary folder; your real library and config are not touched.
"""
import json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "ep-import")
TIDY = os.path.join(ROOT, "ep-tidy")
def _pick_python():
    if os.environ.get("EP_PYTHON"):
        return os.environ["EP_PYTHON"]
    for c in [sys.executable, "/opt/homebrew/opt/beets/libexec/bin/python3", "/usr/local/opt/beets/libexec/bin/python3"]:
        try:
            if subprocess.run([c, "-c", "import mutagen, mediafile"], capture_output=True).returncode == 0:
                return c
        except OSError:
            pass
    sys.exit("tests need a Python with mutagen and mediafile; set EP_PYTHON=/path/to/that/python")

PY = _pick_python()

results = []
def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + name + (("  -- " + detail) if detail and not ok else ""))

def listing(root):
    out = []
    for r, dirs, files in os.walk(root):
        for n in dirs + files:
            out.append(os.path.relpath(os.path.join(r, n), root))
    return sorted(out)


# ---------------------------------------------------------------- root precedence
def test_root(check):
    tmp = tempfile.mkdtemp(prefix="ep-tidy-root-")
    home = os.path.join(tmp, "home")
    os.makedirs(os.path.join(home, ".config", "ep-import"))
    cfg = os.path.join(home, ".config", "ep-import", "config.json")
    base = dict(os.environ, HOME=home, EP_PYTHON=PY)
    base.pop("EP_CONFIG", None); base.pop("EP_TIDY_ROOT", None)
    def show(prog, *args, **extra):
        env = dict(base, **extra)
        p = subprocess.run([PY, prog, "--show-config"] + list(args), env=env, capture_output=True, text=True, cwd=tmp)
        m = re.search(r"effective root: (.*)  \(from (.*)\)$", p.stdout, re.M)
        return (m.group(1), m.group(2)) if m else ("?", p.stdout + p.stderr)
    import re as _re
    default = os.path.join(home, "Music")
    for prog, name in ((TIDY, "ep-tidy"), (SCRIPT, "ep-import")):
        if os.path.exists(cfg):
            os.remove(cfg)
        r = show(prog)
        check("%s: default root is ~/Music" % name, r == (default, "default"), str(r))
        with open(cfg, "w") as fh:
            json.dump({"library_root": os.path.join(tmp, "cfgroot"), "library": os.path.join(tmp, "cfgroot")}, fh)
        r = show(prog)
        check("%s: config root used" % name, r[0] == os.path.join(tmp, "cfgroot") and r[1].startswith("config"), str(r))
        r = show(prog, EP_TIDY_ROOT=os.path.join(tmp, "envroot"))
        check("%s: env overrides config" % name, r == (os.path.join(tmp, "envroot"), "EP_TIDY_ROOT"), str(r))
        r = show(prog, "--root", os.path.join(tmp, "cliroot"), EP_TIDY_ROOT=os.path.join(tmp, "envroot"))
        check("%s: --root overrides env and config" % name, r == (os.path.join(tmp, "cliroot"), "--root"), str(r))
        os.remove(cfg)
        r = show(prog, EP_TIDY_ROOT="~/elsewhere")
        check("%s: env overrides default, ~ expanded" % name, r == (os.path.join(home, "elsewhere"), "EP_TIDY_ROOT"), str(r))
    # --root really changes where ep-tidy works
    lib = os.path.join(tmp, "cliroot")
    os.makedirs(os.path.join(lib, "JAZZ", "Foo - Bar [Lab 1] 2001"))
    outside = os.path.join(tmp, "other")
    os.makedirs(outside)
    env = dict(base)
    p = subprocess.run([PY, TIDY, "--root", lib, "--dry-run", outside], env=env, capture_output=True, text=True, cwd=tmp)
    check("--root: paths outside the chosen root are refused", p.returncode == 2 and "REFUSED" in p.stdout, p.stdout)
    p = subprocess.run([PY, TIDY, "--root", lib, "--dry-run", lib], env=env, capture_output=True, text=True, cwd=tmp)
    check("--root: the chosen root is used", ("library root: %s  (from --root)" % lib) in p.stdout, p.stdout)
    shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- templates, layout and --arrange
def test_layout(check):
    tmp = tempfile.mkdtemp(prefix="ep-tidy-layout-")
    home = os.path.join(tmp, "home")
    lib = os.path.join(tmp, "EPs")
    env = dict(os.environ, HOME=home, EP_PYTHON=PY)
    env.pop("EP_CONFIG", None); env.pop("EP_TIDY_ROOT", None)
    cfg = os.path.join(home, ".config", "ep-import", "config.json")
    def run(*args, cwd=lib, prog=TIDY):
        p = subprocess.run([PY, prog] + list(args), cwd=cwd, env=env, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr
    def setcfg(**kw):
        c = json.load(open(cfg)); c.update(kw); json.dump(c, open(cfg, "w"))
    def fresh():
        subprocess.run([PY, os.path.join(HERE, "gen_tree.py"), tmp], check=True, env=env)
    def dirs():
        return sorted(os.path.relpath(os.path.join(r, d), lib) for r, ds, fs in os.walk(lib) for d in ds)

    # default behaviour unchanged: explicit default templates give the same result as no templates
    fresh(); run()
    default_tree = listing(lib)
    fresh(); run("--folder-format", "{artist} - {title} [{label} {catno}] {year}", "--track-format", "{prefix} - {artist} - {title}")
    check("explicit default templates give the default result", listing(lib) == default_tree)

    # custom folder_format / track_format
    fresh()
    rc, o = run("--folder-format", "{year} - {artist} - {title} [{label} {catno}]", "--dry-run", "JAZZ")
    check("custom folder_format is used", "JAZZ/2019 - the velvet owls - midnight harbour [moonfield mf012]" in o, o)
    run("--folder-format", "{year} - {artist} - {title} [{label} {catno}]", "JAZZ")
    check("custom folder_format applied on disk", os.path.isdir(os.path.join(lib, "JAZZ", "2019 - the velvet owls - midnight harbour [moonfield mf012]")))
    rc, o = run("--folder-format", "{year} - {artist} - {title} [{label} {catno}]", "JAZZ")
    check("custom folder_format is idempotent", "0 changed" in o, o[-300:])
    fresh()
    run("--track-format", "{prefix} {artist} - {title}", "JAZZ/Copper Lanterns - Hollow Pines [Fernwood 004] 2008")
    check("custom track_format is used", os.path.exists(os.path.join(lib, "JAZZ", "copper lanterns - hollow pines [fernwood 004] 2008", "01 copper lanterns - hollow pines.mp3")),
          str(listing(lib)))
    rc, o = run("--track-format", "{prefix} {artist} - {title}", "JAZZ/copper lanterns - hollow pines [fernwood 004] 2008")
    check("custom track_format is idempotent", "0 changed" in o, o[-300:])
    fresh()
    run("--no-lowercase", "JAZZ")
    check("--no-lowercase keeps original case", os.path.isdir(os.path.join(lib, "JAZZ", "The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")), str(dirs()))
    rc, o = run("--folder-format", "{bogus}", "--dry-run")
    check("unknown placeholder is rejected", rc == 1 and "unknown placeholder" in o, o)

    # arrange
    fresh(); run()
    tidied = listing(lib)
    rc, o = run("--arrange", "--dry-run")
    check("--arrange without a layout fails clearly", rc == 1 and "no layout" in o, o)
    rc, o = run("--arrange", "--layout", "{year}/{label}/{release}", "--dry-run")
    check("arrange dry run shows moves", "-> 2019/moonfield/the velvet owls - midnight harbour [moonfield mf012] 2019/" in o, o)
    check("arrange dry run changes nothing", listing(lib) == tidied)
    rc, o = run("--arrange", "--layout", "{year}/{label}/{release}")
    after = listing(lib)
    check("arrange moves releases into year/label/release",
          "2019/moonfield/the velvet owls - midnight harbour [moonfield mf012] 2019/a1 - the velvet owls feat. june ray - lantern.mp3" in after, str(after))
    check("arrange: missing year/label go to placeholders",
          "unknown year/unknown label/june harrow - dreamer/01 - june harrow - dreamer.mp3" in after, str(after))
    check("arrange: clash gets (2)", "2019/moonfield/the velvet owls - midnight harbour [moonfield mf012] 2019 (2)/cover.jpg" in after, str(after))
    check("arrange respects tidy_skip", "MY MUSIC/Project - Demo/01 demo.mp3" in after and "_INBOX/Jazz/Whatever - X/01 x.mp3" in after)
    check("arrange removes folders left empty", not os.path.exists(os.path.join(lib, "JAZZ")) and not os.path.exists(os.path.join(lib, "CLASSICAL")))
    check("arrange keeps audio", sum(1 for f in tidied if f.lower().endswith((".mp3", ".flac"))) == sum(1 for f in after if f.lower().endswith((".mp3", ".flac"))))
    rc, o = run("--arrange", "--layout", "{year}/{label}/{release}")
    check("arrange is idempotent", "0 moved" in o and listing(lib) == after, o[-300:])
    rc, o = run("--dry-run")
    check("plain ep-tidy after arrange leaves arranged releases in place", "0 changed" in o and listing(lib) == after, o[-300:])
    rc, o = run("--undo", "last")
    check("undo of arrange restores the tree", listing(lib) == tidied, str(sorted(set(listing(lib)) ^ set(tidied)))[:300])
    check("undo of arrange removes the layout folders", not os.path.exists(os.path.join(lib, "2019")) and os.path.isdir(os.path.join(lib, "JAZZ")))

    # other layouts
    fresh(); run()
    rc, o = run("--arrange", "--layout", "{artist}/{year} - {title}", "--dry-run")
    check("layout {artist}/{year} - {title}", "-> the velvet owls/2019 - midnight harbour/" in o, o)
    rc, o = run("--arrange", "--layout", "{genre}/{artist}/{release}", "--dry-run")
    check("layout {genre}/{artist}/{release} uses genre tags or unknown", "unknown genre" in o or "/the velvet owls/" in o, o)
    rc, o = run("--arrange", "--layout", "{year}/{release}", "--genre", "jazz", "--dry-run")
    check("layout without label works", "-> 2019/the velvet owls - midnight harbour [moonfield mf012] 2019/" in o, o)
    rc, o = run("--arrange", "--layout", "{year}/{label}", "--dry-run")
    check("layout without {release}: last segment names the release", rc == 0, o)
    # custom placeholder text
    setcfg(unknown_year="no year", unknown_label="no label")
    rc, o = run("--arrange", "--layout", "{year}/{label}/{release}", "--dry-run")
    check("placeholder text is configurable", "no year/no label/june harrow - dreamer/" in o, o)
    # layout from config
    setcfg(layout="{year}/{label}/{release}")
    rc, o = run("--arrange", "--dry-run")
    check("layout from config is used", "layout: {year}/{label}/{release}" in o, o)
    shutil.rmtree(tmp, ignore_errors=True)

def main():
    if not shutil.which("ffmpeg"):
        sys.exit("tests need ffmpeg to generate the silent test files")
    tmp = tempfile.mkdtemp(prefix="ep-tidy-test-")
    home = os.path.join(tmp, "home")
    lib = os.path.join(tmp, "EPs")
    env = dict(os.environ, HOME=home, EP_PYTHON=PY)
    env.pop("EP_CONFIG", None)
    env.pop("EP_TIDY_ROOT", None)
    def run(*args, cwd=lib, prog=TIDY):
        p = subprocess.run([PY, prog] + list(args), cwd=cwd, env=env, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    subprocess.run([PY, os.path.join(HERE, "gen_tree.py"), tmp], check=True, env=env)
    before = listing(lib)

    # dry run
    rc, o = run("--dry-run")
    check("dry run exits 0", rc == 0, o)
    check("dry run reports changes", "14 changed" in o, o[-400:])
    check("dry run changes nothing", listing(lib) == before)
    check("dry run warns about a folder with several releases", "holds several releases, skipped" in o)
    check("dry run skips configured folders", "skipped (configured tidy_skip)" in o)

    # real run
    rc, o = run()
    after = listing(lib)
    check("real run exits 0", rc == 0, o)
    check("real run changed the tree", after != before)
    expect = [
        "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/a1 - the velvet owls feat. june ray - lantern.mp3",
        "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/b1 - the velvet owls - midnight harbour.mp3",
        "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/cover.jpg",
        "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/the velvet owls - midnight harbour [moonfield mf012] 2019 back.jpg",
        "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/the velvet owls - midnight harbour [moonfield mf012] 2019 info.txt",
        "JAZZ/marigold lane feat. sable wren - alameda [tideglass tg04] 2008/a1 - marigold lane feat. sable wren - alameda.flac",
        "JAZZ/copper lanterns - hollow pines [fernwood 004] 2008/02 - copper lanterns - quiet roads.mp3",
        "JAZZ/the paper kites - where's the moon? [lanternglass lg 100] 2010/01 - the paper kites - wheres the moon ?.mp3",
        "JAZZ/va - winter sessions 9 [northgate cd 100] 2008/cd2/2-02 - artist2 - tune 2.mp3",
        "JAZZ/june harrow - dreamer/01 - june harrow - dreamer.mp3",
        "JAZZ/mystery track/01 - mystery track.flac",
        "CLASSICAL/_A/hazel quartet - winter rooms [cedar 12] 2009/01 - hazel quartet - friday letters.mp3",
        "CLASSICAL/A/somebody - else [x 1] 2001/01 - somebody - else.mp3",
        "ROCK/foo - bar [lab 1] 2001/01 - foo - bar.mp3",
        "ROCK/foo - bar [lab 1] 2001/cover.jpg",
        "ROCK/dup - one [lab l 2] 2000/01 - dup - one.mp3",
        "ROCK/dup - one [lab l 2] 2000 (2)/01 - dup - one.mp3",
        "ROCK/the velvet owls - midnight harbour [moonfield mf012] 2019/a1 - the velvet owls feat. june ray - lantern.mp3",
        "ROCK/Various - Pack - Part 1/Sub One/01 - b.mp3",
        "MY MUSIC/Project - Demo/01 demo.mp3",
        "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/.DS_Store",
    ]
    missing = [e for e in expect if e not in after]
    check("expected names after the real run", not missing, "missing: %r" % missing)
    aud = lambda fs: sum(1 for f in fs if f.lower().endswith((".mp3", ".flac")))
    check("no audio file lost", aud(before) == aud(after), "%d vs %d" % (aud(before), aud(after)))
    undo_dir = os.path.join(home, ".config", "ep-import", "undo")
    logs = [f for f in os.listdir(undo_dir) if f.endswith(".json")]
    check("undo log written", len(logs) == 1, str(logs))

    # second run
    rc, o = run()
    check("second run changes nothing", listing(lib) == after and "0 changed" in o, o[-300:])
    rc, o = run("--dry-run", "--verbose")
    check("second dry run: all already fine", "0 changed" in o and listing(lib) == after)

    # marker tag present
    code = ("import sys, mutagen; t = mutagen.File(sys.argv[1]).tags; "
            "print(t.get('TCON'), t.get('TXXX:EPTIDY'))")
    p = subprocess.run([PY, "-c", code, os.path.join(lib, "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/a1 - the velvet owls feat. june ray - lantern.mp3")],
                       capture_output=True, text=True, env=env)
    check("tags written (genre) and EPTIDY marker set", p.stdout.strip() == "jazz 1", p.stdout + p.stderr)

    # --clean
    rel = os.path.join(lib, "JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019")
    rc, o = run("--clean", cwd=rel)
    check("--clean moves junk to the undo stash", not os.path.exists(os.path.join(rel, ".DS_Store")), o)
    rc, o = run("--undo", "last")
    check("undo of --clean restores the junk file", os.path.exists(os.path.join(rel, ".DS_Store")), o)

    # undo the big run
    rc, o = run("--undo", logs[0] and os.path.join(undo_dir, logs[0]))
    check("undo exits 0", rc == 0, o)
    check("undo restores the original tree", listing(lib) == before,
          "diff: %r" % sorted(set(listing(lib)) ^ set(before))[:10])
    rc, o = run("--dry-run")
    check("after undo the release is tidied again", "changed" in o and "0 changed" not in o.split("summary:")[-1], o[-300:])

    # refusal outside library_root
    rc, o = run("--dry-run", os.path.join(tmp, "outside"))
    check("refuses paths outside library_root", rc == 2 and "REFUSED" in o, o)
    rc, o = run("--force", "--genre", "rock", "--dry-run", os.path.join(tmp, "outside"))
    check("--force allows them", rc == 0 and "someone - else" in o, o)

    # ep-import copy mode and inbox mode
    listing_before_import = listing(lib)
    src = os.path.join(tmp, "EPs", "JAZZ")
    rc, o = run("--no-beets", "--genre", "jazz", src, prog=SCRIPT)
    out_lib = os.path.join(tmp, "lib", "jazz")
    check("ep-import copy mode works", rc == 0 and os.path.isdir(out_lib) and len(os.listdir(out_lib)) == 7, o[-400:])
    check("ep-import leaves its source alone", listing(lib) == listing_before_import)
    inbox = os.path.join(tmp, "inbox", "classical", "_A")
    os.makedirs(inbox)
    hazel_src = os.path.join(lib, "CLASSICAL", "_A", "Hazel Quartet - Winter Rooms [Cedar 12] 2009")
    shutil.copytree(hazel_src, os.path.join(inbox, os.path.basename(hazel_src)))
    rc, o = run("--no-beets", prog=SCRIPT)
    check("ep-import inbox mode works", rc == 0 and os.path.isdir(os.path.join(tmp, "lib", "classical", "_A", "hazel quartet - winter rooms [cedar 12] 2009")), o[-400:])

    # ep-tidy on ep-import output is a no-op
    cfg = os.path.join(home, ".config", "ep-import", "config.json")
    c = json.load(open(cfg)); c["library_root"] = os.path.join(tmp, "lib"); json.dump(c, open(cfg, "w"))
    rc, o = run("--dry-run", cwd=os.path.join(tmp, "lib"))
    check("ep-tidy leaves ep-import output unchanged", "0 changed" in o, o[-300:])

    test_root(check)
    test_layout(check)
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d passed, %d failed" % (sum(results), len(results) - sum(results)))
    return 0 if all(results) else 1

if __name__ == "__main__":
    sys.exit(main())
