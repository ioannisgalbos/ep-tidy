# Running the tests

The tests build a throw-away music library with tiny silent mp3/flac files (made with
ffmpeg) in a temporary folder and a temporary HOME, so your real library and config are
never touched. All artists, labels and titles in the fake library are fictional, and its genre
folders are mixed (JAZZ, CLASSICAL, ROCK).

Requirements: Python 3 with mutagen and mediafile, plus ffmpeg.

    python3 tests/run_tests.py

If your default python3 does not have mutagen/mediafile, point the tests at one that does:

    EP_PYTHON=/path/to/python python3 tests/run_tests.py

The suite runs a dry run, a real run, a second run (must change nothing), --clean, undo,
refusal outside the library root, and the ep-import copy and inbox modes. It prints one
PASS/FAIL line per check and exits non-zero if anything failed.

To look at a fake library by hand:

    python3 tests/gen_tree.py /tmp/fake          # creates /tmp/fake/EPs and /tmp/fake/home
    cd /tmp/fake/EPs
    HOME=/tmp/fake/home /path/to/repo/ep-tidy --dry-run
