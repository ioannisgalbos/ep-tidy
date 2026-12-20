# ep-tidy (classic)

> These are the docs of the original `ep-tidy` / `ep-import` commands. They are still included and work as before. For the new app and the `tidy-ep` command, see the [main README](../README.md).

Keep your music collection tidy, whatever you listen to: jazz, rock, hip-hop, classical, folk,
electronic, or a bit of everything.

Over the years a collection fills up with folders named in a dozen different styles: vinyl rips with
side letters, Bandcamp downloads, CD rips, promo files with underscores and catalogue numbers in odd
places. `ep-tidy` brings them all into one consistent, lowercase **store-style** format, like the
listings of a record shop: `artist - title [label catno] year`. Releases of any genre are easy to scan,
sort and find, duplicates stand out, and the label and catalogue number in brackets are kept for
collectors who care about pressings and editions. Because the names and tags are consistent, library
players such as Jellyfin, Plex and Navidrome show your music the way you organised it.

`ep-tidy` works **in place**, is safe to run again (idempotent) and writes an undo log. It walks a
folder of releases (or a single release) and renames release folders, track files, covers and extra
files to that scheme, then writes matching tags. Releases stay in the
folder they are in: nothing is moved between genre or bucket folders. `ep-import` is the companion
**copy** mode: it copies new releases from an inbox (or any folder) into the library and can register
them in [beets](https://beets.io/).

Both are the same Python script. `ep-tidy` is a symlink to `ep-import`; the name it is called by
selects the mode.

## Before / after

All names below are fictional.

```
before: JAZZ/The Velvet Owls - Midnight Harbour [Moonfield 12] VINYL 2019/
          A1 the velvet owls - lantern (feat june ray).flac
          B1 the velvet owls - midnight harbour.flac
          the velvet owls - midnight harbour [moonfield 12] vinyl 2019.jpg
          the velvet owls - midnight harbour [moonfield 12] vinyl 2019 back.jpg
          info.txt

after:  JAZZ/the velvet owls - midnight harbour [moonfield mf012] 2019/
          a1 - the velvet owls feat. june ray - lantern.flac
          b1 - the velvet owls - midnight harbour.flac
          cover.jpg
          the velvet owls - midnight harbour [moonfield mf012] 2019 back.jpg
          the velvet owls - midnight harbour [moonfield mf012] 2019 info.txt
```

The label and catalogue number come from the tags (`Moonfield` / `MF012`), "vinyl" is dropped, and
the featured artist moves from the title into the artist.

More examples, one per genre folder:

```
ROCK/copper lanterns - hollow pines [fernwood fw004] 2008/
  01 - copper lanterns - hollow pines.mp3          # numbered tracks when there are no vinyl sides
  02 - copper lanterns - quiet roads.mp3
  cover.jpg

HIP-HOP/marigold lane feat. sable wren - alameda [tideglass tg04] 2008/
  a1 - marigold lane feat. sable wren - alameda.flac
  b1 - marigold lane feat. sable wren - alameda (dub).flac
  marigold lane feat. sable wren - alameda [tideglass tg04] 2008 cover back.jpg

CLASSICAL/va - winter sessions 9 [northgate cd 100] 2008/     # a compilation (va), two discs
  cd1/1-01 - some ensemble - opening.flac
  cd1/cover.jpg
  cd2/2-01 - another ensemble - finale.flac

FOLK/june harrow - dreamer/                                   # a loose track got its own folder
  01 - june harrow - dreamer.mp3
```

## Naming format

Everything is lowercase, single-spaced, and Unicode-normalised (NFC). Only `/` and `:` are replaced
(by `-`); apostrophes and question marks are kept (`where's the moon?`).

| Level | Format |
|---|---|
| Release folder | `artist - title [label catno] year` |
| Compilation | `va - title [label catno] year` |
| Track, vinyl side | `a2 - artist feat. x - title.ext` (sides `a1`, `b2`, `aa` ...), e.g. `a2 - the velvet owls feat. june ray - lantern.flac` |
| Track, no side | `NN - artist - title.ext`, e.g. `01 - ...` |
| Track, multi-disc | `1-06 - artist - title.ext`; disc folders become `cd1`, `cd2` |
| Main cover | `cover.jpg` (the best front image in the folder) |
| Other extras (scans, pdf, nfo, txt) | `<release folder name>[ suffix].ext`, e.g. `... 2019 back.jpg`, `... 2019 side a.jpg`, `... 2019.nfo` |

Rules:

- **Vinyl sides** are kept when the old file name or the track tags have them; otherwise the track number is used.
- **feat. artists** are kept, from the tags or else from the old file name. `ft.` and `featuring` become
  `feat.`; a `(feat. x)` in the title moves to the artist and is never added twice.
- **Label** comes from the label tag, or from ORGANIZATION/PUBLISHER if that is empty. If the catalogue
  number already starts with the label name, the label is not repeated.
- **Fallbacks:** if label or catalogue number is missing in the tags, the bracket text of the original
  folder name is used. If the year is missing it is left out. Empty brackets are never written.
- **Wrong tags:** if the tagged artist or album clearly disagrees with the old folder name, the folder
  name wins and a `note:` line says so. On track level, a file-name artist wins over a completely
  different tag artist.
- **Titles:** the tag title is used unless it is download junk or the file name has the same words with
  better punctuation. A trailing `[ep]` becomes `ep`.
- **Loose tracks** (audio files sitting directly in a folder, without their own release folder) get
  their own release folder next to them, built from their tags: `artist - album-or-title [label catno] year`.
  Several loose tracks share a folder only if their tags say they belong to the same release.

```
before: FOLK/june harrow - dreamer (live).mp3
after:  FOLK/june harrow - dreamer (live)/01 - june harrow - dreamer (live).mp3
```

## Requirements

- Python 3.8 or newer.
- The Python modules `mutagen` and `mediafile`:
  `python3 -m pip install mutagen mediafile` (or in a virtual environment, see below).
- Optional: `ffmpeg`, only to generate the test files.
- Optional: `beets`, only for `ep-import` registration.

The script starts with `#!/usr/bin/env python3`. If that Python lacks mutagen/mediafile, it re-runs
itself with another interpreter, tried in this order:

1. the interpreter in the environment variable `EP_PYTHON`;
2. the `python` entry in the config file;
3. Homebrew's beets Python (`/opt/homebrew/opt/beets/libexec/bin/python3` or
   `/usr/local/opt/beets/libexec/bin/python3`), which already includes both modules.

If none has the modules, it stops with a message explaining how to install them. On macOS with
Homebrew beets installed, nothing else is needed.

Example with a virtual environment:

```sh
python3 -m venv ~/.venvs/ep-tidy
~/.venvs/ep-tidy/bin/pip install mutagen mediafile
export EP_PYTHON=~/.venvs/ep-tidy/bin/python      # put this in ~/.zshrc or ~/.bashrc
```

## Install

```sh
git clone https://github.com/ioannisgalbos/ep-tidy.git
cd ep-tidy
./install.sh              # installs into ~/bin
./install.sh ~/.local/bin # or into another directory
./install.sh --root "~/Music/Library"   # also set your music folder (only if no config exists yet)
```

`install.sh` copies the script to the target directory, creates the `ep-tidy` symlink, checks the
dependencies and tells you if the directory is not on your `PATH`. Manual install:

```sh
mkdir -p ~/bin
cp ep-import ~/bin/ && chmod +x ~/bin/ep-import
ln -sf ~/bin/ep-import ~/bin/ep-tidy
```

## Choose your music folder

By default the library root (your music folder, the one that holds your genre folders) is `~/Music`.
There are three ways to point the tools somewhere else. If more than one is set, the first wins:

1. **`--root DIR`** on the command line, for a single run:
   ```sh
   ep-tidy --root "/Volumes/Records/Music" --dry-run
   ep-import --root "~/Music/Library" --dry-run
   ```
2. **The environment variable `EP_TIDY_ROOT`**, for a shell session or your shell startup file:
   ```sh
   export EP_TIDY_ROOT="/Volumes/Records/Music"
   ep-tidy --dry-run
   ```
3. **The config file** `~/.config/ep-import/config.json`: set `library_root` (used by `ep-tidy`) and
   `library` (used by `ep-import`). `install.sh --root DIR` writes this for you when no config exists
   yet, and `install.sh` asks for the folder when run in a terminal. An existing config is never overwritten.
   ```json
   { "library_root": "~/Music/Library", "library": "~/Music/Library" }
   ```

If none of these is set, `~/Music` is used.

- `--root` and `EP_TIDY_ROOT` apply to both `ep-tidy` and `ep-import`: they set the root that `ep-tidy`
  works under and the library that `ep-import` copies into. The inbox moves to `<root>/_INBOX` too,
  unless the config points `inbox` somewhere outside your library.
- `ep-tidy --show-config` and `ep-import --show-config` print the effective root and where it came from
  (`--root`, `EP_TIDY_ROOT`, `config (...)` or `default`).
- `~` and relative paths are accepted.

## Quick start

Put a release anywhere under your library, then:

```sh
cd ~/Music/jazz               # the folder with the new release (or the release folder itself)
ep-tidy --dry-run             # 1. preview: prints every rename, changes nothing
ep-tidy                       # 2. do it
```

You can also pass paths instead of changing directory: `ep-tidy --dry-run ~/Music/rock`.

Always read the dry-run output first, and keep a backup of your library before tidying a lot of it.

## ep-tidy options

```
ep-tidy [--dry-run] [PATH...]

PATH      library root, genre folder, _A folder, sub-bucket folder, one release folder,
          or one loose track. Default: the current folder.
--dry-run, -n   print the plan, change nothing
--genre G       override the genre inferred from the path
--a-class       override: treat as favourites (normally on when any folder in the path is _A)
--clean         also move junk files (.DS_Store, Thumbs.db, desktop.ini, .directory)
                to the undo stash; off by default
--force         allow paths outside library_root (then --genre is needed if it cannot be inferred)
--undo FILE     reverse the renames of an undo log; FILE can be "last"
--verbose, -v   also list releases that are already fine
--root DIR      your music folder (overrides EP_TIDY_ROOT and the config)
--arrange       move releases into the folder tree given by the layout (see "Your own format and layout")
--layout T      layout template for --arrange, e.g. '{year}/{label}/{release}'
--folder-format T  release folder name template
--track-format T   track file name template
--no-lowercase  keep the original case of names
--show-config   print the effective configuration and where the root comes from
```

## Folder layout assumptions

```
~/Music/                         library_root
  JAZZ/
    _A/                          your favourites of this genre
      the velvet owls - midnight harbour [moonfield mf012] 2019/
    copper lanterns - hollow pines [fernwood fw004] 2008/
  ROCK/
  HIP-HOP/
  CLASSICAL/
  FOLK/
  ELECTRONIC/
```

- The **genre** is the first folder below `library_root`, lowercased. It is written into each file's
  genre tag. Genre folder names are kept as they are.
- `_A` anywhere in the path marks **your favourites** (for example the records you play most). It is
  optional; if you don't use it, ignore it. Other sub-folders are
  treated as ordinary buckets and are kept.
- A release is a folder that directly contains audio files (or only disc sub-folders such as `cd1`).
- A folder that is named like a release but contains several releases is skipped with a warning.
- `ep-tidy` refuses to run outside `library_root` unless you add `--force`.

## Your own format and layout

The defaults give the store-style format described above. You can change the release folder names,
the track file names and the folder tree with templates in `~/.config/ep-import/config.json`, or for a
single run with command-line options. All names below are fictional.

| Setting | Default | Meaning |
|---|---|---|
| `folder_format` | `{artist} - {title} [{label} {catno}] {year}` | Name of a release folder. |
| `track_format` | `{prefix} - {artist} - {title}` | Name of a track file (without extension). `{prefix}` is the vinyl side, `NN` or `disc-NN`, as in the default rules. |
| `lowercase` | `true` | `false` keeps the original case of names (same as `--no-lowercase`). |
| `layout` | `` (off) | Folder tree used by `ep-tidy --arrange`, e.g. `{year}/{label}/{release}`. |
| `unknown_year`, `unknown_label`, `unknown_other` | `unknown year`, `unknown label`, `unknown` | Text used in a layout when a value is missing, so no folder level is ever empty. |

Command-line overrides: `--folder-format TEMPLATE`, `--track-format TEMPLATE`, `--no-lowercase` (also for
`ep-import`), and `--layout TEMPLATE` for `ep-tidy --arrange`.

**Placeholders:** `{artist}`, `{albumartist}`, `{title}`, `{label}`, `{catno}`, `{year}`, `{genre}`,
`{side}`, `{nn}`, `{disc}`, `{initial}` (first letter of the artist), `{favourite}` (`_A` for releases in a
favourites folder, empty otherwise). Track templates can also use `{prefix}`, `{trackartist}` and
`{tracktitle}`; layouts can use `{release}`, which is the result of `folder_format`. An unknown
placeholder is reported as an error.

In `folder_format` and `track_format`, a `[...]` or `(...)` group is dropped when all placeholders inside
it are empty, and a missing year is left out, just like the defaults. Characters that are not allowed in
file names (`/`, `:`) are replaced by `-`.

### Arranging into a folder tree

By default `ep-tidy` only renames releases where they are. `ep-tidy --arrange` instead **moves** releases
under your music folder into the tree described by `layout`:

```sh
ep-tidy --arrange --dry-run                          # preview, using "layout" from the config
ep-tidy --arrange                                    # do it
ep-tidy --arrange --layout '{year}/{label}/{release}' --dry-run
ep-tidy --undo last                                  # move everything back
```

- It has a dry run, writes an undo log, adds ` (2)` on name clashes, leaves releases that are already in
  place untouched (running it twice changes nothing the second time), and respects `tidy_skip`.
- Folders left empty after a move are removed, and undo recreates them. Undo moves every release back to
  where it was.
- Loose tracks that are not in a release folder are left alone; run plain `ep-tidy` first.
- The release folder itself is named with `folder_format`, so run plain `ep-tidy` before or after
  arranging if the releases are not tidied yet.
- If your layout is not genre-first, the first folder of a path is no longer the genre. When `layout` is
  set in the config, plain `ep-tidy` therefore takes the genre from `--genre`, or else from the genre tag
  of the files, and leaves the genre tag unchanged if neither exists.
- Favourites: a `_A` folder in the old path is only kept if your layout uses `{favourite}`.

### Examples

**1. Year / label / release** (`"layout": "{year}/{label}/{release}"`)

```
before:                                  after:
JAZZ/                                    2019/
  the velvet owls - midnight harbour       moonfield/
    [moonfield mf012] 2019/                  the velvet owls - midnight harbour [moonfield mf012] 2019/
ROCK/                                    2008/
  copper lanterns - hollow pines           fernwood/
    [fernwood fw004] 2008/                     copper lanterns - hollow pines [fernwood fw004] 2008/
FOLK/                                    unknown year/
  june harrow - dreamer/                   unknown label/
                                             june harrow - dreamer/
```

**2. Artist / year - title** (`"layout": "{artist}/{year} - {title}"`)

```
before:                                  after:
JAZZ/                                    the velvet owls/
  the velvet owls - midnight harbour       2019 - midnight harbour/
    [moonfield mf012] 2019/              copper lanterns/
ROCK/                                      2008 - hollow pines/
  copper lanterns - hollow pines
    [fernwood fw004] 2008/
```

**3. Genre / artist / release** (`"layout": "{genre}/{artist}/{release}"`)

```
before:                                  after:
JAZZ/                                    jazz/
  the velvet owls - midnight harbour       the velvet owls/
    [moonfield mf012] 2019/                  the velvet owls - midnight harbour [moonfield mf012] 2019/
CLASSICAL/                               classical/
  _A/                                      hazel quartet/
    hazel quartet - winter rooms             hazel quartet - winter rooms [cedar 12] 2009/
      [cedar 12] 2009/
```

**4. A different release folder name** (`"folder_format": "{year} - {artist} - {title} [{label} {catno}]"`)

```
before:  JAZZ/The Velvet Owls - Midnight Harbour [Moonfield 12] VINYL 2019/
after:   JAZZ/2019 - the velvet owls - midnight harbour [moonfield mf012]/
```

## Idempotency and the EPTIDY marker

Running `ep-tidy` twice changes nothing the second time. Every file it names gets an invisible tag
`EPTIDY=1` ("already done"). A folder counts as done when its name is in the format and its tracks
carry that tag, or when its name equals what the tags would produce. So a folder such as
`the velvet owls - midnight harbour [moonfield mf012] 2019` is never re-derived or flipped around. Old-style
folders (uppercase, "vinyl", wrong label) are tidied.

## Undo

Every real `ep-tidy` run writes an undo log, `~/.config/ep-import/undo/<date-time>.json`, listing old
and new paths.

```sh
ep-tidy --undo last                  # reverse the newest run
ep-tidy --undo last --dry-run        # list what would be reversed
ep-tidy --undo ~/.config/ep-import/undo/20261213-201500.json
```

Undo puts files and folders back to their old names and removes folders the run created (if empty).
The log is then renamed to `.json.undone`. **Tag changes cannot be undone**; undo only removes the
EPTIDY marker so that a later run tidies those files again. If a path has changed since the run, that
step is skipped and reported.

## Junk files and --clean

Audio files are never deleted. Junk files (`.DS_Store`, `Thumbs.db`, `desktop.ini`, `.directory`, and
stale `.m3u`/`.sfv`/`.db` files inside releases) are left alone unless you add `--clean`. Even then
they are only moved into the undo stash (`~/.config/ep-import/undo/<date-time>.removed/`), not
deleted, and `--undo` puts them back.

## Skip list

When run on a larger folder, `ep-tidy` skips folders named in `tidy_skip` (default
`MY MUSIC`, `MIXES & LIVESETS`, `_INBOX`, `_processed`). Name such a folder explicitly to process it anyway.

## ep-import: copy mode

`ep-import` does the same naming, but **copies** releases into the library and never edits the files
you give it. Use it when the source should stay untouched.

```
ep-import [--dry-run]                                  process everything in the inbox
ep-import --genre "jazz" [--a-class] [--dry-run] PATH...
ep-import --no-beets ...                               skip beets registration
ep-import --root DIR                                   your music folder (overrides EP_TIDY_ROOT and the config)
ep-import --show-config
```

Inbox layout:

```
<inbox>/jazz/artist - some album/            normal
<inbox>/jazz/_A/artist - some album/         favourites
```

After a real inbox run the originals are moved to `<inbox>/_processed/<date-time>/`, never deleted.
The genre folder is matched without regard to case.

**beets is optional.** If `register_in_beets` is true and the `beet` command is found, `ep-import`
registers each copied release in the beets database. If beets is not installed, registration is
silently skipped. `ep-tidy` never touches beets, because beets remembers file paths and in-place
renames would make its entries stale. Do not run `beet move` on files named by these scripts.

## Configuration

The config file is `~/.config/ep-import/config.json` (override the location with the environment
variable `EP_CONFIG`). It is optional; missing keys use the defaults. Start from
`config.example.json`:

```sh
mkdir -p ~/.config/ep-import
cp config.example.json ~/.config/ep-import/config.json
```

| Key | Default | Used by | Meaning |
|---|---|---|---|
| `library_root` | `~/Music` | ep-tidy | Your music folder: the top of the library, holding your genre folders. See [Choose your music folder](#choose-your-music-folder). |
| `tidy_skip` | `MY MUSIC`, `MIXES & LIVESETS`, `_INBOX`, `_processed` | ep-tidy | Folder names skipped when tidying a larger folder. |
| `inbox` | `~/Music/_INBOX` | ep-import | Inbox folder. |
| `library` | `~/Music` | ep-import | Where copies are filed. |
| `beets_config` | `~/.config/beets/config.yaml` | ep-import | Passed to `beet -c` if the file exists. |
| `beet` | `beet` | ep-import | beets command or path. |
| `register_in_beets` | `true` | ep-import | Register copied releases in beets when `beet` is available. |
| `folder_format` | `""` (the default format) | both | Release folder name template. |
| `track_format` | `""` (the default format) | both | Track file name template. |
| `lowercase` | `true` | both | `false` keeps the original case of names. |
| `layout` | `""` (off) | ep-tidy | Folder tree for `ep-tidy --arrange`. |
| `unknown_year`, `unknown_label`, `unknown_other` | `unknown year`, `unknown label`, `unknown` | ep-tidy | Placeholder text for missing values in a layout. |
| `genre_from_tags` | `false` | ep-tidy | Take the genre from the genre tag instead of the path (automatic when `layout` is set). |
| `python` | `""` | both | Python interpreter to use if the default one lacks mutagen/mediafile. |

Logs of real runs are appended to `~/.config/ep-import/ep-import.log`.

## Safety notes and limitations

- Use `--dry-run` first and read the `note:` lines; they mark every fallback (no year, bracket taken
  from the old folder name, no clear cover, no tags).
- Keep a backup before tidying a large collection. Undo restores names, not tags.
- **No online lookups.** Names are built only from the file tags and the existing folder and file
  names. Wrong or missing tags give wrong or incomplete names; check the result.
- Tag writes (album, album artist, label, catalogue number, year, genre) cannot be undone.
- Name clashes get ` (2)`. Case-only renames and Unicode-form changes go through a temporary name, so
  they work on case-insensitive volumes such as default macOS APFS.
- Renaming files changes their paths, so library managers, playlists or sync tools that track files by
  path may need a rescan.
- Splitting one release across genre folders on purpose is preserved, because releases are never moved.

## Tests

See [tests/README.md](tests/README.md). In short: `python3 tests/run_tests.py` (needs ffmpeg).

## License

MIT, copyright (c) 2026 Ioannis Galbos. See [LICENSE](LICENSE).
