# ep-tidy

Rename an electronic music collection into one lowercase **store format**, in place, idempotent, with undo.

`ep-tidy` walks a folder of releases (or a single release) and renames release folders, track files,
covers and extra files to a consistent lowercase scheme, then writes matching tags. Releases stay in the
folder they are in: nothing is moved between genre or bucket folders. `ep-import` is the companion
**copy** mode: it copies new releases from an inbox (or any folder) into the library and can register
them in [beets](https://beets.io/).

Both are the same Python script. `ep-tidy` is a symlink to `ep-import`; the name it is called by
selects the mode.

## Before / after

```
before: HOUSE/ARK - Arkpocalypse Now [Perlon 79] VINYL 2010/
          A1 ark - puince (feat lippie).mp3
          B1 ark - arkpocalypse now.mp3
          ark - arkpocalypse now [perlon 79] vinyl 2010.jpg
          ark - arkpocalypse now [perlon 79] vinyl 2010 back.jpg
          info.txt

after:  HOUSE/ark - arkpocalypse now [perlon perl79cd] 2010/
          a1 - ark feat. lippie - puince.mp3
          b1 - ark - arkpocalypse now.mp3
          cover.jpg
          ark - arkpocalypse now [perlon perl79cd] 2010 back.jpg
          ark - arkpocalypse now [perlon perl79cd] 2010 info.txt
```

The label and catalogue number come from the tags (`Perlon` / `PERL79CD`), "vinyl" is dropped, and
the featured artist moves from the title into the artist.

## Naming format

Everything is lowercase, single-spaced, and Unicode-normalised (NFC). Only `/` and `:` are replaced
(by `-`); apostrophes and question marks are kept (`geht's noch?`).

| Level | Format |
|---|---|
| Release folder | `artist - title [label catno] year` |
| Compilation | `va - title [label catno] year` |
| Track, vinyl side | `a3 - artist feat. x - title.ext` (sides `a1`, `b2`, `aa` ...) |
| Track, no side | `NN - artist - title.ext`, e.g. `01 - ...` |
| Track, multi-disc | `1-06 - artist - title.ext`; disc folders become `cd1`, `cd2` |
| Main cover | `cover.jpg` (the best front image in the folder) |
| Other extras (scans, pdf, nfo, txt) | `<release folder name>[ suffix].ext`, e.g. `... 2010 back.jpg`, `... 2010 side a.jpg`, `... 2010.nfo` |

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
- **Titles:** the tag title is used unless it is scene junk or the file name has the same words with
  better punctuation. A trailing `[ep]` becomes `ep`.
- **Loose tracks** (audio files sitting directly in a folder, without their own release folder) get
  their own release folder next to them, built from their tags: `artist - album-or-title [label catno] year`.
  Several loose tracks share a folder only if their tags say they belong to the same release.

```
before: TECHNO/some artist - some track (remix).mp3
after:  TECHNO/some artist - some track (remix)/01 - some artist - some track (remix).mp3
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
```

`install.sh` copies the script to the target directory, creates the `ep-tidy` symlink, checks the
dependencies and tells you if the directory is not on your `PATH`. Manual install:

```sh
mkdir -p ~/bin
cp ep-import ~/bin/ && chmod +x ~/bin/ep-import
ln -sf ~/bin/ep-import ~/bin/ep-tidy
```

## Quick start

Put a release anywhere under your library, then:

```sh
cd ~/Music/EPs/house          # the folder with the new release (or the release folder itself)
ep-tidy --dry-run             # 1. preview: prints every rename, changes nothing
ep-tidy                       # 2. do it
```

You can also pass paths instead of changing directory: `ep-tidy --dry-run ~/Music/EPs/techno`.

Always read the dry-run output first, and keep a backup of your library before tidying a lot of it.

## ep-tidy options

```
ep-tidy [--dry-run] [PATH...]

PATH      EPs root, genre folder, _A folder, sub-bucket folder, one release folder,
          or one loose track. Default: the current folder.
--dry-run, -n   print the plan, change nothing
--genre G       override the genre inferred from the path
--a-class       override: treat as A-class (normally on when any folder in the path is _A)
--clean         also move junk files (.DS_Store, Thumbs.db, desktop.ini, .directory)
                to the undo stash; off by default
--force         allow paths outside library_root (then --genre is needed if it cannot be inferred)
--undo FILE     reverse the renames of an undo log; FILE can be "last"
--verbose, -v   also list releases that are already fine
--show-config   print the effective configuration
```

## Folder layout assumptions

```
~/Music/EPs/                     library_root
  HOUSE/
    _A/                          A-class releases of this genre
      some artist - some ep [label 001] 2009/
    some artist - another ep [label 002] 2010/
  TECHNO/
  MINIMAL/
```

- The **genre** is the first folder below `library_root`, lowercased. It is written into each file's
  genre tag. Genre folder names are kept as they are.
- `_A` anywhere in the path means **A-class** (a flag for favourite releases). Other sub-folders are
  treated as ordinary buckets and are kept.
- A release is a folder that directly contains audio files (or only disc sub-folders such as `cd1`).
- A folder that is named like a release but contains several releases is skipped with a warning.
- `ep-tidy` refuses to run outside `library_root` unless you add `--force`.

## Idempotency and the EPTIDY marker

Running `ep-tidy` twice changes nothing the second time. Every file it names gets an invisible tag
`EPTIDY=1` ("already done"). A folder counts as done when its name is in the format and its tracks
carry that tag, or when its name equals what the tags would produce. So a folder such as
`ark - arkpocalypse now [perlon perl79cd] 2010` is never re-derived or flipped around. Old-style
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
ep-import --genre "house" [--a-class] [--dry-run] PATH...
ep-import --no-beets ...                               skip beets registration
ep-import --show-config
```

Inbox layout:

```
<inbox>/house/artist - some ep/            normal
<inbox>/house/_A/artist - some ep/         A-class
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
| `library_root` | `~/Music/EPs` | ep-tidy | Top of the library. Change it if your collection lives elsewhere, e.g. `~/Music` or an external drive. |
| `tidy_skip` | `MY MUSIC`, `MIXES & LIVESETS`, `_INBOX`, `_processed` | ep-tidy | Folder names skipped when tidying a larger folder. |
| `inbox` | `~/Music/EPs/_INBOX` | ep-import | Inbox folder. |
| `library` | `~/Music/EPs` | ep-import | Where copies are filed. |
| `beets_config` | `~/.config/beets/config.yaml` | ep-import | Passed to `beet -c` if the file exists. |
| `beet` | `beet` | ep-import | beets command or path. |
| `register_in_beets` | `true` | ep-import | Register copied releases in beets when `beet` is available. |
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
