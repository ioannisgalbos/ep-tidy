#!/usr/bin/env python3
"""Build a standalone macOS tidy-ep.app (PyInstaller) and package it as a drag-to-Applications .dmg.

    python scripts/build_dmg.py                                  # tidy-ep-<version>-macos-<arch>.dmg in dist/
    python scripts/build_dmg.py --version 2.1.0 --arch arm64 --out-dir dist

Runs on macOS (a local Mac or a GitHub Actions macOS runner) and needs PyInstaller
(pip install pyinstaller). The .app bundles Python, Tk and tidy-ep's dependencies, so people who
install from the .dmg do not need Python. The result is ad-hoc signed (not signed with an Apple
Developer ID certificate and not notarized).

Output next to each other in --out-dir:
    tidy-ep-<version>-macos-<arch>.dmg
    tidy-ep-<version>-macos-<arch>.dmg.sha256
and the app bundle dist/tidy-ep.app (PyInstaller's --distpath is --out-dir).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tidy_ep import __version__, COPYRIGHT  # noqa: E402
from tidy_ep import macapp  # noqa: E402

APP_NAME = "tidy-ep"
ENTRY = ROOT / "scripts" / "gui_entry.py"
ASSETS = ROOT / "tidy_ep" / "assets"
# Runtime dependencies from pyproject.toml (mutagen, mediafile); collect everything they ship.
RUNTIME_PACKAGES = ("mutagen", "mediafile")


def normalize_version(version: str) -> str:
    """'v2.0.0' / ' 2.0.0 ' -> '2.0.0'."""
    v = str(version or "").strip()
    if v[:1] in ("v", "V"):
        v = v[1:]
    if not v:
        raise ValueError("empty version")
    return v


def normalize_arch(arch: str) -> str:
    """platform.machine() -> 'arm64' or 'x86_64' (accepts aarch64 / amd64 / x64 spellings)."""
    a = str(arch or "").strip().lower()
    return {"aarch64": "arm64", "arm64": "arm64", "amd64": "x86_64", "x64": "x86_64",
            "x86_64": "x86_64"}.get(a, a or "unknown")


def dmg_name(version: str, arch: str) -> str:
    """tidy-ep-2.0.0-macos-arm64.dmg"""
    return "%s-%s-macos-%s.dmg" % (APP_NAME, normalize_version(version), normalize_arch(arch))


def build_icns(dest: Path) -> Path:
    """Write tidy-ep.icns (sips + iconutil on macOS, pure-Python fallback elsewhere)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    png = dest.with_suffix(".png")
    png.write_bytes(macapp.icon_png(512))
    try:
        if not macapp._make_icns(str(png), str(dest)) or not dest.is_file():
            dest.write_bytes(macapp.icns_bytes())
    finally:
        try:
            png.unlink()
        except OSError:
            pass
    return dest


def write_credits(dest: Path) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(macapp.credits_html(), encoding="utf-8")
    return dest


def have_certifi() -> bool:
    """True when certifi (CA certificates for HTTPS) is installed in the build Python."""
    try:
        return importlib.util.find_spec("certifi") is not None
    except (ImportError, ValueError):
        return False


def pyinstaller_command(icns: Path, work_dir: Path, out_dir: Path, python: str = "",
                        include_certifi=None) -> list:
    """The PyInstaller command line for a windowed, one-folder tidy-ep.app.

    When certifi is installed (the release workflow installs it), its CA bundle (certifi/cacert.pem)
    is bundled too, so HTTPS works on Macs where the bundled OpenSSL's own CA path does not exist.
    include_certifi=None decides from the current Python; True/False forces it (tests).
    """
    sep = os.pathsep   # ':' on macOS
    cmd = [python or sys.executable, "-m", "PyInstaller",
           "--windowed", "--onedir", "--noconfirm", "--clean",
           "--name", APP_NAME,
           "--icon", str(icns),
           "--add-data", "%s%s%s" % (ASSETS, sep, "tidy_ep/assets"),
           "--osx-bundle-identifier", macapp.BUNDLE_ID,
           "--distpath", str(out_dir),
           "--workpath", str(Path(work_dir) / "build"),
           "--specpath", str(Path(work_dir) / "spec")]
    for pkg in RUNTIME_PACKAGES:
        cmd += ["--collect-submodules", pkg]
    if have_certifi() if include_certifi is None else include_certifi:
        cmd += ["--collect-data", "certifi", "--hidden-import", "certifi"]
    cmd += ["--hidden-import", "tidy_ep.gui", "--hidden-import", "tkinter", str(ENTRY)]
    return cmd


def patch_info_plist(plist_path: Path, version: str, name: str = APP_NAME) -> dict:
    """Make the frozen bundle's Info.plist match the tidy-ep.app that install.sh builds."""
    plist_path = Path(plist_path)
    with open(plist_path, "rb") as fh:
        info = plistlib.load(fh)
    v = normalize_version(version)
    info.update({
        "CFBundleName": name,
        "CFBundleDisplayName": name,
        "CFBundleIdentifier": macapp.BUNDLE_ID,
        "CFBundleShortVersionString": v,
        "CFBundleVersion": v,
        "CFBundleIconFile": name,
        "LSMinimumSystemVersion": "10.13",
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.music",
        "NSHumanReadableCopyright": COPYRIGHT,
    })
    with open(plist_path, "wb") as fh:
        plistlib.dump(info, fh)
    return info


def codesign_app(app_path: Path) -> Path:
    """Ad-hoc sign tidy-ep.app again and check the seal.

    PyInstaller ad-hoc signs the bundle it builds, but patching Info.plist and adding
    Credits.html afterwards breaks that seal. On Apple Silicon macOS then treats the
    downloaded app as damaged ("tidy-ep is damaged and can't be opened", only Cancel /
    Move to Bin, no Open Anyway). Re-signing after the last change to the bundle restores
    a valid seal, so Gatekeeper shows the normal "unidentified developer" message that can
    be allowed in System Settings -> Privacy & Security -> Open Anyway.
    """
    app_path = Path(app_path)
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app_path)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app_path)], check=True)
    return app_path


def stage_dmg_folder(app: Path, staging: Path) -> Path:
    """Copy tidy-ep.app into *staging* next to an 'Applications -> /Applications' symlink."""
    staging = Path(staging)
    staging.mkdir(parents=True, exist_ok=True)
    target = staging / (APP_NAME + ".app")
    if target.exists():
        shutil.rmtree(target)
    # ditto keeps symlinks, permissions and resource forks inside the bundle
    if shutil.which("ditto"):
        subprocess.run(["ditto", str(app), str(target)], check=True)
    else:
        shutil.copytree(app, target, symlinks=True)
    link = staging / "Applications"
    if link.is_symlink() or link.exists():
        link.unlink()
    os.symlink("/Applications", link)
    return staging


def write_sha256(path: Path) -> Path:
    """Write <file>.sha256 in the usual 'shasum -a 256' format."""
    path = Path(path)
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    out = path.with_name(path.name + ".sha256")
    out.write_text("%s  %s\n" % (h.hexdigest(), path.name), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="build a standalone tidy-ep.app and package it as a .dmg (macOS)")
    ap.add_argument("--version", default=__version__, help="version for Info.plist and the file name (default %(default)s)")
    ap.add_argument("--arch", default=platform.machine(), help="architecture label in the file name (default: this Mac)")
    ap.add_argument("--out-dir", default="dist", help="where the .app and .dmg go (default: dist)")
    a = ap.parse_args(argv)

    if sys.platform != "darwin":
        print("build_dmg.py needs macOS (PyInstaller .app bundles and hdiutil).", file=sys.stderr)
        return 2
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed: python -m pip install pyinstaller", file=sys.stderr)
        return 2

    version = normalize_version(a.version)
    out_dir = Path(a.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="tidy-ep-dmg-"))
    try:
        icns = build_icns(work / (APP_NAME + ".icns"))
        credits = write_credits(work / "Credits.html")

        app = out_dir / (APP_NAME + ".app")
        if app.exists():
            shutil.rmtree(app)
        subprocess.run(pyinstaller_command(icns, work, out_dir), check=True, cwd=str(ROOT))
        if not app.is_dir():
            print("PyInstaller did not produce %s" % app, file=sys.stderr)
            return 1

        contents = app / "Contents"
        res = contents / "Resources"
        res.mkdir(parents=True, exist_ok=True)
        patch_info_plist(contents / "Info.plist", version)
        shutil.copyfile(credits, res / "Credits.html")
        if not (res / (APP_NAME + ".icns")).is_file():
            shutil.copyfile(icns, res / (APP_NAME + ".icns"))

        # The bundle was modified after PyInstaller signed it: seal it again before packaging.
        codesign_app(app)

        staging = work / "staging"
        stage_dmg_folder(app, staging)
        dmg = out_dir / dmg_name(version, a.arch)
        if dmg.exists():
            dmg.unlink()
        subprocess.run(["hdiutil", "create", "-volname", APP_NAME, "-srcfolder", str(staging),
                        "-ov", "-format", "UDZO", str(dmg)], check=True)
        sha = write_sha256(dmg)
        print("Built %s" % dmg)
        print("Built %s" % sha)
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
