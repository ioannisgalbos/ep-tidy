"""Organiser integration tests: real (tiny, silent) audio files in a temporary folder."""
import json, os, shutil, tempfile, threading, unittest
from unittest import mock

import helpers
from helpers import mk, touch, listing, tags, small_library, FakeWeb
from tidy_ep import engine as E
from tidy_ep import metadata as M
from tidy_ep.formats import FormatSpec
from test_metadata import mb_web, MB_ID

needs_ffmpeg = unittest.skipUnless(helpers.have_ffmpeg(), "needs ffmpeg")
SKIP = ["_INBOX"]


@needs_ffmpeg
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-engine-")
        self.conf = os.path.join(self.tmp, "conf")
        self.lib = small_library(self.tmp)
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_org(self, dry=False, http=None, cancel=None, progress=None, **kw):
        kw.setdefault("skip", SKIP)
        kw.setdefault("formats", FormatSpec.from_preset("label"))
        o = E.Options(source=kw.pop("source", self.lib), dry_run=dry, **kw)
        self.lines = []
        org = E.Organizer(o, log=self.lines.append, conf_dir=self.conf, http=http, cancel=cancel,
                          **({"progress": progress} if progress else {}))
        return org.run()

    @property
    def out(self):
        return "\n".join(self.lines)


class InPlaceTests(Base):
    def test_dry_run_changes_nothing(self):
        before = listing(self.lib)
        res = self.run_org(dry=True)
        self.assertEqual(listing(self.lib), before)
        self.assertEqual(res.stats["changed"], 4)
        self.assertIn("DRY RUN", self.out)
        self.assertIn("-> Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/", self.out)
        self.assertIsNone(res.undo_file)

    def test_by_label_real_run_idempotent_and_undo(self):
        before = listing(self.lib)
        res = self.run_org()
        after = listing(self.lib)
        expect = [
            "Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/A1 - The Velvet Owls feat. June Ray - Lantern.mp3",
            "Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/B1 - The Velvet Owls - Midnight Harbour.mp3",
            "Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 front.jpg",
            "Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/.DS_Store",
            "unknown label/Copper Lanterns - Hollow Pines/01 - Copper Lanterns - Hollow Pines.mp3",
            "Northgate/VA - Winter Sessions 9 [Northgate NG100] 2008/CD1/1-01 - Artist1 - Tune.mp3",
            "Northgate/VA - Winter Sessions 9 [Northgate NG100] 2008/CD2/2-01 - Artist2 - Tune.mp3",
            "unknown label/June Harrow - Dreamer/01 - June Harrow - Dreamer.mp3",
            "_INBOX/Whatever - X/01 x.mp3",
        ]
        missing = [e for e in expect if e not in after]
        self.assertFalse(missing, "missing %r in %r" % (missing, after))
        for gone in ("Jazz", "Electronic", "Folk"):
            self.assertNotIn(gone, after, "empty source folders are removed")
        self.assertTrue(res.undo_file and os.path.exists(res.undo_file))
        t = tags(os.path.join(self.lib, expect[0]))
        self.assertEqual((t["label"], t["catno"], t["year"], t["genre"]), ("Moonfield", "MF012", 2019, "Jazz"))
        # second run: nothing to do
        res2 = self.run_org()
        self.assertEqual(res2.stats["changed"], 0, self.out)
        self.assertEqual(listing(self.lib), after)
        self.assertIsNone(res2.undo_file)
        # undo restores the tree exactly
        self.assertEqual(E.undo("last", log=self.lines.append, conf_dir=self.conf), 0, self.out)
        self.assertEqual(listing(self.lib), before)

    def test_by_genre_and_lowercase(self):
        before = listing(self.lib)
        self.run_org(formats=FormatSpec.from_preset("genre", lowercase=True))
        after = listing(self.lib)
        self.assertIn("jazz/the velvet owls - midnight harbour [moonfield mf012] 2019/a1 - the velvet owls feat. june ray - lantern.mp3", after)
        self.assertIn("electronic/va - winter sessions 9 [northgate ng100] 2008/cd1/1-01 - artist1 - tune.mp3", after)
        self.assertIn("folk/june harrow - dreamer/01 - june harrow - dreamer.mp3", after)
        self.assertEqual(self.run_org(formats=FormatSpec.from_preset("genre", lowercase=True)).stats["changed"], 0, self.out)
        self.assertNotIn("Jazz", after)      # genre folders really lowercased (also on case-insensitive disks)
        self.assertNotIn("CD1", " ".join(after))
        self.assertEqual(E.undo("last", log=self.lines.append, conf_dir=self.conf), 0, self.out)
        self.assertEqual(listing(self.lib), before)

    def test_custom_swapped_formats(self):
        spec = FormatSpec(["<year>", "<label>"], "<release> - <artist> (<catno>)", "<track>. <title> - <artist>")
        self.run_org(formats=spec)
        after = listing(self.lib)
        self.assertIn("2019/Moonfield/Midnight Harbour - The Velvet Owls (MF012)/A1. Lantern - The Velvet Owls feat. June Ray.mp3", after)
        self.assertIn("unknown year/unknown label/Hollow Pines - Copper Lanterns/01. Hollow Pines - Copper Lanterns.mp3", after)
        self.assertEqual(self.run_org(formats=spec).stats["changed"], 0, self.out)

    def test_flat(self):
        self.run_org(formats=FormatSpec.from_preset("flat"))
        self.assertIn("The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 front.jpg", listing(self.lib))

    def test_skip_list(self):
        self.run_org()
        self.assertIn("_INBOX/Whatever - X/01 x.mp3", listing(self.lib))
        self.assertIn("skipped (skip list)", self.out)

    def test_daw_projects_and_app_libraries_left_alone(self):
        proj = os.path.join(self.lib, "Projects", "My Track Project")
        mk(os.path.join(proj, "Samples", "Recorded", "take 1.mp3"), artist="Me", title="Take")
        touch(os.path.join(proj, "My Track.als"))
        lib = os.path.join(self.lib, "Music", "Music Library.musiclibrary")
        mk(os.path.join(lib, "x.mp3"), artist="A", title="B")
        logic = os.path.join(self.lib, "Songs", "Beat.logicx")
        mk(os.path.join(logic, "Media", "Audio Files", "bass.mp3"), artist="Me", title="Bass")
        self.run_org()
        after = listing(self.lib)
        self.assertIn("Projects/My Track Project/Samples/Recorded/take 1.mp3", after)
        self.assertIn("Songs/Beat.logicx/Media/Audio Files/bass.mp3", after)
        self.assertIn("Music/Music Library.musiclibrary/x.mp3", after)
        self.assertIn("app library or music project", self.out)

    def test_clash_gets_number(self):
        dup = os.path.join(self.lib, "Other", "The Velvet Owls - Midnight Harbour (copy)")
        shutil.copytree(os.path.join(self.lib, "Jazz", "The Velvet Owls - Midnight Harbour (Moonfield 12) VINYL 2019"), dup)
        self.run_org()
        after = listing(self.lib)
        self.assertIn("Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 (2)/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 front.jpg", after)
        self.assertEqual(sum(1 for f in after if f.endswith(".mp3")), 10)   # 8 + the 2 copied tracks, none lost
        self.assertEqual(self.run_org().stats["changed"], 0, self.out)

    def test_junk_cleaning_goes_to_stash_and_undo(self):
        self.run_org(clean_junk=True)
        after = listing(self.lib)
        self.assertFalse(any(f.endswith(".DS_Store") for f in after))
        E.undo("last", log=self.lines.append, conf_dir=self.conf)
        self.assertIn("Jazz/The Velvet Owls - Midnight Harbour (Moonfield 12) VINYL 2019/.DS_Store", listing(self.lib))

    def test_no_tags_option(self):
        p = os.path.join(self.lib, "Electronic", "Copper Lanterns - Hollow Pines", "01 - Copper Lanterns - Hollow Pines.mp3")
        self.run_org(write_tags=False)
        t = tags(os.path.join(self.lib, "unknown label", "Copper Lanterns - Hollow Pines", "01 - Copper Lanterns - Hollow Pines.mp3"))
        self.assertIsNone(t["label"])

    def test_one_bad_release_does_not_stop_the_run(self):
        real = E.core.plan_release
        def boom(tracks, folder_name, *a, **k):
            if folder_name and folder_name.startswith("Copper"):
                raise RuntimeError("corrupt file")
            return real(tracks, folder_name, *a, **k)
        with mock.patch.object(E.core, "plan_release", side_effect=boom):
            res = self.run_org()
        self.assertEqual(res.stats["failed"], 1)
        self.assertIn("FAILED", self.out)
        self.assertIn("Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 front.jpg", listing(self.lib))


class TargetTests(Base):
    def test_copy_into_target(self):
        target = os.path.join(self.tmp, "Library")
        before = listing(self.lib)
        src_file = os.path.join(self.lib, "Electronic", "Copper Lanterns - Hollow Pines", "01 - Copper Lanterns - Hollow Pines.mp3")
        src_tags = tags(src_file)
        res = self.run_org(target=target, mode="copy")
        self.assertEqual(listing(self.lib), before, "copy leaves the source alone")
        self.assertEqual(tags(src_file), src_tags, "tags are only written to the copies")
        out = listing(target)
        self.assertIn("Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/A1 - The Velvet Owls feat. June Ray - Lantern.mp3", out)
        self.assertIn("unknown label/June Harrow - Dreamer/01 - June Harrow - Dreamer.mp3", out)
        self.assertFalse(any(f.endswith(".DS_Store") for f in out), "junk is not copied")
        self.assertEqual(self.run_org(target=target, mode="copy").stats["changed"], 0, self.out)
        self.assertEqual(listing(target), out)
        E.undo("last", log=self.lines.append, conf_dir=self.conf)
        self.assertEqual(listing(target), [], "undo removes the copies and the folders it made")
        self.assertEqual(listing(self.lib), before)

    def test_move_into_target_and_undo(self):
        target = os.path.join(self.tmp, "Library")
        before = listing(self.lib)
        self.run_org(target=target, mode="move")
        self.assertEqual(listing(self.lib), ["_INBOX", "_INBOX/Whatever - X", "_INBOX/Whatever - X/01 x.mp3"])
        self.assertIn("Northgate/VA - Winter Sessions 9 [Northgate NG100] 2008/CD2/2-01 - Artist2 - Tune.mp3", listing(target))
        E.undo("last", log=self.lines.append, conf_dir=self.conf)
        self.assertEqual(listing(self.lib), before)

    def test_target_inside_source_is_not_rescanned(self):
        target = os.path.join(self.lib, "Sorted")
        self.run_org(target=target, mode="move")
        res = self.run_org(target=target, mode="move")
        self.assertEqual(res.stats["changed"], 0, self.out)
        self.assertIn("Moonfield", os.listdir(target))

    def test_option_checks(self):
        probs = E.check_options(E.Options(source=os.path.join(self.tmp, "nope"), mode="copy"))
        self.assertTrue(any("does not exist" in p for p in probs))
        self.assertTrue(any("target folder" in p for p in probs))
        self.assertTrue(any("same as the music folder" in p for p in E.check_options(E.Options(source=self.lib, target=self.lib, mode="move"))))
        with self.assertRaises(E.OptionsError):
            self.run_org(formats=FormatSpec(["<bpm>"]))


class CancelProgressTests(Base):
    def test_progress_reported(self):
        seen = []
        self.run_org(dry=True, progress=lambda d, t, l: seen.append((d, t)))
        self.assertEqual(seen[0], (0, 4))
        self.assertEqual(seen[-1], (4, 4))

    def test_cancel_between_releases(self):
        ev = threading.Event()
        def progress(done, total, label):
            if done == 1:
                ev.set()
        before = listing(self.lib)
        res = self.run_org(cancel=ev, progress=progress)
        self.assertTrue(res.cancelled)
        self.assertEqual(res.stats["changed"], 1)
        self.assertIn("cancelled", self.out)
        E.undo("last", log=self.lines.append, conf_dir=self.conf)
        self.assertEqual(listing(self.lib), before)


class MetadataIntegrationTests(Base):
    """Online metadata with the short player names (cover.jpg, info.txt); release names: ReleaseNamingMetadataTests."""
    naming = "short"

    def run_org(self, dry=False, http=None, **kw):
        kw.setdefault("artwork_naming", self.naming)
        return super().run_org(dry=dry, http=http, **kw)

    def web(self):
        w = mb_web()
        # Copper Lanterns - Hollow Pines: found online with label / catno / year / genre
        cid = "22222222-0000-0000-0000-000000000000"
        rel = {"id": cid, "title": "Hollow Pines", "date": "2008-05-01", "country": "GB",
               "artist-credit": [{"name": "Copper Lanterns"}],
               "label-info": [{"catalog-number": "FW004", "label": {"name": "Fernwood"}}],
               "genres": [{"name": "ambient", "count": 2}],
               "media": [{"format": "CD", "tracks": [{"number": "1", "title": "Hollow Pines", "length": 1000},
                                                      {"number": "2", "title": "Quiet Roads", "length": 2000}]}]}
        w.routes.insert(0, ["musicbrainz.org/ws/2/release/?query=release%3A%22Hollow", 200, {"releases": [rel]}, {}, None])
        w.routes.insert(0, ["musicbrainz.org/ws/2/release/" + cid, 200, rel, {}, None])
        w.routes.insert(0, ["coverartarchive.org/release/" + cid, 200, {"images": [
            {"front": True, "image": "https://coverartarchive.org/release/x/9.jpg", "thumbnails": {}},
            {"back": True, "image": "https://coverartarchive.org/release/x/10.jpg", "thumbnails": {}}]}, {}, None])
        return w

    def http(self, w):
        return M.Http(os.path.join(self.conf, "cache"), opener=w, sleep=lambda s: None)

    def meta(self, **kw):
        base = dict(enabled=True, provider="musicbrainz", extra_images=False)
        base.update(kw)
        return M.MetadataOptions(**base)

    def test_fill_tags_cover_info_and_cache(self):
        w = self.web()
        res = self.run_org(dry=True, http=self.http(w), metadata=self.meta())
        self.assertIn("metadata: MusicBrainz match", self.out)
        self.assertIn("-> Fernwood/Copper Lanterns - Hollow Pines [Fernwood FW004] 2008/", self.out)
        self.assertIn("+ cover.jpg", self.out)
        self.assertIn("+ info.txt", self.out)
        calls_after_dry = len(w.calls)
        w2 = self.web()
        res = self.run_org(http=self.http(w2), metadata=self.meta())
        meta_calls = [u for u, h in w2.calls if "/ws/2/" in u]
        self.assertEqual(meta_calls, [], "the real run reuses the Dry Run's cached lookups")
        rel = os.path.join(self.lib, "Fernwood", "Copper Lanterns - Hollow Pines [Fernwood FW004] 2008")
        self.assertTrue(os.path.exists(os.path.join(rel, "cover.jpg")))
        with open(os.path.join(rel, "info.txt")) as fh:
            info = fh.read()
        self.assertIn("Label:    Fernwood", info)
        self.assertIn("Quiet Roads", info)
        t = tags(os.path.join(rel, "01 - Copper Lanterns - Hollow Pines.mp3"))
        self.assertEqual((t["label"], t["catno"], t["year"], t["genre"]), ("Fernwood", "FW004", 2008, "Electronic"),
                         "existing genre tag is kept; only missing fields are filled")
        # the velvet owls already have a cover: none downloaded, but info.txt written
        vo = os.path.join(self.lib, "Moonfield", "The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")
        with open(os.path.join(vo, "cover.jpg")) as fh:
            self.assertEqual(fh.read(), "x")
        self.assertTrue(os.path.exists(os.path.join(vo, "info.txt")))
        # rerun: nothing changes
        res3 = self.run_org(http=self.http(self.web()), metadata=self.meta())
        self.assertEqual(res3.stats["changed"], 0, self.out)
        # undo removes downloaded files too
        E.undo("last", log=self.lines.append, conf_dir=self.conf)
        self.assertFalse(os.path.exists(os.path.join(self.lib, "Fernwood")))

    def test_selective_fetch(self):
        w = self.web()
        self.run_org(http=self.http(w), metadata=self.meta(fetch_cover=False, write_info=False, tag_fields=("year",)))
        rel = os.path.join(self.lib, "unknown label", "Copper Lanterns - Hollow Pines 2008")
        self.assertTrue(os.path.isdir(rel), listing(self.lib))
        self.assertFalse(os.path.exists(os.path.join(rel, "cover.jpg")))
        self.assertFalse(os.path.exists(os.path.join(rel, "info.txt")))
        self.assertFalse(any("coverartarchive" in u for u, h in w.calls))

    def test_extra_images(self):
        w = self.web()
        self.run_org(http=self.http(w), metadata=self.meta(extra_images=True))
        rel = os.path.join(self.lib, "Fernwood", "Copper Lanterns - Hollow Pines [Fernwood FW004] 2008")
        self.assertTrue(os.path.exists(os.path.join(rel, "cover.jpg")))
        self.assertTrue(os.path.exists(os.path.join(rel, "back.jpg")), "the online back cover is named like one")
        self.assertEqual(self.run_org(http=self.http(self.web()), metadata=self.meta(extra_images=True)).stats["changed"], 0, self.out)

    def test_network_failure_does_not_stop_the_run(self):
        w = FakeWeb()
        w.add("musicbrainz.org", body=OSError("offline"))
        res = self.run_org(http=self.http(w), metadata=self.meta())
        self.assertEqual(res.stats["failed"], 0)
        self.assertEqual(res.stats["changed"], 4)
        self.assertIn("lookup failed", self.out)

    def test_users_info_txt_is_never_overwritten(self):
        a = os.path.join(self.lib, "Electronic", "Copper Lanterns - Hollow Pines")
        touch(os.path.join(a, "info.txt"), "my own notes")
        self.run_org(http=self.http(self.web()), metadata=self.meta())
        rel = os.path.join(self.lib, "Fernwood", "Copper Lanterns - Hollow Pines [Fernwood FW004] 2008")
        names = os.listdir(rel)
        mine = [n for n in names if n.endswith("info.txt") and n != "info.txt"]
        self.assertEqual(len(mine), 1, names)
        with open(os.path.join(rel, mine[0])) as fh:
            self.assertEqual(fh.read(), "my own notes")


class SplitBracketTests(unittest.TestCase):
    def test_split(self):
        self.assertEqual(E.split_bracket("Fernwood 004"), ("Fernwood", "004"))
        self.assertEqual(E.split_bracket("MF012"), ("", "MF012"))
        self.assertEqual(E.split_bracket("Moonfield"), ("Moonfield", ""))
        self.assertEqual(E.split_bracket("Northgate CD 100"), ("Northgate", "CD 100"))


@needs_ffmpeg
class TagCleanupTests(Base):
    """Cases from a real run on a small vinyl EP collection (2026-12-20)."""

    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.tmp, "MINIMALS")
        os.makedirs(self.src)
        # a container folder (release subfolder + loose tracks), like the user's MINIMALS folder
        mk(os.path.join(self.src, "Other - Thing", "01 - Other - Thing.mp3"), artist="Other", album="Thing", title="Thing")
        self.dst = os.path.join(self.tmp, "out")

    def run_case(self):
        return self.run_org(source=self.src, target=self.dst, mode="copy",
                            formats=FormatSpec.from_preset("label", lowercase=True))

    def test_dj_bpm_camelot_suffix_removed(self):
        d = os.path.join(self.src, "adultnapper - juror no 9 [am 26] 2007")
        mk(os.path.join(d, "01-adultnapper_-_juror_no_9.mp3"), artist="Adultnapper", album="Juror No 9",
           title="Juror No. 9 - 124 - 8A", track=1, year=2007)
        self.run_case()
        after = listing(self.dst)
        self.assertTrue(any(f.endswith("01 - adultnapper - juror no. 9.mp3") for f in after), after)

    def test_dj_suffix_patterns_are_strict(self):
        from tidy_ep import core
        for t, want in [("juror no. 9 - 124 - 8a", "juror no. 9"), ("x - 128 - 11B", "x"), ("x (124 - 8A)", "x"),
                        ("x [124 - 8a]", "x"), ("x - 8a - 124", "x"), ("x - 2008 - 8a", "x - 2008 - 8a"),
                        ("juror no. 9", "juror no. 9"), ("x - 124", "x - 124"), ("x - 45 - 8a", "x - 45 - 8a"),
                        ("x - 124 - 13a", "x - 124 - 13a"), ("song - 100 - 8a extra", "song - 100 - 8a extra")]:
            self.assertEqual(core.strip_dj_suffix(t), want, t)

    def test_artist_trailing_dot_aligned_with_release(self):
        d = os.path.join(self.src, "a-inc - iron ep [material 012] vinyl 2009")
        mk(os.path.join(d, "b2 a-inc - folk.mp3"), artist="A-Inc.", albumartist="A-Inc", album="Iron EP",
           title="Folk", label="Material Series", catalognum="Material012", year=2009)
        self.run_case()
        after = listing(self.dst)
        self.assertIn("material series/a-inc - iron ep [material series material012] 2009/b2 - a-inc - folk.mp3", after)

    def test_artist_trailing_dot_keeps_feat(self):
        from tidy_ep import core
        info = dict(artist="a-inc", va=False)
        t = dict(path="/x/b2 a-inc - folk.mp3", ext=".mp3", artist="A-Inc. feat. Someone", albumartist="A-Inc",
                 title="Folk", track=0, disc=0, tag_side=None,
                 fn=dict(side="b2", disc=None, num=None, artist="a-inc", title="folk"), has_tags=True)
        old = dict(core.FMT)
        try:
            core.FMT["lowercase"] = True
            prefix, artist, title, _ = core.track_fields(t, 1, False, [], info, "")
        finally:
            core.FMT.clear(); core.FMT.update(old)
        self.assertEqual(artist, "a-inc feat. someone")

    def test_loose_remix_keeps_its_ep_album(self):
        mk(os.path.join(self.src, "dapayk solo - marek stolpert from karaoke to stardom remix.mp3"),
           artist="Dapayk Solo", title="Marek Stolpert From Karaoke To Stardom Remix",
           album="Impulsion Parasite Remixes Part 2 Vinyl", track=2)
        self.run_case()
        after = listing(self.dst)
        self.assertTrue(any("impulsion parasite remixes part 2" in f and f.endswith(".mp3") for f in after), after)
        self.assertNotIn("does not match this track", self.out)
        self.assertTrue(any(f.endswith("02 - dapayk solo - marek stolpert from karaoke to stardom remix.mp3") for f in after), after)

    def test_loose_track_from_compilation_still_named_after_track(self):
        mk(os.path.join(self.src, "June Harrow - Dreamer.mp3"), artist="June Harrow", title="Dreamer",
           album="Some Other Compilation", year=2005)
        mk(os.path.join(self.src, "Ann Lee - Night.mp3"), artist="Ann Lee", albumartist="Various Artists",
           title="Night", album="Winter Vibes", year=2004)
        self.run_case()
        after = listing(self.dst)
        self.assertIn("unknown label/june harrow - dreamer/01 - june harrow - dreamer.mp3", after)
        self.assertNotIn("some other compilation", " ".join(after))
        self.assertNotIn("winter vibes", " ".join(after))
        self.assertIn("does not match this track", self.out)


if __name__ == "__main__":
    unittest.main()
