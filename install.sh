#!/bin/sh
# Install tidy-ep (app + terminal commands) on macOS.  Also works on Linux (without the .app).
#
# From a clone:        git clone https://github.com/ioannisgalbos/tidy-ep.git && cd tidy-ep && ./install.sh
# Straight from GitHub: curl -fsSL https://raw.githubusercontent.com/ioannisgalbos/tidy-ep/main/install.sh | sh
#
# Options:
#   --bin DIR        where the commands go (default ~/bin; a bare DIR argument works too)
#   --root DIR       your music folder, saved as the default (asked for when run in a terminal)
#   --no-app         do not create ~/Applications/tidy-ep.app
#   --app            create the .app even when not on macOS (for testing)
#   --app-dir DIR    where tidy-ep.app goes (default ~/Applications)
#   --python PATH    the Python 3 to build the environment with (default: the best one found)
#   --dev            install in editable mode (a git pull is picked up without reinstalling)
#   --uninstall      remove the environment, the commands and the app (your settings are kept)
#
# What it does: creates a private Python environment in ~/.local/share/tidy-ep/venv with
# mutagen and mediafile, links tidy-ep, tidy-ep-gui, ep-tidy and ep-import into the bin folder,
# and builds tidy-ep.app (no Xcode needed). Existing config files are never overwritten.
set -eu

REPO_URL=${TIDY_EP_REPO:-"https://github.com/ioannisgalbos/tidy-ep"}
REF=${TIDY_EP_REF:-"main"}
HOME_DIR=${TIDY_EP_HOME:-"$HOME/.local/share/tidy-ep"}
VENV="$HOME_DIR/venv"
BIN=""
ROOT=""
APP="auto"
APP_DIR="$HOME/Applications"
PY=""
FALLBACK=""
DEV=0
UNINSTALL=0

say() { printf '%s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --bin) [ $# -ge 2 ] || die "--bin needs a directory"; BIN=$2; shift 2 ;;
    --bin=*) BIN=${1#--bin=}; shift ;;
    --root) [ $# -ge 2 ] || die "--root needs a directory"; ROOT=$2; shift 2 ;;
    --root=*) ROOT=${1#--root=}; shift ;;
    --no-app) APP="no"; shift ;;
    --app) APP="yes"; shift ;;
    --app-dir) [ $# -ge 2 ] || die "--app-dir needs a directory"; APP_DIR=$2; shift 2 ;;
    --python) [ $# -ge 2 ] || die "--python needs a path"; PY=$2; shift 2 ;;
    --dev) DEV=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,22p' "$0" 2>/dev/null || say "see https://github.com/ioannisgalbos/tidy-ep"; exit 0 ;;
    -*) die "unknown option: $1" ;;
    *) BIN=$1; shift ;;
  esac
done
BIN=${BIN:-"$HOME/bin"}
case "$APP" in auto) if [ "$(uname -s)" = "Darwin" ]; then APP="yes"; else APP="no"; fi ;; esac

if [ "$UNINSTALL" = 1 ]; then
  for c in tidy-ep tidy-ep-gui ep-tidy ep-import; do
    if [ -L "$BIN/$c" ]; then rm -f "$BIN/$c"; say "removed $BIN/$c"; fi
  done
  if [ -d "$APP_DIR/tidy-ep.app" ]; then rm -rf "$APP_DIR/tidy-ep.app"; say "removed $APP_DIR/tidy-ep.app"; fi
  if [ -d "$HOME_DIR" ]; then rm -rf "$HOME_DIR"; say "removed $HOME_DIR"; fi
  say "settings and undo logs are kept in ~/.config/tidy-ep (delete that folder by hand if you like)."
  exit 0
fi

# ---------------------------------------------------------------- source code
SRC_DIR=""
case "$0" in
  */install.sh|install.sh) SRC_DIR=$(cd "$(dirname "$0")" && pwd) ;;
esac
if [ -z "$SRC_DIR" ] || [ ! -f "$SRC_DIR/tidy_ep/__init__.py" ]; then
  SRC_DIR="$HOME_DIR/src"
  say "downloading tidy-ep ($REF) from $REPO_URL ..."
  mkdir -p "$HOME_DIR"
  if command -v git >/dev/null 2>&1 && git --version >/dev/null 2>&1; then
    if [ -d "$SRC_DIR/.git" ]; then
      git -C "$SRC_DIR" fetch -q --depth 1 origin "$REF" && git -C "$SRC_DIR" checkout -q -f FETCH_HEAD
    else
      rm -rf "$SRC_DIR"
      git clone -q --depth 1 --branch "$REF" "$REPO_URL.git" "$SRC_DIR"
    fi
  else
    rm -rf "$SRC_DIR" "$HOME_DIR/src.tar.gz"
    curl -fsSL "$REPO_URL/archive/$REF.tar.gz" -o "$HOME_DIR/src.tar.gz"
    mkdir -p "$SRC_DIR"
    tar -xzf "$HOME_DIR/src.tar.gz" -C "$SRC_DIR" --strip-components 1
    rm -f "$HOME_DIR/src.tar.gz"
  fi
  [ -f "$SRC_DIR/tidy_ep/__init__.py" ] || die "the download does not contain tidy-ep (branch $REF)"
fi

# ---------------------------------------------------------------- python
py_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; }
py_tk() { "$1" -c 'import tkinter; tkinter.Tcl()' >/dev/null 2>&1; }
if [ -z "$PY" ]; then
  # prefer a Python whose tkinter works (Homebrew python + python-tk, or python.org)
  for c in /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/Current/bin/python3 python3; do
    p=$(command -v "$c" 2>/dev/null || true)
    [ -n "$p" ] || continue
    py_ok "$p" || continue
    if py_tk "$p"; then PY=$p; break; fi
    [ -z "$FALLBACK" ] && FALLBACK=$p
  done
  PY=${PY:-$FALLBACK}
fi
[ -n "$PY" ] || die "Python 3.9 or newer is needed. On macOS: install it from https://www.python.org or with 'brew install python python-tk'."
py_ok "$PY" || die "$PY is older than Python 3.9"
say "python: $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"

# ---------------------------------------------------------------- environment
if [ ! -x "$VENV/bin/python" ]; then
  say "creating the tidy-ep environment in $VENV ..."
  mkdir -p "$HOME_DIR"
  "$PY" -m venv "$VENV" || die "could not create a virtual environment with $PY"
fi
"$VENV/bin/python" -m pip install -q --upgrade pip >/dev/null 2>&1 || true
if [ "$DEV" = 1 ]; then
  "$VENV/bin/python" -m pip install -q -e "$SRC_DIR" || die "pip install failed"
else
  "$VENV/bin/python" -m pip install -q --upgrade "$SRC_DIR" || die "pip install failed"
fi
"$VENV/bin/python" -c 'import mutagen, mediafile, tidy_ep' || die "the environment is incomplete"
say "installed: tidy-ep $("$VENV/bin/python" -c 'import tidy_ep; print(tidy_ep.__version__)') with mutagen and mediafile"

# ---------------------------------------------------------------- commands
mkdir -p "$BIN"
for c in tidy-ep tidy-ep-gui ep-tidy ep-import; do
  if [ -x "$VENV/bin/$c" ]; then
    ln -sf "$VENV/bin/$c" "$BIN/$c"
  fi
done
say "commands: $BIN/tidy-ep, tidy-ep-gui, ep-tidy, ep-import"
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) say "note: $BIN is not on your PATH. Add this line to ~/.zshrc (or ~/.bashrc), then open a new terminal:"
     say "      export PATH=\"$BIN:\$PATH\"" ;;
esac

# ---------------------------------------------------------------- app
if py_tk "$VENV/bin/python"; then
  TKV=$("$VENV/bin/python" -c 'import tkinter; print(tkinter.TkVersion)' 2>/dev/null || echo "?")
  case "$TKV" in 8.5*) say "warning: this Python uses the old Tk $TKV; the window may look wrong. Better: brew install python python-tk, then ./install.sh --python /opt/homebrew/bin/python3" ;; esac
else
  say "warning: this Python has no tkinter, so the app window cannot open (the terminal commands work)."
  say "         Fix: brew install python-tk   (or install Python from python.org), then run ./install.sh again."
fi
if [ "$APP" = "yes" ]; then
  APP_PATH=$("$VENV/bin/python" -m tidy_ep.macapp --dest "$APP_DIR" --python "$VENV/bin/python") || die "could not create the app"
  say "app: $APP_PATH  (open it from Finder > Applications, Spotlight or Launchpad)"
fi

# ---------------------------------------------------------------- settings
if [ -z "$ROOT" ] && [ ! -f "$HOME/.config/tidy-ep/config.json" ] && [ -t 0 ]; then
  printf 'Where is your music collection? [~/Music] '
  read -r ROOT || ROOT=""
fi
ROOT=${ROOT:-"~/Music"}
TIDY_EP_ROOT_CHOICE="$ROOT" "$VENV/bin/python" - <<'PYEOF'
import os
from tidy_ep import config as cfg
p = cfg.config_path()
if os.path.exists(p):
    print("settings: %s already exists and was left unchanged." % p)
else:
    s = cfg.Settings(source=os.environ["TIDY_EP_ROOT_CHOICE"])
    print("settings: wrote %s (music folder %s)" % (cfg.save(s), s.source))
PYEOF
CONF="$HOME/.config/ep-import/config.json"
if [ ! -f "$CONF" ] && [ -f "$SRC_DIR/config.example.json" ]; then
  mkdir -p "$(dirname "$CONF")"
  ROOT_JSON=$(printf '%s' "$ROOT" | sed 's/\\/\\\\/g; s/"/\\"/g')
  sed -e "s#\"library_root\": \"~/Music\"#\"library_root\": \"$ROOT_JSON\"#" \
      -e "s#\"library\": \"~/Music\"#\"library\": \"$ROOT_JSON\"#" \
      -e "s#\"inbox\": \"~/Music/_INBOX\"#\"inbox\": \"$ROOT_JSON/_INBOX\"#" \
      "$SRC_DIR/config.example.json" > "$CONF"
  say "classic ep-tidy config: wrote $CONF"
fi

say ""
say "Done. Open the app with:   tidy-ep --gui     (or tidy-ep.app on a Mac)"
say "Terminal help:             tidy-ep --help"
say "Always start with a Dry Run: nothing is changed until you choose 'Organise now'."
