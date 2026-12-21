"""AcoustID audio fingerprinting: fpcalc, lookup client, fallback integration, CLI, config and GUI."""
import json, os, shutil, stat, sys, tempfile, unittest
import urllib.parse
from unittest import mock

import helpers
from helpers import mk, listing, FakeWeb
from tidy_ep import acoustid as A
from tidy_ep import metadata as M
from tidy_ep import config as cfg
from tidy_ep import cli
from test_metadata import MB_ID, MB_RELEASE, CAA

KEY = "SECRET-ACOUSTID-KEY"
REL_A = "aaaaaaaa-0000-0000-0000-000000000001"
REL_B = "bbbbbbbb-0000-0000-0000-000000000002"
REL_C = "cccccccc-0000-0000-0000-000000000003"


def answer(*results):
    """results: (score, [release ids], title, artist)"""
    return {"status": "ok", "results": [
        {"id": "r%d" % i, "score": s, "recordings": [
            {"id": "rec%d" % i, "title": t, "artists": [{"name": a}], "releases": [{"id": r} for r in rels]}]}
        for i, (s, rels, t, a) in enumerate(results)]}


class FakePoster:
    def __init__(self, responses):
        self.responses = list(responses)   # (status, body) or Exception
        self.calls = []

    def __call__(self, url, data, headers, timeout):
        self.calls.append((url, data, dict(headers)))
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        status, body = r
        return status, {}, body if isinstance(body, bytes) else json.dumps(body).encode()


def script(path, body):
    with open(path, "w") as fh:
        fh.write(body)
    os.chmod(path, 0o755)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-acoustid-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def audio(self, name="a.mp3", data="audio"):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as fh:
            fh.write(data)
        return p


# ------------------------------------------------------------------ fpcalc
class FpcalcTests(Base):
    def test_find_order_bundle_then_path_then_common(self):
        bundle = os.path.join(self.tmp, "bundle")
        os.makedirs(bundle)
        bundled = script(os.path.join(bundle, "fpcalc"), "#!/bin/sh\n")
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        onpath = script(os.path.join(bindir, "fpcalc"), "#!/bin/sh\n")
        common = script(os.path.join(self.tmp, "brew-fpcalc"), "#!/bin/sh\n")
        env = dict(os.environ, PATH=bindir)
        with mock.patch.dict(os.environ, env), mock.patch.object(A, "COMMON_FPCALC", (common,)):
            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "_MEIPASS", bundle, create=True):
                self.assertEqual(A.find_fpcalc(), bundled)
            with mock.patch.object(sys, "frozen", False, create=True):
                self.assertEqual(A.find_fpcalc(), onpath)
            os.remove(onpath)
            # GUI .app on macOS: minimal PATH without Homebrew, so the common folders are checked
            self.assertEqual(A.find_fpcalc(), common)
            os.remove(common)
            self.assertIsNone(A.find_fpcalc())

    def test_parse_json_and_plain(self):
        self.assertEqual(A.parse_fpcalc_output('{"duration": 212.45, "fingerprint": "AQADtNqS"}'), (212, "AQADtNqS"))
        self.assertEqual(A.parse_fpcalc_output("FILE=x.mp3\nDURATION=185\nFINGERPRINT=AQAA_abc\n"), (185, "AQAA_abc"))
        self.assertIsNone(A.parse_fpcalc_output(""))
        self.assertIsNone(A.parse_fpcalc_output("{not json"))
        self.assertIsNone(A.parse_fpcalc_output("DURATION=0\nFINGERPRINT=x"))
        self.assertIsNone(A.parse_fpcalc_output("ERROR: could not decode"))

    def test_fingerprint_json_and_old_fpcalc_fallback(self):
        f = self.audio()
        new = script(os.path.join(self.tmp, "fpcalc-new"),
                     '#!/bin/sh\nif [ "$1" = "-json" ]; then echo \'{"duration": 200.6, "fingerprint": "JSONFP"}\'; exit 0; fi\nexit 1\n')
        self.assertEqual(A.fingerprint_file(f, new), (201, "JSONFP"))
        old = script(os.path.join(self.tmp, "fpcalc-old"),
                     '#!/bin/sh\nif [ "$1" = "-json" ]; then echo "unknown option" >&2; exit 2; fi\necho DURATION=99\necho FINGERPRINT=PLAINFP\n')
        self.assertEqual(A.fingerprint_file(f, old), (99, "PLAINFP"))

    def test_fingerprint_errors_are_none(self):
        f = self.audio()
        bad = script(os.path.join(self.tmp, "fpcalc-bad"), '#!/bin/sh\necho "ERROR: bad" >&2\nexit 1\n')
        self.assertIsNone(A.fingerprint_file(f, bad))
        self.assertIsNone(A.fingerprint_file(f, os.path.join(self.tmp, "does-not-exist")))
        slow = script(os.path.join(self.tmp, "fpcalc-slow"), '#!/bin/sh\nsleep 5\n')
        self.assertIsNone(A.fingerprint_file(f, slow, timeout=1))


# ------------------------------------------------------------------ client
    def test_fingerprint_valid_stdout_with_nonzero_exit(self):
        # fpcalc warns about a damaged MP3 frame on stderr and exits 3, but still prints the fingerprint
        f = self.audio()
        warn = script(os.path.join(self.tmp, "fpcalc-warn"),
                      '#!/bin/sh\nif [ "$1" = "-json" ]; then\n'
                      '  echo \'{"duration": 327.99, "fingerprint": "WARNFP"}\'\n'
                      'else\n  echo DURATION=328\n  echo FINGERPRINT=WARNFP\nfi\n'
                      'echo "ERROR: Error decoding audio frame (Invalid data found)" >&2\nexit 3\n')
        self.assertEqual(A.fingerprint_file(f, warn), (328, "WARNFP"))
        plain = script(os.path.join(self.tmp, "fpcalc-warn-plain"),
                       '#!/bin/sh\nif [ "$1" = "-json" ]; then echo "unknown option" >&2; exit 2; fi\n'
                       'echo DURATION=328\necho FINGERPRINT=PLAINWARN\n'
                       'echo "ERROR: Error decoding audio frame" >&2\nexit 3\n')
        self.assertEqual(A.fingerprint_file(f, plain), (328, "PLAINWARN"))
        # non-zero exit without a usable fingerprint is still a failure
        junk = script(os.path.join(self.tmp, "fpcalc-junk"),
                      '#!/bin/sh\necho "ERROR: could not decode"\nexit 3\n')
        self.assertIsNone(A.fingerprint_file(f, junk))


class ClientTests(Base):
    def client(self, poster, **kw):
        kw.setdefault("sleep", lambda s: None)
        return A.AcoustIDClient(KEY, kw.pop("cache", None), poster=poster, **kw)

    def test_empty_key_passed_directly_stays_empty_and_skips_lookup(self):
        # AcoustIDClient does not substitute the built-in key: an explicitly empty key means no lookup.
        # The built-in default is applied earlier, when the settings are resolved (Settings.acoustid_key).
        p = FakePoster([(200, answer((0.9, [REL_A], "T", "A")))])
        c = A.AcoustIDClient("", None, poster=p, sleep=lambda s: None)
        self.assertEqual(c.api_key, "")
        self.assertIsNone(c.lookup(200, "AQAA"))
        self.assertEqual(p.calls, [])

    def test_post_form_body(self):
        p = FakePoster([(200, answer((0.9, [REL_A], "T", "A")))])
        c = self.client(p)
        data = c.lookup(200, "AQADt" * 400)      # long fingerprint
        self.assertEqual(data["status"], "ok")
        url, body, headers = p.calls[0]
        self.assertEqual(url, "https://api.acoustid.org/v2/lookup")
        self.assertNotIn("?", url)
        form = urllib.parse.parse_qs(body.decode())
        self.assertEqual(form["client"], [KEY])
        self.assertEqual(form["duration"], ["200"])
        self.assertEqual(form["fingerprint"], ["AQADt" * 400])
        self.assertEqual(form["meta"], ["recordings+releases+releasegroups+compress"])
        self.assertEqual(headers["Content-Type"], "application/x-www-form-urlencoded")

    def test_rate_limit_spacing(self):
        now = [100.0]
        waits = []

        def sleep(s):
            waits.append(s)
            now[0] += s
        p = FakePoster([(200, answer())])
        c = self.client(p, sleep=sleep, clock=lambda: now[0])
        for i in range(3):
            c.lookup(100 + i, "FP%d" % i)
        self.assertEqual(len(waits), 2)
        for w in waits:
            self.assertAlmostEqual(w, A.MIN_INTERVAL, places=6)
        self.assertGreaterEqual(A.MIN_INTERVAL, 1 / 3)

    def test_retries_transient_errors(self):
        p = FakePoster([(503, b""), (429, b""), (200, answer((0.9, [REL_A], "T", "A")))])
        waits = []
        c = self.client(p, sleep=waits.append)
        self.assertEqual(c.lookup(10, "FP")["status"], "ok")
        self.assertEqual(len(p.calls), 3)
        p = FakePoster([OSError("down")])
        c = self.client(p)
        with self.assertRaises(M.FetchError):
            c.lookup(10, "FP")
        self.assertEqual(len(p.calls), 3)

    def test_bad_key_message_never_contains_key(self):
        p = FakePoster([(400, {"status": "error", "error": {"code": 4, "message": "invalid API key " + KEY}})])
        c = self.client(p)
        with self.assertRaises(M.FetchError) as cm:
            c.lookup(10, "FP")
        self.assertNotIn(KEY, str(cm.exception))
        self.assertIn("API key", str(cm.exception))

    def test_cache_fingerprint_and_lookup(self):
        cache = os.path.join(self.tmp, "cache")
        f = self.audio()
        calls = []

        def fp(path):
            calls.append(path)
            return 120, "FPRINT"
        p = FakePoster([(200, answer((0.9, [REL_A], "T", "A")))])
        c = A.AcoustIDClient(KEY, cache, poster=p, fingerprinter=fp, sleep=lambda s: None)
        m, notes = c.identify([f])
        self.assertEqual(m.release_id, REL_A)
        c2 = A.AcoustIDClient(KEY, cache, poster=p, fingerprinter=fp, sleep=lambda s: None)
        m2, _ = c2.identify([f])
        self.assertEqual(m2.release_id, REL_A)
        self.assertEqual(len(calls), 1, "fingerprint cached by path + mtime + size")
        self.assertEqual(len(p.calls), 1, "lookup cached")
        self.assertEqual(c2.fingerprints, 0)
        # a changed file is fingerprinted again
        with open(f, "a") as fh:
            fh.write("more")
        c2.identify([f])
        self.assertEqual(len(calls), 2)
        for root, dirs, files in os.walk(cache):
            for n in files:
                with open(os.path.join(root, n)) as fh:
                    self.assertNotIn(KEY, fh.read(), "API key never cached")

    def test_failed_fingerprints_are_not_cached(self):
        cache = os.path.join(self.tmp, "cache")
        f = self.audio()
        calls = []
        results = [None, (120, "FPRINT")]

        def fp(path):
            calls.append(path)
            return results.pop(0)
        c = A.AcoustIDClient(KEY, cache, poster=FakePoster([(200, answer())]), fingerprinter=fp, sleep=lambda s: None)
        self.assertIsNone(c.fingerprint(f))
        cached = [n for root, dirs, files in os.walk(cache) for n in files]
        self.assertEqual(cached, [], "a failed fingerprint must not be cached")
        self.assertEqual(c.fingerprint(f), (120, "FPRINT"), "the next run tries again")
        self.assertEqual(len(calls), 2)
        self.assertEqual(c.fingerprint(f), (120, "FPRINT"))
        self.assertEqual(len(calls), 2, "a successful fingerprint is cached")

    def test_legacy_cached_fingerprint_failures_are_ignored(self):
        cache = os.path.join(self.tmp, "cache")
        f = self.audio()
        calls = []

        def fp(path):
            calls.append(path)
            return 90, "HEALED"
        c = A.AcoustIDClient(KEY, cache, poster=FakePoster([(200, answer())]), fingerprinter=fp, sleep=lambda s: None)
        for legacy in ({"duration": 0, "fingerprint": ""}, {"duration": 0, "fingerprint": "X"},
                       {"duration": "bad", "fingerprint": "X"}):
            c._cache_put(c.file_key(f), legacy)
            before = len(calls)
            self.assertEqual(c.fingerprint(f), (90, "HEALED"), legacy)
            self.assertEqual(len(calls), before + 1)
            # healed: now served from the refreshed cache
            self.assertEqual(c.fingerprint(f), (90, "HEALED"))
            self.assertEqual(len(calls), before + 1)

    def test_urlerror_message_includes_redacted_reason(self):
        import ssl
        import urllib.error
        err = urllib.error.URLError(ssl.SSLCertVerificationError(
            1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate"))
        c = self.client(FakePoster([err]), retries=0)
        with self.assertRaises(M.FetchError) as cm:
            c.lookup(10, "FP")
        msg = str(cm.exception)
        self.assertIn("AcoustID did not answer", msg)
        self.assertIn("URLError", msg)
        self.assertIn("CERTIFICATE_VERIFY_FAILED", msg)
        c = self.client(FakePoster([urllib.error.URLError("dns failed for " + KEY)]), retries=0)
        with self.assertRaises(M.FetchError) as cm:
            c.lookup(10, "FP")
        self.assertIn("dns failed", str(cm.exception))
        self.assertNotIn(KEY, str(cm.exception))

    def test_default_poster_uses_ca_bundle_context(self):
        import ssl
        seen = {}

        class Resp:
            status = 200
            headers = {}
            def read(self):
                return b"{}"
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def fake(req, timeout=None, context=None):
            seen["context"] = context
            return Resp()
        with mock.patch("urllib.request.urlopen", side_effect=fake):
            A._default_poster("https://api.acoustid.org/v2/lookup", b"x", {}, 5)
        self.assertIsInstance(seen["context"], ssl.SSLContext)
        self.assertEqual(seen["context"].verify_mode, ssl.CERT_REQUIRED)

    def test_representative_tracks(self):
        self.assertEqual(A.representative(["a", "b"]), ["a", "b"])
        self.assertEqual(A.representative(list("abcdefg")), ["a", "d", "g"])
        self.assertEqual(A.representative(list("abcd")), ["a", "c", "d"])


class SelectionTests(unittest.TestCase):
    def test_single_track_best_release(self):
        m = A.choose_release([answer((0.6, [REL_B], "low", "x"), (0.95, [REL_A], "Song", "Artist"))])
        self.assertEqual(m.release_id, REL_A)
        self.assertAlmostEqual(m.score, 0.95)

    def test_single_track_recording_without_release(self):
        m = A.choose_release([answer((0.9, [], "Lonely Song", "Some Artist"))])
        self.assertEqual(m.release_id, "")
        self.assertEqual((m.recording_title, m.recording_artist), ("Lonely Song", "Some Artist"))

    def test_low_confidence_ignored(self):
        self.assertIsNone(A.choose_release([answer((0.3, [REL_A], "Song", "Artist"))]))
        self.assertIsNone(A.choose_release([None, None]))

    def test_multi_track_consensus(self):
        # REL_B has the single highest score, but REL_A is on two tracks
        t1 = answer((0.99, [REL_B], "x", "y"), (0.8, [REL_A], "x", "y"))
        t2 = answer((0.85, [REL_A, REL_C], "x", "y"))
        t3 = answer((0.7, [REL_A], "x", "y"))
        m = A.choose_release([t1, t2, t3])
        self.assertEqual(m.release_id, REL_A)
        self.assertEqual((m.votes, m.tracks), (3, 3))

    def test_releasegroups_nested_releases(self):
        data = {"status": "ok", "results": [{"score": 0.9, "recordings": [
            {"id": "rec", "title": "T", "artists": [{"name": "A", "joinphrase": " feat. "}, {"name": "B"}],
             "releasegroups": [{"id": "rg", "releases": [{"id": REL_C}]}]}]}]}
        m = A.choose_release([data])
        self.assertEqual(m.release_id, REL_C)
        self.assertEqual(m.recording_artist, "A feat. B")


# ------------------------------------------------------------------ integration with metadata / engine
def mb_release_web():
    w = FakeWeb()
    w.add("musicbrainz.org/ws/2/release/" + MB_ID, body=MB_RELEASE)
    w.add("musicbrainz.org/ws/2/release/" + REL_A, body=dict(MB_RELEASE, id=REL_A))
    w.add("coverartarchive.org/release/", body=CAA)
    w.add("coverartarchive.org/release/x/", body=b"\xff\xd8JPEG" * 20)
    return w


class FallbackTests(Base):
    def engine(self, web, poster, fingerprinter=lambda p: (120, "FP-" + os.path.basename(p)), **opts):
        base = dict(enabled=True, provider="musicbrainz", acoustid_enabled=True, acoustid_api_key=KEY)
        base.update(opts)
        http = M.Http(os.path.join(self.tmp, "cache"), opener=web, sleep=lambda s: None)
        e = M.MetadataEngine(M.MetadataOptions(**base), os.path.join(self.tmp, "cache"), http=http, log=self.logs.append)
        self.poster = poster
        if e.opts.acoustid_enabled and e.opts.acoustid_api_key:
            e._acoustid_checked = True
            e.acoustid = A.AcoustIDClient(e.opts.acoustid_api_key, e.cache_dir, poster=poster,
                                          fingerprinter=fingerprinter, sleep=lambda s: None)
        return e

    def setUp(self):
        super().setUp()
        self.logs = []

    def test_fallback_fetches_musicbrainz_release(self):
        f = self.audio()
        e = self.engine(mb_release_web(), FakePoster([(200, answer((0.93, [MB_ID], "Lantern", "The Velvet Owls")))]))
        info, notes = e.acoustid_fallback([f])
        self.assertIsNotNone(info, notes)
        self.assertEqual((info.source, info.via, info.id), ("musicbrainz", "acoustid", MB_ID))
        self.assertEqual((info.artist, info.title, info.label, info.catno, info.year),
                         ("The Velvet Owls", "Midnight Harbour", "Moonfield", "MF012", 2019))
        self.assertAlmostEqual(info.score, 0.93)
        self.assertTrue(e.images(info))

    def test_fallback_works_with_discogs_only(self):
        f = self.audio()
        e = self.engine(mb_release_web(), FakePoster([(200, answer((0.93, [MB_ID], "Lantern", "The Velvet Owls")))]),
                        provider="discogs")
        self.assertEqual(e.providers(), [])     # no Discogs token
        info, notes = e.acoustid_fallback([f])
        self.assertEqual(info.id, MB_ID)

    def test_recording_without_release(self):
        f = self.audio()
        e = self.engine(mb_release_web(), FakePoster([(200, answer((0.9, [], "Lonely Song", "Some Artist")))]))
        info, notes = e.acoustid_fallback([f])
        self.assertEqual((info.source, info.artist, info.title), ("acoustid", "Some Artist", "Lonely Song"))

    def test_builtin_default_key_reaches_the_engine(self):
        s = cfg.Settings(metadata_enabled=True, acoustid_enabled=True)
        http = M.Http(None, opener=mb_release_web(), sleep=lambda s: None)
        e = M.MetadataEngine(s.metadata(), http=http, log=self.logs.append)
        with mock.patch.object(A, "find_fpcalc", return_value="/usr/bin/fpcalc"):
            client = e.acoustid_client()
        self.assertIsNotNone(client)
        self.assertEqual(client.api_key, A.DEFAULT_ACOUSTID_API_KEY)
        self.assertFalse([l for l in self.logs if "AcoustID API key" in l])

    def test_missing_key_warns_once(self):
        e = self.engine(mb_release_web(), FakePoster([(200, answer())]), acoustid_api_key="")
        self.assertIsNone(e.acoustid_client())
        self.assertIsNone(e.acoustid_client())
        warns = [l for l in self.logs if "AcoustID API key" in l]
        self.assertEqual(len(warns), 1)

    def test_missing_fpcalc_warns_once(self):
        http = M.Http(None, opener=mb_release_web(), sleep=lambda s: None)
        e = M.MetadataEngine(M.MetadataOptions(enabled=True, acoustid_enabled=True, acoustid_api_key=KEY),
                             http=http, log=self.logs.append)
        with mock.patch.object(A, "find_fpcalc", return_value=None):
            self.assertIsNone(e.acoustid_client())
            self.assertIsNone(e.acoustid_client())
        warns = [l for l in self.logs if "fpcalc was not found" in l]
        self.assertEqual(len(warns), 1)
        self.assertIn("brew install chromaprint", warns[0])

    def test_disabled_does_nothing(self):
        e = self.engine(mb_release_web(), FakePoster([(200, answer())]), acoustid_enabled=False)
        self.assertEqual(e.acoustid_fallback([self.audio()]), (None, []))

    def test_generic_detection(self):
        for s in ("", "Track 01", "track 3", "Unknown Artist", "unknown", "Untitled", "Audio Track 02"):
            self.assertTrue(M.is_generic_name(s), s)
        for s in ("The Velvet Owls", "VA", "Tracks of My Tears"):
            self.assertFalse(M.is_generic_name(s), s)
        self.assertTrue(M.missing_details("Artist", ""))
        self.assertTrue(M.missing_details("Artist", "Album", ["Track 01", "Track 02", "Real"]))
        self.assertFalse(M.missing_details("Artist", "Album", ["One", "Two"]))


@unittest.skipUnless(helpers.have_ffmpeg(), "needs ffmpeg")
class EngineFallbackTests(Base):
    """A release folder with generic names: the normal lookup finds nothing, AcoustID rescues it."""

    def setUp(self):
        super().setUp()
        self.conf = os.path.join(self.tmp, "conf")
        self.lib = os.path.join(self.tmp, "music")
        d = os.path.join(self.lib, "Unknown Artist - Untitled")
        for i in (1, 2):
            mk(os.path.join(d, "Track 0%d.mp3" % i), title="Track 0%d" % i)
        self.lines = []

    def run_org(self, poster, fingerprinter, dry=True, **meta):
        from tidy_ep import engine as E
        base = dict(enabled=True, provider="musicbrainz", acoustid_enabled=True, acoustid_api_key=KEY)
        base.update(meta)
        o = E.Options(source=self.lib, dry_run=dry, metadata=M.MetadataOptions(**base))
        web = mb_release_web()
        http = M.Http(os.path.join(self.conf, "cache"), opener=web, sleep=lambda s: None)
        self.lines = []
        org = E.Organizer(o, log=self.lines.append, conf_dir=self.conf, http=http)
        real = M.MetadataEngine.acoustid_client

        def patched(engine):
            c = real(engine)
            if c is not None and not getattr(c, "_patched", False):
                c.poster, c.fingerprinter, c._patched = poster, fingerprinter, True
            return c
        with mock.patch.object(M.MetadataEngine, "acoustid_client", patched), \
                mock.patch.object(A, "find_fpcalc", return_value="/usr/bin/true"):
            res = org.run()
        return res, web

    @property
    def out(self):
        return "\n".join(self.lines)

    def test_generic_folder_identified_by_fingerprint(self):
        fps = []

        def fp(p):
            fps.append(p)
            return 100, "FP" + os.path.basename(p)
        poster = FakePoster([(200, answer((0.95, [MB_ID], "Lantern", "The Velvet Owls")))])
        res, web = self.run_org(poster, fp)
        self.assertIn("AcoustID fingerprint -> MusicBrainz match", self.out, self.out)
        self.assertIn("Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/", self.out)
        self.assertEqual(len(fps), 2)
        self.assertEqual(res.stats["matched"], 1)
        # dry run then real run: cached, nothing fingerprinted or looked up again
        poster2 = FakePoster([(200, answer())])
        fps.clear()
        self.run_org(poster2, fp, dry=False)
        self.assertEqual((fps, poster2.calls), ([], []))
        self.assertTrue(any("Midnight Harbour" in p for p in listing(self.lib)), listing(self.lib))
        # key never logged
        self.assertNotIn(KEY, self.out)

    def test_missing_fpcalc_continues_normally(self):
        from tidy_ep import engine as E
        o = E.Options(source=self.lib, dry_run=True, metadata=M.MetadataOptions(
            enabled=True, provider="musicbrainz", acoustid_enabled=True, acoustid_api_key=KEY))
        self.lines = []
        with mock.patch.object(A, "find_fpcalc", return_value=None):
            res = E.Organizer(o, log=self.lines.append, conf_dir=self.conf,
                              http=M.Http(None, opener=mb_release_web(), sleep=lambda s: None)).run()
        self.assertEqual(self.out.count("fpcalc was not found"), 1, self.out)
        self.assertEqual(res.stats["failed"], 0)

    def test_acoustid_off_never_fingerprints(self):
        fps = []
        self.run_org(FakePoster([(200, answer())]), lambda p: fps.append(p), acoustid_enabled=False)
        self.assertEqual(fps, [])
        self.assertNotIn("acoustid:", self.out.lower())


# ------------------------------------------------------------------ config and CLI
class ConfigCliTests(Base):
    def setUp(self):
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"TIDY_EP_CONFIG_DIR": os.path.join(self.tmp, "conf")})
        self.env.start()
        os.environ.pop("ACOUSTID_API_KEY", None)

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def test_defaults_save_load_permissions_and_masking(self):
        s = cfg.Settings()
        self.assertFalse(s.acoustid_enabled)
        self.assertEqual(s.acoustid_api_key, "")
        s.acoustid_enabled, s.acoustid_api_key = True, KEY
        path = cfg.save(s)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        t = cfg.load()
        self.assertTrue(t.acoustid_enabled)
        self.assertEqual(t.acoustid_api_key, KEY)
        self.assertEqual(t.metadata().acoustid_api_key, KEY)
        self.assertEqual(t.public_dict()["acoustid_api_key"], "*** (set)")

    def test_env_overrides_saved_key(self):
        with mock.patch.dict(os.environ, {"ACOUSTID_API_KEY": "envkey"}):
            self.assertEqual(cfg.Settings().metadata().acoustid_api_key, "envkey")
            self.assertEqual(cfg.Settings(acoustid_api_key="saved").metadata().acoustid_api_key, "envkey")
        self.assertEqual(cfg.Settings(acoustid_api_key="saved").metadata().acoustid_api_key, "saved")

    def test_builtin_default_key_used_when_nothing_else_is_set(self):
        self.assertEqual(A.DEFAULT_ACOUSTID_API_KEY, "EbRN5rnsBC")
        s = cfg.Settings()
        self.assertEqual(s.acoustid_api_key, "")                 # config.json stays clean
        self.assertEqual(s.acoustid_key(), (A.DEFAULT_ACOUSTID_API_KEY, "default"))
        self.assertEqual(s.metadata().acoustid_api_key, A.DEFAULT_ACOUSTID_API_KEY)
        self.assertEqual(s.public_dict()["acoustid_api_key"], "(built-in default)")
        with mock.patch.dict(os.environ, {"ACOUSTID_API_KEY": "  "}):
            self.assertEqual(s.metadata().acoustid_api_key, A.DEFAULT_ACOUSTID_API_KEY)
        # saving the defaults does not write the built-in key into config.json
        import json
        with open(cfg.save(s)) as fh:
            self.assertEqual(json.load(fh)["acoustid_api_key"], "")

    def test_custom_keys_override_builtin_default_in_order(self):
        ap = cli.build_parser()

        def resolve(args, saved=""):
            s = cli.settings_from_args(ap.parse_args(args), cfg.Settings(acoustid_api_key=saved))
            return s.acoustid_key(), s.metadata().acoustid_api_key

        self.assertEqual(resolve([]), ((A.DEFAULT_ACOUSTID_API_KEY, "default"), A.DEFAULT_ACOUSTID_API_KEY))
        self.assertEqual(resolve([], saved="saved"), (("saved", "config"), "saved"))
        with mock.patch.dict(os.environ, {"ACOUSTID_API_KEY": "envkey"}):
            self.assertEqual(resolve([]), (("envkey", "env"), "envkey"))
            self.assertEqual(resolve([], saved="saved"), (("envkey", "env"), "envkey"))
            self.assertEqual(resolve(["--acoustid-key", "cli"]), (("cli", "cli"), "cli"))
            self.assertEqual(resolve(["--acoustid-key", "cli"], saved="saved"), (("cli", "cli"), "cli"))
        self.assertEqual(resolve(["--acoustid-key", " cli "], saved="saved"), (("cli", "cli"), "cli"))

    def test_show_config_reports_key_source_without_revealing_keys(self):
        import io, contextlib

        def show(args=()):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli.main(["--show-config"] + list(args)), 0)
            return buf.getvalue()

        out = show()
        self.assertIn('"acoustid_api_key": "(built-in default)"', out)
        self.assertNotIn(A.DEFAULT_ACOUSTID_API_KEY, out)
        cfg.save(cfg.Settings(acoustid_api_key=KEY))
        out = show()
        self.assertIn('"acoustid_api_key": "*** (set)"', out)
        self.assertNotIn(KEY, out)
        with mock.patch.dict(os.environ, {"ACOUSTID_API_KEY": "envkey"}):
            out = show()
            self.assertIn("*** (set by ACOUSTID_API_KEY)", out)
            self.assertNotIn("envkey", out)
        out = show(["--acoustid-key", "clikey"])
        self.assertIn("*** (set by --acoustid-key)", out)
        self.assertNotIn("clikey", out)

    def test_cli_key_is_only_saved_with_save(self):
        import io, contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["--show-config", "--acoustid-key", "clikey"])
        self.assertFalse(os.path.exists(cfg.config_path()))
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main([self.tmp, "--dry-run", "--save", "--acoustid-key", "clikey"])
        self.assertEqual(cfg.load().acoustid_api_key, "clikey")

    def test_cli_flags(self):
        ap = cli.build_parser()
        s = cli.settings_from_args(ap.parse_args(["--metadata", "--acoustid", "--acoustid-key", " k1 "]), cfg.Settings())
        self.assertTrue(s.acoustid_enabled)
        self.assertEqual(s.acoustid_api_key, "")          # the saved key is untouched
        self.assertEqual(s.metadata().acoustid_api_key, "k1")
        s = cli.settings_from_args(ap.parse_args(["--no-acoustid"]), s)
        self.assertFalse(s.acoustid_enabled)
        o = cli.options_from_settings(cli.settings_from_args(ap.parse_args(["--acoustid"]), cfg.Settings()), True)
        self.assertTrue(o.metadata.acoustid_enabled)
        h = ap.format_help()
        self.assertIn("--acoustid", h)
        self.assertIn("--acoustid-key", h)

    def test_set_acoustid_key_saves_without_echo(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(["--set-acoustid-key", KEY]), 0)
        self.assertEqual(cfg.load().acoustid_api_key, KEY)
        self.assertNotIn(KEY, buf.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["--set-acoustid-key", ""])
        self.assertEqual(cfg.load().acoustid_api_key, "")


def _tk_ok():
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(os.environ.get("DISPLAY") and _tk_ok(), "needs tkinter and a display")
class GuiSmokeTests(Base):
    def test_acoustid_controls(self):
        import tkinter as tk
        from tidy_ep import gui
        from tidy_ep.gui_model import AppController
        root = tk.Tk()
        try:
            s = cfg.Settings(source=self.tmp, metadata_enabled=True, acoustid_enabled=True, acoustid_api_key=KEY)
            app = gui.App(root, AppController(s, conf_path=os.path.join(self.tmp, "c.json"), conf_dir=self.tmp))
            root.update()
            self.assertTrue(app.v_acoustid.get())
            self.assertEqual(app.e_ackey.cget("show"), "\u2022")
            self.assertIn("fpcalc", app.v_fpcalc.get())
            app.v_acoustid.set(False)
            app.v_ackey.set(" new ")
            app.changed()
            self.assertFalse(app.c.s.acoustid_enabled)
            self.assertEqual(app.c.s.acoustid_api_key, "new")
            # disabled together with the other metadata controls when online metadata is off
            app.v_meta.set(False)
            app.changed()
            self.assertTrue(app.e_ackey.instate(["disabled"]))
            with mock.patch.object(A, "find_fpcalc", return_value=None):
                app.refresh_fpcalc_status()
            self.assertIn("fpcalc not found", app.v_fpcalc.get())
            with mock.patch.object(A, "find_fpcalc", return_value="/opt/homebrew/bin/fpcalc"):
                app.refresh_fpcalc_status()
            self.assertIn("fpcalc ready", app.v_fpcalc.get())
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
