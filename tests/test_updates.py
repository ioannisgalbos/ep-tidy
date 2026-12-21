"""Update checker: versions, schedule, GitHub Releases lookup, settings, app windows and CLI."""
import io, json, os, shutil, sys, socket, tempfile, time, tkinter as tk, unittest, urllib.error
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
        res, op = self.check(lambda req, timeout=None, **_kw: release("v2.0.0"))
        req = op.call_args.args[0]
        self.assertEqual(req.full_url, "https://api.github.com/repos/ioannisgalbos/tidy-ep/releases/latest")
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers["accept"], "application/vnd.github+json")
        self.assertEqual(headers["user-agent"], "tidy-ep/2.0.0 (https://github.com/ioannisgalbos/tidy-ep)")
        self.assertEqual(op.call_args.kwargs.get("timeout"), 5.0)

    def test_newer_release(self):
        res, _ = self.check(lambda req, timeout=None, **_kw: release("v2.1.0", "Big improvements"))
        self.assertEqual(res.status, "update_available")
        self.assertEqual(res.latest_version, "2.1.0")
        self.assertEqual(res.release_url, "https://github.com/ioannisgalbos/tidy-ep/releases/tag/v2.1.0")
        self.assertEqual(res.release_notes, "Big improvements")
        self.assertIn("2.1.0", res.message)
        self.assertTrue(res.reached_github)

    def test_same_or_older_release(self):
        for tag in ("v2.0.0", "v1.9.9"):
            res, _ = self.check(lambda req, timeout=None, tag=tag, **_kw: release(tag))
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
        res, _ = self.check(lambda req, timeout=None, **_kw: FakeResponse(b"<html>not json"))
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


# --------------------------------------------------------------------------- one-click update
class FakeProc:
    def __init__(self, lines, rc=0):
        self.stdout = io.StringIO("".join(l + "\n" for l in lines))
        self.rc = rc
        self.killed = False

    def wait(self, timeout=None):
        return self.rc

    def kill(self):
        self.killed = True


class SelfUpdateTests(unittest.TestCase):
    def run_update(self, popen, download=None, **kw):
        download = download or (lambda req, timeout=None, **_kw: FakeResponse(b"#!/bin/sh\necho hi\n"))
        with mock.patch("urllib.request.urlopen", side_effect=download) as op, \
                mock.patch.object(updates.subprocess, "Popen", side_effect=popen) as po:
            res = updates.run_self_update(**kw)
        return res, op, po

    def test_success_streams_lines_and_cleans_up(self):
        seen_paths = []
        def popen(cmd, **kwargs):
            seen_paths.append(cmd)
            self.assertEqual(cmd[0], "sh")
            self.assertTrue(os.path.exists(cmd[1]), "script written to a temp file")
            with open(cmd[1], "rb") as fh:
                self.assertTrue(fh.read().startswith(b"#!/bin/sh"))
            self.assertEqual(kwargs.get("stdin"), updates.subprocess.DEVNULL)
            self.assertIn("/opt/homebrew/bin", kwargs["env"]["PATH"].split(os.pathsep))
            return FakeProc(["downloading tidy-ep (main) ...", "Done."])
        lines = []
        res, op, po = self.run_update(popen, on_line=lines.append)
        self.assertTrue(res.ok)
        self.assertEqual(res.returncode, 0)
        self.assertIn("Update installed!", res.message)
        self.assertIn("Done.", res.output)
        self.assertIn("downloading tidy-ep (main) ...", lines)
        self.assertFalse(os.path.exists(seen_paths[0][1]), "temp script removed")
        req = op.call_args.args[0]
        self.assertEqual(req.full_url, "https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh")
        self.assertEqual(op.call_args.kwargs.get("timeout"), 15.0)
        self.assertEqual(updates.INSTALL_SCRIPT_URL, "https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh")

    def test_subprocess_failure(self):
        res, _, _ = self.run_update(lambda cmd, **kw: FakeProc(["pip install failed"], rc=1))
        self.assertFalse(res.ok)
        self.assertEqual(res.returncode, 1)
        self.assertIn("exit code 1", res.message)
        self.assertIn("pip install failed", res.output)

    def test_download_error(self):
        res, _, po = self.run_update(lambda cmd, **kw: FakeProc([]),
                                     download=urllib.error.URLError("offline"))
        self.assertFalse(res.ok)
        self.assertIn("Could not download", res.message)
        po.assert_not_called()

    def test_download_that_is_not_a_script(self):
        res, _, po = self.run_update(lambda cmd, **kw: FakeProc([]),
                                     download=lambda req, timeout=None, **_kw: FakeResponse(b"<html>404</html>"))
        self.assertFalse(res.ok)
        po.assert_not_called()

    def test_cannot_start_sh(self):
        res, _, _ = self.run_update(OSError("no sh"))
        self.assertFalse(res.ok)
        self.assertIn("Could not start", res.message)

    def test_path_augmentation(self):
        env = updates.update_environment({"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
        parts = env["PATH"].split(os.pathsep)
        self.assertIn("/opt/homebrew/bin", parts)
        self.assertIn("/usr/local/bin", parts)
        self.assertIn(os.path.dirname(sys.executable), parts)
        self.assertLess(parts.index("/opt/homebrew/bin"), parts.index("/usr/bin"))
        self.assertEqual(parts[-4:], ["/usr/bin", "/bin", "/usr/sbin", "/sbin"])
        env = updates.update_environment({"PATH": "/opt/homebrew/bin:/usr/bin"})
        self.assertEqual(env["PATH"].split(os.pathsep).count("/opt/homebrew/bin"), 1)
        self.assertEqual(updates.update_environment({})["PATH"].split(os.pathsep)[0], "/opt/homebrew/bin")


class RelaunchTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="tidy-ep-home-")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_macos_app(self):
        app = os.path.join(self.home, "Applications", "tidy-ep.app")
        os.makedirs(app)
        with mock.patch.object(updates.sys, "platform", "darwin"), \
                mock.patch.object(updates.Path, "home", return_value=updates.Path(self.home)):
            self.assertEqual(updates.relaunch_command(), ["open", "-n", app])

    def test_without_app(self):
        with mock.patch.object(updates.sys, "platform", "darwin"), \
                mock.patch.object(updates.Path, "home", return_value=updates.Path(self.home)):
            self.assertEqual(updates.relaunch_command(), [sys.executable, "-m", "tidy_ep.gui"])
        with mock.patch.object(updates.sys, "platform", "linux"):
            self.assertEqual(updates.relaunch_command(), [sys.executable, "-m", "tidy_ep.gui"])

    def test_relaunch_app(self):
        with mock.patch.object(updates.subprocess, "Popen") as po:
            self.assertTrue(updates.relaunch_app())
        self.assertTrue(po.call_args.kwargs.get("start_new_session"))
        with mock.patch.object(updates.subprocess, "Popen", side_effect=OSError("nope")):
            self.assertFalse(updates.relaunch_app())


@unittest.skipUnless(os.environ.get("DISPLAY") and _tk_ok(), "needs tkinter and a display (e.g. xvfb-run)")
class GuiSelfUpdateTests(GuiUpdateTests):
    # reuse setUp/tearDown/helpers, but not the inherited tests
    def run(self, result=None):
        if self._testMethodName in GuiUpdateTests.__dict__ and not self._testMethodName.startswith("test_update_now") \
                and self._testMethodName != "test_restart_after_update":
            return None
        return super().run(result)

    NEWER = UpdateCheckResult("update_available", __version__, "2.1.0",
                              "https://github.com/ioannisgalbos/tidy-ep/releases/tag/v2.1.0", "notes")

    def open_dialog(self):
        with mock.patch.object(updates, "check_for_updates", return_value=self.NEWER), self.sync_threads():
            w = self.app.show_update_check()
            self.root.update()
        return w

    def install_inline(self, result, lines=()):
        def fake(on_line=None, **kw):
            for ln in lines:
                on_line(ln)
            return result
        return mock.patch.object(updates, "run_self_update", side_effect=fake)

    def test_update_now_button_shown(self):
        w = self.open_dialog()
        texts = self.texts(w)
        self.assertIn("Update Now", texts)
        self.assertIn("Open Release Page", texts)
        self.assertIn("Copy command", texts)
        self.assertNotIn("Restart tidy-ep", texts)
        self.assertEqual(str(self.app.update_now_button.master), str(self.app.update_open_button.master))

    def test_update_now_blocked_while_running(self):
        w = self.open_dialog()
        with mock.patch.object(type(self.app.c), "running", new_callable=mock.PropertyMock, return_value=True), \
                mock.patch.object(updates, "run_self_update") as run:
            # re-render with a run going: disabled with the explanation
            self.app._show_update_result(self.NEWER)
            self.root.update()
            self.assertIn("disabled", self.app.update_now_button.state())
            self.assertIn("Finish or cancel the current organise run before updating.", self.texts(w))
            self.app.update_now_button.state(["!disabled"])
            self.app.start_self_update()   # even if clicked, nothing starts
            self.root.update()
        run.assert_not_called()
        self.assertFalse(self.app._installing)
        self.assertIn("disabled", self.app.update_now_button.state())

    def test_update_now_success_shows_restart(self):
        w = self.open_dialog()
        ok = updates.UpdateInstallResult(True, "Update installed! Restart tidy-ep to use the new version.", "Done.", 0)
        with self.install_inline(ok, ["downloading tidy-ep (main) ...", "Done."]):
            self.app.update_now_button.invoke()
            self.assertTrue(self.wait_for(lambda: self.app._update_installed))
        self.assertEqual(str(self.app.update_status.cget("text")),
                         "Update installed! Restart tidy-ep to use the new version.")
        self.assertIn("Restart tidy-ep", self.texts(w))
        self.assertFalse(self.app.update_now_button.winfo_ismapped())
        self.assertIn("disabled", self.app.update_check_again.state())
        self.assertIn("Copy command", self.texts(w), "Terminal fallback stays available")

    def test_update_now_failure(self):
        w = self.open_dialog()
        bad = updates.UpdateInstallResult(False, "The installer stopped with an error (exit code 1).",
                                          "creating environment\ninstall.sh: pip install failed", 1)
        with self.install_inline(bad):
            self.app.update_now_button.invoke()
            self.assertTrue(self.wait_for(lambda: getattr(self.app, "_install_result", None) is bad))
        self.assertEqual(str(self.app.update_status.cget("text")), "The update could not be installed.")
        note = str(self.app.update_install_note.cget("text"))
        self.assertIn("exit code 1", note)
        self.assertIn("pip install failed", note)
        self.assertIn("Terminal command below", note)
        self.assertNotIn("disabled", self.app.update_now_button.state())
        self.assertNotIn("Restart tidy-ep", self.texts(w))

    def test_restart_after_update(self):
        self.open_dialog()
        ok = updates.UpdateInstallResult(True, "ok", "", 0)
        with self.install_inline(ok):
            self.app.update_now_button.invoke()
            self.assertTrue(self.wait_for(lambda: self.app._update_installed))
        with mock.patch.object(updates, "relaunch_app", return_value=True) as rel:
            self.app.update_restart_button.invoke()
            self.root.update()
        rel.assert_called_once_with()
        try:
            alive = bool(self.root.winfo_exists())
        except tk.TclError:
            alive = False
        self.assertFalse(alive)


for _name in list(GuiUpdateTests.__dict__):
    if _name.startswith("test_"):
        setattr(GuiSelfUpdateTests, _name, None)


if __name__ == "__main__":
    unittest.main()
