#!/bin/sh
# Installs nautilus-transmute for the current user.
#
#   ./install.sh              copy it into ~/.local/share/nautilus-python/extensions
#   ./install.sh --link       symlink it instead, to work on the code
#   ./install.sh --uninstall  remove it
#
# Nautilus only loads extensions when it starts: restart it afterwards (nautilus -q).
set -eu

cd "$(dirname "$0")"
dest="${XDG_DATA_HOME:-$HOME/.local/share}/nautilus-python/extensions"

remove() {
    rm -rf "$dest/nautilus-transmute.py" "$dest/nautilus_transmute" \
        "$dest"/__pycache__/nautilus-transmute.*.pyc
}

case "${1:-}" in
    "")
        remove
        mkdir -p "$dest/nautilus_transmute"
        cp nautilus-transmute.py "$dest/"
        cp nautilus_transmute/*.py "$dest/nautilus_transmute/"
        ;;
    --link)
        remove
        mkdir -p "$dest"
        ln -s "$PWD/nautilus-transmute.py" "$PWD/nautilus_transmute" "$dest/"
        ;;
    --uninstall)
        remove
        rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/nautilus-transmute"  # error log, LibreOffice profile
        echo "Removed from $dest"
        echo "Restart Nautilus to finish: nautilus -q"
        exit 0
        ;;
    *)
        echo "usage: $0 [--link | --uninstall]" >&2
        exit 2
        ;;
esac

echo "Installed in $dest"
echo
PYTHONPATH="$dest" python3 -m nautilus_transmute check || true
echo
echo "Restart Nautilus to load it: nautilus -q"
