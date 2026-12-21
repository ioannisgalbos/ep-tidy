"""Update checker: versions, schedule, GitHub Releases lookup, settings, app windows and CLI."""
import io, json, os, shutil, socket, tempfile, time, unittest, urllib.error
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

import helpers  # noqa: F401  (puts the repo on sys.path)
from tidy_ep import __version__, cli, config as cfg, updates
from tidy_ep.updates import (UpdateCheckResult, check_for_updates, is_newer_version, parse_version,
                             should_check_for_updates)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def release(tag, body="notes", url=None):
    return FakeResponse(json.dumps({"tag_name": tag, "body": body,
                                    "html_url": url or "https://github.com/ioannisgalbos/tidy-ep/releases/tag/" + tag}).encode())


def http_error(code):
    return urllib.error.HTTPError(updates.RELEASES_API_URL, code, "err", {}, None)


class VersionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_version("v2.1.0"), (2, 1, 0))
        self.assertEqual(parse_version("2.0.0"), (2, 0, 0))
        self.assertEqual(parse_version("V2.0"), (2, 0))
        self.assertEqual(parse_version(" v3 "), (3,))
        self.assertEqual(parse_version("v2.1.0-beta.1"), (2, 1, 0))
        self.assertEqual(parse_version(""), (0,))
        self.assertEqual(parse_version("nightly"), (0,))
        self.assertEqual(parse_version(None), (0,))

    def test_is_newer(self):
        self.assertTrue(is_newer_version("v2.1.0", "2.0.0"))
        self.assertTrue(is_newer_version("2.0.1", "v2.0.0"))
        self.assertTrue(is_newer_version("v2.1", "2.0.0"))
        self.assertTrue(is_newer_version("v3.0.0", "2.9.9"))
        self.assertTrue(is_newer_version("v2.0.0.1", "2.0.0"))
        self.assertFalse(is_newer_version("v2.0.0", "2.0.0"))
        self.assertFalse(is_newer_version("v2.0", "2.0.0"))
        self.assertFalse(is_newer_version("v1.9.9", "2.0.0"))
        self.assertFalse(is_newer_version("v2.0.0", "2.1"))


class ScheduleTests(unittest.TestCase):
    NOW = 1_800_000_000.0

    def test_never_checked_is_due(self):
        for f in ("daily", "weekly", "monthly"):
            self.assertTrue(should_check_for_updates(f, 0, self.NOW), f)
            self.assertTrue(should_check_for_updates(f, 0.0, self.NOW), f)

    def test_intervals(self):
        day = 86_400
        self.assertEqual(updates.FREQUENCY_SECONDS, {"daily": day, "weekly": 7 * day, "monthly": 30 * day})
        for f, span in updates.FREQUENCY_SECONDS.items():
            self.assertFalse(should_check_for_updates(f, self.NOW - span + 60, self.NOW), f)
            self.assertTrue(should_check_for_updates(f, self.NOW - span, self.NOW), f)
            self.assertTrue(should_check_for_updates(f, self.NOW - span - 1, self.NOW), f)

    def test_never_and_unknown(self):
        self.assertFalse(should_check_for_updates("never", 0, self.NOW))
        self.assertFalse(should_check_for_updates("hourly", 0, self.NOW))
        self.assertFalse(should_check_for_updates("", 0, self.NOW))

    def test_uses_current_time_by_default(self):
        with mock.patch.object(updates.time, "time", return_value=self.NOW):
            self.assertFalse(should_check_for_updates("daily", self.NOW - 10))
            self.assertTrue(should_check_for_updates("daily", self.NOW - 90_000))

    def test_normalize(self):
        self.assertEqual(updates.normalize_frequency("Monthly"), "monthly")
        self.assertEqual(updates.normalize_frequency("bogus"), "weekly")
        self.assertEqual(updates.normalize_frequency(None), "weekly")


class LookupTests(unittest.TestCase):
    def check(self, side_effect, current="2.0.0"):
        with mock.patch("urllib.request.urlopen", side_effect=side_effect) as op:
            res = check_for_updates(current)
        return res, op

    def test_request_headers(self):
        res, op = self.check(lambda req, timeout=None: release("v2.0.0"))
        req = op.call_args.args[0]
        self.assertEqual(req.full_url, "https://api.github.com/repos/ioannisgalbos/tidy-ep/releases/latest")
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers["accept"], "application/vnd.github+json")
        self.assertEqual(headers["user-agent"], "tidy-ep/2.0.0 (https://github.com/ioannisgalbos/tidy-ep)")
        self.assertEqual(op.call_args.kwargs.get("timeout"), 5.0)

    def test_newer_release(self):
        res, _ = self.check(lambda req, timeout=None: release("v2.1.0", "Big improvements"))
        self.assertEqual(res.status, "update_available")
        self.assertEqual(res.latest_version, "2.1.0")
        self.assertEqual(res.release_url, "https://github.com/ioannisgalbos/tidy-ep/releases/tag/v2.1.0")
        self.assertEqual(res.release_notes, "Big improvements")
        self.assertIn("2.1.0", res.message)
        self.assertTrue(res.reached_github)

    def test_same_or_older_release(self):
        for tag in ("v2.0.0", "v1.9.9"):
            res, _ = self.check(lambda req, timeout=None, tag=tag: release(tag))
            self.assertEqual(res.status, "up_to_date", tag)
            self.assertEqual(res.message, "You're up to date (version 2.0.0).")

    def test_no_releases_yet(self):
        res, _ = self.check(http_error(404))
        self.assertEqual(res.status, "no_releases")
        self.assertEqual(res.message, "No releases have been published yet.")
        self.assertEqual(res.release_url, updates.RELEASES_PAGE_URL)
        self.assertTrue(res.reached_github)

    def test_network_failure(self):
        for err in (urllib.error.URLError("offline"), socket.timeout("slow"), OSError("no route")):
            res, _ = self.check(err)
            self.assertEqual(res.status, "error", err)
            self.assertTrue(res.message)
            self.assertFalse(res.reached_github)

    def test_rate_limited_and_bad_json(self):
        res, _ = self.check(http_error(403))
        self.assertEqual(res.status, "error")
        res, _ = self.check(lambda req, timeout=None: FakeResponse(b"<html>not json"))
        self.assertEqual(res.status, "error")

    def test_constants(self):
        self.assertEqual(updates.UPDATE_FREQUENCIES, ("daily", "weekly", "monthly", "never"))
        self.assertEqual(updates.UPDATE_COMMAND,
                         "curl -fsSL https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh | sh")
        self.assertEqual(UpdateCheckResult("up_to_date", "2.0.0").release_url, updates.RELEASES_PAGE_URL)


class ConfigUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-upd-")
        self.path = os.path.join(self.tmp, "config.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults(self):
        s = cfg.Settings()
        self.assertEqual(s.update_check_frequency, "weekly")
        self.assertEqual(s.last_update_check, 0.0)

    def test_roundtrip(self):
        cfg.save(cfg.Settings(update_check_frequency="monthly", last_update_check=1_700_000_000.5), self.path)
        t = cfg.load(self.path)
        self.assertEqual(t.update_check_frequency, "monthly")
        self.assertEqual(t.last_update_check, 1_700_000_000.5)

    def test_old_config_without_the_fields(self):
        with open(self.path, "w") as fh:
            json.dump({"source": "~/Music", "mode": "copy"}, fh)
        t = cfg.load(self.path)
        self.assertEqual((t.mode, t.update_check_frequency, t.last_update_check), ("copy", "weekly", 0.0))

    def test_invalid_values(self):
        self.assertEqual(cfg.Settings.from_dict({"update_check_frequency": "hourly"}).update_check_frequency, "weekly")
        self.assertEqual(cfg.Settings.from_dict({"update_check_frequency": "Never"}).update_check_frequency, "never")
        self.assertEqual(cfg.Settings.from_dict({"last_update_check": "nope"}).last_update_check, 0.0)
        self.assertEqual(cfg.Settings.from_dict({"last_update_check": -5}).last_update_check, 0.0)


class CliUpdateTests(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                rc = cli.main(list(args))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue() + err.getvalue()

    def test_update_available(self):
        r = UpdateCheckResult("update_available", __version__, "2.1.0",
                              "https://github.com/ioannisgalbos/tidy-ep/releases/tag/v2.1.0")
        with mock.patch.object(updates, "check_for_updates", return_value=r) as chk:
            rc, out = self.run_cli("--check-updates")
        chk.assert_called_once()
        self.assertEqual(rc, 0)
        self.assertIn("tidy-ep %s" % __version__, out)
        self.assertIn("Update available: tidy-ep 2.1.0", out)
        self.assertIn("releases/tag/v2.1.0", out)
        self.assertIn(updates.UPDATE_COMMAND, out)

    def test_other_outcomes_exit_zero(self):
        for status, needle in (("up_to_date", "up to date"), ("no_releases", "No releases have been published yet"),
                               ("error", "Could not check for updates")):
            with mock.patch.object(updates, "check_for_updates",
                                   return_value=UpdateCheckResult(status, __version__, message="offline")):
                rc, out = self.run_cli("--check-updates")
            self.assertEqual(rc, 0)
            self.assertIn(needle, out)

    def test_help_mentions_flag(self):
        rc, out = self.run_cli("--help")
        self.assertIn("--check-updates", out)


def _tk_ok():
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(os.environ.get("DISPLAY") and _tk_ok(), "needs tkinter and a display (e.g. xvfb-run)")
class GuiUpdateTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from tidy_ep import gui
        from tidy_ep.gui_model import AppController
        self.gui = gui
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-updgui-")
        self.conf = os.path.join(self.tmp, "c.json")
        self.net = mock.patch("urllib.request.urlopen", side_effect=AssertionError("tests must not reach the internet"))
        self.net.start()
        self.root = tk.Tk()
        self.app = gui.App(self.root, AppController(cfg.Settings(source=self.tmp), conf_path=self.conf, conf_dir=self.tmp))
        self.root.update()

    def tearDown(self):
        try:
            if self.root.winfo_exists():
                self.root.destroy()
        except Exception:
            pass
        self.net.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wait_for(self, cond, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            self.root.update()
            if cond():
                return True
            time.sleep(0.02)
        return False

    @staticmethod
    def walk(w):
        for c in w.winfo_children():
            yield c
            yield from GuiUpdateTests.walk(c)

    def texts(self, w):
        out = []
        for c in self.walk(w):
            try:
                out.append(str(c.cget("text")))
            except Exception:
                pass
        return out

    def sync_threads(self):
        """Make background checks run inline and deliver results immediately."""
        return mock.patch.object(self.app, "_run_update_check_async",
                                 side_effect=lambda cb: cb(updates.check_for_updates(__version__)))

    def test_building_the_window_does_not_schedule_a_check(self):
        self.assertIsNone(self.app._auto_check_id)
        pending = self.root.tk.call("after", "info")
        scripts = [str(self.root.tk.call("after", "info", i)) for i in (pending if isinstance(pending, tuple) else (pending,))]
        self.assertFalse(any("update" in s for s in scripts), scripts)

    def test_auto_check_only_when_due(self):
        self.assertIsNotNone(self.app.schedule_auto_update_check(delay_ms=60_000))
        first = self.app._auto_check_id
        self.app.close()
        self.assertIsNone(self.app._auto_check_id)
        self.assertNotIn(first, [str(i) for i in (self.root.tk.call("after", "info") or ())])

    def test_auto_check_respects_frequency(self):
        self.app.c.s.update_check_frequency = "never"
        self.assertIsNone(self.app.schedule_auto_update_check())
        self.app.c.s.update_check_frequency = "weekly"
        self.app.c.s.last_update_check = time.time()
        self.assertIsNone(self.app.schedule_auto_update_check())
        with mock.patch.dict(os.environ, {"TIDY_EP_NO_UPDATE_CHECK": "1"}):
            self.app.c.s.last_update_check = 0
            self.assertIsNone(self.app.schedule_auto_update_check())

    def test_background_check_shows_banner_only_for_updates(self):
        newer = UpdateCheckResult("update_available", __version__, "2.1.0")
        with mock.patch.object(updates, "check_for_updates", return_value=newer) as chk:
            self.app._maybe_auto_check_updates()
            self.assertTrue(self.wait_for(lambda: self.app._update_banner is not None))
        chk.assert_called_once()
        self.assertIn("Update available: tidy-ep 2.1.0 is out", " ".join(self.texts(self.app._update_banner)))
        buttons = [str(c.cget("text")) for c in self.walk(self.app._update_banner) if c.winfo_class() == "TButton"]
        self.assertEqual(sorted(buttons), ["Dismiss", "View update"])
        # the banner sits under the header and above the main body
        packed = [str(w) for w in self.app._outer.pack_slaves()]
        self.assertLess(packed.index(str(self.app._update_banner)), packed.index(str(self.app._body)))
        # last check remembered and saved
        self.assertGreater(cfg.load(self.conf).last_update_check, 0)
        # View update opens the update window with the result
        [b for b in self.walk(self.app._update_banner) if str(b.cget("text")) == "View update"][0].invoke()
        self.root.update()
        self.assertIn("Update available: tidy-ep 2.1.0", str(self.app.update_status.cget("text")))
        self.app._update_dialog.destroy()
        [b for b in self.walk(self.app._update_banner) if str(b.cget("text")) == "Dismiss"][0].invoke()
        self.root.update()
        self.assertIsNone(self.app._update_banner)

    def test_background_check_is_silent_otherwise(self):
        for status in ("up_to_date", "no_releases", "error"):
            self.app.c.s.last_update_check = 0
            with mock.patch.object(updates, "check_for_updates", return_value=UpdateCheckResult(status, __version__)):
                self.app._maybe_auto_check_updates()
                self.wait_for(lambda: False, 0.3)
            self.assertIsNone(self.app._update_banner, status)
            tops = [w for w in self.root.winfo_children() if w.winfo_class() == "Toplevel"]
            self.assertEqual(tops, [], status)
            if status == "error":
                self.assertEqual(self.app.c.s.last_update_check, 0, "offline errors are retried next launch")
            else:
                self.assertGreater(self.app.c.s.last_update_check, 0, status)

    def test_manual_dialog_up_to_date(self):
        with mock.patch.object(updates, "check_for_updates", return_value=UpdateCheckResult("up_to_date", __version__)), \
                self.sync_threads():
            w = self.app.show_update_check()
            self.root.update()
        self.assertEqual(w.title(), "Check for Updates")
        self.assertEqual(str(self.app.update_status.cget("text")), "You're up to date (version %s)." % __version__)
        self.assertIn("Installed version: %s" % __version__, self.texts(w))
        self.assertEqual(str(self.app.update_freq_combo.cget("state")), "readonly")
        self.assertEqual(list(self.app.update_freq_combo.cget("values")), ["Daily", "Weekly", "Monthly", "Never"])
        self.assertIs(self.app.show_update_check(), w)
        w.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(w.winfo_exists())

    def test_manual_dialog_update_available(self):
        r = UpdateCheckResult("update_available", __version__, "2.1.0",
                              "https://github.com/ioannisgalbos/tidy-ep/releases/tag/v2.1.0", "What is new\n- faster")
        with mock.patch.object(updates, "check_for_updates", return_value=r), self.sync_threads():
            w = self.app.show_update_check()
            self.root.update()
        self.assertIn("Update available: tidy-ep 2.1.0", str(self.app.update_status.cget("text")))
        self.assertIn("- faster", self.app.update_notes.get("1.0", "end"))
        self.assertEqual(self.app.update_command_entry.get(), updates.UPDATE_COMMAND)
        texts = self.texts(w)
        self.assertIn("Open Release Page", texts)
        self.assertIn("Copy command", texts)
        with mock.patch.object(self.gui.webbrowser, "open") as op:
            self.app.update_open_button.invoke()
        op.assert_called_once_with("https://github.com/ioannisgalbos/tidy-ep/releases/tag/v2.1.0")
        self.app.update_copy_button.invoke()
        self.root.update()
        self.assertEqual(self.root.clipboard_get(), updates.UPDATE_COMMAND)

    def test_manual_dialog_no_releases_and_error(self):
        for status, needle in (("no_releases", "No releases have been published yet."),
                               ("error", "Could not reach GitHub")):
            with mock.patch.object(updates, "check_for_updates",
                                   return_value=UpdateCheckResult(status, __version__,
                                                                  message="Could not reach GitHub. Please check your internet connection.")), \
                    self.sync_threads():
                w = self.app.show_update_check()
                self.root.update()
            self.assertIn(needle, str(self.app.update_status.cget("text")))
            self.assertNotIn("Copy command", self.texts(w))
            w.destroy()
            self.root.update()

    def test_frequency_change_is_saved_immediately(self):
        with mock.patch.object(updates, "check_for_updates", return_value=UpdateCheckResult("up_to_date", __version__)), \
                self.sync_threads():
            self.app.show_update_check()
        cb = self.app.update_freq_combo
        cb.set("Monthly")
        cb.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(self.app.c.s.update_check_frequency, "monthly")
        self.assertEqual(cfg.load(self.conf).update_check_frequency, "monthly")
        # About shows the same choice and can change it too
        about = self.app.show_about()
        self.root.update()
        self.assertEqual(str(self.app.about_freq_combo.get()), "Monthly")
        self.assertIn("Check now", self.texts(about))
        self.app.about_freq_combo.set("Never")
        self.app.about_freq_combo.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(cfg.load(self.conf).update_check_frequency, "never")
        self.assertEqual(str(cb.get()), "Never")
        self.app.about_check_now.invoke()
        self.assertTrue(self.wait_for(lambda: self.app._update_dialog is not None
                                      and "up to date" in str(self.app.update_status.cget("text"))))
        self.assertEqual(self.app._update_dialog.title(), "Check for Updates")

    def test_macos_menu_item(self):
        self.app._setup_macos_menu()
        apple = self.app._macos_menus["apple"]
        labels = [apple.entrycget(i, "label") for i in range(apple.index("end") + 1)]
        self.assertEqual(labels, ["About tidy-ep", "Check for Updates\u2026"])
        with mock.patch.object(updates, "check_for_updates", return_value=UpdateCheckResult("up_to_date", __version__)), \
                self.sync_threads():
            apple.invoke(1)
            self.root.update()
        self.assertEqual(self.app._update_dialog.title(), "Check for Updates")
        self.assertEqual(str(self.app._update_dialog.cget("menu")), str(self.app._macos_menubar))

    def test_dialog_themes(self):
        for dark in (True, False):
            self.app.theme = "dark" if dark else "light"
            self.app.pal = self.gui.palette_for(self.app.theme)
            r = UpdateCheckResult("update_available", __version__, "9.0.0", "", "notes")
            with mock.patch.object(updates, "check_for_updates", return_value=r), self.sync_threads():
                w = self.app.show_update_check()
                self.root.update()
            p = self.app.pal
            self.assertEqual(self.app.update_notes.cget("background"), p["help_bg"])
            self.assertEqual(self.app.update_notes.cget("foreground"), p["help_fg"])
            w.destroy()
            self.root.update()


if __name__ == "__main__":
    unittest.main()
