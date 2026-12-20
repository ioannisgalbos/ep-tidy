"""Uniform artwork / info naming, removing non-essential extras, and not downloading artwork a release already has."""
import os, shutil, tempfile, unittest

import helpers
from helpers import listing, small_library, ep_library, touch, EP_STEM
from tidy_ep import engine as E
from tidy_ep import metadata as M
from tidy_ep import config as cfg
from tidy_ep.formats import FormatSpec
from test_metadata import mb_web, MB_ID

needs_ffmpeg = unittest.skipUnless(helpers.have_ffmpeg(), "needs ffmpeg")
REL = "A-Inc - Iron EP [Material Series MATERIAL012] 2009"
DEST = "Material Series/" + REL


class NamingUnitTests(unittest.TestCase):
    def test_release_names(self):
        n = E.artwork_name
        self.assertEqual(n("release", "X - Y", "front", ".jpg"), "X - Y front.jpg")
        self.assertEqual(n("release", "X - Y", "back", ".png"), "X - Y back.png")
        self.assertEqual(n("release", "X - Y", "other", ".jpg", 0, "side a"), "X - Y side a.jpg")
        self.assertEqual(n("release", "X - Y", "other", ".jpg", 2), "X - Y 02.jpg")
        self.assertEqual(n("release", "X - Y", "extra", ".jpg", 3), "X - Y 03.jpg")
        self.assertEqual(n("release", "X - Y", "info"), "X - Y info.txt")

    def test_short_names(self):
        n = E.artwork_name
        self.assertEqual(n("short", "X - Y", "front", ".jpg"), "cover.jpg")
        self.assertEqual(n("short", "X - Y", "back", ".jpg"), "back.jpg")
        self.assertEqual(n("short", "X - Y", "other", ".jpg", 0, "inlay"), "inlay.jpg")
        self.assertEqual(n("short", "X - Y", "extra", ".jpg", 2), "artwork-02.jpg")
        self.assertEqual(n("short", "X - Y", "info"), "info.txt")

    def test_image_roles(self):
        r = E.image_role
        self.assertEqual(r(EP_STEM + " back", EP_STEM), ("back", ""))
        self.assertEqual(r("cover back", "x"), ("back", ""))
        self.assertEqual(r("side a", "x"), ("other", "side a"))
        self.assertEqual(r("artwork-02", "x"), ("other", ""))
        self.assertEqual(r("scan", "x"), ("other", ""))
        self.assertEqual(r(REL + " 02", REL), ("other", ""), "our own numbered names stay generic (idempotent)")
        self.assertEqual(r(REL + " side a", REL), ("other", "side a"))

    def test_essential_files(self):
        for p in ("a.mp3", "a.FLAC", "a.jpg", "a.JPEG", "a.png", "a.webp", "a.gif", "a.bmp", "a.tif", "a.tiff", "info.txt"):
            self.assertTrue(E.is_essential(p), p)
        for p in ("a.pdf", "a.nfo", "a.m3u", "a.m3u8", "a.sfv", "a.log", "a.cue", "a.url", ".DS_Store", "Thumbs.db"):
            self.assertFalse(E.is_essential(p), p)

    def test_defaults(self):
        self.assertEqual(E.Options(source="x").artwork_naming, "release")
        self.assertFalse(E.Options(source="x").keep_only_essential)
        self.assertEqual(cfg.Settings().artwork_naming, "release")
        self.assertFalse(cfg.Settings().keep_only_essential)
        self.assertEqual(cfg.Settings.from_dict({"artwork_naming": "bogus"}).artwork_naming, "release")
        self.assertEqual(cfg.Settings.from_dict({"artwork_naming": "short", "keep_only_essential": 1}).to_dict()["artwork_naming"], "short")
        self.assertTrue(cfg.Settings.from_dict({"keep_only_essential": 1}).keep_only_essential)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertTrue(any("artwork naming" in p for p in E.check_options(E.Options(source=tmp, artwork_naming="odd"))))


@needs_ffmpeg
class EPBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-art-")
        self.conf = os.path.join(self.tmp, "conf")
        self.lib, self.src = ep_library(self.tmp)
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_org(self, dry=False, http=None, **kw):
        kw.setdefault("formats", FormatSpec.from_preset("label"))
        o = E.Options(source=kw.pop("source", self.lib), dry_run=dry, **kw)
        self.lines = []
        return E.Organizer(o, log=self.lines.append, conf_dir=self.conf, http=http).run()

    def undo(self):
        self.assertEqual(E.undo("last", log=self.lines.append, conf_dir=self.conf), 0, self.out)

    @property
    def out(self):
        return "\n".join(self.lines)

    def files(self, root=None):
        d = os.path.join(root or self.lib, DEST)
        return sorted(os.listdir(d))


class ArtworkNamingTests(EPBase):
    def test_release_naming_is_the_default_idempotent_and_undoable(self):
        before = listing(self.lib)
        res = self.run_org()   # no artwork_naming given: the release-style default
        self.assertEqual(res.stats["changed"], 1, self.out)
        self.assertEqual(self.files(), sorted([
            "A1 - A-Inc - Iron.mp3", "B2 - A-Inc - Folk.mp3",
            REL + " front.jpg", REL + " back.jpg", REL + " side a.jpg", REL + " 02.png",
            REL + " tracklist.txt", REL + ".pdf", REL + ".nfo", REL + ".cue"]))
        with open(os.path.join(self.lib, DEST, REL + " front.jpg")) as fh:
            self.assertEqual(fh.read(), "front")
        with open(os.path.join(self.lib, DEST, REL + " back.jpg")) as fh:
            self.assertEqual(fh.read(), "back")
        after = listing(self.lib)
        res2 = self.run_org()
        self.assertEqual(res2.stats["changed"], 0, self.out)
        self.assertEqual(listing(self.lib), after)
        self.undo()
        self.assertEqual(listing(self.lib), before)

    def test_short_naming_idempotent_and_undoable(self):
        before = listing(self.lib)
        self.run_org(artwork_naming="short")
        self.assertEqual([n for n in self.files() if not n.endswith((".mp3", ".pdf", ".nfo", ".cue", ".txt"))],
                         sorted(["cover.jpg", "back.jpg", "side a.jpg", "artwork-02.png"]))
        after = listing(self.lib)
        self.assertEqual(self.run_org(artwork_naming="short").stats["changed"], 0, self.out)
        self.assertEqual(listing(self.lib), after)
        self.undo()
        self.assertEqual(listing(self.lib), before)

    def test_switching_naming_back_and_forth(self):
        self.run_org(artwork_naming="short")
        self.run_org(artwork_naming="release")
        imgs = [n for n in self.files() if n.endswith((".jpg", ".png"))]
        self.assertEqual(imgs, sorted([REL + " front.jpg", REL + " back.jpg", REL + " side a.jpg", REL + " 02.png"]))
        self.run_org(artwork_naming="short")
        imgs = [n for n in self.files() if n.endswith((".jpg", ".png"))]
        self.assertEqual(imgs, sorted(["cover.jpg", "back.jpg", "side a.jpg", "artwork-02.png"]))

    def test_dry_run_shows_names(self):
        before = listing(self.lib)
        self.run_org(dry=True)
        self.assertIn("-> %s front.jpg" % REL, self.out)
        self.assertIn("-> %s back.jpg" % REL, self.out)
        self.assertEqual(listing(self.lib), before)

    def test_copy_mode_uses_the_naming_too(self):
        target = os.path.join(self.tmp, "target")
        before = listing(self.lib)
        self.run_org(mode="copy", target=target)
        self.assertIn(REL + " front.jpg", self.files(target))
        self.assertEqual(listing(self.lib), before)


class KeepOnlyEssentialTests(EPBase):
    GONE = (REL + ".pdf", REL + ".nfo", REL + ".cue")

    def test_dry_run_lists_removals_and_changes_nothing(self):
        before = listing(self.lib)
        self.run_org(dry=True, keep_only_essential=True)
        self.assertEqual(listing(self.lib), before)
        self.assertIn("release.nfo", self.out)
        self.assertIn("(removed: moved to the undo stash)", self.out)
        self.assertIn("removed:  3 extra files", self.out)

    def test_in_place_stashes_and_undo_restores(self):
        touch(os.path.join(self.src, ".DS_Store"), "junk")
        touch(os.path.join(self.src, "iron.m3u"), "#EXTM3U")
        before = listing(self.lib)
        res = self.run_org(keep_only_essential=True)
        names = self.files()
        for g in self.GONE + (".DS_Store", "iron.m3u", REL + ".m3u"):
            self.assertNotIn(g, names)
        for keep in ("A1 - A-Inc - Iron.mp3", REL + " front.jpg", REL + " back.jpg", REL + " 02.png", REL + " tracklist.txt"):
            self.assertIn(keep, names)
        self.assertEqual(res.stats["removed"], 3)
        stash = [os.path.join(r, f) for r, d, fs in os.walk(os.path.join(self.conf, "undo")) for f in fs if not f.endswith(".json")]
        stashed = sorted(f.split("_", 1)[1] for f in map(os.path.basename, stash))
        self.assertEqual(stashed, sorted([".DS_Store", "iron.m3u", EP_STEM + ".pdf", "release.nfo", "iron.cue"]))
        # second run: nothing left to remove
        self.assertEqual(self.run_org(keep_only_essential=True).stats["changed"], 0, self.out)
        self.undo()
        self.assertEqual(listing(self.lib), before)
        with open(os.path.join(self.src, "release.nfo")) as fh:
            self.assertEqual(fh.read(), "nfo")

    def test_move_mode_stashes_and_undo_restores(self):
        target = os.path.join(self.tmp, "target")
        before = listing(self.lib)
        self.run_org(mode="move", target=target, keep_only_essential=True)
        names = self.files(target)
        self.assertFalse(set(self.GONE) & set(names), names)
        self.assertIn(REL + " front.jpg", names)
        self.assertFalse(os.path.exists(self.src), "the source release folder is emptied and removed")
        self.undo()
        self.assertEqual(listing(self.lib), before)
        self.assertEqual(listing(target) if os.path.isdir(target) else [], [])

    def test_copy_mode_skips_and_leaves_originals(self):
        target = os.path.join(self.tmp, "target")
        before = listing(self.lib)
        res = self.run_org(mode="copy", target=target, keep_only_essential=True)
        names = self.files(target)
        self.assertFalse(set(self.GONE) & set(names), names)
        self.assertIn(REL + " tracklist.txt", names)
        self.assertIn("(removed: not copied, original untouched)", self.out)
        self.assertEqual(listing(self.lib), before)
        self.assertEqual(res.stats["removed"], 3)
        self.assertEqual(self.run_org(mode="copy", target=target, keep_only_essential=True).stats["changed"], 0, self.out)

    def test_off_by_default_keeps_everything(self):
        self.run_org()
        for g in self.GONE:
            self.assertIn(g, self.files())
        self.assertNotIn("removed:", self.out)


@needs_ffmpeg
class ArtworkDedupeTests(unittest.TestCase):
    """small_library: The Velvet Owls have front.jpg (matched to MB_ID), Copper Lanterns have no artwork."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-dedupe-")
        self.conf = os.path.join(self.tmp, "conf")
        self.lib = small_library(self.tmp)
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def web(self):
        from test_engine import MetadataIntegrationTests
        return MetadataIntegrationTests.web(None)

    def run_org(self, w, **kw):
        meta = dict(enabled=True, provider="musicbrainz")
        meta.update(kw.pop("meta", {}))
        o = E.Options(source=self.lib, dry_run=kw.pop("dry", False), skip=["_INBOX"], formats=FormatSpec.from_preset("label"),
                      metadata=M.MetadataOptions(**meta), **kw)
        self.lines = []
        http = M.Http(os.path.join(self.conf, "cache"), opener=w, sleep=lambda s: None)
        return E.Organizer(o, log=self.lines.append, conf_dir=self.conf, http=http).run()

    VO = "Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019"
    CL = "Fernwood/Copper Lanterns - Hollow Pines [Fernwood FW004] 2008"

    def test_existing_artwork_is_not_topped_up_with_online_scans(self):
        w = self.web()
        self.run_org(w, meta=dict(extra_images=True))
        vo = sorted(os.listdir(os.path.join(self.lib, self.VO)))
        rn = os.path.basename(self.VO)
        self.assertIn(rn + " front.jpg", vo)
        self.assertFalse([n for n in vo if n.endswith(" 02.jpg") or n.startswith("artwork-") or n.endswith(" back.jpg")], vo)
        self.assertFalse([u for u, h in w.calls if "coverartarchive.org/release/" + MB_ID in u],
                         "no artwork is even listed for a release that has some")
        self.assertIn("artwork already in the folder: no extra images downloaded", "\n".join(self.lines))
        with open(os.path.join(self.lib, self.VO, rn + " front.jpg")) as fh:
            self.assertEqual(fh.read(), "x", "the owner's cover is kept")
        # a release without any artwork still gets front + back, named like the release
        cl = sorted(os.listdir(os.path.join(self.lib, self.CL)))
        rn = os.path.basename(self.CL)
        self.assertIn(rn + " front.jpg", cl)
        self.assertIn(rn + " back.jpg", cl)
        self.assertIn(rn + " info.txt", cl)
        self.assertEqual(self.run_org(self.web(), meta=dict(extra_images=True)).stats["changed"], 0, "\n".join(self.lines))

    def test_back_only_release_gets_just_the_missing_front(self):
        vo_src = os.path.join(self.lib, "Jazz", "The Velvet Owls - Midnight Harbour (Moonfield 12) VINYL 2019")
        os.rename(os.path.join(vo_src, "front.jpg"), os.path.join(vo_src, "back.jpg"))
        w = self.web()
        self.run_org(w, meta=dict(extra_images=True))
        rn = os.path.basename(self.VO)
        vo = sorted(n for n in os.listdir(os.path.join(self.lib, self.VO)) if n.endswith(".jpg"))
        self.assertEqual(vo, [rn + " back.jpg", rn + " front.jpg"])
        with open(os.path.join(self.lib, self.VO, rn + " back.jpg")) as fh:
            self.assertEqual(fh.read(), "x", "the owner's back scan is not replaced")
        with open(os.path.join(self.lib, self.VO, rn + " front.jpg"), "rb") as fh:
            self.assertTrue(fh.read().startswith(b"\xff\xd8"), "the missing front cover was downloaded")

    def test_release_naming_with_metadata_info_and_undo(self):
        before = listing(self.lib)
        self.run_org(self.web(), dry=True)
        out = "\n".join(self.lines)
        rn = os.path.basename(self.CL)
        self.assertIn("+ %s front.jpg (cover from Cover Art Archive)" % rn, out)
        self.assertIn("+ %s info.txt" % rn, out)
        self.run_org(self.web())
        cl = os.path.join(self.lib, self.CL)
        with open(os.path.join(cl, rn + " info.txt")) as fh:
            self.assertIn("Label:    Fernwood", fh.read())
        self.assertFalse(os.path.exists(os.path.join(cl, "info.txt")))
        self.assertFalse(os.path.exists(os.path.join(cl, "cover.jpg")))
        self.assertEqual(self.run_org(self.web()).stats["changed"], 0, "\n".join(self.lines))
        # switching to short names renames our info file and the cover, without downloading again
        w = self.web()
        self.run_org(w, artwork_naming="short")
        self.assertTrue(os.path.exists(os.path.join(cl, "info.txt")))
        self.assertTrue(os.path.exists(os.path.join(cl, "cover.jpg")))
        self.assertFalse([u for u, h in w.calls if "coverartarchive.org/release/x/" in u])
        E.undo("last", log=self.lines.append, conf_dir=self.conf)
        E.undo("last", log=self.lines.append, conf_dir=self.conf)
        self.assertEqual(listing(self.lib), before)


if __name__ == "__main__":
    unittest.main()
