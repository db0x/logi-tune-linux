<h1 align="center">logi-tune-linux</h1>

<p align="center">
  <strong>Your MX Master 4, fully configurable on Linux.</strong><br>
  An open alternative to Logi Options+ — including the haptic motor and the
  Actions Ring button that no other Linux tool reaches.
</p>

<p align="center">
  <a href="https://github.com/renangraciano/logi-tune-linux/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/renangraciano/logi-tune-linux/tests.yml?branch=main&label=tests&logo=github"></a>
  <a href="https://github.com/renangraciano/logi-tune-linux/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/renangraciano/logi-tune-linux?label=release&color=blue"></a>
  <a href="https://github.com/renangraciano/logi-tune-linux/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/renangraciano/logi-tune-linux/total?label=downloads&color=success"></a>
  <a href="https://github.com/renangraciano/logi-tune-linux/discussions"><img alt="Discussions" src="https://img.shields.io/github/discussions/renangraciano/logi-tune-linux?label=discussions&color=blueviolet"></a>
  <a href="https://github.com/renangraciano/logi-tune-linux/issues"><img alt="Issues" src="https://img.shields.io/github/issues/renangraciano/logi-tune-linux?label=issues"></a>
</p>

<p align="center">
  <a href="SECURITY.md"><img alt="Security policy" src="https://img.shields.io/badge/security-policy-informational"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/renangraciano/logi-tune-linux?label=license&color=blue"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-blue?logo=python&logoColor=white">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Linux-lightgrey?logo=linux&logoColor=white">
  <a href="CONTRIBUTING.md"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-brightgreen"></a>
  <img alt="Views" src="https://visitor-badge.laobi.icu/badge?page_id=renangraciano.logi-tune-linux&title=views&color=0e75b6">
</p>

<p align="center">
  <a href="README.pt-BR.md">🇧🇷 Leia em português</a>
</p>

<p align="center">
  <img src="docs/screenshot.png" alt="logi-tune-linux configuring an MX Master 4" width="420">
</p>

---

Logitech ships Options+ for Windows and macOS. On Linux you get nothing — no
DPI control, no SmartShift, no button remapping, and none of the MX Master 4's
new hardware.

This project talks **HID++ 2.0 straight to `/dev/hidraw`**. No Solaar, no
logiops, no root.

## What works

Every item below was verified against real hardware: an MX Master 4
(WPID `B042`, firmware `RBM 27.03.B0019`) on a Bolt receiver, Ubuntu 24.04.4,
GNOME 46, X11. Per-application profiles were also verified on GNOME 46 under
Wayland (Ubuntu 24.04.5), through the bundled shell extension.

| | Capability | HID++ |
| --- | --- | --- |
| ✅ | Battery level and charging state | `0x1004` |
| ✅ | Pointer sensitivity (200–8000 DPI) | `0x2201` |
| ✅ | SmartShift threshold and wheel mode | `0x2111` |
| ✅ | High-resolution scrolling, wheel inversion | `0x2121` |
| ✅ | Thumb wheel direction | `0x2150` |
| ✅ | Button remapping and diversion | `0x1B04` |
| ✅ | Easy-Switch between three hosts | `0x1814` `0x1815` |
| ✅ | **Haptic feedback — 15 waveforms** | `0x19B0` |
| ✅ | **Thumb wheel bound to any action, or the app switcher** | `0x2150` |
| ✅ | Per-application profiles, pointer and scrolling included (X11, and Wayland on GNOME) | — |
| ✅ | **53 actions to bind buttons to** | — |
| ✅ | Gestures on a held button (opt-in) | `0x1B04` |
| ✅ | Silence the haptic motor on low battery | `0x1004` |
| ✅ | System pointer settings (GNOME) | — |
| 🚧 | Actions Ring radial menu | `0x01A0` |

## Three things you will not find elsewhere

**The haptic motor works.** Feature `0x19B0` was undocumented. Probing the
hardware established that function `0x04` plays a waveform, that indices 0–14
are accepted, and that 15 and above are rejected with `INVALID_ARGUMENT`. Your
mouse can now buzz on command:

```bash
logitune haptic --all
```

**The Actions Ring button is reachable.** The MX Master 4 added a button that
exists on no earlier model — control `0x01A0`, task `0x0109`. It is both
remappable and divertable, so you can bind it to anything today:

```bash
logitune watch 0x01A0     # see the event arrive as you press it
```

Between the button and the motor, both hardware halves of the Actions Ring are
solved. What is left is drawing the radial menu — see the [roadmap](#roadmap).

**One button can carry seven functions.** Every divertable button reports raw
movement while held, so tap, double tap, hold and drag in four directions are
all distinguishable — against one function per button in the official app,
which is a limit of their software and not of the hardware. The thresholds were
measured rather than guessed; see [Gestures](#gestures-optional).

## Install

### Quick install (Ubuntu, Debian and derivatives)

One command installs everything, and running it again updates:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/db0x/logi-tune-linux/main/install.sh)
```

> **No curl?** Ubuntu 24.04 and later no longer ship it: `sudo apt install curl`.

The script checks for the tools it needs to build the package (git, gettext,
`glib-compile-schemas`, python3-venv) and offers to install the missing ones.
It clones the repository to `~/.local/share/logi-tune-linux`, builds a `.deb`
from it and installs that with apt, which brings the program's own
dependencies, the udev rule, the service unit, the menu entry and the GNOME
Shell extension. Then it starts the service and, on GNOME, enables the
extension. It offers to remove an earlier pipx install, which would otherwise
keep running instead of the package. The build output goes to
`~/.cache/logi-tune-linux-install.log`.

After the first install, two things are left that no script can do for you:
unplug the receiver and plug it back in, so the udev rule applies, and log
out and back in, for `/dev/uinput` access and the GNOME extension. Then:

```bash
logitune doctor
```

**Other users on the same computer.** The package is installed system-wide:
the commands, the udev rule, the service unit, the menu entry and the GNOME
extension are there for every account, and the udev rule gives the mouse to
whoever is logged in at the computer. What the script sets up only for the
account that ran it is the service, the extension being switched on, and the
source in `~/.local/share`. Another user does not run the script again; they
only switch on their own service and, on GNOME, the extension, then log out
and back in once:

```bash
systemctl --user enable --now logitune-daemon
gnome-extensions enable logi-tune-linux@renangraciano.github.io
```

Each account keeps its own profiles in `~/.config/logitune`. Updates go
through the account that installed it, by running the script again.

To remove it, with a question before deleting the source or your settings:

```bash
~/.local/share/logi-tune-linux/install.sh --uninstall
```

To try a branch instead of `main`, set `LOGITUNE_REF`:

```bash
LOGITUNE_REF=some-branch bash <(curl -fsSL https://raw.githubusercontent.com/db0x/logi-tune-linux/main/install.sh)
```

### From the .deb (Ubuntu, Debian and derivatives)

Download the package from the
[latest release](https://github.com/renangraciano/logi-tune-linux/releases/latest)
and install it with apt, which pulls the dependencies for you:

```bash
sudo apt install ./logi-tune-linux_*_all.deb
```

Use `apt` rather than `dpkg -i`: the package needs `python3-gi` and the GTK 4
and libadwaita typelibs, and `dpkg` would install without them and leave the
window unable to start.

**Remove a pipx install first.** The two do not conflict as packages, and that
is the problem: `~/.local/bin` comes before `/usr/bin` on the path, and a unit
in `~/.config/systemd/user` wins over the packaged one, so the pipx copy keeps
running and the package appears to have changed nothing. `logitune doctor`
reports it if you meet this. To switch over:

```bash
systemctl --user disable --now logitune-daemon
rm ~/.config/systemd/user/logitune-daemon.service
pipx uninstall logi-tune-linux
```

The package brings the udev rule, the menu entry and the service unit with it.
Two steps are left, and neither can be done for you — three on GNOME with
Wayland:

```bash
# 1. Replug the receiver so the rule applies, then log out and back in so the
#    /dev/uinput access is granted to your session.
# 2. Start the service that applies actions and profiles.
systemctl --user enable --now logitune-daemon
# 3. GNOME on Wayland only: switch on the extension that reports the focused
#    window, for per-application profiles. The log-out in step 1 is what lets
#    the shell find it.
gnome-extensions enable logi-tune-linux@renangraciano.github.io

logitune doctor    # checks every step and names whatever is missing
```

To remove it: `sudo apt remove logi-tune-linux`. Read the note about settings
stored in the mouse under [uninstalling](#uninstalling) first — some of them
outlive the package.

### From source

Also how to get changes that are not in a release yet.

```bash
git clone https://github.com/renangraciano/logi-tune-linux.git
cd logi-tune-linux

# Dependencies. python3-xlib is only for per-application profiles;
# gettext only for translations.
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-evdev \
                 python3-xlib gettext pipx

# Device access without root: the mouse, and /dev/uinput for key synthesis.
sudo scripts/install-udev.sh

# Install. --system-site-packages lets the isolated environment reach the
# PyGObject that the GTK interface needs, which apt installed system-wide.
pipx install --system-site-packages .

# GNOME on Wayland: the shell extension behind per-application profiles.
# Log out and back in once afterwards, so the shell finds it.
scripts/install-gnome-extension.sh

# Add it to the application menu. pipx installs the commands but not a
# desktop entry, so without this the app never shows up in your launcher.
scripts/install-desktop.sh

# Start the background service. Button actions, gestures and profiles are
# all applied by it — without it the app still works, but a button you
# bind does nothing.
cp packaging/systemd/logitune-daemon.service ~/.config/systemd/user/
systemctl --user enable --now logitune-daemon
```

**Unplug and replug the receiver** after installing the udev rule, then run
`logitune doctor` — it checks every one of the steps above and names the fix
for whatever is missing.

> **Why pipx?** Ubuntu 24.04 and other recent distributions mark the system
> Python as externally managed ([PEP 668](https://peps.python.org/pep-0668/)),
> so `pip install --user` refuses to run. pipx gives each application its own
> environment and puts `logitune`, `logitune-gui` and `logitune-daemon` on your
> `PATH`. If `~/.local/bin` is not in `PATH`, run `pipx ensurepath` and open a
> new shell.

### Updating

With the quick install, run the same command again: it pulls the latest
source, rebuilds the package and restarts the service.

From the .deb, download the newer package and install it the same way — apt
replaces the installed version:

```bash
sudo apt install ./logi-tune-linux_*_all.deb
systemctl --user restart logitune-daemon
```

From source:

```bash
cd logi-tune-linux
git pull
pipx install --system-site-packages --force .
systemctl --user restart logitune-daemon
```

`--force` is what makes pipx replace the existing install instead of refusing
because the package is already there. Your settings live in
`~/.config/logitune/config.json` and are not touched.

Re-run `sudo scripts/install-udev.sh` as well if `logitune doctor` complains
about device access after an update — the rule changes rarely, but when it does
it needs reinstalling and a replug.

### Uninstalling

From the .deb — the package owns the rule, the unit and the menu entry, so
removing it takes them with it:

```bash
systemctl --user disable --now logitune-daemon
sudo apt remove logi-tune-linux
```

From source:

```bash
systemctl --user disable --now logitune-daemon
rm ~/.config/systemd/user/logitune-daemon.service

scripts/install-desktop.sh --uninstall   # menu entry and icon
pipx uninstall logi-tune-linux
sudo rm /etc/udev/rules.d/70-logitune.rules
```

Settings stay in `~/.config/logitune/` unless you remove it yourself.

**Anything the mouse itself is holding — a diverted button, a diverted thumb
wheel, a remapped control — is stored in its firmware and outlives the
uninstall.** Run `logitune button <cid> --reset` and `logitune scroll
--no-thumb-divert` before removing the package, or the mouse keeps behaving as
configured with nothing left to explain why. This is the same trap Solaar
leaves behind, described under [known limitations](#known-limitations).

## Use

There are three ways in, and they share the same settings.

**The app.** Search for *Logi Tune Linux* in your application menu, or run
`logitune-gui`. Pick a button from the list to choose what it does, add a
profile per application, and set the gesture and thumb-wheel timings.

Everything you change is written to the configuration and picked up by the
daemon without a restart — including the pointer speed and the scrolling
switches, which is what makes them work per profile. Writing them straight to
the mouse would not: the daemon re-applies the profile on every window switch,
so a setting that lives only on the device lasts until the next application
takes focus.

<p align="center">
  <img src="docs/screenshot-buttons.png" alt="The list of programmable buttons" width="380">
  <img src="docs/screenshot-button-editor.png" alt="Editing what a button does" width="380">
</p>

**The daemon**, in the background, applying button actions, gestures and
per-application profiles. Installed above; `systemctl --user status
logitune-daemon` shows how it is doing.

**The command line**, for scripting and for the reverse-engineering commands:

```bash
logitune                      # summary
logitune dpi 1600             # pointer sensitivity
logitune smartshift 40        # ratchet threshold
logitune scroll --invert
logitune scroll --no-thumb-divert         # give horizontal scrolling back
logitune buttons              # list controls and their mappings
logitune button back --remap 0x0052
logitune hosts                # paired computers
logitune host 2               # move the mouse to channel 2
logitune haptic 3             # play one vibration pattern
logitune actions              # the catalogue a button can be bound to
logitune actions --run media.play_pause   # try one out
logitune watch --raw-xy       # measure movement, to calibrate gestures
logitune watch --thumb        # watch the thumb wheel report rotation
logitune doctor               # check permissions, dependencies and device state
logitune-gui                  # graphical interface
```

Every command takes `--help`, and `logitune doctor` is the one to reach for
first when something does not work: it checks the udev rule, device access,
`/dev/uinput`, the session type, the configuration file, the state of the mouse
and whether the daemon is running, and names the fix for each.

```
MX Master 4 (receiver)
  Battery      ██████████░░░░░░░░░░ 50% (discharging)
  Sensitivity  2800 DPI (default 1000, range 200–8000)
  SmartShift   ratchet mode, threshold 32 (default 70)
  Wheel        normal resolution
  Thumb wheel  inverted
  Active host  channel 1 (Bolt receiver)
```

### Per-application profiles

The daemon watches the focused window and reconfigures the mouse as you switch
apps — a lower DPI in the browser, a locked ratchet in your editor. Add a
profile in the app with the **+** button beside the profile tabs, or write one
by hand:

```bash
logitune-daemon --write-example   # creates ~/.config/logitune/config.json
```

```json
{
  "default": { "dpi": 2800, "smartshift": 32 },
  "profiles": [
    {
      "name": "Browser",
      "match": { "wm_class": ["firefox", "brave", "chrome"] },
      "settings": { "dpi": 2000 }
    },
    {
      "name": "Editor",
      "match": { "wm_class": ["code"] },
      "settings": {
        "dpi": 3200,
        "ratchet": true,
        "bindings": { "0x0056": "browser.reopen_tab" }
      }
    }
  ]
}
```

`buttons` remaps a control in firmware. `bindings` diverts a button so the daemon
runs an action instead; diverted buttons are restored when the daemon exits.

#### On Wayland (GNOME)

On X11 the daemon reads the focused window itself. Wayland hides other
applications' windows from ordinary programs on purpose, and GNOME closed its
own D-Bus routes to that information in GNOME 41. Only code running inside
the shell can still see it. So the project ships a small GNOME Shell
extension, `packaging/gnome-shell/`, that does one thing: whenever the focus
changes, it sends the window's class and title to the daemon over the session
bus.

```
GNOME Shell (focus changes) → extension → D-Bus signal → logitune-daemon → profile
```

Setting it up takes one command and one log-out, because GNOME on Wayland
only discovers a new extension at login:

```bash
# The .deb already installed the extension; from source, install it first
# with scripts/install-gnome-extension.sh.
gnome-extensions enable logi-tune-linux@renangraciano.github.io
# log out and back in, then:
logitune doctor          # ✓ GNOME Shell extension   active (per-application profiles)
```

The daemon notices the extension whenever it appears or goes away, so it does
not matter which one starts first. Without the extension it falls back to the
default profile and says so in the journal.

**The top bar shows which profile is on.** While an application profile
overrides the defaults, a mouse icon appears in the top bar; with the default
profile, nothing does. Hovering the icon shows the profile's name with the
icon of the app it is for, and its menu's one entry, *Open settings*, opens
the Logi Tune Linux window on that profile (`logitune-gui --profile NAME` does
the same from a terminal; an open window switches tabs instead of a second one
starting). The daemon tells the extension
whenever the profile changes, and the indicator disappears if the daemon
stops, so it never claims a profile nothing applies. To hide it, switch off
*Show the active profile* in the extension's settings (Extensions app, or
`gnome-extensions prefs logi-tune-linux@renangraciano.github.io`).

With *Always show the icon* switched on there, the icon stays in the top bar
with the default profile too, and is coloured while an application profile
applies — the same colour GNOME gives the microphone indicator, taken from
the theme.

The tooltip is one line, like GNOME's own: the mouse and what applies to it —
the profile while an application profile applies, *Desktop* with the default
settings, or a warning that the service is not running, rather than naming a
profile nothing applies. The menu says more above *Open settings*: the mouse
with its charge (the theme's battery icon and the percentage, with *charging*
while it is), the app's icon and the profile, or the desktop's icon and
*Desktop*. With no Logitech mouse connected — a laptop on its touchpad — the
mouse icon is struck through in red and the tooltip says *No Logitech mouse
found*: the service keeps running and picks the mouse up as soon as it
appears. The icon is struck through the same way while the service is not
running. Under an application profile the menu also lists what that profile
changes from the default — "Back → Hold a key: Alt", "Pointer speed (DPI):
3200 → 1600" — comparing the settings that actually apply, so a profile that
repeats a default value adds no line.

**Class names look different under Wayland.** A native Wayland app reports
its application ID, an X11 app running through XWayland its `WM_CLASS`
instance. A `wm_class` entry matches when it appears anywhere in that name,
ignoring case, so `code` covers both `code` and `com.microsoft.VSCode`. Some
names seen on GNOME 46:

| Application | Reported class |
| --- | --- |
| VS Code (`.deb`, running natively on Wayland) | `com.microsoft.VSCode` |
| GNOME Terminal | `gnome-terminal-server` |
| logi-tune-linux itself | `io.github.renangraciano.LogiTuneLinux` |
| Diablo: Hellfire | `vDiablo` |

To see what an app reports, run this, then switch to the app within three
seconds:

```bash
sleep 3; gdbus call --session \
  --dest io.github.renangraciano.LogiTuneLinux.Shell \
  --object-path /io/github/renangraciano/LogiTuneLinux/Focus \
  --method io.github.renangraciano.LogiTuneLinux.Focus.GetFocus
# ('gnome-terminal-server', 'gnome-terminal-server', 'user@host: ~')
#   class                    instance                 title
```

Profiles created with the **+** button use the name from the app's `.desktop`
file, which usually matches. If a profile never switches on, compare the two
and put the reported name into `wm_class`.

Button actions work inside Wayland apps and games as well: key presses are
synthesised through `/dev/uinput`, below the compositor, so a button bound to
`key.shortcut` with `"keys": "1"` presses 1 in a game exactly like the
keyboard would. For a key the game wants held, such as the Alt that shows
items on the ground, use `key.hold`: the key stays down for as long as the
mouse button does.

What the extension does not do:

- **It does not report title changes within one window.** Switching browser
  tabs changes the title but not the focus, so a profile that matches on
  `title` applies at the next focus change. X11 behaves the same way.
- **It does not log or store anything.** The class and title travel over the
  session bus, where any program in your session could read them. That is no
  more than X11 hands to every client. The daemon never writes titles to the
  journal.
- **It only works on GNOME.** KDE, Sway and other compositors need their own
  way to report the focused window; until then, profiles stay off there.

### Button actions

`logitune actions` lists everything a button can do, grouped the way Logi
Options+ groups it, with a mark next to whatever is unavailable in your session
and why. Bind by id, and pass parameters when an action needs them:

```json
"bindings": {
  "0x0053": "browser.back",
  "0x0056": { "action": "key.shortcut", "keys": "ctrl+shift+t" },
  "0x0052": { "action": "key.hold", "keys": "alt" },
  "0x00C4": { "action": "app.launch", "app": "org.gnome.Calculator.desktop" }
}
```

The app writes the desktop id for you — the parameter opens the list of
installed applications rather than asking you to know one. Written by hand it
also accepts the command name (`gnome-calculator`) or the visible name
(`Calculator`).

Keys work the same way: in the app you press **Record** and then the key or
combination, instead of typing its name. Pressing Alt alone and letting go
records `alt`; Esc on its own cancels. What is recorded is the physical key,
which is also what the daemon sends, so the keyboard layout does not matter.
While recording, the window asks GNOME to hold back its own shortcuts so that
Super combinations can be recorded too; GNOME asks for permission the first
time.

There are two key actions. `key.shortcut` presses the key or combination once
when the button is clicked. `key.hold` holds it down for as long as the button
is: a game's Alt, a held Shift. A held key is let go when the button comes up,
when the profile changes and when the daemon stops, so it cannot get stuck.

Each action runs through whichever backend fits it, and the difference matters:

| Kind of action | Backend | Needs |
| --- | --- | --- |
| Media, lock screen, app grid | D-Bus (MPRIS, GNOME Shell) | nothing extra |
| Volume, microphone mute | PipeWire (`wpctl`) | nothing extra |
| Open an app, a file, a URL | `Gio.AppInfo` | nothing extra |
| DPI, wheel mode, Easy-Switch, haptics | HID++, our own stack | nothing extra |
| Keyboard shortcuts (copy, tabs, workspaces) | `uinput` | the udev rule |

Only the last row needs `/dev/uinput`, because reaching the focused application
is the one thing no session API can do. Everything else works without it —
`logitune doctor` tells you where you stand.

A button whose action cannot run is left alone rather than diverted: a dead
button that does nothing and says nothing is worse than one that still clicks.

The `actions` key from earlier versions still works — each entry becomes the
`shell.run` action — so existing configurations keep running untouched.

### Gestures (optional)

**One button, one action is the default, and for most people it should stay
that way.** The Actions Ring behaves like any other button unless you ask for
more. There is a switch for it in the app, under *Gestures* — flipping it takes
effect immediately, without restarting the daemon or losing the configuration.

If you do want more, a button can carry up to seven functions — tap, double
tap, hold, and drag in four directions:

```json
"bindings": {
  "0x01A0": {
    "tap":        "system.overview",
    "hold":       "media.play_pause",
    "drag_left":  "workspace.left",
    "drag_right": "workspace.right"
  }
}
```

Every divertable button on the MX Master 4 reports `RAW_XY`, streaming movement
while held, so all seven work on any of them. The mouse buzzes when a direction
is recognised and again when the action fires, which is what makes a gesture
usable without looking at the screen.

Be honest with yourself about the cost before turning this on. **Gestures are
invisible**: nothing on screen says which direction does what, and six
functions on one button is more than most people reliably remember. Logi
Options+ gives that button a single function for this reason, not a technical
one. The proper answer to "many actions on one button" is the Actions Ring
radial menu, which shows you the options — that is on the
[roadmap](#roadmap), and gestures are the stopgap until it exists.

What gestures do handle well is a small, opinionated set: a tap and one or two
drags whose direction *means* something (drag left goes left).

Thresholds were measured, not guessed — 25 presses on real hardware, kept as a
regression test. Two findings shaped them:

- An ordinary click can displace the mouse by **98 units**: the hand shoves it
  while pressing. A distance-only threshold fires drags you never asked for.
- Accidental movement always arrives in **0 or 1 sample**, a real drag in
  **29 to 72**. A bump is one jolt, a drag is a stream — so a drag requires
  distance *and* continuity.

Tune them per hand if your wrist is steadier or shakier than the one they were
calibrated on, or raise `hold_ms` if your ordinary clicks are slow enough to
register as holds:

```json
"gestures": { "enabled": true, "drag_units": 200, "drag_samples": 3, "hold_ms": 500, "double_tap_ms": 400 }
```

The app has these under *Gestures*, so the file is optional.

<p align="center">
  <img src="docs/screenshot-gestures.png" alt="Gesture thresholds and the thumb wheel" width="420">
</p>

### The thumb wheel

Rolling it can switch applications instead of scrolling sideways — the feature
Logi Options+ calls App Switcher — or fire any action in the catalogue, one per
direction of travel. Pick it under *Thumb wheel* in the app, or:

```json
"default": { "thumbwheel": "window.switch_apps" },
"wheel": { "switcher_idle_ms": 800 }
```

`switcher_idle_ms` is how long the switcher waits, once the wheel stops, before
bringing the chosen window forward. One action per direction works too:

```json
"thumbwheel": { "up": "media.volume_up", "down": "media.volume_down" }
```

Or switch it off, so it neither scrolls nor does anything else — in a game
where a stray roll would only get in the way:

```json
"thumbwheel": "wheel.off"
```

The firmware has no "off" for the thumb wheel, so this diverts it to the
daemon and ignores the rolling; with the service stopped it scrolls again.

On a mouse with a haptic motor, the wheel can tick under your thumb for each
notch, which gives the smooth wheel the feel of a clicking one. It is the
*Haptic feedback* switch in the thumb wheel editor, or per profile:

```json
"thumbwheel": "window.switch_apps", "wheel_haptics": true
```

It works while the wheel is diverted — switching applications or firing an
action per direction — since only then does the rolling pass through the
daemon. A fast roll gives a steady texture rather than one tick per notch:
each command takes about 22 ms through the Bolt receiver, so ticks are at
least 45 ms apart, and they are sent without waiting for the reply so the
action of the roll is never held up. *Silence haptics below* applies here as
well.

Each profile can set its own mode, and one that sets none follows the global
setting — shown as *inherited from Global* in the app. For a profile to
scroll sideways while the global setting switches applications, it says so
explicitly with `"thumbwheel": "wheel.scroll"`; the app writes that when you
pick *Scroll sideways* in a profile, and *Same as Global* removes it again.

The wheel is only diverted when something is bound to it. Diverting it
otherwise costs you horizontal scrolling and gives nothing back — which is
exactly the state Solaar leaves behind, and what `logitune doctor` now tells
apart from a wheel that is diverted on purpose.

Measure your own with `logitune watch <cid> --raw-xy`, which prints a
per-button summary of duration, displacement and sample count.

### System settings

Some of what Logi Options+ offers is not the mouse's at all but the desktop's.
Under *System* the app edits the GNOME keys directly:

| Setting | `gsettings` key |
| --- | --- |
| Left-handed | `org.gnome.desktop.peripherals.mouse left-handed` |
| Pointer speed | `…mouse speed` |
| Acceleration | `…mouse accel-profile` |

These are **not** device settings and the section says so. They apply to every
pointer including the touchpad, are the same in every profile, and stay behind
after this program is uninstalled. Pointer speed in particular is a different
thing from the DPI above: the DPI lives in the mouse and travels with it, this
does not.

The section is hidden entirely on desktops without the GNOME schema, where
there would be nothing to write to.

### Power saving

The haptic motor is the hungriest part after the sensor. Under *Power saving*
you can silence it below a given charge:

```json
"power": { "haptics_below": 20 }
```

Zero turns the saving off. While the mouse is charging the motor buzzes
regardless: plugged in, there is nothing to save.

The daemon blocks in `select` on the X and hidraw descriptors — no polling, no
CPU at rest. It reloads on `SIGHUP` (`systemctl --user reload logitune-daemon`),
so a configuration change applies without dropping the service and losing the
state of the diverted buttons.

If your settings ever seem to stop applying, run `logitune doctor`: a malformed
`config.json` makes the daemon fall back to defaults, and until now the only
trace was a line in the journal.

## How it compares

| | logi-tune-linux | Solaar | logiops |
| --- | --- | --- | --- |
| Knows the MX Master 4 | ✅ | partly | ❌ (`B042` unsupported in 0.3.3) |
| Haptic feedback | ✅ | ❌ | ❌ |
| Actions Ring button | ✅ | shows as unknown | ❌ |
| Runs without root | ✅ | ✅ | ❌ |
| Per-application profiles | ✅ | ❌ | ✅ |
| Reads state back (battery, DPI) | ✅ | ✅ | ❌ |
| Scope | one device, done well | the whole Logitech line | button remapping |

Solaar is an excellent project and its reverse engineering informed parts of
this protocol work. The goal here is different: match the Options+ experience
for a specific mouse, including hardware nothing on Linux supports yet.

## Reverse engineering

The MX Master 4 advertises 46 HID++ features. These are absent from public
documentation:

| Feature | Status |
| --- | --- |
| `0x19B0` | **haptic motor** — decoded, see [docs/haptic-waveforms.md](docs/haptic-waveforms.md) |
| `0x19C0` | responds to functions `0x00`–`0x02`; values vary between reads, suggesting a sensor |
| `0x1701` | undecoded |
| `0x00D1` | undecoded |

Also corrected along the way: on feature `0x1815`, `getHostFriendlyName` is
function `0x03`, not `0x02` — `0x02` returns a host identifier.

Two commands exist for this work:

```bash
logitune features    # full HID++ feature table
logitune watch       # divert buttons and print the events they emit
```

If you decode something, please [open an issue](https://github.com/renangraciano/logi-tune-linux/issues/new/choose)
— record the raw bytes and your firmware version, not only your interpretation.

## Roadmap

Tracked as [issues](https://github.com/renangraciano/logi-tune-linux/issues),
roughly in the order they matter.

**Risky, or research with an uncertain outcome**

- [#14](https://github.com/renangraciano/logi-tune-linux/issues/14) Extended
  scrolling — the riskiest item here; diverting the wheel can leave a mouse
  that does not scroll
- [#15](https://github.com/renangraciano/logi-tune-linux/issues/15) Actions Ring
  radial menu via a GNOME Shell extension. Per-application profiles on Wayland
  already have one; the menu can live in the same extension
- [#16](https://github.com/renangraciano/logi-tune-linux/issues/16) Decode
  haptic intensity and the unknown `0x19C0` — it may not be exposed at all
- [#17](https://github.com/renangraciano/logi-tune-linux/issues/17) Test on mice
  other than the MX Master 4 — the stack is generic HID++ 2.0, it just needs
  hardware
- [#33](https://github.com/renangraciano/logi-tune-linux/issues/33) A Flatpak.
  The sandbox cannot install the udev rule or the service unit on the host, so
  it would not remove the manual steps the `.deb` does — the reason it is not
  simply the next package after it

Issues marked *good first issue* are self-contained and do not need the
hardware to get started.

## Known limitations

- **Wayland outside GNOME**: the protocol does not let an ordinary application
  know which window has focus, so per-application profiles are disabled on
  KDE, Sway and the rest. Everything else works. The daemon says so on startup.
  On GNOME the bundled shell extension fills the gap.
- **Running alongside Solaar** works, but both write to the same device and can
  undo each other. Use one at a time.
- **Some settings live in the mouse, not on your computer.** A diverted
  button, a diverted thumb wheel and a firmware remap are all stored on the
  device and survive uninstalling anything — including this. Solaar is the
  usual way people meet this: it diverts the thumb wheel (`thumb-scroll-mode`)
  and does not restore it when removed, so the wheel keeps reporting to
  software that is no longer there and simply stops scrolling. `logitune
  doctor` tells that apart from a wheel diverted on purpose, and `logitune
  scroll --no-thumb-divert` fixes it.
- **Wheel mode is volatile**: with SmartShift active the firmware switches
  between ratchet and freewheel on its own. Forcing a mode lasts until the next
  fast scroll.
- Tested only with the MX Master 4 over a Bolt receiver.

## Translating

The source language is English; everything else is a `gettext` catalogue —
currently Brazilian Portuguese and German. Portuguese was the original, and
became a translation so that arriving through the README does not mean meeting
a language you may not read.

```bash
sudo apt install gettext
scripts/build-translations.sh          # compile the catalogues to run translated
LOGITUNE_LANG=pt_BR logitune-gui       # try one without changing your session
```

To start a new language, copy `po/logi-tune-linux.pot` to `po/<code>.po`, fill
in the `msgstr` lines, and run the build script. After changing any translatable
string in the code, run `scripts/update-translations.sh` — the test suite fails
when the catalogue falls behind, which is what stops a message from quietly
appearing untranslated in an otherwise translated window.

Installing compiles the catalogues automatically. Without `gettext` on the
machine the build skips that step with a warning and the interface stays
English, which is a working program rather than a broken install.

## Contributing

Device reports are the most valuable contribution — `logitune features` and
`logitune buttons` from a mouse we have not seen describe its entire HID++
surface. See [CONTRIBUTING.md](CONTRIBUTING.md) for commit conventions and the
development setup.

## Credits

The reverse engineering behind [Solaar](https://github.com/pwr-Solaar/Solaar)
and Logitech's public HID++ 2.0 specification were the basis for understanding
the protocol. That feature `0x19B0` is the haptic motor was independently
identified by [ncr/mx-master-4-haptic](https://github.com/ncr/mx-master-4-haptic)
and [talamar49/orbit-mouse](https://github.com/talamar49/orbit-mouse), and the
probing here agrees with both.

## License

[GPL-3.0-or-later](LICENSE).
