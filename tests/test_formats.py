"""Format engine: fields, rendering, presets and validation."""
import unittest

import helpers  # noqa: F401  (sets sys.path)
from tidy_ep import formats as F


V = F.release_values("The Velvet Owls", "Midnight Harbour", "Moonfield", "MF012", 2019, "Jazz")


class RenderTests(unittest.TestCase):
    def test_default_release_name(self):
        self.assertEqual(F.render(F.DEFAULT_RELEASE_FORMAT, V), "The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")

    def test_empty_group_dropped(self):
        self.assertEqual(F.render(F.DEFAULT_RELEASE_FORMAT, dict(V, label="", catno="")), "The Velvet Owls - Midnight Harbour 2019")

    def test_half_empty_group(self):
        self.assertEqual(F.render(F.DEFAULT_RELEASE_FORMAT, dict(V, label="")), "The Velvet Owls - Midnight Harbour [MF012] 2019")

    def test_no_dangling_separator(self):
        self.assertEqual(F.render(F.DEFAULT_RELEASE_FORMAT, dict(V, release="", year="", label="", catno="")), "The Velvet Owls")
        self.assertEqual(F.render("<year> - <artist> - <release>", dict(V, year="")), "The Velvet Owls - Midnight Harbour")
        self.assertEqual(F.render("<artist> - <release> - <year>", dict(V, year="")), "The Velvet Owls - Midnight Harbour")
        self.assertNotIn("[]", F.render("<artist> [<catno>]", dict(V, catno="")))

    def test_separator_next_to_value_kept(self):
        self.assertEqual(F.render(F.DEFAULT_RELEASE_FORMAT, dict(V, release="")), "The Velvet Owls [Moonfield MF012] 2019")

    def test_label_not_repeated_in_catno(self):
        self.assertEqual(F.render("[<label> <catno>]", dict(V, label="Moonfield", catno="MOONFIELD 12")), "[MOONFIELD 12]")

    def test_track_disc_prefix(self):
        tv = dict(V, artist="X", title="Lantern")
        self.assertEqual(F.render(F.DEFAULT_TRACK_FORMAT, dict(tv, disc="", track="A1")), "A1 - X - Lantern")
        self.assertEqual(F.render(F.DEFAULT_TRACK_FORMAT, dict(tv, disc="2", track="06")), "2-06 - X - Lantern")
        self.assertEqual(F.render(F.DEFAULT_TRACK_FORMAT, dict(tv, disc="", track="01", artist="")), "01 - Lantern")

    def test_lowercase_and_case(self):
        self.assertEqual(F.render("<artist>", V, lowercase=True), "the velvet owls")
        self.assertEqual(F.render("<artist>", V), "The Velvet Owls")

    def test_filesystem_safe(self):
        out = F.render("<artist> - <release>", dict(V, artist="AC/DC", release="Live: 1991"))
        self.assertEqual(out, "AC-DC - Live- 1991")
        self.assertFalse(F.render("<release>", dict(V, release=".hidden")).startswith("."))

    def test_curly_braces_compatible(self):
        self.assertEqual(F.render("{artist} - {release}", V), "The Velvet Owls - Midnight Harbour")

    def test_trailing_text_kept(self):
        self.assertEqual(F.render("<release> EP", V), "Midnight Harbour EP")


class HierarchyTests(unittest.TestCase):
    def test_unknown_placeholder(self):
        self.assertEqual(F.render_hierarchy(["<genre>", "<label>"], dict(V, label="")), ["Jazz", "unknown label"])

    def test_parse(self):
        self.assertEqual(F.parse_hierarchy("<genre>/<label>"), ["<genre>", "<label>"])
        self.assertEqual(F.parse_hierarchy("flat"), [])
        self.assertEqual(F.hierarchy_text([]), "flat")

    def test_initial(self):
        self.assertEqual(F.initial_of("The Velvet Owls"), "V")
        self.assertEqual(F.initial_of("Ølafur"), "Ø")
        self.assertEqual(F.initial_of("2 Many"), "0-9")
        self.assertEqual(F.release_values(artist="x", va=True)["initial"], "VA")


class PresetTests(unittest.TestCase):
    def path(self, key):
        spec = F.FormatSpec.from_preset(key)
        return "/".join(["<music>"] + F.render_hierarchy(spec.hierarchy, V) + [F.render(spec.release_format, V)])

    def test_users_examples(self):
        # <music>/<label>/<artist> - <release> [<label catnum>] <year>
        self.assertEqual(self.path("label"), "<music>/Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")
        # <music>/<genre>/<artist> - <release> [<label catnum>] <year>
        self.assertEqual(self.path("genre"), "<music>/Jazz/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")

    def test_all_presets_valid(self):
        for k in F.PRESETS:
            self.assertEqual(F.FormatSpec.from_preset(k).problems(), [], k)
        self.assertEqual(self.path("flat"), "<music>/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")
        self.assertEqual(self.path("genre-label"), "<music>/Jazz/Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019")


class TokenAndValidationTests(unittest.TestCase):
    def test_roundtrip(self):
        for tpl in (F.DEFAULT_RELEASE_FORMAT, F.DEFAULT_TRACK_FORMAT, "<year> (<label>) <artist>"):
            self.assertEqual(F.join_tokens(F.tokenize(tpl)), tpl)

    def test_tokens(self):
        kinds = [t.kind for t in F.tokenize(F.DEFAULT_RELEASE_FORMAT)]
        self.assertEqual(kinds, ["field", "text", "field", "text", "group", "text", "field"])
        self.assertEqual(F.tokenize("[<label> <catno>]")[0].fields(), ["label", "catno"])

    def test_validate(self):
        self.assertIsNone(F.validate(F.DEFAULT_RELEASE_FORMAT, F.RELEASE_FIELDS))
        self.assertIn("unknown field <bpm>", F.validate("<artist> <bpm>", F.RELEASE_FIELDS))
        self.assertIn("brackets", F.validate("<artist> [<label>", F.RELEASE_FIELDS))
        self.assertIn("slash", F.validate("<artist>/<release>", F.RELEASE_FIELDS))
        self.assertIn("at least one field", F.validate("plain", F.RELEASE_FIELDS))
        self.assertIsNotNone(F.validate("<title>", F.RELEASE_FIELDS))   # track fields not allowed in folder names

    def test_spec_problems(self):
        spec = F.FormatSpec(["<bpm>"], "<artist>", "<artist>")
        probs = spec.problems()
        self.assertTrue(any("folder level 1" in p for p in probs))
        self.assertTrue(any("include <track> or <title>" in p for p in probs))

    def test_no_bpm_field(self):
        self.assertNotIn("bpm", F.FIELDS)
        for f in ("genre", "label", "catno", "artist", "release", "year", "disc", "track", "title", "initial"):
            self.assertIn(f, F.FIELDS)


if __name__ == "__main__":
    unittest.main()
