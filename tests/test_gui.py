"""GUI: the headless controller (chips, presets, preview, runs) and a smoke test of the Tk window."""
import os, shutil, tempfile, time, unittest
from unittest import mock

import helpers
from helpers import listing, small_library
from tidy_ep import config as cfg
from tidy_ep.gui_model import AppController, ChipRow, human_time, tree_lines, LARGE_NOTE, HELP_TEXT, layout_examples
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


class LayoutExampleTests(unittest.TestCase):
    """The live 'Example: ...' line under each of the three Layout format boxes."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-ex-")
        self.c = AppController(cfg.Settings(source=self.tmp), conf_path=os.path.join(self.tmp, "c.json"), conf_dir=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ex(self, lowercase=False):
        self.c.s.lowercase = lowercase
        return {k: v[0] for k, v in self.c.layout_examples().items()}

    def test_presets(self):
        want = {
            "label": "Example: Moonfield/",
            "genre": "Example: Jazz/",
            "genre-label": "Example: Jazz/Moonfield/",
            "artist": "Example: The Velvet Owls/",
            "year": "Example: 2019/",
            "initial": "Example: V/The Velvet Owls/",
            "flat": "Example: (directly inside your music folder)",
        }
        for key, folders in want.items():
            self.c.apply_preset(key)
            e = self.ex()
            self.assertEqual(e["hierarchy"], folders, key)
            self.assertEqual(e["track"], "Example: A1 - The Velvet Owls feat. June Ray - Lantern.flac", key)
            if key in ("artist", "initial"):
                self.assertEqual(e["release"], "Example: 2019 - Midnight Harbour [Moonfield MF012]", key)
            else:
                self.assertEqual(e["release"], "Example: The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019", key)

    def test_lowercase_toggle(self):
        self.c.apply_preset("genre-label")
        e = self.ex(lowercase=True)
        self.assertEqual(e["hierarchy"], "Example: jazz/moonfield/")
        self.assertEqual(e["release"], "Example: the velvet owls - midnight harbour [moonfield mf012] 2019")
        self.assertEqual(e["track"], "Example: a1 - the velvet owls feat. june ray - lantern.flac")
        self.c.apply_preset("label")
        self.assertEqual(self.ex(lowercase=True)["hierarchy"], "Example: moonfield/")
        self.assertEqual(self.ex(lowercase=False)["hierarchy"], "Example: Moonfield/")

    def test_custom_template_edits(self):
        # typed straight into the box, as in the user's screenshot
        self.c.rows["hierarchy"].set_template("<artist>")
        self.c.rows["release"].set_template("<release> - [<label> <catno>] <year>")
        self.c.rows["track"].set_template("<disc>-<track> - <artist> - <title>")
        e = self.ex()
        self.assertEqual(e["hierarchy"], "Example: The Velvet Owls/")
        self.assertEqual(e["release"], "Example: Midnight Harbour - [Moonfield MF012] 2019")
        self.assertEqual(e["track"], "Example: A1 - The Velvet Owls feat. June Ray - Lantern.flac")
        # chip edits: move the first release chip to the right
        r = self.c.rows["release"]
        r.set_template(DEFAULT_RELEASE_FORMAT)
        r.select(0)
        r.move(1)
        self.assertEqual(self.ex()["release"], "Example: Midnight Harbour - The Velvet Owls [Moonfield MF012] 2019")
        t = self.c.rows["track"]
        t.set_template("<track> - <title>")
        self.assertEqual(self.ex()["track"], "Example: A1 - Lantern.flac")
        h = self.c.rows["hierarchy"]
        h.set_template("")
        self.assertEqual(self.ex()["hierarchy"], "Example: (directly inside your music folder)")

    def test_examples_match_preview(self):
        for key in ("label", "genre", "genre-label", "initial"):
            for lc in (False, True):
                self.c.apply_preset(key)
                e = self.ex(lowercase=lc)
                after = self.c.preview()[1]
                for seg in e["hierarchy"].replace("Example: ", "").rstrip("/").split("/"):
                    self.assertIn(seg + "/", after)
                self.assertIn(e["release"].replace("Example: ", "") + "/", after)
                self.assertIn(e["track"].replace("Example: ", ""), after)

    def test_invalid_templates_are_reported_not_crashed(self):
        res = layout_examples("<bpm>", "<release> [", "<artist>")
        self.assertTrue(res["hierarchy"][1])
        self.assertIn("unknown field <bpm>", res["hierarchy"][0])
        self.assertTrue(res["release"][1])
        self.assertIn("brackets do not match", res["release"][0])
        self.assertTrue(res["track"][1])
        self.assertIn("<track> or <title>", res["track"][0])
        res = layout_examples("<genre>", "", "<track> - <bpm>")
        self.assertTrue(res["release"][1])
        self.assertIn("add at least one field", res["release"][0])
        self.assertTrue(res["track"][1])
        self.assertIn("<bpm>", res["track"][0])
        for bad in (None, "<", "[[[", "{", "<genre>/<oops>", "a/b/c"):
            for args in ((bad, bad, bad), (bad or "", "<release>", "<title>")):
                out = layout_examples(*args)
                self.assertEqual(set(out), {"hierarchy", "release", "track"})
                for text, _ in out.values():
                    self.assertIsInstance(text, str)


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


class PaletteTests(unittest.TestCase):
    """Dark / Light Mode colours: palette choice and contrast, no display needed."""

    def setUp(self):
        from tidy_ep import gui
        if gui.tk is None:
            self.skipTest("tkinter not available")
        self.gui = gui

    def lum(self, c):
        return self.gui.luminance(self.gui.parse_hex(c))

    def test_palette_selection(self):
        g = self.gui
        self.assertEqual(g.palette_for("dark"), g.PALETTES["dark"])
        self.assertEqual(g.palette_for("light"), g.PALETTES["light"])
        self.assertEqual(g.palette_for("anything else"), g.PALETTES["light"])
        self.assertIsNot(g.palette_for("dark"), g.PALETTES["dark"])   # a copy, safe to edit
        self.assertEqual(set(g.PALETTES["dark"]), set(g.PALETTES["light"]))

    def test_dark_detection_by_luminance(self):
        g = self.gui
        self.assertTrue(g.is_dark_color(g.parse_hex("#2c2c2e")))      # macOS Dark Mode window
        self.assertTrue(g.is_dark_color(g.parse_hex("#1e1e1e")))
        self.assertFalse(g.is_dark_color(g.parse_hex("#ececec")))     # macOS Light Mode window
        self.assertFalse(g.is_dark_color(g.parse_hex("#ffffff")))
        self.assertEqual(g.parse_hex("#fff"), (1.0, 1.0, 1.0))

    def test_dark_palette_is_bright_on_dark(self):
        p = self.gui.PALETTES["dark"]
        for bg, fg in self.gui.SURFACE_PAIRS:
            if bg != "select_bg":
                self.assertLess(self.lum(p[bg]), 0.2, bg)
            self.assertGreater(self.lum(p[fg]), 0.3, fg)

    def test_light_palette_is_dark_on_light(self):
        p = self.gui.PALETTES["light"]
        for bg, fg in self.gui.SURFACE_PAIRS:
            if bg in ("select_bg", "sel_bg"):   # blue highlights keep white text in both modes
                continue
            self.assertGreater(self.lum(p[bg]), 0.6, bg)
            self.assertLess(self.lum(p[fg]), 0.3, fg)

    def test_contrast_is_readable_in_both(self):
        for name, p in self.gui.PALETTES.items():
            for bg, fg in self.gui.SURFACE_PAIRS:
                self.assertGreaterEqual(self.gui.contrast_ratio(p[bg], p[fg]), 4.5, "%s: %s on %s" % (name, fg, bg))

    def test_selected_chip_stands_out(self):
        for name, p in self.gui.PALETTES.items():
            self.assertGreaterEqual(self.gui.contrast_ratio(p["sel_bg"], p["chip_bg"]), 1.4, name)

    def test_every_surface_has_bg_and_fg(self):
        for name, p in self.gui.PALETTES.items():
            for bg, fg in self.gui.SURFACE_PAIRS:
                self.assertRegex(p[bg], r"^#[0-9a-fA-F]{6}$", "%s %s" % (name, bg))
                self.assertRegex(p[fg], r"^#[0-9a-fA-F]{6}$", "%s %s" % (name, fg))

    def test_no_hardcoded_colours_left_in_widgets(self):
        import inspect
        src = inspect.getsource(self.gui)
        body = src[src.index("class ChipEditor"):]
        bad = [l for l in body.splitlines() if "#" in l and ("foreground=" in l or "background=" in l)]
        self.assertEqual(bad, [])


def _force_theme(style, dark):
    style.theme_use("clam")
    bg, fg = ("#2c2c2e", "#ffffff") if dark else ("#ececec", "#000000")
    style.configure(".", background=bg, foreground=fg)
    style.configure("TLabel", background=bg, foreground=fg)


@unittest.skipUnless(os.environ.get("DISPLAY") and _tk_ok(), "needs tkinter and a display (e.g. xvfb-run)")
class WindowColourTests(unittest.TestCase):
    def _build(self, dark):
        import tkinter as tk
        from tkinter import ttk
        from tidy_ep import gui
        root = tk.Tk()
        _force_theme(ttk.Style(root), dark)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        app = gui.App(root, AppController(cfg.Settings(source=tmp), conf_path=os.path.join(tmp, "c.json"), conf_dir=tmp))
        root.update()
        return root, app

    def _check(self, dark):
        from tidy_ep import gui
        root, app = self._build(dark)
        try:
            name = "dark" if dark else "light"
            self.assertEqual(app.theme, name)
            p = gui.PALETTES[name]
            for t, kind in ((app.t_before, "before"), (app.t_after, "after"), (app.t_log, "log")):
                self.assertEqual(str(t.cget("background")), p[kind + "_bg"])
                self.assertEqual(str(t.cget("foreground")), p[kind + "_fg"])
            st = __import__("tkinter").ttk.Style(root)
            self.assertEqual(st.lookup("Muted.TLabel", "foreground"), p["muted"])
            self.assertEqual(st.lookup("Warn.TLabel", "foreground"), p["warn"])
            ed = app.editors["release"]
            ed._click(0, type("E", (), {"state": 0})())
            chips = [w for w in ed.chips.winfo_children() if w.winfo_class() == "Label"]
            self.assertTrue(chips)
            bgs = set()
            for w in chips:
                bg, fg = str(w.cget("background")), str(w.cget("foreground"))
                self.assertIn(bg, (p["chip_bg"], p["sep_bg"], p["sel_bg"]))
                self.assertIn(fg, (p["chip_fg"], p["sep_fg"], p["sel_fg"]))
                self.assertGreaterEqual(gui.contrast_ratio(bg, fg), 4.5)
                bgs.add(bg)
            self.assertIn(p["sel_bg"], bgs)
            app.show_help()
            root.update()
            tops = [w for w in root.winfo_children() if w.winfo_class() == "Toplevel"]
            texts = [w for t in tops for w in t.winfo_children() if w.winfo_class() == "Text"]
            self.assertEqual(str(texts[0].cget("background")), p["help_bg"])
            self.assertEqual(str(texts[0].cget("foreground")), p["help_fg"])
        finally:
            root.destroy()

    def test_dark_window_colours(self):
        self._check(True)

    def test_light_window_colours(self):
        self._check(False)


@unittest.skipUnless(os.environ.get("DISPLAY") and _tk_ok(), "needs tkinter and a display (e.g. xvfb-run)")
class WindowExampleTests(unittest.TestCase):
    def _build(self, dark):
        import tkinter as tk
        from tkinter import ttk
        from tidy_ep import gui
        root = tk.Tk()
        _force_theme(ttk.Style(root), dark)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        app = gui.App(root, AppController(cfg.Settings(source=tmp), conf_path=os.path.join(tmp, "c.json"), conf_dir=tmp))
        root.update()
        return root, app

    def _texts(self, app):
        return {k: ed.example.cget("text") for k, ed in app.editors.items()}

    def _check(self, dark):
        from tkinter import ttk
        from tidy_ep import gui
        root, app = self._build(dark)
        try:
            p = gui.PALETTES["dark" if dark else "light"]
            self.assertEqual(app.theme, "dark" if dark else "light")
            t = self._texts(app)
            self.assertEqual(t["hierarchy"], "Example: Moonfield/")
            self.assertEqual(t["release"], "Example: The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")
            self.assertEqual(t["track"], "Example: A1 - The Velvet Owls feat. June Ray - Lantern.flac")
            # each example sits directly under its own entry box
            for ed in app.editors.values():
                entry = [w for w in ed.winfo_children() if w.winfo_class() == "TEntry"][0]
                self.assertEqual(int(ed.example.grid_info()["row"]), int(entry.grid_info()["row"]) + 1)
                self.assertEqual(str(ed.example.cget("style")), "Muted.TLabel")
            st = ttk.Style(root)
            self.assertEqual(st.lookup("Muted.TLabel", "foreground"), p["muted"])
            self.assertEqual(st.lookup("Error.TLabel", "foreground"), p["error"])

            # preset switch
            app.v_preset.set("By genre, then label")
            app.preset_chosen()
            self.assertEqual(self._texts(app)["hierarchy"], "Example: Jazz/Moonfield/")
            app.v_preset.set("Flat (all releases in one folder)")
            app.preset_chosen()
            self.assertEqual(self._texts(app)["hierarchy"], "Example: (directly inside your music folder)")

            # chip move
            app.v_preset.set("By label")
            app.preset_chosen()
            ed = app.editors["release"]
            ed._click(0, type("E", (), {"state": 0})())
            ed.b_right.invoke()
            self.assertEqual(self._texts(app)["release"], "Example: Midnight Harbour - The Velvet Owls [Moonfield MF012] 2019")

            # lowercase toggle
            app.v_lower.set(True)
            app.changed()
            t = self._texts(app)
            self.assertEqual(t["hierarchy"], "Example: moonfield/")
            self.assertEqual(t["track"], "Example: a1 - the velvet owls feat. june ray - lantern.flac")

            # typing straight into the box updates the example before Return
            ed = app.editors["track"]
            ed.var.set("<track>. <title>")
            root.update()
            self.assertEqual(self._texts(app)["track"], "Example: a1. lantern.flac")
            ed.var.set("<bpm>")
            root.update()
            self.assertIn("unknown field <bpm>", self._texts(app)["track"])
            self.assertEqual(str(ed.example.cget("style")), "Error.TLabel")
            ed._typed()
            self.assertEqual(str(ed.example.cget("style")), "Error.TLabel")
            ed.var.set("<track> - <title>")
            ed._typed()
            self.assertEqual(str(ed.example.cget("style")), "Muted.TLabel")
            self.assertEqual(self._texts(app)["track"], "Example: a1 - lantern.flac")

            # live theme switch recolours the example lines through the styles
            other = not dark
            _force_theme(st, other)
            root.update()
            app.watch_theme()
            self.assertEqual(app.theme, "dark" if other else "light")
            q = gui.PALETTES[app.theme]
            self.assertEqual(st.lookup("Muted.TLabel", "foreground"), q["muted"])
            self.assertEqual(st.lookup("Error.TLabel", "foreground"), q["error"])
            self.assertTrue(self._texts(app)["release"].startswith("Example: "))
        finally:
            root.destroy()

    def test_dark(self):
        self._check(True)

    def test_light(self):
        self._check(False)


if __name__ == "__main__":
    unittest.main()
