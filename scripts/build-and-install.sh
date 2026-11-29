#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds a .deb from the working tree and installs it over the current one.
#
#   scripts/build-and-install.sh          # build what is checked out now
#   scripts/build-and-install.sh --pull   # fast-forward the branch first
#
# Meant for running your own changes on your own machine. It installs exactly
# what is in the working tree, uncommitted edits included, so the version you
# end up with is the one you are looking at in the editor.
set -euo pipefail

# From the script's own location, not the current directory: install.sh runs
# this from wherever the user happened to be, usually their home, where
# "git rev-parse --show-toplevel" fails with "not a git repository".
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"

pull=0
for arg in "$@"; do
  case "$arg" in
    --pull) pull=1 ;;
    -h|--help) sed -n '3,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 1 ;;
  esac
done

if [ "$pull" = 1 ]; then
  echo "==> pulling $(git rev-parse --abbrev-ref HEAD)"
  git pull --ff-only
fi

# -- tools --------------------------------------------------------------
for tool in msgfmt dpkg-deb; do
  command -v "$tool" >/dev/null || {
    echo "$tool not found. Install it with: sudo apt install gettext dpkg-dev" >&2
    exit 1
  }
done

# build-deb.sh runs "python3 -m build". The system Python rarely has that
# module, so a project venv with it goes first on the PATH; one is created
# with --system-site-packages, which keeps python3-gi and friends visible.
if ! python3 -I -c "import build" 2>/dev/null; then
  if [ ! -x .venv/bin/python ]; then
    echo "==> creating .venv"
    python3 -m venv --system-site-packages .venv
  fi
  if ! .venv/bin/python -I -c "import build" 2>/dev/null; then
    echo "==> installing the 'build' module into .venv"
    .venv/bin/pip install -q build
  fi
  export PATH="$root/.venv/bin:$PATH"
fi

# -- build ----------------------------------------------------------------
version=$(python3 -c 'import re,pathlib; print(re.search(r"__version__ = \"([^\"]+)\"", pathlib.Path("logitune/__init__.py").read_text()).group(1))')
deb_version=$(python3 scripts/deb_version.py "$version")
deb="dist/logi-tune-linux_${deb_version}_all.deb"

rm -f dist/*.deb
scripts/build-deb.sh dist
[ -f "$deb" ] || { echo "expected $deb, but the build did not produce it" >&2; exit 1; }

# -- install --------------------------------------------------------------
# --reinstall because rebuilding without bumping the version is the normal
# case here, and apt would otherwise say "already the newest" and do nothing.
# The ./ prefix is what tells apt this is a file and not a package name.
echo "==> installing $deb (sudo)"
# The lock timeout makes apt wait, with a message, for an apt or
# unattended-upgrades that is already running, instead of failing at once.
sudo apt-get -o DPkg::Lock::Timeout=300 install --reinstall -y "./$deb"

# A pipx copy in ~/.local/bin shadows /usr/bin and would make it look as if
# nothing changed. "logitune doctor" explains it; here we only warn.
if [ -x "$HOME/.local/bin/logitune-daemon" ]; then
  echo
  echo "warning: a pipx copy exists in ~/.local/bin and runs instead of the package."
  echo "         See 'logitune doctor' for how to remove it."
fi

if systemctl --user is-enabled --quiet logitune-daemon 2>/dev/null; then
  echo "==> restarting logitune-daemon"
  systemctl --user restart logitune-daemon
else
  echo "logitune-daemon is not enabled; start it with:"
  echo "  systemctl --user enable --now logitune-daemon"
fi

echo
echo "Installed logi-tune-linux $(dpkg-query -W -f='${Version}' logi-tune-linux)."
echo "Close and reopen the window if it is running."
