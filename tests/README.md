# Running the tests

All tests build a throw-away music library with tiny silent mp3/flac files (made with ffmpeg) in a
temporary folder, with a temporary config folder. Your real library and settings are never touched.
All artists, labels and titles are fictional.

You need Python 3.9+ with mutagen and mediafile, plus ffmpeg.

    python3 tests/run_all.py                 # everything
    xvfb-run python3 tests/run_all.py        # on Linux without a screen, to include the window test
    EP_PYTHON=/path/to/python python3 tests/run_all.py

`run_all.py` runs two suites:

1. **tidy-ep unit and integration tests** (`python3 -m unittest discover -s tests`):
   - `test_formats.py`: fields, rendering (empty groups and separators collapse), presets, validation
   - `test_metadata.py`: Discogs, MusicBrainz and the Cover Art Archive behind a fake web; rate limiting,
     `Retry-After`, cache reuse, confidence scoring, fill-only vs overwrite, network errors, and the token
     never appearing in the cache or logs
   - `test_engine.py`: organising in place, copy and move into a target, presets and swapped formats,
     idempotency, undo, clashes, junk, cancel and progress, and metadata (tags, cover, extra images,
     `info.txt`, the Dry Run cache reused by the real run)
   - `test_cli.py`: the command line, the settings file (0600), the macOS app bundle and the launchers
   - `test_gui.py`: the GUI controller (chips, presets, live preview, background runs, cancel, undo),
     plus a Tk window smoke test when a display is available
2. **The classic ep-tidy / ep-import suite** (`python3 tests/run_tests.py`): dry run, real run, second run,
   `--clean`, undo, refusal outside the library root, templates, `--arrange`, and the ep-import copy and
   inbox modes.

To look at a fake library by hand:

    python3 tests/gen_tree.py /tmp/fake          # creates /tmp/fake/EPs and /tmp/fake/home
    TIDY_EP_CONFIG_DIR=/tmp/fake/conf ./tidy-ep /tmp/fake/EPs --dry-run
    HOME=/tmp/fake/home ./ep-tidy --dry-run      # the classic command (run inside /tmp/fake/EPs)
