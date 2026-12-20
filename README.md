# tidy-ep

**Organise your music collection into the folder layout and names you choose.** You get a simple
Mac app and a terminal command, and both use the same engine.

tidy-ep (previously **ep-tidy**) reads the tags of every release in your music folder. It works out
artist, release, label, catalogue number, year and genre, and can look up whatever is missing on
Discogs or MusicBrainz. It then files each release where you want it, for example:

```
<music>/<label>/<artist> - <release> [<label catno>] <year>
Music/Moonfield/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/
    A1 - The Velvet Owls feat. June Ray - Lantern.flac
    B1 - The Velvet Owls - Midnight Harbour.flac
    cover.jpg
    info.txt
```

or

```
<music>/<genre>/<artist> - <release> [<label catno>] <year>
Music/Jazz/The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/
```

All names in this README are made up.

- **Safe:** start with a Dry Run, which shows every change and touches nothing. Every real run writes an
  undo log, and *Undo last run* puts the files back where they were.
- **Your layout:** pick a preset, or arrange the fields yourself. You can reorder them, swap them, and
  add or remove them. Empty fields disappear cleanly, so you never get `[]` or a dangling ` - `.
- **Optional online metadata:** fill in a missing label, catalogue number, year or genre, download cover
  art, and write an `info.txt`. Discogs and MusicBrainz are both supported, and MusicBrainz works
  without an account.
- **Good with messy folders:** it handles vinyl sides (`A1`, `B2`), `feat.` artists, multi-disc
  releases (`CD1`, `CD2`), compilations (`VA`), loose tracks, covers and scans, and macOS case-only
  renames. Running it again changes nothing.

> **Large collections take time.** Reading thousands of files takes minutes. Online lookups are
> limited to about one per second, so with metadata switched on, tens of thousands of releases can
> take hours. Always start with a Dry Run. You can cancel at any time: tidy-ep finishes the release
> it is on, so nothing is left half-moved. When you run it again, releases that are already in place
> are skipped quickly, and lookups are cached.

---

## Install (macOS)

You need Python 3.9 or newer with Tk for the window. Homebrew users can run
`brew install python python-tk`, or you can use the installer from [python.org](https://www.python.org/downloads/macos/).

**Option 1: one line in Terminal**

```sh
curl -fsSL https://raw.githubusercontent.com/ioannisgalbos/ep-tidy/main/install.sh | sh
```

**Option 2: from a clone**

```sh
git clone https://github.com/ioannisgalbos/ep-tidy.git
cd ep-tidy
./install.sh
```

The installer:

- creates a private Python environment in `~/.local/share/tidy-ep/venv` with the two libraries tidy-ep
  needs (`mutagen` and `mediafile`). Your system Python is not touched.
- links the commands `tidy-ep`, `tidy-ep-gui`, `ep-tidy` and `ep-import` into `~/bin`. Use
  `--bin ~/.local/bin` to put them somewhere else.
- creates **`~/Applications/tidy-ep.app`**. Open it from Finder, Spotlight or Launchpad. No Xcode is needed.
- asks where your music is, unless you pass `--root ~/Music`. Existing settings are never overwritten.

Other options: `--no-app`, `--python /path/to/python3`, `--dev` (an editable install, so a `git pull`
is picked up straight away), and `--uninstall`. Your settings in `~/.config/tidy-ep` are kept.

**Without installing:** from a clone, `./tidy-ep --gui` or `./tidy-ep --help` works, as long as your
Python has `mutagen` and `mediafile` (`python3 -m pip install --user mutagen mediafile`).
`pip install .` also works.

---

## Using the app

Open **tidy-ep.app**, or run `tidy-ep --gui`. The window works in four steps:

1. **Folders.** Choose your music folder, then choose what should happen:
   - *Organise in place*: everything is rearranged inside the music folder itself.
   - *Copy into a target folder*: your originals stay exactly as they are. This is the best choice for a first try.
   - *Move into a target folder*.

   You can also list folders to leave alone (for example `_INBOX`), and choose whether to write tags
   and whether to clear out junk files such as `.DS_Store`.
2. **Layout.** Pick a preset, or build your own. Each part is a row of chips:
   - **Folders**: the folder levels inside your music folder, e.g. `label`, or `genre / label`.
   - **Release folder name**: e.g. `artist - release [label catno] year`.
   - **Track file name**: e.g. `disc-track - artist - title`.

   Click a chip to select it. Use **◀ ▶** to move it, shift-click two chips and press **Swap** to
   exchange them, press **✕** to remove it, and use **+ Add** for fields, separators or
   `[bracket]` groups. Power users can type the format straight into the text field under the chips.
   The **preview** on the right updates as you edit.
3. **Metadata** (optional). See below.
4. Press **Preview (Dry Run)**. The log lists every planned change. When it looks right, press
   **Organise now**. The progress bar shows how many releases are done and roughly how long is left.
   **Cancel** stops after the current release. **Undo last run** reverses the last real run.

Your choices are saved and become the defaults for the terminal command too.

## Fields and formats

| Field | Meaning |
|---|---|
| `<artist>` | Artist (`VA` for compilations; in track names the track artist, with `feat.`) |
| `<release>` | Release title (album / EP / single) |
| `<label>` | Record label |
| `<catno>` | Catalogue number |
| `<year>` | Release year |
| `<genre>` | Genre |
| `<initial>` | First letter of the artist (`The Velvet Owls` → `V`) |
| `<disc>` | Disc number (multi-disc releases only) |
| `<track>` | Track number or vinyl side (`01`, `A1`) |
| `<title>` | Track title |

Rules that keep names tidy:

- Text between fields is a separator. A separator disappears together with an empty field.
- A `[...]` or `(...)` group whose fields are all empty is dropped. `[<label> <catno>]` shows only the
  catalogue number when that already starts with the label name.
- An empty **folder level** becomes a placeholder such as `unknown label` or `unknown genre`, so releases
  are never dumped in an unnamed folder.
- `/` and `:` inside values become `-`. Names never start with a dot.
- Original capitalisation is kept, unless you tick **all lowercase** (or pass `--lowercase`).

Presets (`tidy-ep --list-presets`):

| Preset | Result |
|---|---|
| `label` | `<music>/<label>/<artist> - <release> [<label catno>] <year>` |
| `genre` | `<music>/<genre>/<artist> - <release> [<label catno>] <year>` |
| `genre-label` | `<music>/<genre>/<label>/<artist> - <release> [<label catno>] <year>` |
| `artist` | `<music>/<artist>/<year> - <release> [<label catno>]` |
| `year` | `<music>/<year>/<artist> - <release> [<label catno>] <year>` |
| `initial` | `<music>/<A-Z>/<artist>/<year> - <release> [<label catno>]` |
| `flat` | `<music>/<artist> - <release> [<label catno>] <year>` |

## Online metadata (Discogs and MusicBrainz)

This is off by default. When you switch it on, you choose:

- **Source:** *Discogs + MusicBrainz fallback*, *MusicBrainz only* (no account needed) or *Discogs only*.
- **Discogs token** (optional): create a personal access token at
  [discogs.com/settings/developers](https://www.discogs.com/settings/developers) and paste it in the app,
  or run `tidy-ep --set-discogs-token`, which asks for it without echoing. You can also set
  `DISCOGS_TOKEN` in your environment. The token is stored only in `~/.config/tidy-ep/config.json`,
  with permissions `0600`. It is never written to logs or to the cache.
- **What to fetch:**
  - **Release tags:** fill in missing artist, release, label, catno, year or genre, and you choose which
    of these. Each match is scored, and a doubtful match is ignored rather than written. Existing
    tags are only replaced if you also tick *replace existing tags*, and then only when the match is
    almost certain.
  - **Release artwork:** `cover.jpg` (Discogs images or the MusicBrainz Cover Art Archive) when a release
    has no cover, and optionally extra images (`artwork-02.jpg` and so on).
  - **Release info file:** `info.txt` in the release folder with artist, title, label, catno, year,
    genre and styles, format, country, tracklist and a link to the source. An `info.txt` that you wrote
    yourself is never overwritten.

tidy-ep is polite to these free services. It makes about one MusicBrainz request per second with a
proper User-Agent, follows the Discogs rate limits and `Retry-After`, and keeps a local cache in
`~/.config/tidy-ep/cache`, so the real run after a Dry Run does not look everything up again. If the
network fails, tidy-ep notes it and carries on with the next release.

Tip: a catalogue number in your tags gives much better matches. Without one, tidy-ep cannot tell
pressings apart, which is why it only *fills gaps* by default.

## Terminal

```sh
tidy-ep --gui                                            # open the app
tidy-ep ~/Music --dry-run                                # preview: organise ~/Music in place, by label
tidy-ep ~/Downloads/new --target ~/Music --mode copy --preset genre
tidy-ep ~/Music --hierarchy "<genre>/<label>" --release-format "<artist> - <release> (<year>)"
tidy-ep ~/Music --track-format "<track>. <title>" --lowercase --dry-run
tidy-ep ~/Music --metadata --provider musicbrainz --fetch tags,cover,info --dry-run
tidy-ep --undo                                           # reverse the last real run
tidy-ep --show-config                                    # effective settings (the token is masked)
```

| Option | |
|---|---|
| `SOURCE` | music folder (default: the saved one, otherwise `~/Music`) |
| `--dry-run`, `-n` | only show what would happen |
| `--target DIR`, `--mode inplace\|copy\|move` | where the music goes (`--target` alone means copy) |
| `--skip "A,B"` | folder names to leave alone |
| `--preset NAME` | `label`, `genre`, `genre-label`, `artist`, `year`, `initial` or `flat` |
| `--hierarchy`, `--release-format`, `--track-format` | your own formats (`--hierarchy flat` for none) |
| `--lowercase` / `--keep-case` | capitalisation |
| `--no-tags` | do not write tags |
| `--clean-junk` | move `.DS_Store`, `Thumbs.db` and similar files to the undo stash |
| `--metadata` / `--no-metadata`, `--provider both\|musicbrainz\|discogs` | online lookups |
| `--fetch tags,cover,images,info`, `--tag-fields label,catno,year,genre`, `--overwrite-tags` | what to fetch |
| `--set-discogs-token [TOKEN]` | save your Discogs token |
| `--save` | store the given options as your defaults |
| `--yes`, `-y` | do not ask for confirmation |
| `--undo [LOG]` | reverse the last run, or the given undo log |
| `--install-app [DIR]` | (re)create `tidy-ep.app` |

## How tidy-ep reads your releases

- A **release** is a folder with audio files, possibly in disc sub-folders (`CD1`, `Disc 2`). A folder
  that holds several releases is reported and skipped.
- **Music projects and app libraries are left alone:** DAW project folders (Ableton `.als`, Logic `.logicx`,
  FL Studio, Pro Tools, Cubase, Reaper and others), GarageBand projects and the Apple Music or iTunes library
  are skipped, even if they sit inside your music folder.
- **Loose tracks** get their own release folder. Tracks only share one if their tags name the same release.
  A folder such as `Folk/` that only holds loose singles is treated as loose tracks.
- Values come from the tags first, then from the folder name (e.g. `Artist - Title [Label 123] 2019`),
  then from the file names. When tags and names disagree, a note in the log says which was used.
- The cover is chosen from `cover`, `folder`, `front` and similar images and named `cover.jpg`. Other files
  (back covers, scans, booklets, `.nfo`) are kept and renamed after the release.
- Tags written: album, album artist, label, catalogue number, year, genre, plus an invisible `EPTIDY`
  marker. On the next run, a release with the marker is read from its tags only, so your own naming
  formats are never parsed back by mistake.
- Never lost: when two releases would get the same name, the second gets ` (2)`. Existing files are
  never overwritten. Folders left empty by a move are removed, and undo puts them back.

## Undo

Every real run writes `~/.config/tidy-ep/undo/<date>.json`. *Undo last run* (or `tidy-ep --undo`) reverses
moves and renames, deletes copies and downloaded files, and recreates removed folders. Changes to
**tags** cannot be undone, so use the Dry Run, or *Copy into a target folder*, if you are unsure.
Junk files cleared with *clean junk* are kept in the undo folder and come back with an undo.

## Classic ep-tidy and ep-import

The original commands still work exactly as before. `ep-tidy` renames releases in place inside genre
folders in the lowercase store style `artist - title [label catno] year`, and `ep-import` copies
releases from an inbox into the library, with optional [beets](https://beets.io/) registration. They
keep their own settings in `~/.config/ep-import/config.json` and their own undo logs. Their full
documentation is in [docs/ep-tidy-classic.md](docs/ep-tidy-classic.md).

## Settings file

`~/.config/tidy-ep/config.json` (or `$TIDY_EP_CONFIG_DIR/config.json`) is written by the app and by `--save`:

```json
{
  "source": "~/Music",
  "target": "",
  "mode": "inplace",
  "skip": ["_INBOX", "_processed"],
  "hierarchy": "<label>",
  "release_format": "<artist> - <release> [<label> <catno>] <year>",
  "track_format": "<disc>-<track> - <artist> - <title>",
  "lowercase": false,
  "metadata_enabled": false,
  "provider": "both",
  "fetch_tags": true,
  "tag_fields": ["label", "catno", "year", "genre"],
  "fetch_cover": true,
  "extra_images": false,
  "write_info": true
}
```

## Troubleshooting

- **The app does not open, or looks broken:** your Python lacks Tk, or has the old Tk 8.5.
  Run `brew install python python-tk`, then `./install.sh --python /opt/homebrew/bin/python3`.
  Errors are logged to `~/Library/Logs/tidy-ep.log`.
- **`tidy-ep: command not found`:** add `export PATH="$HOME/bin:$PATH"` to `~/.zshrc` and open a new Terminal.
- **Discogs says "check your Discogs token":** create a new token and save it again. MusicBrainz still works.

## Tests

```sh
python3 tests/run_all.py          # all tests (on Linux: xvfb-run python3 tests/run_all.py for the window test)
```

You need Python with `mutagen` and `mediafile`, plus `ffmpeg`. The tests build tiny silent audio files
in a temporary folder and never touch your music or settings. See [tests/README.md](tests/README.md).

## License

MIT. See [LICENSE](LICENSE).
