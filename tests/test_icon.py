"""The bundled minimal vinyl icon (LP Vinyl Symbol Icon by Franci98my, CC BY 4.0) and its credits."""
import base64
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tidy_ep  # noqa: E402
from tidy_ep import macapp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def png_header(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">IIBBBBB", data[16:29])


class IconAssetTests(unittest.TestCase):
    def test_bundled_assets_are_rgba_pngs_with_transparent_corners(self):
        for name, size in (("icon.png", 512), ("icon-128.png", 128), ("icon-1024.png", 1024)):
            path = os.path.join(ROOT, "tidy_ep", "assets", name)
            self.assertTrue(os.path.isfile(path), path)
            with open(path, "rb") as fh:
                data = fh.read()
            w, h, depth, ctype, _c, _f, interlace = png_header(data)
            self.assertEqual((w, h, depth, ctype, interlace), (size, size, 8, 6, 0), name)
            dw, dh, rows = macapp._decode_png(data)
            self.assertEqual((dw, dh), (size, size))
            for x, y in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1)):
                self.assertEqual(rows[y][x * 4 + 3], 0, "%s corner %s" % (name, (x, y)))
            # the disc itself is opaque, and ~82 % of the canvas wide (macOS icon margin)
            self.assertEqual(rows[size // 2][(size // 2) * 4 + 3], 255)
            mid = rows[size // 2]
            xs = [x for x in range(size) if mid[x * 4 + 3] > 127]
            frac = (xs[-1] - xs[0] + 1) / float(size)
            self.assertTrue(0.78 <= frac <= 0.86, (name, frac))

    def test_icon_png_sizes_without_pillow(self):
        self.assertNotIn("PIL", sys.modules)
        for size in (16, 32, 64, 128, 256, 512, 1024):
            data = macapp.icon_png(size)
            w, h, _d, ctype = png_header(data)[:4]
            self.assertEqual((w, h, ctype), (size, size, 6), size)
            _w, _h, rows = macapp._decode_png(data)
            self.assertEqual(rows[0][3], 0, size)
            self.assertEqual(rows[size - 1][(size - 1) * 4 + 3], 0, size)
        self.assertNotIn("PIL", sys.modules)

    def test_bundled_sizes_are_returned_as_is(self):
        for size, name in macapp.ICON_FILES.items():
            self.assertEqual(macapp.icon_png(size), macapp._asset(name))

    def test_pyproject_packages_the_assets(self):
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
            self.assertIn("assets/*.png", fh.read())


class IcnsTests(unittest.TestCase):
    def test_build_app_writes_icns_from_new_icon(self):
        tmp = tempfile.mkdtemp()
        app = macapp.build_app(os.path.join(tmp, "Applications"), python="/opt/venv/bin/python")
        res = os.path.join(app, "Contents", "Resources")
        with open(os.path.join(res, "tidy-ep.png"), "rb") as fh:
            self.assertEqual(fh.read(), macapp._asset("icon.png"))
        with open(os.path.join(res, "tidy-ep.icns"), "rb") as fh:
            b = fh.read()
        self.assertEqual(b[:4], b"icns")
        self.assertEqual(struct.unpack(">I", b[4:8])[0], len(b))
        found = {}
        pos = 8
        while pos < len(b):
            tag = b[pos:pos + 4]
            ln = struct.unpack(">I", b[pos + 4:pos + 8])[0]
            found[tag] = b[pos + 8:pos + ln]
            pos += ln
        # PNG chunks written by both macOS iconutil and the pure-Python builder
        for tag, px in ((b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024)):
            self.assertIn(tag, found)
            self.assertEqual(png_header(found[tag])[:2], (px, px), tag)
        # the pure-Python builder writes the full modern chunk list, small sizes included
        pure = macapp.icns_bytes()
        self.assertEqual(pure[:4], b"icns")
        pure_found, pos = {}, 8
        while pos < len(pure):
            ln = struct.unpack(">I", pure[pos + 4:pos + 8])[0]
            pure_found[pure[pos:pos + 4]] = pure[pos + 8:pos + ln]
            pos += ln
        for tag, px in macapp.ICNS_TYPES:
            self.assertIn(tag, pure_found)
            self.assertEqual(png_header(pure_found[tag])[:2], (px, px), tag)
        if not (shutil.which("sips") and shutil.which("iconutil")):
            self.assertEqual(b, pure)      # without iconutil the bundle uses the pure-Python .icns
            self.assertEqual(found[b"ic09"], macapp._asset("icon.png"))
            self.assertEqual(found[b"ic10"], macapp._asset("icon-1024.png"))
        self.assertFalse(os.path.exists(os.path.join(res, "tidy-ep-1024.png")))


class AttributionTests(unittest.TestCase):
    def test_credits_html_attribution(self):
        tmp = tempfile.mkdtemp()
        app = macapp.build_app(os.path.join(tmp, "Applications"), python="/opt/venv/bin/python")
        with open(os.path.join(app, "Contents", "Resources", "Credits.html"), encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn("Franci98my", html)
        self.assertIn("CC BY 4.0", html)
        self.assertIn('href="https://commons.wikimedia.org/wiki/File:LP_Vinyl_Symbol_Icon.png"', html)
        self.assertIn('href="https://creativecommons.org/licenses/by/4.0/"', html)
        self.assertIn("adapted for macOS", html)

    def test_readme_attribution(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        for s in ("Credits / Icon License", "Franci98my",
                  "https://commons.wikimedia.org/wiki/File:LP_Vinyl_Symbol_Icon.png",
                  "https://creativecommons.org/licenses/by/4.0/"):
            self.assertIn(s, readme)

    def test_credit_constant(self):
        self.assertEqual(tidy_ep.ICON_CREDIT, "Vinyl icon by Franci98my (CC BY 4.0), adapted")


def _tk_ok():
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(os.environ.get("DISPLAY") and _tk_ok(), "needs tkinter and a display (e.g. xvfb-run)")
class AboutIconTests(unittest.TestCase):
    def test_about_shows_new_icon_and_credit_without_pillow(self):
        import tkinter as tk
        from tidy_ep import gui, config as cfg
        from tidy_ep.gui_model import AppController
        tmp = tempfile.mkdtemp()
        root = tk.Tk()
        try:
            app = gui.App(root, AppController(cfg.Settings(source=tmp), conf_path=os.path.join(tmp, "c.json"),
                                             conf_dir=tmp))
            w = app.show_about()
            root.update()
            self.assertEqual((app._about_icon.width(), app._about_icon.height()), (128, 128))
            # the About image is the bundled 128 px vinyl (compare pixels via Tk, not Pillow)
            ref = tk.PhotoImage(master=w, data=base64.b64encode(macapp._asset("icon-128.png")).decode("ascii"))
            for x, y in ((64, 64), (64, 20), (30, 64), (0, 0), (5, 5)):
                self.assertEqual(app._about_icon.get(x, y), ref.get(x, y), (x, y))
            self.assertTrue(app._about_icon.transparency_get(0, 0))
            texts = []

            def walk(c):
                for ch in c.winfo_children():
                    if ch.winfo_class() == "TLabel":
                        texts.append(str(ch.cget("text")))
                    walk(ch)
            walk(w)
            self.assertIn("Vinyl icon by Franci98my (CC BY 4.0), adapted", texts)
            self.assertNotIn("PIL", sys.modules)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
