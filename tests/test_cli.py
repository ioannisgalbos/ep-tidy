"""Command line, settings file and macOS app bundle."""
import io, json, os, plistlib, shutil, stat, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

import helpers
from helpers import listing, small_library
from tidy_ep import cli, config as cfg, macapp


class EnvMixin:
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-cli-")
        self.conf = os.path.join(self.tmp, "conf")
        self.env = mock.patch.dict(os.environ, {"TIDY_EP_CONFIG_DIR": self.conf})
        self.env.start()
        os.environ.pop("DISCOGS_TOKEN", None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                rc = cli.main(list(args))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue() + err.getvalue()


class ConfigTests(EnvMixin, unittest.TestCase):
    def test_save_is_private_and_roundtrips(self):
        s = cfg.Settings(source="/music", discogs_token="tok", hierarchy="<genre>/<label>", lowercase=True)
        p = cfg.save(s)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        t = cfg.load()
        self.assertEqual((t.source, t.discogs_token, t.hierarchy, t.lowercase), ("/music", "tok", "<genre>/<label>", True))
        self.assertEqual(t.formats().hierarchy, ["<genre>", "<label>"])

    def test_bad_values_are_tolerated(self):
        t = cfg.Settings.from_dict({"mode": "explode", "skip": "a, b", "lowercase": 1, "unknown": 5})
        self.assertEqual((t.mode, t.skip, t.lowercase), ("inplace", ["a", "b"], True))
        os.makedirs(self.conf, exist_ok=True)
        with open(cfg.config_path(), "w") as fh:
            fh.write("{broken")
        self.assertEqual(cfg.load().mode, "inplace")

    def test_token_from_environment(self):
        with mock.patch.dict(os.environ, {"DISCOGS_TOKEN": "envtok"}):
            self.assertEqual(cfg.Settings().metadata().discogs_token, "envtok")

    def test_public_dict_masks_token(self):
        self.assertNotIn("tok123", json.dumps(cfg.Settings(discogs_token="tok123").public_dict()))


@unittest.skipUnless(helpers.have_ffmpeg(), "needs ffmpeg")
class CliTests(EnvMixin, unittest.TestCase):
    def test_list_presets(self):
        rc, out = self.run_cli("--list-presets")
        self.assertEqual(rc, 0)
        self.assertIn("<music>/<label>/<artist> - <release> [<label catno>] <year>", out)
        self.assertIn("<music>/<genre>/<artist> - <release> [<label catno>] <year>", out)

    def test_dry_run_genre_preset(self):
        lib = small_library(self.tmp)
        before = listing(lib)
        rc, out = self.run_cli(lib, "--preset", "genre", "--dry-run", "--skip", "_INBOX")
        self.assertEqual(rc, 0, out)
        self.assertIn("-> Jazz/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/", out)
        self.assertEqual(listing(lib), before)

    def test_real_run_copy_and_undo(self):
        lib = small_library(self.tmp)
        target = os.path.join(self.tmp, "out")
        rc, out = self.run_cli(lib, "--target", target, "--hierarchy", "<year>", "--release-format", "<artist> - <release>",
                               "--track-format", "<track> <title>", "--lowercase", "--skip", "_INBOX", "--yes")
        self.assertEqual(rc, 0, out)
        self.assertIn("2019/the velvet owls - midnight harbour/a1 lantern.mp3", listing(target))
        rc, out = self.run_cli("--undo")
        self.assertEqual(rc, 0, out)
        self.assertEqual(listing(target), [])

    def test_bad_format_is_reported(self):
        lib = small_library(self.tmp)
        rc, out = self.run_cli(lib, "--release-format", "<artist> <bpm>", "--dry-run")
        self.assertEqual(rc, 1)
        self.assertIn("unknown field <bpm>", out)

    def test_bad_fetch_item(self):
        rc, out = self.run_cli("--fetch", "tags,lyrics", "--dry-run")
        self.assertNotEqual(rc, 0)
        self.assertIn("lyrics", str(rc) + out)

    def test_missing_target(self):
        lib = small_library(self.tmp)
        rc, out = self.run_cli(lib, "--mode", "move", "--dry-run")
        self.assertEqual(rc, 1)
        self.assertIn("target folder", out)

    def test_save_show_config_and_token(self):
        rc, out = self.run_cli("--set-discogs-token", "abc123secret")
        self.assertEqual(rc, 0)
        self.assertEqual(stat.S_IMODE(os.stat(cfg.config_path()).st_mode), 0o600)
        self.assertEqual(cfg.load().discogs_token, "abc123secret")
        rc, out = self.run_cli("--show-config")
        self.assertNotIn("abc123secret", out)
        self.assertIn("*** (set)", out)
        lib = small_library(self.tmp)
        rc, out = self.run_cli(lib, "--preset", "genre-label", "--provider", "musicbrainz",
                               "--fetch", "tags,info", "--tag-fields", "label,year", "--save", "--dry-run", "--no-metadata")
        s = cfg.load()
        self.assertEqual((s.hierarchy, s.provider, s.fetch_cover, s.write_info, s.tag_fields, s.metadata_enabled),
                         ("<genre>/<label>", "musicbrainz", False, True, ["label", "year"], False))
        self.assertEqual(s.discogs_token, "abc123secret")

    def test_metadata_flags_reach_the_engine(self):
        s = cli.settings_from_args(cli.build_parser().parse_args(
            ["x", "--metadata", "--provider", "discogs", "--fetch", "cover,images", "--overwrite-tags"]), cfg.Settings())
        m = s.metadata()
        self.assertEqual((m.enabled, m.provider, m.fetch_tags, m.fetch_cover, m.extra_images, m.write_info, m.overwrite_tags),
                         (True, "discogs", False, True, True, False, True))

    def test_confirmation_in_terminal(self):
        lib = small_library(self.tmp)
        before = listing(lib)
        with mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", return_value="n"):
            stdin.isatty.return_value = True
            rc, out = self.run_cli(lib)
        self.assertEqual(rc, 1)
        self.assertIn("nothing changed", out)
        self.assertEqual(listing(lib), before)


class MacAppTests(EnvMixin, unittest.TestCase):
    def test_bundle(self):
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python="/opt/venv/bin/python")
        self.assertTrue(app.endswith("tidy-ep.app"))
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as fh:
            info = plistlib.load(fh)
        self.assertEqual(info["CFBundleExecutable"], "tidy-ep")
        self.assertEqual(info["CFBundlePackageType"], "APPL")
        exe = os.path.join(app, "Contents", "MacOS", "tidy-ep")
        self.assertTrue(os.access(exe, os.X_OK))
        with open(exe) as fh:
            self.assertIn('exec "/opt/venv/bin/python" -m tidy_ep.gui', fh.read())
        with open(os.path.join(app, "Contents", "Resources", "tidy-ep.png"), "rb") as fh:
            self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
        # rebuilding replaces the old bundle
        self.assertEqual(macapp.build_app(os.path.join(self.tmp, "Applications")), app)


class LauncherTests(unittest.TestCase):
    def test_repo_launchers_exist(self):
        for name in ("tidy-ep", "ep-import"):
            p = os.path.join(helpers.ROOT, name)
            self.assertTrue(os.access(p, os.X_OK), name)
        self.assertEqual(os.readlink(os.path.join(helpers.ROOT, "ep-tidy")), "ep-import")


class PolishCliTests(EnvMixin, unittest.TestCase):
    """--artwork-naming, --keep-only-essential / --remove-extras, the About copyright and the tidy-ep URLs."""

    def parse(self, *args):
        return cli.settings_from_args(cli.build_parser().parse_args(list(args)), cfg.Settings())

    def test_artwork_naming_flag(self):
        self.assertEqual(self.parse().artwork_naming, "release")
        self.assertEqual(self.parse("--artwork-naming", "short").artwork_naming, "short")
        self.assertEqual(self.parse("--artwork-naming", "release").artwork_naming, "release")
        rc, out = self.run_cli("--artwork-naming", "cover")
        self.assertEqual(rc, 2)
        o = cli.options_from_settings(self.parse("--artwork-naming", "short"), True)
        self.assertEqual(o.artwork_naming, "short")

    def test_keep_only_essential_flags(self):
        self.assertFalse(self.parse().keep_only_essential)
        self.assertTrue(self.parse("--keep-only-essential").keep_only_essential)
        self.assertTrue(self.parse("--remove-extras").keep_only_essential)
        s = cfg.Settings(keep_only_essential=True)
        a = cli.build_parser().parse_args(["--keep-extras"])
        self.assertFalse(cli.settings_from_args(a, s).keep_only_essential)
        self.assertTrue(cli.options_from_settings(self.parse("--remove-extras"), True).keep_only_essential)

    @unittest.skipUnless(helpers.have_ffmpeg(), "needs ffmpeg")
    def test_cli_dry_run_with_new_options(self):
        lib, src = helpers.ep_library(self.tmp)
        before = listing(lib)
        rc, out = self.run_cli(lib, "--dry-run", "--keep-only-essential", "--artwork-naming", "short")
        self.assertEqual(rc, 0, out)
        self.assertIn("-> cover.jpg", out)
        self.assertIn("(removed: moved to the undo stash)", out)
        self.assertEqual(listing(lib), before)

    def test_saved_settings_round_trip(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        rc, out = self.run_cli(empty, "--artwork-naming", "short", "--remove-extras", "--save", "--dry-run")
        self.assertEqual(rc, 0, out)
        rc, out = self.run_cli("--show-config")
        self.assertIn('"artwork_naming": "short"', out)
        self.assertIn('"keep_only_essential": true', out)
        s = cfg.load()
        self.assertEqual((s.artwork_naming, s.keep_only_essential), ("short", True))

    def test_info_plist_copyright(self):
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python="/opt/venv/bin/python")
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as fh:
            info = plistlib.load(fh)
        self.assertEqual(info["NSHumanReadableCopyright"], "Copyright \u00a9 2026 Ioannis Galbos")

    def test_repo_urls_point_to_tidy_ep(self):
        import tidy_ep
        from tidy_ep import metadata
        self.assertEqual(tidy_ep.HOMEPAGE, "https://github.com/ioannisgalbos/tidy-ep")
        self.assertIn("https://github.com/ioannisgalbos/tidy-ep", metadata.USER_AGENT)
        for rel in ("README.md", "install.sh", "pyproject.toml", "tidy_ep/metadata.py", "tidy_ep/macapp.py",
                    "docs/ep-tidy-classic.md"):
            with open(os.path.join(helpers.ROOT, rel), encoding="utf-8") as fh:
                text = fh.read()
            self.assertNotIn("ioannisgalbos/ep-tidy", text, rel)
        with open(os.path.join(helpers.ROOT, "install.sh")) as fh:
            self.assertIn('REPO_URL=${TIDY_EP_REPO:-"https://github.com/ioannisgalbos/tidy-ep"}', fh.read())
        with open(os.path.join(helpers.ROOT, "README.md")) as fh:
            readme = fh.read()
        self.assertIn("https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh", readme)
        self.assertIn("ep-tidy", readme, "the legacy ep-tidy / ep-import command notes stay")


class CreditsHtmlTests(EnvMixin, unittest.TestCase):
    def test_credits_html_in_bundle(self):
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python="/opt/venv/bin/python")
        p = os.path.join(app, "Contents", "Resources", "Credits.html")
        self.assertTrue(os.path.isfile(p))
        with open(p, encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn('<a href="https://github.com/ioannisgalbos/tidy-ep">', html)
        self.assertIn("MIT License", html)
        self.assertIn('<meta name="color-scheme" content="light dark">', html)
        self.assertIn("-apple-system", html)
        self.assertIn("prefers-color-scheme: dark", html)
        self.assertIn("Built with Python, Mutagen, MediaFile, Discogs API &amp; MusicBrainz", html)
        self.assertIn("Music collection organiser for macOS &amp; Terminal", html)

if __name__ == "__main__":
    unittest.main()


class MacAppBundledPythonTests(EnvMixin, unittest.TestCase):
    """tidy-ep.app runs its own copy of the Python binary so macOS shows 'tidy-ep' in the menu bar."""

    def _launcher(self, app):
        with open(os.path.join(app, "Contents", "MacOS", "tidy-ep")) as fh:
            return fh.read()

    def test_real_binary_is_copied_and_launched_from_the_bundle(self):
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python=sys.executable)
        bundled = os.path.join(app, "Contents", "MacOS", "tidy-ep-python")
        self.assertTrue(os.path.isfile(bundled))
        self.assertTrue(os.access(bundled, os.X_OK))
        self.assertFalse(os.path.islink(bundled))
        with open(macapp._resolve_real_python(sys.executable), "rb") as a, open(bundled, "rb") as b:
            src_bytes, dst_bytes = a.read(), b.read()
        if sys.platform == "darwin":
            # the copy is ad-hoc re-signed on macOS, which may rewrite the signature bytes
            self.assertEqual(dst_bytes[:4], src_bytes[:4])      # same Mach-O magic
            self.assertGreater(len(dst_bytes), 0)
        else:
            self.assertEqual(src_bytes, dst_bytes)      # byte-for-byte copy
        text = self._launcher(app)
        self.assertIn('exec "$DIR/tidy-ep-python" -m tidy_ep.gui "$@"', text)
        self.assertIn("PYTHONPATH=", text)
        self.assertIn("export PYTHONPATH", text)
        # the bundled interpreter finds tidy_ep through the launcher's environment
        probe = os.path.join(app, "Contents", "MacOS", "probe")
        with open(probe, "w") as fh:
            fh.write(text.replace("-m tidy_ep.gui", '-c "import tidy_ep, sys; print(tidy_ep.__file__)"'))
        env = dict(os.environ, HOME=self.tmp)
        env.pop("PYTHONPATH", None)
        res = subprocess.run(["sh", probe], capture_output=True, text=True, env=env, cwd=self.tmp)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("tidy_ep", res.stdout)

    def test_venv_python_sets_virtual_env_and_site_packages(self):
        venv = os.path.join(self.tmp, "venv")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True, capture_output=True)
        py = os.path.join(venv, "bin", "python")
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python=py)
        text = self._launcher(app)
        self.assertIn("export VIRTUAL_ENV=%s" % venv, text)
        sp = [p for p in macapp.site_packages(py) if p.startswith(venv) and p.endswith("site-packages")]
        self.assertTrue(sp, macapp.site_packages(py))
        self.assertIn(sp[0], text)
        self.assertTrue(os.path.isfile(os.path.join(app, "Contents", "MacOS", "tidy-ep-python")))

    def test_missing_python_falls_back(self):
        missing = os.path.join(self.tmp, "nowhere", "bin", "python")
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python=missing)
        self.assertFalse(os.path.exists(os.path.join(app, "Contents", "MacOS", "tidy-ep-python")))
        self.assertIn('exec "%s" -m tidy_ep.gui "$@"' % missing, self._launcher(app))

    def test_rebuild_replaces_bundled_binary(self):
        d = os.path.join(self.tmp, "Applications")
        macapp.build_app(d, python=sys.executable)
        app = macapp.build_app(d, python=os.path.join(self.tmp, "missing-python"))
        self.assertFalse(os.path.exists(os.path.join(app, "Contents", "MacOS", "tidy-ep-python")))

    def _framework(self, with_app=True, app_bytes=None):
        """A macOS framework layout: <prefix>/bin/python3.15 is a stub that execs the real
        interpreter in <prefix>/Resources/Python.app/Contents/MacOS/Python."""
        prefix = os.path.join(self.tmp, "Frameworks", "Python.framework", "Versions", "3.15")
        os.makedirs(os.path.join(prefix, "bin"))
        stub = os.path.join(prefix, "bin", "python3.15")
        with open(stub, "wb") as fh:
            fh.write(b"\xcf\xfa\xed\xfe" + b"framework stub that execs Python.app" + b"\x00" * 64)
        os.chmod(stub, 0o755)
        real = os.path.join(prefix, "Resources", "Python.app", "Contents", "MacOS", "Python")
        if with_app:
            os.makedirs(os.path.dirname(real))
            with open(real, "wb") as fh:
                fh.write(app_bytes if app_bytes is not None
                         else b"\xcf\xfa\xed\xfe" + b"the real framework interpreter" + b"\x01" * 256)
            os.chmod(real, 0o755)
        return prefix, stub, real

    def test_framework_stub_copies_the_python_app_binary(self):
        prefix, stub, real = self._framework()
        # through a venv symlink, as install.sh's venv python normally is
        venv_bin = os.path.join(self.tmp, "venv", "bin")
        os.makedirs(venv_bin)
        link = os.path.join(venv_bin, "python")
        os.symlink(stub, link)
        # macOS resolves /var -> /private/var, so compare fully resolved paths
        self.assertEqual(macapp._resolve_real_python(link), os.path.realpath(real))
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python=link)
        bundled = os.path.join(app, "Contents", "MacOS", "tidy-ep-python")
        with open(real, "rb") as a, open(bundled, "rb") as b:
            self.assertEqual(a.read(), b.read())      # the real interpreter, not the stub
        with open(stub, "rb") as a, open(bundled, "rb") as b:
            self.assertNotEqual(a.read(), b.read())
        self.assertTrue(os.access(bundled, os.X_OK))
        self.assertIn('exec "$DIR/tidy-ep-python" -m tidy_ep.gui "$@"', self._launcher(app))

    def test_without_python_app_the_binary_itself_is_copied(self):
        prefix, stub, real = self._framework(with_app=False)
        self.assertEqual(macapp._resolve_real_python(stub), os.path.realpath(stub))
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python=stub)
        with open(stub, "rb") as a, open(os.path.join(app, "Contents", "MacOS", "tidy-ep-python"), "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_python_app_with_relative_library_paths_falls_back(self):
        prefix, stub, real = self._framework(
            app_bytes=b"\xcf\xfa\xed\xfe" + b"@executable_path/../Python" + b"\x01" * 64)
        app = macapp.build_app(os.path.join(self.tmp, "Applications"), python=stub)
        self.assertFalse(os.path.exists(os.path.join(app, "Contents", "MacOS", "tidy-ep-python")))
        self.assertIn('exec "%s" -m tidy_ep.gui "$@"' % stub, self._launcher(app))
