#!/bin/sh
# Install ep-tidy and ep-import into ~/bin (or a directory given as the first argument).
#
#   ./install.sh            installs into ~/bin
#   ./install.sh ~/.local/bin
#
# It copies the script, creates the ep-tidy symlink, and checks that a Python with
# mutagen and mediafile is available.
set -eu

SRC_DIR=$(cd "$(dirname "$0")" && pwd)
DEST=${1:-"$HOME/bin"}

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
if [ ! -f "$CONF" ]; then
  echo "no config yet: defaults are used (library root ~/Music/EPs). To customise:"
  echo "    mkdir -p ~/.config/ep-import && cp $SRC_DIR/config.example.json $CONF"
fi
