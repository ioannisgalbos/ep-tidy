"""Command line, settings file and macOS app bundle."""
import io, json, os, plistlib, shutil, stat, tempfile, unittest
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


if __name__ == "__main__":
    unittest.main()
