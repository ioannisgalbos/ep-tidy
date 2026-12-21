"""tidy-ep command line.

    tidy-ep --gui                                   open the app
    tidy-ep ~/Music --dry-run                       preview organising ~/Music in place (by label)
    tidy-ep ~/Downloads/music --target ~/Music --mode copy --preset genre
    tidy-ep ~/Music --hierarchy "<genre>/<label>" --release-format "<artist> - <release> (<year>)"
    tidy-ep ~/Music --metadata --provider musicbrainz --fetch tags,cover,info --dry-run
    tidy-ep ~/Music --keep-only-essential --artwork-naming short --dry-run
    tidy-ep --undo last
    tidy-ep --check-updates

Settings you choose in the app are saved in ~/.config/tidy-ep/config.json and used as the
defaults here; options on the command line win. Add --save to store them.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from . import __version__
from . import config as cfg
from .formats import FIELDS, PRESETS, parse_hierarchy, hierarchy_text
from .metadata import PROVIDERS, TAG_FIELDS


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="tidy-ep",
        description="Organise a music collection into the folder layout and names you choose. "
                    "Start with --dry-run: it shows every change without touching anything.",
        epilog="Fields you can use in formats: " + ", ".join("<%s>" % f for f in FIELDS) +
               ".  Presets: " + ", ".join(PRESETS) + ".  Large collections can take a long time, "
               "especially with --metadata (online lookups are limited to about one per second).")
    ap.add_argument("source", nargs="?", help="music folder to organise (default: the saved one, else ~/Music)")
    ap.add_argument("--gui", action="store_true", help="open the tidy-ep app window")
    ap.add_argument("--dry-run", "-n", action="store_true", help="only show what would happen")
    ap.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation")
    g = ap.add_argument_group("where the music goes")
    g.add_argument("--target", "-t", metavar="DIR", help="target music folder (for --mode copy or move)")
    g.add_argument("--mode", choices=["inplace", "copy", "move"], help="inplace (default), copy or move into --target")
    g.add_argument("--skip", metavar="NAMES", help="comma separated folder names to leave alone")
    g = ap.add_argument_group("layout and names")
    g.add_argument("--preset", choices=sorted(PRESETS), help="ready-made layout (label, genre, genre-label, artist, year, initial, flat)")
    g.add_argument("--hierarchy", metavar="LEVELS", help="folder levels, e.g. '<label>' or '<genre>/<label>' or 'flat'")
    g.add_argument("--release-format", metavar="FMT", help="release folder name, e.g. '<artist> - <release> [<label> <catno>] <year>'")
    g.add_argument("--track-format", metavar="FMT", help="track file name, e.g. '<track> - <artist> - <title>'")
    lc = g.add_mutually_exclusive_group()
    lc.add_argument("--lowercase", dest="lowercase", action="store_true", default=None, help="write all names in lowercase")
    lc.add_argument("--keep-case", dest="lowercase", action="store_false", help="keep the original capitalisation (default)")
    tg = g.add_mutually_exclusive_group()
    tg.add_argument("--no-tags", dest="write_tags", action="store_false", default=None, help="do not write tags to the files")
    tg.add_argument("--tags", dest="write_tags", action="store_true", help="write tags (default)")
    g.add_argument("--clean-junk", action="store_true", default=None, help="move .DS_Store, Thumbs.db ... to the undo stash")
    kg = g.add_mutually_exclusive_group()
    kg.add_argument("--keep-only-essential", "--remove-extras", dest="keep_only_essential", action="store_true", default=None,
                    help="remove everything in a release that is not audio, an image or an info .txt (.pdf, .nfo, .cue, "
                         ".m3u ...): moved to the undo stash, or simply not copied with --mode copy")
    kg.add_argument("--keep-extras", dest="keep_only_essential", action="store_false",
                    help="keep every extra file (default)")
    g.add_argument("--artwork-naming", choices=sorted(cfg.ARTWORK_NAMINGS),
                   help="release (default): '<release> front.jpg', '<release> back.jpg', '<release> info.txt'; "
                        "short: cover.jpg, back.jpg, artwork-02.jpg, info.txt")
    g = ap.add_argument_group("online metadata (Discogs / MusicBrainz)")
    mg = g.add_mutually_exclusive_group()
    mg.add_argument("--metadata", dest="metadata", action="store_true", default=None, help="look releases up online")
    mg.add_argument("--no-metadata", dest="metadata", action="store_false", help="no online lookups")
    g.add_argument("--provider", choices=sorted(PROVIDERS), help="both (Discogs, then MusicBrainz), musicbrainz or discogs")
    g.add_argument("--fetch", metavar="WHAT", help="comma list of: tags, cover, images, info (default: tags,cover,info)")
    g.add_argument("--tag-fields", metavar="FIELDS", help="tags that may be filled: " + ",".join(TAG_FIELDS))
    g.add_argument("--overwrite-tags", action="store_true", default=None, help="replace existing tags on a very confident match")
    ag = g.add_mutually_exclusive_group()
    ag.add_argument("--acoustid", dest="acoustid", action="store_true", default=None,
                    help="with --metadata: when Discogs / MusicBrainz find nothing (or names and tags are missing or "
                         "generic, like 'Track 01'), identify the audio by its AcoustID fingerprint and use the "
                         "MusicBrainz release it points at; needs Chromaprint's fpcalc (tidy-ep includes a built-in "
                         "AcoustID application key)")
    ag.add_argument("--no-acoustid", dest="acoustid", action="store_false", help="no AcoustID fingerprinting (default)")
    g.add_argument("--acoustid-key", metavar="KEY",
                   help="use your own AcoustID application API key (free at https://acoustid.org/new-application) "
                        "instead of tidy-ep's built-in one; ACOUSTID_API_KEY in the environment works too")
    g.add_argument("--set-acoustid-key", nargs="?", const="-", metavar="KEY",
                   help="save your own AcoustID API key to use instead of the built-in one (asks for it when no "
                        "KEY is given; an empty KEY goes back to the built-in key)")
    g.add_argument("--set-discogs-token", nargs="?", const="-", metavar="TOKEN",
                   help="save your Discogs personal access token (asks for it when no TOKEN is given)")
    g = ap.add_argument_group("other")
    g.add_argument("--undo", nargs="?", const="last", metavar="LOG", help="reverse the last run (or the given undo log)")
    g.add_argument("--save", action="store_true", help="save these options as your defaults")
    g.add_argument("--show-config", action="store_true", help="print the effective settings")
    g.add_argument("--list-presets", action="store_true", help="show the ready-made layouts")
    g.add_argument("--install-app", nargs="?", const="~/Applications", metavar="DIR", help="create tidy-ep.app (macOS)")
    g.add_argument("--check-updates", action="store_true", help="check GitHub for a newer tidy-ep release")
    g.add_argument("--version", action="version", version="tidy-ep " + __version__)
    return ap


def settings_from_args(a, s: cfg.Settings) -> cfg.Settings:
    if a.source:
        s.source = a.source
    if a.target:
        s.target = a.target
        if not a.mode and s.mode == "inplace":
            s.mode = "copy"
    if a.mode:
        s.mode = a.mode
    if a.skip is not None:
        s.skip = [x.strip() for x in a.skip.split(",") if x.strip()]
    if a.preset:
        s.apply_preset(a.preset)
    if a.hierarchy is not None:
        s.hierarchy = hierarchy_text(parse_hierarchy(a.hierarchy))
    if a.release_format:
        s.release_format = a.release_format
    if a.track_format:
        s.track_format = a.track_format
    if a.lowercase is not None:
        s.lowercase = a.lowercase
    if a.write_tags is not None:
        s.write_tags = a.write_tags
    if a.clean_junk:
        s.clean_junk = True
    if a.keep_only_essential is not None:
        s.keep_only_essential = a.keep_only_essential
    if a.artwork_naming:
        s.artwork_naming = a.artwork_naming
    if a.metadata is not None:
        s.metadata_enabled = a.metadata
    if a.provider:
        s.provider = a.provider
    if a.fetch is not None:
        what = {x.strip().lower() for x in a.fetch.split(",") if x.strip()}
        unknown = what - {"tags", "cover", "images", "info"}
        if unknown:
            raise SystemExit("tidy-ep: --fetch: unknown item(s) %s (use tags, cover, images, info)" % ", ".join(sorted(unknown)))
        s.fetch_tags, s.fetch_cover = "tags" in what, "cover" in what
        s.extra_images, s.write_info = "images" in what, "info" in what
    if a.tag_fields is not None:
        fs = [x.strip() for x in a.tag_fields.split(",") if x.strip()]
        bad = [x for x in fs if x not in TAG_FIELDS]
        if bad:
            raise SystemExit("tidy-ep: --tag-fields: unknown %s (use %s)" % (", ".join(bad), ", ".join(TAG_FIELDS)))
        s.tag_fields = fs
    if a.overwrite_tags:
        s.overwrite_tags = True
    if a.acoustid is not None:
        s.acoustid_enabled = a.acoustid
    if a.acoustid_key is not None:
        s._acoustid_key_cli = a.acoustid_key.strip()
    return s


def options_from_settings(s: cfg.Settings, dry_run: bool):
    from .engine import Options
    return Options(source=s.source, target=s.target if s.mode != "inplace" else "", mode=s.mode, formats=s.formats(),
                   skip=list(s.skip), dry_run=dry_run, write_tags=s.write_tags, clean_junk=s.clean_junk,
                   keep_only_essential=s.keep_only_essential, artwork_naming=s.artwork_naming, metadata=s.metadata())


def print_update_check() -> int:
    """--check-updates: print the installed version and whether a newer release exists."""
    from . import updates
    r = updates.check_for_updates(__version__)
    print("tidy-ep %s (installed)" % __version__)
    if r.status == "update_available":
        print("Update available: tidy-ep %s" % r.latest_version)
        print("Release page: %s" % r.release_url)
        print("To update, run:")
        print("  " + updates.UPDATE_COMMAND)
    elif r.status == "up_to_date":
        print("You are up to date%s." % ((" (latest release: %s)" % r.latest_version) if r.latest_version else ""))
    elif r.status == "no_releases":
        print("No releases have been published yet.")
        print("Releases: %s" % updates.RELEASES_PAGE_URL)
    else:
        print("Could not check for updates: %s" % r.message)
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.gui:
        from .gui import main as gui_main
        return gui_main()
    if a.list_presets:
        for k, p in PRESETS.items():
            print("%-12s %-36s %s" % (k, p.name, p.description))
        return 0
    if a.install_app:
        from .macapp import build_app
        path = build_app(os.path.expanduser(a.install_app))
        print("created %s" % path)
        return 0
    if getattr(a, "check_updates", False):
        return print_update_check()
    if a.undo:
        from .engine import undo
        return undo(a.undo, a.dry_run)
    s = settings_from_args(a, cfg.load())
    if a.set_discogs_token is not None:
        tok = a.set_discogs_token
        if tok == "-":
            tok = getpass.getpass("Discogs personal access token (input hidden): ").strip()
        s.discogs_token = tok
        path = cfg.save(s)
        print("Discogs token %s in %s (readable only by you)." % ("saved" if tok else "removed", path))
        return 0
    if a.set_acoustid_key is not None:
        key = a.set_acoustid_key
        if key == "-":
            key = getpass.getpass("AcoustID API key (input hidden): ").strip()
        s.acoustid_api_key = key
        path = cfg.save(s)
        print("AcoustID API key %s in %s (readable only by you)." % ("saved" if key else "removed", path))
        return 0
    if a.show_config:
        print(json.dumps(s.public_dict(), indent=2, ensure_ascii=False))
        print("config file: %s" % cfg.config_path())
        return 0
    if a.save:
        cli_key = getattr(s, "_acoustid_key_cli", "")
        if cli_key:
            s.acoustid_api_key = cli_key   # --save --acoustid-key KEY keeps the key as your saved override
        print("saved settings to %s" % cfg.save(s))
    from .engine import Organizer, OptionsError, check_options
    opts = options_from_settings(s, a.dry_run)
    probs = check_options(opts)
    if probs:
        for p in probs:
            print("tidy-ep: " + p, file=sys.stderr)
        return 1
    if not a.dry_run and not a.yes and sys.stdin.isatty():
        verb = {"inplace": "rename and rearrange the files in", "copy": "copy music from", "move": "MOVE music from"}[s.mode]
        print("tidy-ep will %s %s%s." % (verb, os.path.expanduser(s.source), (" into " + os.path.expanduser(s.target)) if s.mode != "inplace" else ""))
        print("Tip: run with --dry-run first to see every change. An undo log is written either way.")
        try:
            if input("Continue? [y/N] ").strip().lower() not in ("y", "yes"):
                print("nothing changed.")
                return 1
        except EOFError:
            return 1
    try:
        res = Organizer(opts).run()
    except OptionsError as e:
        print("tidy-ep: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted")
        return 130
    return 1 if res.stats["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
