"""PyInstaller entry point for the standalone tidy-ep.app (built by scripts/build_dmg.py).

A plain script with an absolute import, so the frozen app starts the GUI without any
relative-import problems.
"""
import multiprocessing
import sys

from tidy_ep.gui import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
