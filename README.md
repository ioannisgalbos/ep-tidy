# tidy-ep

**Organise your music collection into the folder layout and names you choose.** tidy-ep comes as a
simple desktop app and as a terminal command. It works on **macOS and Linux**, and both the app
and the command use the same engine.

![tidy-ep app window](docs/screenshot.png)

tidy-ep (previously **ep-tidy**) reads the tags of every release in your music folder to work out the
artist, release, label, catalogue number, year and genre. If you switch on online metadata, it can look
up whatever is missing on Discogs or MusicBrainz. Then it files each release where you want it.

- **Safe:** start with a Dry Run, which lists every change without touching anything. Every real run
  writes an undo log, and *Undo last run* puts the files back where they were.
- **Your layout:** pick a preset or arrange the fields yourself. You can reorder, swap, add and remove
  them. Empty fields disappear cleanly, so you never get `[]` or a dangling ` - `.
- **Uniform artwork names:** covers, back covers, scans and the info file all follow the release folder
  name (`<release> front.jpg`, `<release> back.jpg`, `<release> info.txt`), or short player names if you prefer.
- **Tidy folders:** optionally remove everything that is not audio, a release image or an info `.txt`
  (`.pdf`, `.nfo`, `.cue`, `.m3u` ...). Removed files go to the undo stash, never straight to the bin.
- **Optional online metadata:** fill in a missing label, catalogue number, year or genre, download cover
  art when a release has none, and write an info file. Both Discogs and MusicBrainz are supported, and MusicBrainz needs no account.
- **Good with messy folders:** it handles vinyl sides (`A1`, `B2`), `feat.` artists, multi-disc releases
  (`CD1`, `CD2`), compilations (`VA`), loose tracks, covers and scans, and macOS case-only renames.
  Running it a second time changes nothing.

> **Large collections take time.** Reading thousands of files takes minutes. Online lookups are limited
> to about one per second, so with metadata switched on, tens of thousands of releases can take hours.
> Always start with a Dry Run. You can cancel at any time: tidy-ep finishes the release it is on, so
> nothing is left half-moved. On the next run, releases that are already in place are skipped quickly,
> and earlier lookups come from the cache.

---

## What your library looks like afterwards

Here is a messy folder of downloads:

```
Music/
├── The Velvet Owls - Midnight Harbour (Moonfield 12) VINYL 2019/
│   ├── A1 the velvet owls - lantern (feat june ray).flac
│   └── B1 the velvet owls - midnight harbour.flac
├── VA_-_Winter_Sessions_9-WEB-2008/
│   ├── CD1/01-artist_one-opening.mp3
│   └── CD2/01-artist_two-finale.mp3
├── Kite Parade - Slow Signals [Fernwood FRN-07] 2021/
│   └── ...
└── june harrow - dreamer.mp3        (a loose track)
```

With the **By label** preset (`<music>/<label>/<artist> - <release> [<label catno>] <year>`) it becomes:

```
Music/
├── Fernwood/
│   └── Kite Parade - Slow Signals [Fernwood FRN-07] 2021/
│       ├── 01 - Kite Parade - Slow Signals.flac
│       ├── 02 - Kite Parade - Night Ferry.flac
│       ├── Kite Parade - Slow Signals [Fernwood FRN-07] 2021 front.jpg
│       └── Kite Parade - Slow Signals [Fernwood FRN-07] 2021 info.txt
├── Moonfield/
│   └── The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/
│       ├── A1 - The Velvet Owls feat. June Ray - Lantern.flac
│       ├── B1 - The Velvet Owls - Midnight Harbour.flac
│       ├── The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 front.jpg
│       └── The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 info.txt
├── Northgate/
│   └── VA - Winter Sessions 9 [Northgate NG100] 2008/
│       ├── CD1/
│       │   ├── 1-01 - Artist One - Opening.mp3
│       │   └── 1-02 - Artist Three - Interlude.mp3
│       ├── CD2/
│       │   ├── 2-01 - Artist Two - Finale.mp3
│       │   └── VA - Winter Sessions 9 [Northgate NG100] 2008 front.jpg
│       └── VA - Winter Sessions 9 [Northgate NG100] 2008 info.txt
└── unknown label/
    └── June Harrow - Dreamer/
        └── 01 - June Harrow - Dreamer.mp3
```

Swap the `label` folder for `genre` (the **By genre** preset) and the same releases are filed like this:

```
Music/
├── Electronic/
│   ├── Kite Parade - Slow Signals [Fernwood FRN-07] 2021/
│   │   ├── 01 - Kite Parade - Slow Signals.flac
│   │   ├── 02 - Kite Parade - Night Ferry.flac
│   │   ├── Kite Parade - Slow Signals [Fernwood FRN-07] 2021 front.jpg
│   │   └── Kite Parade - Slow Signals [Fernwood FRN-07] 2021 info.txt
│   └── VA - Winter Sessions 9 [Northgate NG100] 2008/
│       ├── CD1/ ...
│       └── CD2/ ...
├── Folk/
│   └── June Harrow - Dreamer/
│       └── 01 - June Harrow - Dreamer.mp3
└── Jazz/
    └── The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019/
        ├── A1 - The Velvet Owls feat. June Ray - Lantern.flac
        ├── B1 - The Velvet Owls - Midnight Harbour.flac
        ├── The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 front.jpg
        └── The Velvet Owls - Midnight Harbour [Moonfield MF012] 2019 info.txt
```

Notes on the trees:

- Vinyl sides (`A1`, `B1`) are kept. Other tracks are numbered `01`, `02`, and so on.
- Multi-disc releases keep their disc folders (`CD1/`, `CD2/`), and the disc number goes in front of the
  track number (`1-01`).
- A loose track gets its own release folder.
- A release with no label goes into `unknown label` (or `unknown genre`, and so on), never into an unnamed folder.
- Artwork and the release info file are named after the release folder, like a hand-kept collection:
  `<release> front.jpg` (the cover), `<release> back.jpg`, `<release> side a.jpg`, `<release> 02.jpg` for
  other scans, and `<release> info.txt`. Prefer the short names media players look for? Choose
  **Short player names** (`--artwork-naming short`) and you get `cover.jpg`, `back.jpg`, `artwork-02.jpg`
  and `info.txt` instead. Switching back and forth simply renames the files.
- The info file is only written when you switch on online metadata and tick *Release info file*.

All names in this README are made up.

---

## Install (macOS and Linux)

tidy-ep runs on **macOS and Linux**. On a Mac there are three ways to install it: the `.dmg`
(Option 1), `install.sh` (Option 2) or Homebrew (Option 3). On Linux, use `install.sh` (Option 2);
the `.dmg` and the Homebrew Cask are macOS-only.

### Option 1: macOS `.dmg` installer (macOS only, drag and drop, no Terminal needed)

1. Open the [latest release on GitHub](https://github.com/ioannisgalbos/tidy-ep/releases/latest) and download
   the `.dmg` for your Mac: `tidy-ep-<version>-macos-arm64.dmg` for Apple Silicon (M1, M2, M3, M4 ...)
   or `tidy-ep-<version>-macos-x86_64.dmg` for Intel Macs.
2. Open the `.dmg` and drag **tidy-ep.app** onto the **Applications** folder.
3. Open tidy-ep from Applications, Spotlight or Launchpad.

The `.dmg` includes Python and everything else tidy-ep needs, so you do not have to install Python.
It is not signed with an Apple Developer certificate yet, so the first time you open tidy-ep, macOS may
say it cannot verify the developer. That is expected: click **Done**, then open **System Settings →
Privacy & Security**, scroll down and click **Open Anyway** next to the tidy-ep message, and confirm with
**Open Anyway**. You only need to do this once. (On older macOS versions you can instead right-click
tidy-ep.app and choose **Open**.)

If macOS ever says *"tidy-ep" is damaged and can't be opened* and only offers **Cancel** or
**Move to Bin**, click **Cancel** and run this once in Terminal, then open tidy-ep again:

```sh
xattr -cr /Applications/tidy-ep.app
```

To update a `.dmg` install, download the new `.dmg` from the release page and drag tidy-ep.app to
Applications again, replacing the old one. Your settings are kept. The **Check for Updates** window
in a `.dmg` install points you to the release page instead of offering **Update Now**.

### Option 2: one-line Terminal install (`install.sh`, macOS and Linux)

This option works on both macOS and Linux, and it supports the one-click **Update Now** button inside
the app. On a Mac it never shows a Gatekeeper warning, because the app is built on your own Mac, and it
installs both **tidy-ep.app** and the `tidy-ep` Terminal command.

You need Python 3.9 or newer with Tk for the window. On a Mac, run `brew install python python-tk` with
Homebrew, or use the installer from [python.org](https://www.python.org/downloads/macos/).

**On Linux**, `install.sh` automatically skips the macOS `.app` bundle and installs the `tidy-ep`
Terminal command and the `tidy-ep-gui` launcher (open the window with `tidy-ep --gui` or `tidy-ep-gui`).
The window needs Tkinter; install it with `sudo apt install python3-tk` on Debian/Ubuntu,
`sudo dnf install python3-tkinter` on Fedora, or your distro's Tk package. The `tidy-ep` Terminal
command works headless without Tk.

#### One line in Terminal

```sh
curl -fsSL https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh | sh
```

#### From a clone

```sh
git clone https://github.com/ioannisgalbos/tidy-ep.git
cd tidy-ep
./install.sh
```

### Option 3: Homebrew (macOS only)

If you use [Homebrew](https://brew.sh) on a Mac, you can install tidy-ep from the
[ioannisgalbos/homebrew-tap](https://github.com/ioannisgalbos/homebrew-tap) tap:

```sh
brew install --cask ioannisgalbos/tap/tidy-ep
```

To update later:

```sh
brew upgrade --cask tidy-ep
```

The first time you open tidy-ep after installing with Homebrew, macOS may show the same Gatekeeper
message as for the .dmg. Use the same one-time step: open **System Settings → Privacy & Security**,
scroll down and click **Open Anyway** next to the tidy-ep message. Or run
`xattr -cr /Applications/tidy-ep.app` once in Terminal.

### What the installer does

- Creates a private Python environment in `~/.local/share/tidy-ep/venv` with the two libraries tidy-ep
  needs (`mutagen` and `mediafile`). Your system Python is not touched.
- Links the commands `tidy-ep`, `tidy-ep-gui`, `ep-tidy` and `ep-import` into `~/bin`. Pass
  `--bin ~/.local/bin` to put them somewhere else. If that folder is not on your `PATH`, the installer
  prints the line to add to `~/.zshrc` (or `~/.bashrc`).
- On macOS, creates **`~/Applications/tidy-ep.app`**, with its own icon. Open it from Finder, Spotlight or
  Launchpad. No Xcode is needed. On Linux this step is skipped.
- Asks where your music is, unless you pass `--root ~/Music`. Existing settings are never overwritten.

Other options: `--no-app`, `--python /path/to/python3`, `--dev` (an editable install, so a `git pull`
in the clone is picked up straight away) and `--uninstall`. Uninstalling keeps your settings in
`~/.config/tidy-ep`.

### Update an existing install

Updating keeps your settings. Run the same command you used to install:

```sh
# installed with the one-line command: run it again
curl -fsSL https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh | sh

# installed from a clone
cd tidy-ep
git pull
./install.sh
```

```sh
# installed with Homebrew (macOS)
brew upgrade --cask tidy-ep
```

The `install.sh` commands work the same way on macOS and Linux.

### Update notifications

tidy-ep can tell you when a new version is released on
[GitHub Releases](https://github.com/ioannisgalbos/tidy-ep/releases):

- Shortly after the app opens it checks GitHub in the background, at most **once a week** by default.
  If a newer release is out, a slim bar appears under the header: *Update available: tidy-ep X.Y.Z is out*,
  with **View update** and **Dismiss**. If you are up to date, nothing is shown, and being offline is
  ignored silently.
- **tidy-ep → Check for Updates…** in the macOS menu bar (or **Help → Check for Updates…** on other
  systems), or **Check now** in **About tidy-ep**, checks right away. The window shows whether you are
  up to date; when an update is out it shows the release notes, an **Update Now** button, an **Open Release Page** button and the
  one-line update command with a **Copy command** button.
- **Update Now** downloads and runs the installer for you, showing its progress in the same window. When it
  finishes, click **Restart tidy-ep** to start the new version. If tidy-ep was installed from the `.dmg`,
  **Update Now** is not shown; instead **Open Release Page** is the main button, with the note
  *Download the latest .dmg from the GitHub Release page and drag tidy-ep.app to Applications.* If an organise run is going, tidy-ep asks you to
  finish or cancel it first (**Update Now** stays disabled until then). If the one-click update fails, the Terminal command below still works.
- **Check for updates automatically: Daily / Weekly / Monthly / Never** sits in both of those windows and
  is saved as soon as you change it. Choose **Never** to turn automatic checks off.
- In Terminal, `tidy-ep --check-updates` prints the installed version and whether a newer release exists.

The check only reads the public list of releases from GitHub (it sends the app name and version, nothing
about you or your music) and never installs anything by itself.

To remove tidy-ep, run `./install.sh --uninstall` from a clone. If you installed with the one-line
command, run `~/.local/share/tidy-ep/src/install.sh --uninstall` instead. The same works on macOS and
Linux. If you installed with Homebrew on a Mac, run `brew uninstall --cask tidy-ep`.

### Without installing

From a clone, `./tidy-ep --gui` or `./tidy-ep --help` works if your Python has `mutagen` and
`mediafile` (`python3 -m pip install --user mutagen mediafile`). `pip install .` also works.

---

## Using the app

Open **tidy-ep.app**, or run `tidy-ep --gui` (or `tidy-ep-gui`; on Linux there is no `.app`). The window follows macOS Light and Dark Mode. It works in four steps:

1. **Folders.** Choose your music folder, then choose what should happen:
   - *Organise in place*: everything is rearranged inside the music folder itself.
   - *Copy into a target folder*: your originals stay exactly as they are. This is the best choice for a first try.
   - *Move into a target folder*.

   You can also list folders to leave alone (for example `_INBOX`), and choose whether to write tags
   and whether to clear out junk files such as `.DS_Store`.

   - **Remove extra non-audio files** keeps only audio, release images (`.jpg`, `.png`, `.webp`, `.gif`,
     `.bmp`, `.tif`) and info `.txt` files. Everything else in a release folder (`.pdf`, `.nfo`, `.cue`,
     `.m3u`, `.sfv`, `.log`, `.url` ...) is moved to the undo stash when organising in place or moving, so
     *Undo last run* brings every file back. When copying, those files are simply not copied.
   - **Artwork and info file names:** *Like the release folder* (the default: `<release> front.jpg`,
     `<release> back.jpg`, `<release> info.txt`) or *Short player names* (`cover.jpg`, `back.jpg`,
     `artwork-02.jpg`, `info.txt`, which Jellyfin and Plex pick up automatically).
2. **Layout.** Pick a preset, or build your own. Each part is a row of chips:
   - **Folders**: the folder levels inside your music folder, e.g. `label`, or `genre / label`.
   - **Release folder name**: e.g. `artist - release [label catno] year`.
   - **Track file name**: e.g. `disc-track - artist - title`.

   Click a chip to select it. Use **◀ ▶** to move it, shift-click two chips and press **Swap** to
   exchange them, press **✕** to remove it, and use **+ Add** for fields, separators or
   `[bracket]` groups. You can also type the format straight into the text field under the chips.
   The **preview** on the right shows example releases before and after, and updates as you edit.
3. **Metadata** (optional). See [Online metadata](#online-metadata-discogs-and-musicbrainz).
4. Press **Preview (Dry Run)**. The log lists every planned change. When it looks right, press
   **Organise now**. The progress bar shows how many releases are done and roughly how long is left.
   **Cancel** stops after the current release. **Undo last run** reverses the last real run.

Your choices are saved and become the defaults for the terminal command too.

**About tidy-ep** (in the macOS menu bar under *tidy-ep*, or the **About** button at the top right)
shows the version, a short description, credits, copyright and the licence, with a link to this repository.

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

## Online metadata (Discogs, MusicBrainz and AcoustID)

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
  - **Release artwork:** the front cover (Discogs images or the MusicBrainz Cover Art Archive) when a
    release has no cover, saved as `<release> front.jpg` (or `cover.jpg` with short names). *Extra images*
    adds the back cover and other scans, but only for a release that has no artwork at all: tidy-ep never
    piles online scans on top of the front and back scans you already have.
  - **Release info file:** `<release> info.txt` (or `info.txt`) in the release folder with artist, title,
    label, catno, year, genre and styles, format, country, tracklist and a link to the source. An info
    file that you wrote yourself is never overwritten.

tidy-ep is polite to these free services. It makes about one MusicBrainz request per second with a
proper User-Agent, follows the Discogs rate limits and `Retry-After`, and keeps a local cache in
`~/.config/tidy-ep/cache`, so the real run after a Dry Run does not look everything up again. If the
network fails, tidy-ep notes it and carries on with the next release.

Tip: a catalogue number in your tags gives much better matches. Without one, tidy-ep cannot tell
pressings apart, which is why it only *fills gaps* by default.

### AcoustID audio fingerprinting (optional fallback)

Some files have nothing useful to search for: no artist or album, or placeholder names such as
`Track 01`, `Unknown Artist` or `Untitled`. For those, tidy-ep can listen to the audio itself.
[AcoustID](https://acoustid.org/) identifies a track by an acoustic fingerprint computed by
Chromaprint's `fpcalc` tool, and answers with MusicBrainz recording and release IDs. tidy-ep then
fetches that MusicBrainz release exactly as a normal MusicBrainz match, so artist, album, label,
catno, year, genre, tracklist and Cover Art Archive artwork are filled in the same way.

- **When it runs:** only as a fallback, when the normal Discogs / MusicBrainz lookup finds no match,
  or when a release's artist or title is missing or generic. Well-tagged releases are never
  fingerprinted, so they stay just as fast.
- **Discogs only:** AcoustID also works when the source is *Discogs only*, because it resolves to a
  MusicBrainz release and tidy-ep fetches that release from MusicBrainz.
- **Placeholder names:** when the fingerprint identifies a release, placeholder artist and release
  names (`Unknown Artist`, `Untitled`) are replaced by the real ones, even if artist and release are
  not in your chosen tag fields. Real existing names are kept.
- **Speed:** for a release folder, up to three tracks (first, middle and last) are fingerprinted, and
  the MusicBrainz release that most of them agree on wins. Matches below 50% confidence are ignored.
  Fingerprints and lookups are cached in `~/.config/tidy-ep/cache/acoustid`, so the real run after a
  Dry Run does not fingerprint or look anything up again. AcoustID is asked at most 3 times a second.

To use it you only need **Chromaprint's `fpcalc`**, which is not bundled with tidy-ep:

    brew install chromaprint                    # macOS
    sudo apt install libchromaprint-tools       # Debian / Ubuntu

tidy-ep finds `fpcalc` on your `PATH`, and also in `/opt/homebrew/bin` and `/usr/local/bin`, so the
macOS app finds a Homebrew install too. The Metadata tab shows whether `fpcalc` was found.

**API key:** tidy-ep ships with its own registered AcoustID application key, so there is nothing to
sign up for. Once `fpcalc` is installed, just tick the AcoustID checkbox in the app or pass
`--acoustid`. If you prefer to use your own key, get a free one at
[acoustid.org/new-application](https://acoustid.org/new-application) and enter it in the *Your own
AcoustID API key (optional)* field of the Metadata tab, run `tidy-ep --set-acoustid-key` (it asks
without echoing), pass `--acoustid-key YOUR_KEY`, or set `ACOUSTID_API_KEY`. A key of your own takes
precedence over the built-in one, in this order: `--acoustid-key`, then `ACOUSTID_API_KEY`, then the
saved key. Like the Discogs token, a saved key is stored only in `config.json` (`0600`) and never
written to logs or the cache; `config.json` only holds a key if you set one, and
`tidy-ep --show-config` shows `(built-in default)` when the built-in key is used. To go back to the
built-in key, clear the field in the app or run `tidy-ep --set-acoustid-key ""`.

In the app, tick *Look releases up online* and then *AcoustID audio fingerprinting*. On the command
line:

    tidy-ep ~/Music --metadata --acoustid --dry-run
    tidy-ep ~/Music --metadata --provider discogs --acoustid --acoustid-key YOUR_KEY --dry-run

If AcoustID is switched on but `fpcalc` is missing, tidy-ep writes one note and carries on with the
normal lookup.

## Terminal

```sh
tidy-ep --gui                                            # open the app
tidy-ep ~/Music --dry-run                                # preview: organise ~/Music in place, by label
tidy-ep ~/Downloads/new --target ~/Music --mode copy --preset genre
tidy-ep ~/Music --hierarchy "<genre>/<label>" --release-format "<artist> - <release> (<year>)"
tidy-ep ~/Music --track-format "<track>. <title>" --lowercase --dry-run
tidy-ep ~/Music --metadata --provider musicbrainz --fetch tags,cover,info --dry-run
tidy-ep ~/Music --keep-only-essential --artwork-naming short --dry-run
tidy-ep --undo                                           # reverse the last real run
tidy-ep --check-updates                                  # is a newer tidy-ep release out?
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
| `--keep-only-essential` (`--remove-extras`) / `--keep-extras` | remove everything that is not audio, a release image or an info `.txt` (undo stash; not copied in copy mode) |
| `--artwork-naming release\|short` | `<release> front.jpg` / `<release> back.jpg` / `<release> info.txt` (default), or `cover.jpg` / `back.jpg` / `artwork-02.jpg` / `info.txt` |
| `--metadata` / `--no-metadata`, `--provider both\|musicbrainz\|discogs` | online lookups |
| `--fetch tags,cover,images,info`, `--tag-fields label,catno,year,genre`, `--overwrite-tags` | what to fetch |
| `--set-discogs-token [TOKEN]` | save your Discogs token |
| `--save` | store the given options as your defaults |
| `--yes`, `-y` | do not ask for confirmation |
| `--undo [LOG]` | reverse the last run, or the given undo log |
| `--install-app [DIR]` | (re)create `tidy-ep.app` |
| `--check-updates` | check GitHub Releases for a newer tidy-ep and print how to update |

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
- The cover is chosen from `cover`, `folder`, `front` and similar images and named `<release> front.jpg`
  (`cover.jpg` with short names). Back covers become `<release> back.jpg`, described scans keep their
  description (`<release> side a.jpg`, `<release> inlay.jpg`) and other images are numbered
  (`<release> 02.jpg`). Other files (booklets, `.pdf`, `.nfo`) are kept and renamed after the release,
  unless you choose *Remove extra non-audio files*.
- Tags written: album, album artist, label, catalogue number, year, genre, plus an invisible `EPTIDY`
  marker. On the next run, a release with the marker is read from its tags only, so your own naming
  formats are never parsed back by mistake.
- Nothing is lost: when two releases would get the same name, the second gets ` (2)`. Existing files are
  never overwritten. Folders left empty by a move are removed, and undo puts them back.

## Undo

Every real run writes `~/.config/tidy-ep/undo/<date>.json`. *Undo last run* (or `tidy-ep --undo`) reverses
moves and renames, deletes copies and downloaded files, and recreates removed folders. Changes to
**tags** cannot be undone, so use the Dry Run, or *Copy into a target folder*, if you are unsure.
Junk files cleared with *clean junk*, and extra files removed with *Remove extra non-audio files*, are
kept in the undo folder and come back with an undo.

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
  "acoustid_enabled": false,
  "fetch_tags": true,
  "tag_fields": ["label", "catno", "year", "genre"],
  "fetch_cover": true,
  "extra_images": false,
  "write_info": true,
  "update_check_frequency": "weekly",
  "last_update_check": 0.0
}
```

## Troubleshooting

- **The app does not open, or looks broken:** your Python lacks Tk, or has the old Tk 8.5.
  On a Mac, run `brew install python python-tk`, then `./install.sh --python /opt/homebrew/bin/python3`.
  On Linux, install Tkinter (for example `sudo apt install python3-tk`).
  Errors from **tidy-ep.app** are logged to `~/Library/Logs/tidy-ep.log`.
- **`tidy-ep: command not found`:** add `export PATH="$HOME/bin:$PATH"` to `~/.zshrc` and open a new Terminal.
- **Discogs says "check your Discogs token":** create a new token and save it again. MusicBrainz still works.

## Tests

```sh
python3 tests/run_all.py          # all tests (on Linux: xvfb-run python3 tests/run_all.py for the window test)
```

You need Python with `mutagen` and `mediafile`, plus `ffmpeg`. The tests build tiny silent audio files
in a temporary folder and never touch your music or settings. See [tests/README.md](tests/README.md).

## Credits / Icon License

The tidy-ep app icon is **[LP Vinyl Symbol Icon](https://commons.wikimedia.org/wiki/File:LP_Vinyl_Symbol_Icon.png)**
by **Franci98my** on Wikimedia Commons, licensed under
[Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
It was resized, given a transparent margin and adapted for macOS (Dock, app bundle and About window).
The same credit appears in the **About tidy-ep** window. The MIT licence below covers tidy-ep's own code;
the icon stays under CC BY 4.0.

## License

MIT. See [LICENSE](LICENSE).
