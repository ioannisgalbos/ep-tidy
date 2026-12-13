#!/bin/sh
# Install ep-tidy and ep-import into ~/bin (or a directory given as an argument).
#
#   ./install.sh                          installs into ~/bin
#   ./install.sh ~/.local/bin             installs into another directory
#   ./install.sh --root DIR               also sets your music folder to DIR (in a new config)
#   ./install.sh ~/.local/bin --root DIR
#
# It copies the script, creates the ep-tidy symlink, and checks that a Python with
# mutagen and mediafile is available. If no config exists yet and no --root is given,
# it asks for your music folder when run in a terminal (press Enter for the default ~/Music).
# An existing config file is never overwritten.
set -eu

SRC_DIR=$(cd "$(dirname "$0")" && pwd)
DEST=""
ROOT=""

while [ $# -gt 0 ]; do
  case "$1" in
    --root) [ $# -ge 2 ] || { echo "--root needs a directory" >&2; exit 1; }; ROOT=$2; shift 2 ;;
    --root=*) ROOT=${1#--root=}; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    -*) echo "unknown option: $1" >&2; exit 1 ;;
    *) DEST=$1; shift ;;
  esac
done
DEST=${DEST:-"$HOME/bin"}

mkdir -p "$DEST"
cp "$SRC_DIR/ep-import" "$DEST/ep-import"
chmod +x "$DEST/ep-import"
ln -sf ep-import "$DEST/ep-tidy"
echo "installed: $DEST/ep-import  and  $DEST/ep-tidy -> ep-import"

case ":$PATH:" in
  *":$DEST:"*) ;;
  *) echo "note: $DEST is not on your PATH. Add this to your shell startup file (~/.zshrc or ~/.bashrc):"
     echo "      export PATH=\"$DEST:\$PATH\"" ;;
esac

if "$DEST/ep-tidy" --help >/dev/null 2>&1; then
  echo "dependency check: ok (mutagen and mediafile found)"
else
  echo "dependency check: mutagen/mediafile not found. Install them, e.g.:"
  echo "    python3 -m pip install --user mutagen mediafile"
  echo "  or use a virtual environment and point the script at it:"
  echo "    python3 -m venv ~/.venvs/ep-tidy && ~/.venvs/ep-tidy/bin/pip install mutagen mediafile"
  echo "    export EP_PYTHON=~/.venvs/ep-tidy/bin/python"
  "$DEST/ep-tidy" --help 2>&1 | sed 's/^/    /' || true
fi

CONF="$HOME/.config/ep-import/config.json"
if [ -f "$CONF" ]; then
  echo "config: $CONF already exists and was left unchanged."
  [ -n "$ROOT" ] && echo "        To change your music folder, edit library_root (and library) there, or use --root / EP_TIDY_ROOT."
else
  if [ -z "$ROOT" ] && [ -t 0 ]; then
    printf 'Where is your music collection? [%s] ' "~/Music"
    read -r ROOT || ROOT=""
  fi
  ROOT=${ROOT:-"~/Music"}
  mkdir -p "$(dirname "$CONF")"
  # write the example config with the chosen folder as library_root, library and inbox parent
  ROOT_JSON=$(printf '%s' "$ROOT" | sed 's/\\/\\\\/g; s/"/\\"/g')
  sed -e "s#\"library_root\": \"~/Music\"#\"library_root\": \"$ROOT_JSON\"#" \
      -e "s#\"library\": \"~/Music\"#\"library\": \"$ROOT_JSON\"#" \
      -e "s#\"inbox\": \"~/Music/_INBOX\"#\"inbox\": \"$ROOT_JSON/_INBOX\"#" \
      "$SRC_DIR/config.example.json" > "$CONF"
  echo "config: wrote $CONF with music folder $ROOT"
fi
