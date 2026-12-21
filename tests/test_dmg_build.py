"""Standalone macOS .dmg builds: frozen-app asset lookup, frozen update dialog, build_dmg helpers."""
import hashlib
import importlib.util
import os
import plistlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from tidy_ep import __version__, COPYRIGHT, macapp, updates  # noqa: E402


def load_build_dmg():
    spec = importlib.util.spec_from_file_location("build_dmg", os.path.join(ROOT, "scripts", "build_dmg.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FrozenDetectionTests(unittest.TestCase):
    def test_not_frozen_normally(self):
        self.assertFalse(updates.is_frozen_app())

    def test_frozen_flag(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertTrue(updates.is_frozen_app())
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertFalse(updates.is_frozen_app())

    def test_dmg_note_text(self):
        self.assertEqual(updates.DMG_UPDATE_NOTE,
                         "Download the latest .dmg from the GitHub Release page and drag tidy-ep.app to Applications.")


class FrozenAssetsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-meipass-")
        self.assets = os.path.join(self.tmp, "tidy_ep", "assets")
        os.makedirs(self.assets)
        for name in ("icon-128.png", "icon.png", "icon-1024.png"):
            shutil.copy(os.path.join(ROOT, "tidy_ep", "assets", name), os.path.join(self.assets, name))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_normal_install_uses_module_folder(self):
        self.assertEqual(os.path.realpath(macapp.assets_dir()),
                         os.path.realpath(os.path.join(ROOT, "tidy_ep", "assets")))

    def test_frozen_uses_meipass(self):
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", self.tmp, create=True):
            self.assertEqual(macapp.assets_dir(), self.assets)

    def test_frozen_icon_reads_from_meipass(self):
        marker = b"\x89PNG\r\n\x1a\nfrozen-marker"
        with open(os.path.join(self.assets, "icon-128.png"), "wb") as fh:
            fh.write(marker)
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", self.tmp, create=True), \
                mock.patch.object(macapp, "ASSETS", macapp.assets_dir()):
            self.assertEqual(macapp.icon_png(128), marker)
        # back to normal afterwards
        self.assertNotEqual(macapp.icon_png(128), marker)

    def test_frozen_without_meipass_falls_back(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            had = hasattr(sys, "_MEIPASS")
            saved = getattr(sys, "_MEIPASS", None)
            if had:
                del sys._MEIPASS
            try:
                self.assertTrue(os.path.isdir(macapp.assets_dir()))
            finally:
                if had:
                    sys._MEIPASS = saved


class FrozenRelaunchTests(unittest.TestCase):
    def test_frozen_relaunches_its_own_bundle(self):
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(updates, "is_frozen_app", return_value=True), \
                mock.patch.object(sys, "executable", "/Applications/tidy-ep.app/Contents/MacOS/tidy-ep"):
            self.assertEqual(updates.relaunch_command(), ["open", "-n", "/Applications/tidy-ep.app"])


class BuildDmgHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bd = load_build_dmg()

    def test_version_and_filename(self):
        bd = self.bd
        self.assertEqual(bd.normalize_version("v2.0.0"), "2.0.0")
        self.assertEqual(bd.normalize_version(" 2.1.0 "), "2.1.0")
        with self.assertRaises(ValueError):
            bd.normalize_version("")
        self.assertEqual(bd.normalize_arch("aarch64"), "arm64")
        self.assertEqual(bd.normalize_arch("arm64"), "arm64")
        self.assertEqual(bd.normalize_arch("x86_64"), "x86_64")
        self.assertEqual(bd.dmg_name("v2.0.0", "arm64"), "tidy-ep-2.0.0-macos-arm64.dmg")
        self.assertEqual(bd.dmg_name("2.0.0", "x86_64"), "tidy-ep-2.0.0-macos-x86_64.dmg")

    def test_plist_patching_matches_macapp(self):
        tmp = tempfile.mkdtemp(prefix="tidy-ep-plist-")
        try:
            path = os.path.join(tmp, "Info.plist")
            with open(path, "wb") as fh:
                plistlib.dump({"CFBundleExecutable": "tidy-ep", "CFBundleName": "tidy-ep",
                               "CFBundleShortVersionString": "0.0.0", "PyStuff": 1}, fh)
            info = self.bd.patch_info_plist(path, "v2.3.4")
            with open(path, "rb") as fh:
                again = plistlib.load(fh)
            self.assertEqual(info, again)
            self.assertEqual(again["CFBundleExecutable"], "tidy-ep")   # PyInstaller's key kept
            self.assertEqual(again["PyStuff"], 1)
            self.assertEqual(again["CFBundleName"], "tidy-ep")
            self.assertEqual(again["CFBundleDisplayName"], "tidy-ep")
            self.assertEqual(again["CFBundleIdentifier"], macapp.BUNDLE_ID)
            self.assertEqual(again["CFBundleShortVersionString"], "2.3.4")
            self.assertEqual(again["CFBundleVersion"], "2.3.4")
            self.assertEqual(again["NSHumanReadableCopyright"], COPYRIGHT)
            self.assertIs(again["NSHighResolutionCapable"], True)
            self.assertEqual(again["LSMinimumSystemVersion"], "10.13")
            # same values as the install.sh bundle
            ref = macapp.build_app(tmp, python=sys.executable)
            with open(os.path.join(ref, "Contents", "Info.plist"), "rb") as fh:
                refinfo = plistlib.load(fh)
            for key in ("CFBundleName", "CFBundleDisplayName", "CFBundleIdentifier", "LSMinimumSystemVersion",
                        "NSHighResolutionCapable", "NSHumanReadableCopyright", "LSApplicationCategoryType"):
                self.assertEqual(again[key], refinfo[key], key)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_icns_and_credits(self):
        tmp = tempfile.mkdtemp(prefix="tidy-ep-icns-")
        try:
            icns = self.bd.build_icns(os.path.join(tmp, "tidy-ep.icns"))
            self.assertEqual(icns.read_bytes()[:4], b"icns")
            self.assertFalse(os.path.exists(os.path.join(tmp, "tidy-ep.png")))
            credits = self.bd.write_credits(os.path.join(tmp, "Credits.html"))
            self.assertEqual(credits.read_text(encoding="utf-8"), macapp.credits_html())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_pyinstaller_command(self):
        cmd = self.bd.pyinstaller_command("/tmp/tidy-ep.icns", "/tmp/work", "/tmp/out", python="python3")
        self.assertEqual(cmd[:3], ["python3", "-m", "PyInstaller"])
        for flag in ("--windowed", "--onedir", "--noconfirm", "--clean"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--name") + 1], "tidy-ep")
        self.assertEqual(cmd[cmd.index("--icon") + 1], "/tmp/tidy-ep.icns")
        self.assertEqual(cmd[cmd.index("--osx-bundle-identifier") + 1], macapp.BUNDLE_ID)
        data = cmd[cmd.index("--add-data") + 1]
        self.assertTrue(data.endswith(os.pathsep + "tidy_ep/assets"), data)
        self.assertTrue(os.path.isdir(data.split(os.pathsep)[0]))
        collected = [cmd[i + 1] for i, c in enumerate(cmd) if c == "--collect-submodules"]
        self.assertIn("mutagen", collected)
        self.assertIn("mediafile", collected)
        self.assertTrue(cmd[-1].endswith(os.path.join("scripts", "gui_entry.py")))

    def test_entry_script(self):
        with open(os.path.join(ROOT, "scripts", "gui_entry.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("from tidy_ep.gui import main", src)
        compile(src, "gui_entry.py", "exec")

    def test_staging_folder(self):
        tmp = tempfile.mkdtemp(prefix="tidy-ep-stage-")
        try:
            app = os.path.join(tmp, "tidy-ep.app", "Contents")
            os.makedirs(os.path.join(app, "MacOS"))
            os.symlink("MacOS", os.path.join(app, "Link"))
            staging = self.bd.stage_dmg_folder(os.path.join(tmp, "tidy-ep.app"), os.path.join(tmp, "staging"))
            self.assertTrue(os.path.isdir(os.path.join(staging, "tidy-ep.app", "Contents", "MacOS")))
            self.assertTrue(os.path.islink(os.path.join(staging, "tidy-ep.app", "Contents", "Link")))
            link = os.path.join(staging, "Applications")
            self.assertTrue(os.path.islink(link))
            self.assertEqual(os.readlink(link), "/Applications")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_sha256(self):
        tmp = tempfile.mkdtemp(prefix="tidy-ep-sha-")
        try:
            dmg = os.path.join(tmp, "tidy-ep-2.0.0-macos-arm64.dmg")
            with open(dmg, "wb") as fh:
                fh.write(b"fake dmg")
            out = self.bd.write_sha256(dmg)
            self.assertEqual(str(out), dmg + ".sha256")
            with open(out) as fh:
                self.assertEqual(fh.read(), hashlib.sha256(b"fake dmg").hexdigest() + "  tidy-ep-2.0.0-macos-arm64.dmg\n")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_refuses_non_macos(self):
        if sys.platform == "darwin":
            self.skipTest("macOS")
        self.assertEqual(self.bd.main([]), 2)


class CodesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bd = load_build_dmg()

    def test_codesign_app_signs_then_verifies(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append((list(cmd), kw))
            return mock.Mock(returncode=0)

        app = os.path.join("dist", "tidy-ep.app")
        with mock.patch.object(self.bd.subprocess, "run", side_effect=fake_run):
            out = self.bd.codesign_app(app)
        self.assertEqual(str(out), app)
        self.assertEqual([c for c, _ in calls], [
            ["codesign", "--force", "--deep", "--sign", "-", app],
            ["codesign", "--verify", "--deep", "--strict", app],
        ])
        for _, kw in calls:
            self.assertTrue(kw.get("check"))

    def test_codesign_app_accepts_path(self):
        from pathlib import Path
        calls = []
        with mock.patch.object(self.bd.subprocess, "run", side_effect=lambda cmd, **kw: calls.append(list(cmd))):
            self.bd.codesign_app(Path("/tmp/tidy-ep.app"))
        self.assertEqual(calls[0][-1], "/tmp/tidy-ep.app")
        self.assertTrue(all(isinstance(a, str) for a in calls[0]))

    def test_codesign_app_fails_when_verify_fails(self):
        import subprocess

        def fake_run(cmd, **kw):
            if "--verify" in cmd:
                raise subprocess.CalledProcessError(1, cmd)
            return mock.Mock(returncode=0)

        with mock.patch.object(self.bd.subprocess, "run", side_effect=fake_run):
            with self.assertRaises(subprocess.CalledProcessError):
                self.bd.codesign_app("dist/tidy-ep.app")

    def test_main_resigns_after_bundle_edits_and_before_hdiutil(self):
        import plistlib
        import types
        from pathlib import Path
        bd = self.bd
        tmp = tempfile.mkdtemp(prefix="tidy-ep-build-order-")
        out = Path(tmp) / "dist"
        events = []
        try:
            def fake_run(cmd, **kw):
                cmd = list(cmd)
                if "PyInstaller" in cmd:
                    events.append("pyinstaller")
                    contents = out / "tidy-ep.app" / "Contents"
                    (contents / "Resources").mkdir(parents=True)
                    (contents / "MacOS").mkdir()
                    with open(contents / "Info.plist", "wb") as fh:
                        plistlib.dump({"CFBundleExecutable": "tidy-ep"}, fh)
                elif cmd[0] == "codesign":
                    events.append("codesign " + " ".join(cmd[1:-1]))
                    # main() resolves --out-dir, and on macOS /var is a symlink to /private/var
                    self.assertEqual(cmd[-1], str((out / "tidy-ep.app").resolve()))
                    # signed only after Info.plist was patched and Credits.html copied
                    with open(out / "tidy-ep.app" / "Contents" / "Info.plist", "rb") as fh:
                        self.assertEqual(plistlib.load(fh)["CFBundleName"], "tidy-ep")
                    self.assertTrue((out / "tidy-ep.app" / "Contents" / "Resources" / "Credits.html").is_file())
                elif cmd[0] == "hdiutil":
                    events.append("hdiutil")
                    Path(cmd[-1]).write_bytes(b"fake dmg")
                return mock.Mock(returncode=0)

            real_stage = bd.stage_dmg_folder

            def stage(app, staging):
                events.append("stage")
                return real_stage(app, staging)

            with mock.patch.object(sys, "platform", "darwin"), \
                    mock.patch.dict(sys.modules, {"PyInstaller": types.ModuleType("PyInstaller")}), \
                    mock.patch.object(bd.subprocess, "run", side_effect=fake_run), \
                    mock.patch.object(bd, "stage_dmg_folder", side_effect=stage):
                rc = bd.main(["--version", "2.0.0", "--arch", "arm64", "--out-dir", str(out)])
            self.assertEqual(rc, 0)
            self.assertEqual(events, [
                "pyinstaller",
                "codesign --force --deep --sign -",
                "codesign --verify --deep --strict",
                "stage",
                "hdiutil",
            ])
            self.assertTrue((out / "tidy-ep-2.0.0-macos-arm64.dmg.sha256").is_file())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)



class WorkflowTests(unittest.TestCase):
    PATH = os.path.join(ROOT, ".github", "workflows", "release-dmg.yml")

    def setUp(self):
        with open(self.PATH, encoding="utf-8") as fh:
            self.text = fh.read()

    def test_yaml_parses_when_pyyaml_available(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        data = yaml.safe_load(self.text)
        on = data.get("on", data.get(True))
        self.assertEqual(on["release"]["types"], ["published"])
        self.assertIn("tag", on["workflow_dispatch"]["inputs"])
        self.assertEqual(data["permissions"]["contents"], "write")
        matrix = data["jobs"]["build"]["strategy"]["matrix"]["include"]
        self.assertEqual({m["arch"] for m in matrix}, {"arm64", "x86_64"})

    def test_structure(self):
        t = self.text
        self.assertNotIn("\t", t)
        for needle in ("release:", "types: [published]", "workflow_dispatch:", "tag:",
                       'description: "Release tag to attach DMG to (e.g. v2.0.0)"',
                       "contents: write", "fail-fast: false", "runner: macos-15 ", "macos-15-intel",
                       "actions/checkout@v4", "actions/setup-python@v5", 'python-version: "3.12"',
                       "import tkinter", "pip install . pyinstaller", "python -m unittest discover -s tests",
                       "scripts/build_dmg.py", "actions/upload-artifact@v4", "gh release upload",
                       "--clobber", "Credits.html", "tidy-ep.icns"):
            self.assertIn(needle, t, needle)
        self.assertNotIn("macos-14", t)   # retired November 2026
        self.assertNotIn("brew install", t)
        self.assertIn("ref: ${{ github.event.release.tag_name || github.ref }}", t)

    def test_smoke_test_verifies_code_signature(self):
        t = self.text
        start = t.index("- name: Smoke-test the app bundle")
        end = t.index("- name: Upload build artifacts")
        smoke = t[start:end]
        self.assertIn("codesign --verify --deep --strict --verbose=2", smoke)
        # verified on the built bundle, after the build step
        self.assertLess(t.index("- name: Build the .dmg"), start)


try:
    import tkinter as tk  # noqa: F401
    HAVE_TK = True
except Exception:  # pragma: no cover
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, "tkinter not available")
class FrozenGuiUpdateTests(unittest.TestCase):
    def setUp(self):
        from tidy_ep import gui, config as cfg
        from tidy_ep.gui_model import AppController
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-frozengui-")
        self.net = mock.patch("urllib.request.urlopen", side_effect=AssertionError("no internet in tests"))
        self.net.start()
        self.root = tk.Tk()
        self.app = gui.App(self.root, AppController(cfg.Settings(source=self.tmp),
                                                    conf_path=os.path.join(self.tmp, "c.json"), conf_dir=self.tmp))
        self.root.update()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass
        self.net.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def walk(self, w):
        for c in w.winfo_children():
            yield c
            yield from self.walk(c)

    def texts(self, w):
        out = []
        for c in self.walk(w):
            try:
                out.append(str(c.cget("text")))
            except Exception:
                pass
        return out

    def open_dialog(self, frozen):
        res = updates.UpdateCheckResult("update_available", __version__, "2.1.0",
                                        "https://github.com/ioannisgalbos/tidy-ep/releases/tag/v2.1.0", "notes")
        with mock.patch.object(updates, "is_frozen_app", return_value=frozen), \
                mock.patch.object(self.app, "_run_update_check_async", side_effect=lambda cb: cb(res)):
            w = self.app.show_update_check()
            self.root.update()
        return w

    def test_frozen_hides_update_now_and_shows_dmg_note(self):
        w = self.open_dialog(True)
        texts = self.texts(w)
        self.assertNotIn("Update Now", texts)
        self.assertIsNone(self.app.update_now_button)
        self.assertIn("Open Release Page", texts)
        self.assertIn(updates.DMG_UPDATE_NOTE, texts)
        self.assertIn("Copy command", texts)          # Terminal option kept
        self.assertIn("Accent.TButton", str(self.app.update_open_button.cget("style")))
        with mock.patch.object(updates, "is_frozen_app", return_value=True), \
                mock.patch.object(updates, "run_self_update") as run:
            self.app.start_self_update()
            run.assert_not_called()

    def test_install_sh_install_keeps_update_now(self):
        w = self.open_dialog(False)
        texts = self.texts(w)
        self.assertIn("Update Now", texts)
        self.assertIn("Open Release Page", texts)
        self.assertNotIn(updates.DMG_UPDATE_NOTE, texts)
        self.assertIn("Accent.TButton", str(self.app.update_now_button.cget("style")))


class CertifiBundleTests(unittest.TestCase):
    def setUp(self):
        self.bd = load_build_dmg()

    def test_pyinstaller_bundles_certifi_when_asked(self):
        on = self.bd.pyinstaller_command("/tmp/tidy-ep.icns", "/tmp/work", "/tmp/out", python="python3",
                                         include_certifi=True)
        self.assertEqual(on[on.index("--collect-data") + 1], "certifi")
        hidden = [on[i + 1] for i, c in enumerate(on) if c == "--hidden-import"]
        self.assertIn("certifi", hidden)
        self.assertEqual(on[-1], str(self.bd.ENTRY))
        off = self.bd.pyinstaller_command("/tmp/tidy-ep.icns", "/tmp/work", "/tmp/out", python="python3",
                                          include_certifi=False)
        self.assertNotIn("--collect-data", off)
        self.assertNotIn("certifi", off)

    def test_pyinstaller_default_follows_installed_certifi(self):
        cmd = self.bd.pyinstaller_command("/tmp/tidy-ep.icns", "/tmp/work", "/tmp/out", python="python3")
        self.assertEqual("--collect-data" in cmd, self.bd.have_certifi())
        with mock.patch.object(self.bd, "have_certifi", return_value=True):
            self.assertIn("--collect-data", self.bd.pyinstaller_command("/tmp/a.icns", "/tmp/w", "/tmp/o"))

    def test_workflow_installs_and_checks_certifi(self):
        with open(os.path.join(ROOT, ".github", "workflows", "release-dmg.yml"), encoding="utf-8") as fh:
            t = fh.read()
        self.assertIn("pip install . pyinstaller certifi", t)
        smoke = t[t.index("- name: Smoke-test the app bundle"):t.index("- name: Upload build artifacts")]
        self.assertIn("cacert.pem", smoke)
        self.assertIn("certifi/cacert.pem", smoke)

    def test_gui_entry_sets_ca_bundle_before_gui(self):
        src = open(os.path.join(ROOT, "scripts", "gui_entry.py"), encoding="utf-8").read()
        self.assertIn("use_ca_bundle_env()", src)
        self.assertLess(src.index("use_ca_bundle_env()\n"), src.index("from tidy_ep.gui import main"))


if __name__ == "__main__":
    unittest.main()
