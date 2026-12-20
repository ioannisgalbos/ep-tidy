"""Metadata engine with mocked Discogs, MusicBrainz and Cover Art Archive."""
import json, os, shutil, tempfile, unittest

from helpers import FakeWeb
from tidy_ep import metadata as M

TOKEN = "SECRET-discogs-TOKEN-123"
MB_ID = "11111111-2222-3333-4444-555555555555"

MB_SEARCH = {"releases": [
    {"id": MB_ID, "title": "Midnight Harbour", "date": "2019-03-01", "track-count": 2,
     "artist-credit": [{"name": "The Velvet Owls", "joinphrase": ""}],
     "label-info": [{"catalog-number": "MF012", "label": {"name": "Moonfield"}}], "media": [{"format": "12\" Vinyl", "track-count": 2}]},
    {"id": "other", "title": "Completely Different", "date": "2001", "artist-credit": [{"name": "Nobody"}]},
]}
MB_RELEASE = dict(MB_SEARCH["releases"][0], country="SE",
                  genres=[{"name": "jazz", "count": 3}, {"name": "nu jazz", "count": 1}],
                  media=[{"format": "12\" Vinyl", "tracks": [
                      {"number": "A1", "title": "Lantern", "length": 241000},
                      {"number": "B1", "title": "Midnight Harbour", "length": 300000}]}])
CAA = {"images": [{"front": True, "image": "https://coverartarchive.org/release/x/1.jpg", "thumbnails": {"1200": "https://coverartarchive.org/release/x/1-1200.jpg"}},
                  {"back": True, "front": False, "image": "https://coverartarchive.org/release/x/2.jpg", "thumbnails": {}}]}
DC_SEARCH = {"results": [{"id": 42, "title": "The Velvet Owls - Midnight Harbour", "label": ["Moonfield"], "catno": "MF012",
                          "year": "2019", "genre": ["Jazz"], "style": ["Nu Jazz"], "country": "Sweden", "format": ["Vinyl", "12\""]}]}
DC_RELEASE = {"id": 42, "title": "Midnight Harbour", "artists": [{"name": "The Velvet Owls (2)", "join": ""}],
              "labels": [{"name": "Moonfield", "catno": "MF012"}], "year": 2019, "genres": ["Jazz"], "styles": ["Nu Jazz", "Soul-Jazz"],
              "country": "Sweden", "formats": [{"name": "Vinyl", "descriptions": ["12\"", "EP"]}],
              "tracklist": [{"position": "A1", "title": "Lantern", "duration": "4:01", "type_": "track"},
                            {"position": "B1", "title": "Midnight Harbour", "duration": "5:00", "type_": "track"}],
              "images": [{"type": "primary", "uri": "https://i.discogs.com/a.jpg"}, {"type": "secondary", "uri": "https://i.discogs.com/b.jpg"}],
              "uri": "https://www.discogs.com/release/42"}

Q = M.Query(artist="The Velvet Owls", title="Midnight Harbour", label="", catno="", year=2019, tracks=2)


def mb_web():
    w = FakeWeb()
    w.add("musicbrainz.org/ws/2/release/?", body=MB_SEARCH)
    w.add("musicbrainz.org/ws/2/release/" + MB_ID, body=MB_RELEASE)
    w.add("coverartarchive.org/release/" + MB_ID, body=CAA)
    w.add("coverartarchive.org/release/x/", body=b"\xff\xd8JPEGDATA" * 50)
    return w


def dc_web():
    w = FakeWeb()
    w.add("api.discogs.com/database/search", body=DC_SEARCH)
    w.add("api.discogs.com/releases/42", body=DC_RELEASE)
    w.add("i.discogs.com/", body=b"\xff\xd8DISCOGSJPEG" * 50)
    return w


class Sleeper:
    def __init__(self):
        self.waits = []

    def __call__(self, s):
        self.waits.append(s)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-meta-")
        self.cache = os.path.join(self.tmp, "cache")
        self.logs = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def engine(self, web, sleeper=None, **opts):
        o = M.MetadataOptions(enabled=True, **opts)
        http = M.Http(self.cache, opener=web, sleep=sleeper or (lambda s: None))
        return M.MetadataEngine(o, http=http, log=self.logs.append)


class MusicBrainzTests(Base):
    def test_lookup_and_parse(self):
        e = self.engine(mb_web(), provider="musicbrainz")
        info, notes = e.lookup(Q)
        self.assertIsNotNone(info, notes)
        self.assertEqual((info.source, info.artist, info.title, info.label, info.catno, info.year),
                         ("musicbrainz", "The Velvet Owls", "Midnight Harbour", "Moonfield", "MF012", 2019))
        self.assertEqual(info.genre, "Jazz")
        self.assertEqual(info.styles, ["Nu Jazz"])
        self.assertEqual(info.tracklist[0], ("A1", "Lantern", "4:01"))
        self.assertGreaterEqual(info.score, 0.9)

    def test_user_agent_and_json(self):
        w = mb_web()
        self.engine(w, provider="musicbrainz").lookup(Q)
        url, headers = w.calls[0]
        self.assertIn("fmt=json", url)
        self.assertTrue(headers["User-Agent"].startswith("tidy-ep/"))
        self.assertIn("github.com", headers["User-Agent"])

    def test_cover_art_archive(self):
        e = self.engine(mb_web(), provider="musicbrainz")
        info, _ = e.lookup(Q)
        imgs = e.images(info)
        self.assertEqual(imgs[0], ("https://coverartarchive.org/release/x/1-1200.jpg", "front"))
        self.assertEqual(imgs[1][1], "back")
        self.assertTrue(e.download(imgs[0][0]).startswith(b"\xff\xd8"))

    def test_rate_limit_one_per_second(self):
        sl = Sleeper()
        e = self.engine(mb_web(), sleeper=sl, provider="musicbrainz")
        e.lookup(Q)
        self.assertGreaterEqual(len(sl.waits), 1)
        self.assertTrue(all(0 < w <= 1.2 for w in sl.waits))
        self.assertGreater(max(sl.waits), 1.0)
        self.assertGreaterEqual(M.Http().intervals["musicbrainz.org"], 1.2)


class DiscogsTests(Base):
    def test_lookup_with_token(self):
        w = dc_web()
        e = self.engine(w, provider="discogs", discogs_token=TOKEN)
        info, notes = e.lookup(Q)
        self.assertIsNotNone(info, notes)
        self.assertEqual(info.source, "discogs")
        self.assertEqual(info.artist, "The Velvet Owls")        # "(2)" suffix removed
        self.assertEqual(info.styles, ["Nu Jazz", "Soul-Jazz"])
        self.assertEqual(info.format, 'Vinyl 12" EP')
        self.assertEqual(e.images(info)[0], ("https://i.discogs.com/a.jpg", "front"))
        self.assertTrue(all(h.get("Authorization") == "Discogs token=" + TOKEN for u, h in w.calls))

    def test_token_never_cached_or_logged(self):
        w = dc_web()
        w.add("api.discogs.com/releases/99", status=401, body={"message": "bad token " + TOKEN})
        e = self.engine(w, provider="discogs", discogs_token=TOKEN)
        e.lookup(Q)
        for r, d, files in os.walk(self.cache):
            for f in files:
                with open(os.path.join(r, f), "rb") as fh:
                    self.assertNotIn(TOKEN.encode(), fh.read())
            for f in files:
                self.assertNotIn(TOKEN, f)
        self.assertFalse(any(TOKEN in line for line in self.logs))

    def test_auth_error_is_a_note(self):
        w = FakeWeb()
        w.add("api.discogs.com/database/search", status=401, body={"message": "Invalid consumer token. " + TOKEN})
        e = self.engine(w, provider="discogs", discogs_token=TOKEN)
        info, notes = e.lookup(Q)
        self.assertIsNone(info)
        self.assertTrue(any("check your Discogs token" in n for n in notes), notes)
        self.assertFalse(any(TOKEN in n for n in notes))

    def test_no_token_falls_back_to_musicbrainz(self):
        w = mb_web()
        e = self.engine(w, provider="both")
        info, notes = e.lookup(Q)
        self.assertEqual(info.source, "musicbrainz")
        self.assertTrue(any("Discogs needs a personal access token" in l for l in self.logs))
        self.assertFalse(any("discogs" in u for u, h in w.calls))

    def test_discogs_only_without_token_makes_no_requests(self):
        w = dc_web()
        e = self.engine(w, provider="discogs")
        info, notes = e.lookup(Q)
        self.assertIsNone(info)
        self.assertEqual(w.calls, [])

    def test_both_prefers_discogs(self):
        w = dc_web()
        for r in mb_web().routes:
            w.routes.append(r)
        e = self.engine(w, provider="both", discogs_token=TOKEN)
        info, _ = e.lookup(Q)
        self.assertEqual(info.source, "discogs")
        self.assertFalse(any("musicbrainz" in u for u, h in w.calls))

    def test_discogs_miss_falls_back_to_musicbrainz(self):
        w = FakeWeb()
        w.add("api.discogs.com/database/search", body={"results": []})
        for r in mb_web().routes:
            w.routes.append(r)
        e = self.engine(w, provider="both", discogs_token=TOKEN)
        info, _ = e.lookup(Q)
        self.assertEqual(info.source, "musicbrainz")


class ResilienceAndCacheTests(Base):
    def test_cache_prevents_refetch(self):
        w = mb_web()
        self.engine(w, provider="musicbrainz").lookup(Q)
        n = len(w.calls)
        self.assertGreater(n, 0)
        w2 = mb_web()
        info, _ = self.engine(w2, provider="musicbrainz").lookup(Q)   # a new run, same cache folder
        self.assertIsNotNone(info)
        self.assertEqual(w2.calls, [])

    def test_retry_after_429(self):
        w = mb_web()
        w.routes.insert(0, ["musicbrainz.org/ws/2/release/?", 429, {}, {"Retry-After": "3"}, 1])
        sl = Sleeper()
        info, notes = self.engine(w, sleeper=sl, provider="musicbrainz").lookup(Q)
        self.assertIsNotNone(info, notes)
        self.assertIn(3.0, sl.waits)

    def test_network_down_never_raises(self):
        w = FakeWeb()
        w.add("musicbrainz.org", body=OSError("network is unreachable"))
        e = self.engine(w, provider="musicbrainz")
        info, notes = e.lookup(Q)
        self.assertIsNone(info)
        self.assertTrue(any("lookup failed" in n for n in notes), notes)

    def test_bad_json_never_raises(self):
        w = FakeWeb()
        w.add("musicbrainz.org", body=b"<html>oops</html>")
        info, notes = self.engine(w, provider="musicbrainz").lookup(Q)
        self.assertIsNone(info)
        self.assertTrue(notes)

    def test_not_found_cached(self):
        w = FakeWeb()
        w.add("musicbrainz.org/ws/2/release/?", body={"releases": []})
        info, notes = self.engine(w, provider="musicbrainz").lookup(Q)
        self.assertIsNone(info)
        self.assertIn("metadata: no match found online", notes)

    def test_low_confidence_ignored(self):
        w = FakeWeb()
        w.add("musicbrainz.org/ws/2/release/?", body={"releases": [MB_SEARCH["releases"][1]]})
        w.add("musicbrainz.org/ws/2/release/other", body=MB_SEARCH["releases"][1])
        info, notes = self.engine(w, provider="musicbrainz").lookup(Q)
        self.assertIsNone(info)

    def test_same_title_other_artist_not_confident(self):
        r = M.ReleaseInfo("musicbrainz", "x", artist="Someone Else Entirely", title="Midnight Harbour", year=1980,
                          tracklist=[("", "", "")] * 12)
        self.assertLess(M.score(Q, r), M.MIN_CONFIDENCE)

    def test_catno_match_boosts(self):
        q = M.Query(artist="Velvet Owls", title="Midnight Harbour", catno="mf-012")
        r = M.ReleaseInfo("discogs", "1", artist="The Velvet Owls", title="Midnight Harbour", catno="MF012")
        self.assertGreater(M.score(q, r), 0.95)

    def test_va(self):
        q = M.Query(title="Winter Sessions 9", va=True)
        self.assertGreater(M.score(q, M.ReleaseInfo("d", "1", artist="Various", title="Winter Sessions 9")), 0.95)


class MergeTests(Base):
    def info(self, score=0.85):
        return M.ReleaseInfo("musicbrainz", "x", artist="The Velvet Owls", title="Midnight Harbour", label="Moonfield",
                             catno="MF012", year=2019, genre="Jazz", score=score)

    def test_fill_missing_only(self):
        e = self.engine(FakeWeb())
        cur = dict(artist="The Velvet Owls", release="Midnight Harbour", label="My Label", catno="", year="", genre="")
        self.assertEqual(e.merge(cur, self.info()), {"catno": "MF012", "year": "2019", "genre": "Jazz"})

    def test_selected_fields_only(self):
        e = self.engine(FakeWeb(), tag_fields=("year",))
        self.assertEqual(e.merge(dict(label="", year="", genre=""), self.info()), {"year": "2019"})

    def test_overwrite_needs_high_confidence(self):
        cur = dict(label="Wrong Label", catno="", year="2018", genre="")
        e = self.engine(FakeWeb(), overwrite_tags=True)
        self.assertEqual(e.merge(cur, self.info(score=0.85)).get("label"), None)
        self.assertEqual(e.merge(cur, self.info(score=0.95))["label"], "Moonfield")

    def test_tags_off(self):
        e = self.engine(FakeWeb(), fetch_tags=False)
        self.assertEqual(e.merge(dict(label=""), self.info()), {})

    def test_info_text(self):
        e = self.engine(mb_web(), provider="musicbrainz")
        info, _ = e.lookup(Q)
        txt = M.info_text(info)
        for s in ("Artist:   The Velvet Owls", "Label:    Moonfield", "Cat. no.: MF012", "Year:     2019", "Genre:    Jazz",
                  "Tracklist:", "A1    Lantern  (4:01)", "Format:", "Country:  SE", "Source:   https://musicbrainz.org/release/" + MB_ID,
                  M.INFO_MARKER):
            self.assertIn(s, txt)


class MusicBrainzBackoffTests(Base):
    MB = "https://musicbrainz.org/ws/2/release/?query=x&fmt=json"

    def http(self, web, sleeper=None, cancelled=None, **kw):
        return M.Http(self.cache, opener=web, sleep=sleeper or (lambda s: None), cancelled=cancelled, **kw)

    def test_user_agent_format(self):
        self.assertRegex(M.USER_AGENT, r"^tidy-ep/\S+ \( https://github\.com/ioannisgalbos/ep-tidy \)$")
        w = mb_web()
        self.engine(w, provider="musicbrainz").lookup(Q)
        self.assertTrue(w.calls)
        for url, h in w.calls:
            self.assertEqual(h["User-Agent"], M.USER_AGENT)

    def test_spacing_between_search_and_details(self):
        from unittest import mock
        clock = {"t": 100.0}
        starts = []
        web = mb_web()

        def opener(url, headers, timeout):
            starts.append(clock["t"])
            clock["t"] += 0.3          # each request itself takes 0.3 s
            return web(url, headers, timeout)

        def sleeper(s):
            clock["t"] += s

        with mock.patch.object(M.time, "monotonic", lambda: clock["t"]):
            e = self.engine(opener, sleeper=sleeper, provider="musicbrainz")
            info, notes = e.lookup(Q)
        self.assertIsNotNone(info, notes)
        self.assertGreaterEqual(len(starts), 2)
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        self.assertTrue(all(g >= 1.2 - 1e-9 for g in gaps), gaps)

    def test_503_retries_with_exponential_backoff(self):
        w = FakeWeb()
        w.add("musicbrainz.org", status=503, body={}, times=3)
        for r in mb_web().routes:
            w.routes.append(r)
        sl = Sleeper()
        info, notes = self.engine(w, sleeper=sl, provider="musicbrainz").lookup(Q)
        self.assertIsNotNone(info, notes)
        backoffs = [x for x in sl.waits if x >= 1.5]
        self.assertEqual(backoffs[:3], [1.5, 3.0, 6.0])

    def test_503_gives_up_after_three_retries(self):
        w = FakeWeb()
        w.add("musicbrainz.org", status=503, body={})
        info, notes = self.engine(w, provider="musicbrainz").lookup(Q)
        self.assertIsNone(info)
        self.assertEqual(len(w.calls), 4)           # first try + 3 retries
        self.assertTrue(any("HTTP 503" in n for n in notes), notes)

    def test_retry_after_on_503(self):
        w = mb_web()
        w.routes.insert(0, ["musicbrainz.org/ws/2/release/?", 503, {}, {"retry-after": "7"}, 1])
        sl = Sleeper()
        info, notes = self.engine(w, sleeper=sl, provider="musicbrainz").lookup(Q)
        self.assertIsNotNone(info, notes)
        self.assertIn(7.0, sl.waits)

    def test_503_not_cached(self):
        w = FakeWeb()
        w.add("musicbrainz.org", status=503, body={})
        info, notes = self.engine(w, provider="musicbrainz").lookup(Q)
        self.assertIsNone(info)
        cached = [f for r, d, fs in os.walk(self.cache) for f in fs]
        self.assertEqual(cached, [])
        w2 = mb_web()
        info, notes = self.engine(w2, provider="musicbrainz").lookup(Q)   # next run tries again
        self.assertIsNotNone(info, notes)
        self.assertGreater(len(w2.calls), 0)

    def test_cancel_during_backoff(self):
        import threading
        cancel = threading.Event()
        w = FakeWeb()
        w.add("musicbrainz.org", status=503, body={})

        def sleeper(s):
            if s >= 1.5:
                cancel.set()           # user presses Cancel while waiting to retry

        h = self.http(w, sleeper=sleeper, cancelled=cancel.is_set)
        with self.assertRaises(M.FetchError):
            h.get(self.MB)
        self.assertEqual(len(w.calls), 1)

    def test_cancel_during_real_sleep_is_quick(self):
        import threading, time as _t
        cancel = threading.Event()
        w = FakeWeb()
        w.add("musicbrainz.org", status=503, body={})
        h = M.Http(self.cache, opener=w, cancelled=cancel.is_set)
        threading.Timer(0.3, cancel.set).start()
        t0 = _t.monotonic()
        with self.assertRaises(M.FetchError):
            h.get(self.MB)
        self.assertLess(_t.monotonic() - t0, 1.2)   # backoff would have been 1.5 s

    def test_cancelled_lookup_is_only_a_note(self):
        w = mb_web()
        e = self.engine(w, provider="musicbrainz")
        e.http.cancelled = lambda: True
        info, notes = e.lookup(Q)
        self.assertIsNone(info)
        self.assertEqual(w.calls, [])
        self.assertTrue(any("cancelled" in n for n in notes), notes)


if __name__ == "__main__":
    unittest.main()
