"""PyInstaller entry point for the standalone tidy-ep.app (built by scripts/build_dmg.py).

A plain script with an absolute import, so the frozen app starts the GUI without any
relative-import problems.
"""
import multiprocessing
import sys

from tidy_ep.net import use_ca_bundle_env

if __name__ == "__main__":
    multiprocessing.freeze_support()
    # The bundled Python's OpenSSL may point at a CA file that only existed on the build machine.
    use_ca_bundle_env()
    from tidy_ep.gui import main
    sys.exit(main())
