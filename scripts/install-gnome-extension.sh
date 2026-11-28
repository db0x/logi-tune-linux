#!/usr/bin/env bash
# Installs the GNOME Shell extension that gives per-application profiles on
# Wayland, for the current user.
#
#   scripts/install-gnome-extension.sh              install and enable
#   scripts/install-gnome-extension.sh --uninstall  disable and remove
#
# The .deb ships the extension system-wide already; this is for pipx and
# source installs. Under Wayland the shell only discovers a new extension at
# login, so the first time you have to log out and back in once.
set -euo pipefail

UUID="logi-tune-linux@renangraciano.github.io"
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
dest="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$UUID"

if [ "${1:-}" = "--uninstall" ]; then
  gnome-extensions disable "$UUID" 2>/dev/null || true
  rm -rf "$dest"
  echo "Removed $dest"
  exit 0
fi

rm -rf "$dest"
mkdir -p "$dest"
cp -r "$root/packaging/gnome-shell/$UUID/." "$dest/"

# The shell reads the settings from a compiled schema next to the extension,
# and translations from locale/ inside it.
glib-compile-schemas --strict "$dest/schemas"
if command -v msgfmt >/dev/null; then
  for po in "$root"/po/*.po; do
    lang=$(basename "$po" .po)
    mkdir -p "$dest/locale/$lang/LC_MESSAGES"
    msgfmt -o "$dest/locale/$lang/LC_MESSAGES/logi-tune-linux.mo" "$po"
  done
fi
echo "Installed $dest"

if ! command -v gnome-extensions >/dev/null; then
  echo "gnome-extensions not found; enable \"Logi Tune Linux\" in the Extensions app." >&2
  exit 0
fi

# Enabling works even before the shell has seen the extension: it only adds
# the UUID to org.gnome.shell enabled-extensions, which the next login reads.
gnome-extensions enable "$UUID" 2>/dev/null || \
  gsettings set org.gnome.shell enabled-extensions \
    "$(python3 -c "import ast,sys; l=ast.literal_eval(sys.argv[1].replace('@as ','')); print(l if sys.argv[2] in l else l+[sys.argv[2]])" \
       "$(gsettings get org.gnome.shell enabled-extensions)" "$UUID")"

# The label is translated ("Status:", "Zustand:"), the value is not. Anchored
# so INACTIVE does not count.
if gnome-extensions info "$UUID" 2>/dev/null | grep -qE ':[[:space:]]*ACTIVE$'; then
  echo "Enabled and running."
else
  echo "Enabled. Log out and back in once so GNOME Shell picks it up,"
  echo "then check with: logitune doctor"
fi
