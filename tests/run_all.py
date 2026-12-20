#!/usr/bin/env python3
"""Run every test: the new tidy-ep unit/integration tests and the classic ep-tidy suite.

    python3 tests/run_all.py                    (on Linux, wrap in xvfb-run to include the window test)
    EP_PYTHON=/path/to/python python3 tests/run_all.py

Needs Python 3.9+ with mutagen and mediafile, and ffmpeg. Nothing outside a temporary folder is touched.
"""
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.environ.get("EP_PYTHON") or sys.executable


def main():
    env = dict(os.environ, EP_PYTHON=PY, TIDY_EP_CONFIG_DIR=tempfile.mkdtemp(prefix="tidy-ep-conf-"))
    print("== tidy-ep unit and integration tests")
    a = subprocess.run([PY, "-m", "unittest", "discover", "-s", HERE, "-p", "test_*.py", "-v"], env=env).returncode
    print("\n== classic ep-tidy / ep-import suite")
    b = subprocess.run([PY, os.path.join(HERE, "run_tests.py")], env=env).returncode
    print("\nunit tests: %s, classic suite: %s" % ("OK" if a == 0 else "FAILED", "OK" if b == 0 else "FAILED"))
    return 0 if a == 0 and b == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
