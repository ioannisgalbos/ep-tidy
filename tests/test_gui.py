"""GUI: the headless controller (chips, presets, preview, runs) and a smoke test of the Tk window."""
import os, shutil, tempfile, time, unittest
from unittest import mock

import helpers
from helpers import listing, small_library
from tidy_ep import config as cfg
from tidy_ep.gui_model import AppController, ChipRow, human_time, tree_lines, LARGE_NOTE, HELP_TEXT
from tidy_ep.formats import DEFAULT_RELEASE_FORMAT, DEFAULT_TRACK_FORMAT


class ChipRowTests(unittest.TestCase):
    def row(self, tpl=DEFAULT_RELEASE_FORMAT, kind="release"):
        return ChipRow(kind, tpl)

    def test_labels(self):
        self.assertEqual(self.row().labels(), ["artist", "-", "release", "\u2423", "[label catno]", "\u2423", "year"])

    def test_move_hops_over_separators(self):
        r = self.row()
        r.select(0)
        self.assertTrue(r.move(1))
        self.assertEqual(r.template(), "<release> - <artist> [<label> <catno>] <year>")
        self.assertEqual(r.selected, [2])
        self.assertTrue(r.move(-1))
        self.assertEqual(r.template(), DEFAULT_RELEASE_FORMAT)
        self.assertFalse(r.move(-1))   # already first

    def test_swap_two_selected(self):
        r = self.row()
        r.select(0)
        r.select(6, add=True)
        self.assertTrue(r.swap())
        self.assertEqual(r.template(), "<year> - <release> [<label> <catno>] <artist>")
        r.selected = [0]
        self.assertFalse(r.swap())     # needs two

    def test_remove_tidies_separators(self):
        r = self.row()
        r.select(4)
        r.remove()
        self.assertEqual(r.template(), "<artist> - <release> <year>")
        r.select(0)
        r.remove()
        self.assertEqual(r.template(), "<release> <year>")

    def test_add_field_separator_group(self):
        r = self.row("<artist>")
        r.add_field("year")
        self.assertEqual(r.template(), "<artist> - <year>")
        self.assertFalse(r.add_field("title"))          # a track field is not allowed in a folder name
        r.add_group("[<label> <catno>]")
        self.assertEqual(r.template(), "<artist> - <year> [<label> <catno>]")
        r.selected = [0]
        r.add_separator(", ")
        self.assertIn("<artist>, ", r.template())

    def test_hierarchy_row(self):
        r = ChipRow("hierarchy", "<label>")
        r.add_field("genre")
        self.assertEqual(r.template(), "<label>/<genre>")
        self.assertEqual(r.selected, [1])      # the new chip is selected
        r.move(-1)
        self.assertEqual(r.template(), "<genre>/<label>")
        r.selected = [0]
        r.remove()
        r.select(0)              # click the remaining chip
        r.remove()
        self.assertEqual(r.template(), "flat")
        self.assertIsNone(r.problem())

    def test_typed_template_and_problem(self):
        r = self.row()
        r.set_template("<artist> <bpm>")
        self.assertIn("unknown field <bpm>", r.problem())
        r.set_template("<artist> - <release>")
        self.assertIsNone(r.problem())


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-gui-")
        self.conf = os.path.join(self.tmp, "conf")
        self.c = AppController(cfg.Settings(source=self.tmp, skip=["_INBOX"]), conf_path=os.path.join(self.conf, "config.json"),
                               conf_dir=self.conf)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_presets_and_custom(self):
        self.c.apply_preset("genre")
        self.assertEqual((self.c.s.hierarchy, self.c.s.preset), ("<genre>", "genre"))
        self.assertEqual(self.c.rows["hierarchy"].template(), "<genre>")
        r = self.c.rows["release"]
        r.select(0)
        r.move(1)
        self.assertEqual(self.c.s.preset, "custom")
        self.assertEqual(self.c.s.release_format, "<release> - <artist> [<label> <catno>] <year>")

    def test_live_preview(self):
        self.c.apply_preset("label")
        before, after = self.c.preview()
        self.assertIn("The Velvet Owls - Midnight Harbour (Moonfield 12) VINYL 2019", before)
        self.assertIn("Moonfield/", after)
        self.assertIn("The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/", after)
        self.assertIn("A1 - The Velvet Owls feat. June Ray - Lantern.flac", after)
        self.assertIn("unknown label/", after)
        self.c.apply_preset("genre")
        self.assertIn("Jazz/", self.c.preview()[1])
        self.c.s.lowercase = True
        self.assertIn("jazz/", self.c.preview()[1])
        self.c.s.metadata_enabled = True
        self.assertIn("info.txt", self.c.preview()[1])
        self.c.rows["release"].set_template("<bpm>")
        self.assertIn("Fix the format first", self.c.preview()[1])

    def test_problems(self):
        self.c.s.mode = "copy"
        self.assertTrue(any("target folder" in p for p in self.c.problems()))
        self.c.s.mode = "inplace"
        self.c.s.metadata_enabled, self.c.s.provider = True, "discogs"
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DISCOGS_TOKEN", None)
            self.assertTrue(any("Discogs token" in p for p in self.c.problems()))
        self.c.s.source = os.path.join(self.tmp, "missing")
        self.assertTrue(any("does not exist" in p for p in self.c.problems()))

    def test_eta(self):
        self.c.started = 100.0
        self.assertIn("about 30 s left", self.c.eta_text(10, 20, now=130.0))
        self.assertIn("starting", self.c.eta_text(0, 20, now=100.0))
        self.assertEqual(human_time(7200 + 300), "2 h 05 min")
        self.assertEqual(human_time(90), "2 min")

    def test_texts_mention_time_and_dry_run(self):
        self.assertIn("long time", LARGE_NOTE)
        self.assertIn("Dry Run", LARGE_NOTE)
        self.assertIn("Undo last run", HELP_TEXT)

    def test_tree_lines(self):
        lines = tree_lines([(["a", "b"], ["1.mp3", "2.mp3"])])
        self.assertEqual(lines, ["<music>", "└── a/", "    └── b/", "        ├── 1.mp3", "        └── 2.mp3"])

    def _wait(self, kinds=("done", "error"), timeout=60):
        evs, t0 = [], time.time()
        while time.time() - t0 < timeout:
            evs += self.c.drain()
            if any(e[0] in kinds for e in evs):
                return evs
            time.sleep(0.02)
        self.fail("no %s event" % (kinds,))

    @unittest.skipUnless(helpers.have_ffmpeg(), "needs ffmpeg")
    def test_background_run_cancel_and_undo(self):
        lib = small_library(self.tmp)
        self.c.s.source = lib
        before = listing(lib)
        self.assertTrue(self.c.start(dry_run=True))
        evs = self._wait()
        self.assertTrue(any(e[0] == "progress" for e in evs))
        done = [e for e in evs if e[0] == "done"][0][1]
        self.assertEqual(done.stats["changed"], 4)
        self.assertEqual(listing(lib), before)
        self.assertTrue(os.path.exists(os.path.join(self.conf, "config.json")), "settings are saved when a run starts")
        # real run, then undo
        self.assertTrue(self.c.start(dry_run=False))
        evs = self._wait()
        self.assertNotEqual(listing(lib), before)
        self.assertEqual(self.c.undo_last(), 0)
        self.assertEqual(listing(lib), before)
        self.assertTrue(any(e[0] == "undone" for e in self.c.drain()))
        # cancel straight away: stops before the first release, nothing is touched
        self.assertTrue(self.c.start(dry_run=False))
        self.c.cancel()
        evs = self._wait()
        res = [e for e in evs if e[0] == "done"][0][1]
        self.assertTrue(res.cancelled)
        self.assertEqual(listing(lib), before)

    def test_start_refuses_with_problems(self):
        self.c.s.source = ""
        self.assertFalse(self.c.start(dry_run=True))
        self.assertEqual(self.c.drain()[0][0], "error")


def _tk_ok():
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(os.environ.get("DISPLAY") and _tk_ok(), "needs tkinter and a display (e.g. xvfb-run)")
class WindowSmokeTests(unittest.TestCase):
    def test_window_builds_and_reacts(self):
        import tkinter as tk
        from tidy_ep.gui import App
        tmp = tempfile.mkdtemp()
        try:
            root = tk.Tk()
            app = App(root, AppController(cfg.Settings(source=tmp), conf_path=os.path.join(tmp, "c.json"), conf_dir=tmp))
            root.update()
            ed = app.editors["release"]
            ed._click(0, type("E", (), {"state": 0})())
            ed.b_right.invoke()
            self.assertEqual(app.c.s.release_format, "<release> - <artist> [<label> <catno>] <year>")
            app.v_preset.set("By genre")
            app.preset_chosen()
            self.assertEqual(app.c.s.hierarchy, "<genre>")
            self.assertIn("Jazz/", app.t_after.get("1.0", "end"))
            app.v_mode.set("copy")
            app.changed()
            self.assertNotIn("disabled", app.e_target.state())
            app.v_mode.set("inplace")
            app.changed()
            self.assertIn("disabled", app.e_target.state())
            root.destroy()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
