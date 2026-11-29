#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Installs or updates logi-tune-linux in one go:
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/db0x/logi-tune-linux/main/install.sh)
#
# It clones the repository to ~/.local/share/logi-tune-linux (or updates it),
# builds a .deb from it and installs that with apt, so the udev rule, the
# service unit, the menu entry and the GNOME Shell extension all land where
# the package puts them. Then it starts the service and, on GNOME, enables the
# extension. Re-running it updates.
#
#   install.sh --uninstall     remove the package, and optionally the clone
#                              and the configuration
#
# Overrides, mainly for testing a branch:
#   LOGITUNE_REPO   repository to clone      (default: the db0x fork)
#   LOGITUNE_REF    branch to install         (default: main)
#   LOGITUNE_DEST   where the clone lives     (default: ~/.local/share/logi-tune-linux)
set -euo pipefail

REPO="${LOGITUNE_REPO:-https://github.com/db0x/logi-tune-linux.git}"
REF="${LOGITUNE_REF:-main}"
DEST="${LOGITUNE_DEST:-$HOME/.local/share/logi-tune-linux}"
UUID="logi-tune-linux@renangraciano.github.io"
# apt waits for another apt or for unattended-upgrades -- common on a freshly
# booted machine or VM -- for this long, with a visible message, and then
# fails instead of hanging without a word.
APT_LOCK=(-o DPkg::Lock::Timeout=300)
PACKAGE="logi-tune-linux"

# ── colours ──────────────────────────────────────────────────────────────────
if [ -t 1 ]; then
  RED='\033[0;31m'; YELLOW='\033[1;33m'; GREEN='\033[0;32m'
  CYAN='\033[0;36m'; BOLD='\033[1m'; RESET='\033[0m'
else
  RED=''; YELLOW=''; GREEN=''; CYAN=''; BOLD=''; RESET=''
fi

info()  { echo -e "  ${CYAN}→${RESET} $*"; }
ok()    { echo -e "  ${GREEN}✓${RESET} $*"; }
warn()  { echo -e "  ${YELLOW}⚠${RESET} $*"; }
die()   { echo -e "  ${RED}✗${RESET} $*" >&2; exit 1; }
header(){ echo -e "\n${BOLD}$*${RESET}"; }

# Run through `bash <(curl …)`, stdin is still the terminal; reading from
# /dev/tty keeps the questions working even when it is not.
ask() {
  local answer=""
  read -rp "  $1 [y/N] " answer </dev/tty || true
  [[ "$answer" =~ ^[yYjJ]$ ]]
}

# ── requirements ─────────────────────────────────────────────────────────────
check_system() {
  command -v apt-get &>/dev/null || die "This installer needs apt (Ubuntu, Debian and derivatives).
         On other distributions, follow \"From source\" in the README:
         https://github.com/db0x/logi-tune-linux#from-source"
  [ "$(id -u)" -ne 0 ] || die "Run it as your normal user, not with sudo. It asks for sudo itself."
  ok "apt-based system"
}

# Only what building the package needs. What the program needs at run time
# comes along when apt installs the .deb, from its Depends line.
check_build_deps() {
  local missing=()
  command -v git              &>/dev/null || missing+=(git)
  command -v msgfmt           &>/dev/null || missing+=(gettext)
  command -v glib-compile-schemas &>/dev/null || missing+=(libglib2.0-bin)
  # python3 -m venv needs ensurepip, which Debian splits into python3-venv.
  python3 -c 'import ensurepip' &>/dev/null || missing+=(python3-venv)

  if [ ${#missing[@]} -eq 0 ]; then
    ok "build tools (git, gettext, glib-compile-schemas, python3-venv)"
    return
  fi
  warn "missing to build the package: ${missing[*]}"
  if ask "Install them now with apt?"; then
    sudo apt-get "${APT_LOCK[@]}" update -qq
    sudo apt-get "${APT_LOCK[@]}" install -y "${missing[@]}"
    ok "build tools installed"
  else
    die "These are needed to build the package: sudo apt install ${missing[*]}"
  fi
}

# A pipx copy in ~/.local/bin wins over /usr/bin, and its unit in
# ~/.config/systemd/user wins over the packaged one, so the package would look
# as if it changed nothing.
check_pipx_copy() {
  if [ ! -x "$HOME/.local/bin/logitune-daemon" ]; then
    return
  fi
  warn "a pipx install exists in ~/.local/bin and would run instead of the package"
  if ask "Remove the pipx install first?"; then
    systemctl --user disable --now logitune-daemon 2>/dev/null || true
    rm -f "$HOME/.config/systemd/user/logitune-daemon.service"
    systemctl --user daemon-reload 2>/dev/null || true
    pipx uninstall "$PACKAGE" || warn "pipx uninstall failed; remove it by hand"
    ok "pipx install removed"
  else
    warn "keeping it; 'logitune doctor' will keep reporting two copies"
  fi
}

# ── clone or update ──────────────────────────────────────────────────────────
fetch_source() {
  if [ -d "$DEST/.git" ]; then
    info "Updating $DEST ($REF) …"
    git -C "$DEST" fetch --quiet origin "$REF"
    git -C "$DEST" checkout --quiet "$REF"
    git -C "$DEST" merge --ff-only --quiet "origin/$REF" \
      || die "$DEST has local changes that block the update. Commit or discard them and re-run."
    ok "source updated to $(git -C "$DEST" rev-parse --short HEAD)"
  else
    info "Cloning $REPO ($REF) → $DEST …"
    mkdir -p "$(dirname "$DEST")"
    git clone --quiet --branch "$REF" "$REPO" "$DEST"
    ok "source cloned at $(git -C "$DEST" rev-parse --short HEAD)"
  fi
}

# ── build and install ────────────────────────────────────────────────────────
install_package() {
  local before="" after="" log="${XDG_CACHE_HOME:-$HOME/.cache}/logi-tune-linux-install.log"
  mkdir -p "$(dirname "$log")"
  before=$(dpkg-query -W -f='${Version}' "$PACKAGE" 2>/dev/null || true)
  # Ask for the password now, while nothing else is printing: a prompt in
  # the middle of the build output is easy to miss, and then the step looks
  # as if it hangs.
  info "sudo may ask for your password, for apt at the end of this step"
  sudo -v || die "sudo is needed to install the package"

  # The repository's own script: builds the .deb, installs it with apt and
  # restarts the service if it is enabled. Its output is shown indented and
  # kept in a log. Hiding it made a slow download or an apt lock look like a
  # hang, with nothing on screen to say which.
  info "building the package and installing it with apt (log: $log) …"
  if ! (cd "$DEST" && scripts/build-and-install.sh) 2>&1 | tee "$log" | sed -u 's/^/      /'; then
    die "the build or the installation failed; the full log is in $log"
  fi
  after=$(dpkg-query -W -f='${Version}' "$PACKAGE")
  if [ -z "$before" ]; then
    ok "installed $PACKAGE $after"
    FIRST_INSTALL=1
  elif [ "$before" = "$after" ]; then
    ok "reinstalled $PACKAGE $after"
  else
    ok "updated $PACKAGE $before → $after"
  fi
}

enable_service() {
  if systemctl --user is-enabled --quiet logitune-daemon 2>/dev/null; then
    ok "service already enabled"
    return
  fi
  systemctl --user daemon-reload
  systemctl --user enable --now logitune-daemon
  ok "service enabled"
}

is_gnome() {
  [[ ":${XDG_CURRENT_DESKTOP:-}:" == *":GNOME:"* ]]
}

# Enabling only adds the UUID to org.gnome.shell enabled-extensions, which works
# before the shell has seen the extension; the next login loads it.
enable_extension() {
  if ! is_gnome; then
    info "not a GNOME session; skipping the shell extension"
    return
  fi
  if gnome-extensions info "$UUID" 2>/dev/null | grep -qE ':[[:space:]]*ACTIVE$'; then
    ok "GNOME Shell extension enabled"
    EXTENSION_UPDATED=1
    return
  fi
  if ! gnome-extensions enable "$UUID" 2>/dev/null; then
    local current
    current=$(gsettings get org.gnome.shell enabled-extensions)
    if [[ "$current" != *"'$UUID'"* ]]; then
      if [[ "$current" == "@as []" || "$current" == "[]" ]]; then
        gsettings set org.gnome.shell enabled-extensions "['$UUID']"
      else
        gsettings set org.gnome.shell enabled-extensions "${current%]}, '$UUID']"
      fi
    fi
  fi
  ok "GNOME Shell extension enabled (loads at the next login)"
  NEEDS_LOGIN=1
}

# ── uninstall ────────────────────────────────────────────────────────────────
uninstall() {
  header "Removing logi-tune-linux …"

  systemctl --user disable --now logitune-daemon 2>/dev/null && ok "service stopped" || true
  gnome-extensions disable "$UUID" 2>/dev/null && ok "extension disabled" || true

  if dpkg-query -W "$PACKAGE" &>/dev/null; then
    sudo apt-get "${APT_LOCK[@]}" remove -y "$PACKAGE"
    ok "package removed"
  else
    info "package not installed, skipping"
  fi

  if [ -d "$DEST" ] && ask "Remove the source at $DEST?"; then
    rm -rf "$DEST"
    ok "source removed"
  fi
  if [ -d "$HOME/.config/logitune" ] && ask "Remove your settings at ~/.config/logitune?"; then
    rm -rf "$HOME/.config/logitune"
    ok "settings removed"
  fi

  echo -e "\n${GREEN}${BOLD}Done.${RESET} Some settings live in the mouse itself and outlast"
  echo "  this (a diverted button or thumb wheel). See \"Uninstalling\" in the README."
  echo
}

# ── main ─────────────────────────────────────────────────────────────────────
echo -e "\n${BOLD}logi-tune-linux installer${RESET}"
echo    "  https://github.com/db0x/logi-tune-linux"

case "${1:-}" in
  --uninstall|-u) uninstall; exit 0 ;;
  "") ;;
  *) die "unknown option: $1 (use --uninstall to remove)" ;;
esac

FIRST_INSTALL=0
NEEDS_LOGIN=0
EXTENSION_UPDATED=0

header "Checking requirements …"
check_system
check_build_deps
check_pipx_copy

header "Getting the source …"
fetch_source

header "Building and installing the package …"
install_package

header "Setting up …"
enable_service
enable_extension

echo -e "\n${GREEN}${BOLD}Done.${RESET}"
if [ "$FIRST_INSTALL" = 1 ]; then
  echo "  First install — two things only you can do:"
  echo "    1. Unplug the receiver (or switch the mouse off) and back on, so the"
  echo "       udev rule applies."
  echo "    2. Log out and back in, for /dev/uinput access and the GNOME extension."
elif [ "$NEEDS_LOGIN" = 1 ] || [ "$EXTENSION_UPDATED" = 1 ]; then
  echo "  Log out and back in once, so GNOME Shell loads the current extension."
fi
echo "  Then check everything with:  logitune doctor"
echo "  Open the window from the application menu, or run:  logitune-gui"
echo
