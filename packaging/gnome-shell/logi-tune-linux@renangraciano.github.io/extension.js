// SPDX-License-Identifier: GPL-3.0-or-later
//
// logi-tune-linux GNOME Shell extension.
//
// Why this exists: per-application profiles need to know which window is in
// front. X11 publishes that to every client (_NET_ACTIVE_WINDOW); Wayland
// deliberately does not, and GNOME closed its own D-Bus routes to it
// (Shell.Eval, Introspect) to ordinary clients in GNOME 41. Only code running
// inside the shell can see the focused window, so this extension hands it to
// the daemon.
//
// What crosses the bus: the focused window's WM_CLASS, its instance and its
// title — the same three things any X11 client can read about any window. The
// daemon needs the title only for profiles that match on it; it never logs it.
//
// The other direction: the daemon is the one that decides which profile
// applies, so it tells us (ShowProfile) and we show that profile in the top
// bar while it overrides the defaults. The indicator follows the daemon's
// connection: when the daemon exits, its bus name vanishes and the indicator
// goes with it, instead of claiming a profile nothing applies any more.
//
// Interface (session bus):
//   name    io.github.renangraciano.LogiTuneLinux.Shell
//   path    /io/github/renangraciano/LogiTuneLinux/Focus
//   GetFocus() -> (wm_class, wm_class_instance, title)
//   signal FocusChanged(wm_class, wm_class_instance, title)
//   ShowProfile(name)  — empty name: the default profile, show nothing
//   SetDevice(name)    — the mouse's name, for the tooltip and menu; an empty
//                        name means the daemon runs but no mouse is connected
//   ShowChanges(lines) — what the profile changes from the default, already
//                        translated by the daemon, one entry per line
//   SetBattery(percent, charging) — the mouse's charge, for the menu;
//                        percent is -1 when the mouse reports only a rough level
//   property Version (u) — bumped when the interface changes
// Empty strings mean no window has focus (the overview, an empty workspace).

import Gio from 'gi://Gio'
import GLib from 'gi://GLib'
import GObject from 'gi://GObject'
import St from 'gi://St'
import Shell from 'gi://Shell'
import Clutter from 'gi://Clutter'
import Cairo from 'cairo'

import { Extension, gettext as _ } from 'resource:///org/gnome/shell/extensions/extension.js'
import * as Main from 'resource:///org/gnome/shell/ui/main.js'
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js'
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js'

const BUS_NAME = 'io.github.renangraciano.LogiTuneLinux.Shell'
const OBJECT_PATH = '/io/github/renangraciano/LogiTuneLinux/Focus'
const INTERFACE_VERSION = 5
const INTERFACE_XML = `
<node>
  <interface name="io.github.renangraciano.LogiTuneLinux.Focus">
    <method name="GetFocus">
      <arg type="s" direction="out" name="wm_class"/>
      <arg type="s" direction="out" name="wm_class_instance"/>
      <arg type="s" direction="out" name="title"/>
    </method>
    <signal name="FocusChanged">
      <arg type="s" name="wm_class"/>
      <arg type="s" name="wm_class_instance"/>
      <arg type="s" name="title"/>
    </signal>
    <method name="ShowProfile">
      <arg type="s" direction="in" name="name"/>
    </method>
    <method name="SetDevice">
      <arg type="s" direction="in" name="name"/>
    </method>
    <method name="ShowChanges">
      <arg type="as" direction="in" name="lines"/>
    </method>
    <method name="SetBattery">
      <arg type="i" direction="in" name="percent"/>
      <arg type="b" direction="in" name="charging"/>
    </method>
    <property name="Version" type="u" access="read"/>
  </interface>
</node>`

function describe(window) {
  if (!window)
    return ['', '', '']
  return [
    window.get_wm_class() ?? '',
    window.get_wm_class_instance() ?? '',
    window.get_title() ?? '',
  ]
}

// Finds the window's command. pipx puts it in ~/.local/bin, which is not on
// the shell's PATH in every distribution.
function findGui() {
  const inPath = GLib.find_program_in_path('logitune-gui')
  if (inPath)
    return inPath
  const local = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'logitune-gui'])
  return GLib.file_test(local, GLib.FileTest.IS_EXECUTABLE) ? local : null
}

// The theme's battery icon for a charge: its 10 % steps, with a bolt while
// charging. A mouse that reports only a rough level gets the plain icon.
function batteryIcon(percent, charging) {
  if (percent < 0)
    return new Gio.ThemedIcon({ name: 'battery-symbolic' })
  const level = Math.min(100, Math.max(0, Math.round(percent / 10) * 10))
  let name = `battery-level-${level}${charging ? '-charging' : ''}-symbolic`
  if (charging && level === 100)
    name = 'battery-level-100-charged-symbolic'
  return Gio.ThemedIcon.new_from_names([name, 'battery-symbolic'])
}

// A menu row that shows something rather than does something: no hover, no
// focus, not dimmed. The children go in from the left; the theme supplies the
// padding and the spacing between them.
function infoRow(...children) {
  const row = new PopupMenu.PopupBaseMenuItem({ reactive: false, can_focus: false })
  for (const child of children)
    row.add_child(child)
  return row
}

// GNOME's red (palette "Red 3"), for the stroke through the mouse icon.
const STRIKE_RGB = [0xe0 / 255, 0x1b / 255, 0x24 / 255]

// A red line from the top left to the bottom right of the icon glyph.
//
// The drawing area covers the whole panel button, padding included, so the
// line is sized from the icon's own size (the theme's icon-size, 16 px in the
// panel) and centred, the way the glyph is. It stays inside the glyph's
// square and is thin enough to cross it without hiding it.
function drawStrike(area, icon) {
  const cr = area.get_context()
  const [w, h] = area.get_surface_size()
  let size = icon.get_theme_node().get_length('icon-size')
  if (!size)
    size = 16 * St.ThemeContext.get_for_stage(global.stage).scale_factor
  const half = size * 0.4
  const cx = w / 2
  const cy = h / 2
  cr.setSourceRGB(...STRIKE_RGB)
  cr.setLineWidth(Math.max(1, size * 0.08))
  cr.setLineCap(Cairo.LineCap.ROUND)
  cr.moveTo(cx - half, cy - half)
  cr.lineTo(cx + half, cy + half)
  cr.stroke()
  cr.$dispose()
}

// Only the mouse icon sits in the panel, so a long profile name does not eat
// the top bar. Hovering it names the mouse and the profile in one line; the
// menu adds the charge and what the profile changes, and opens the window on
// that profile.
//
// By default the icon appears only while an application profile applies.
// With "always show" it stays, and is coloured while an application profile
// applies — the privacy-indicator style GNOME uses for a microphone in use, so
// the colour follows the theme.
//
// The shell has no tooltips for panel buttons, so this draws its own, styled
// like the labels the dash shows over app icons (dash-label).
const ProfileIndicator = GObject.registerClass(
class ProfileIndicator extends PanelMenu.Button {
  _init() {
    super._init(0.0, _('Logi Tune Linux profile'))
    // The theme's own mouse icon, with a red stroke drawn over it when no
    // mouse is connected or the service is not running. Drawn rather than shipped as an SVG, so it matches
    // whatever icon theme is in use.
    this._icon = new St.Icon({ icon_name: 'input-mouse-symbolic', style_class: 'system-status-icon' })
    this._strike = new St.DrawingArea({ visible: false, x_expand: true, y_expand: true })
    this._strike.connect('repaint', area => drawStrike(area, this._icon))
    const stack = new St.Widget({ layout_manager: new Clutter.BinLayout() })
    stack.add_child(this._icon)
    stack.add_child(this._strike)
    this.add_child(stack)

    // The menu opens with what the tooltip only hints at, as GNOME's own
    // menus do: the mouse and its charge, what applies to it, and what that
    // profile changes. Plain menu rows that cannot be clicked, so padding,
    // icon size and colours all come from the theme.
    this._deviceIcon = new St.Icon({ icon_name: 'input-mouse-symbolic', style_class: 'popup-menu-icon' })
    this._deviceLabel = new St.Label({ style: 'font-weight: bold;', x_expand: true, y_align: Clutter.ActorAlign.CENTER })
    this._batteryIcon = new St.Icon({ style_class: 'popup-menu-icon' })
    this._batteryLabel = new St.Label({ y_align: Clutter.ActorAlign.CENTER })
    this._deviceRow = infoRow(this._deviceIcon, this._deviceLabel, this._batteryIcon, this._batteryLabel)
    this.menu.addMenuItem(this._deviceRow)

    this._appIcon = new St.Icon({ style_class: 'popup-menu-icon' })
    this._profileLabel = new St.Label({ x_expand: true, y_align: Clutter.ActorAlign.CENTER })
    this.menu.addMenuItem(infoRow(this._appIcon, this._profileLabel))

    // Smaller and dimmer, as detail rather than headline, and indented by an
    // empty icon so it lines up with the profile's name above.
    this._changesLabel = new St.Label({ style: 'font-size: 90%;', opacity: 180, x_expand: true })
    this._changesRow = infoRow(new St.Icon({ style_class: 'popup-menu-icon' }), this._changesLabel)
    this.menu.addMenuItem(this._changesRow)

    this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem())
    this._settingsItem = new PopupMenu.PopupImageMenuItem(_('Open settings'), 'preferences-system-symbolic')
    this._settingsItem.connect('activate', () => this._openWindow())
    this.menu.addMenuItem(this._settingsItem)

    // A single line, like the labels the dash shows over app icons.
    this._tooltip = new St.Label({ style_class: 'dash-label', visible: false })
    // GNOME 50 rejects affectsInputRegion here ("Unrecognized parameter") and
    // the extension failed to enable. The flag only kept the tooltip out of
    // the X11 input shape; on Wayland, and GNOME 50 has nothing else, it
    // changes nothing, so older shells keep it and newer ones go without.
    try {
      Main.layoutManager.addTopChrome(this._tooltip, { affectsInputRegion: false })
    } catch {
      Main.layoutManager.addTopChrome(this._tooltip)
    }

    this.connect('notify::hover', () => this._syncTooltip())
    this.connect('notify::visible', () => this._syncTooltip())
    this.menu.connect('open-state-changed', () => this._syncTooltip())
    this.connect('destroy', () => {
      Main.layoutManager.removeChrome(this._tooltip)
      this._tooltip.destroy()
    })

    this._profile = ''
  }

  // name: the application profile, or '' for the default one.
  // gicon: the icon of the app the profile is for, or null when unknown.
  // daemonRunning: false until the daemon has said anything, and after it exits.
  // device: the mouse's name; '' when the daemon says no mouse is connected;
  // null before it has said anything.
  // changes: what the profile changes from the default, one line each.
  // battery: { percent, charging } once the daemon has read it, else null.
  setProfile(name, gicon, daemonRunning, device, changes = [], battery = null) {
    this._profile = name
    // A running service with no mouse is not a stopped service: the text says
    // which of the two is missing. Either way nothing reaches the mouse, so the
    // icon is struck through in red for both.
    const noMouse = daemonRunning && device === ''
    this._strike.visible = noMouse || !daemonRunning
    // Without a mouse the settings window has nothing to configure.
    this._settingsItem.setSensitive(!noMouse)
    let text, icon
    if (!daemonRunning) {
      text = _('The Logi Tune Linux service is not running')
      icon = new Gio.ThemedIcon({ name: 'dialog-warning-symbolic' })
    } else if (noMouse) {
      text = _('No Logitech mouse found')
      icon = new Gio.ThemedIcon({ name: 'input-mouse-symbolic' })
    } else if (name) {
      text = name
      icon = gicon ?? new Gio.ThemedIcon({ name: 'application-x-executable-symbolic' })
    } else {
      // The theme's own logo where it has one, a generic desktop otherwise.
      text = _('Desktop')
      icon = Gio.ThemedIcon.new_from_names(['start-here-symbolic', 'user-desktop-symbolic'])
    }
    const mouse = daemonRunning && !noMouse ? device : null
    this._tooltip.text = mouse ? `${mouse} · ${text}` : text
    this._deviceLabel.text = mouse ?? ''
    this._deviceRow.visible = Boolean(mouse)
    this._profileLabel.text = text
    this._appIcon.gicon = icon
    const details = daemonRunning && !noMouse && name ? changes : []
    this._changesLabel.text = details.join('\n')
    this._changesRow.visible = details.length > 0
    let charge = null
    if (mouse && battery) {
      charge = battery.percent < 0 ? _('unknown') : `${battery.percent} %`
      if (battery.charging)
        charge = `${charge} · ${_('charging')}`
      this._batteryIcon.gicon = batteryIcon(battery.percent, battery.charging)
      this._batteryLabel.text = charge
    }
    this._batteryIcon.visible = this._batteryLabel.visible = charge !== null
    const title = mouse || 'Logi Tune Linux'
    this.accessible_name = [`${title}: ${text}`, charge, ...details].filter(Boolean).join(', ')

    if (name && !noMouse)
      this._icon.add_style_class_name('privacy-indicator')
    else
      this._icon.remove_style_class_name('privacy-indicator')
    this._syncTooltip()
  }

  _syncTooltip() {
    const show = this.hover && !this.menu.isOpen && this.visible
    if (!show) {
      this._tooltip.hide()
      return
    }
    this._tooltip.opacity = 0
    this._tooltip.show()

    // Centred under the icon, kept on the monitor the panel is on.
    const [x, y] = this.get_transformed_position()
    const [w, h] = this.get_transformed_size()
    const [, tipWidth] = this._tooltip.get_preferred_width(-1)
    const monitor = Main.layoutManager.findMonitorForActor(this)
    let tipX = Math.round(x + w / 2 - tipWidth / 2)
    if (monitor)
      tipX = Math.max(monitor.x, Math.min(tipX, monitor.x + monitor.width - tipWidth))
    this._tooltip.set_position(tipX, Math.round(y + h + 4))
    this._tooltip.ease({ opacity: 255, duration: 150, mode: Clutter.AnimationMode.EASE_OUT_QUAD })
  }

  _openWindow() {
    const gui = findGui()
    if (!gui) {
      Main.notifyError(_('Logi Tune Linux not found'),
        _('The logitune-gui command is not installed or not on the path.'))
      return
    }
    try {
      // A window that is already open receives --profile and switches tabs
      // instead of a second one opening.
      const argv = this._profile ? [gui, '--profile', this._profile] : [gui]
      Gio.Subprocess.new(argv, Gio.SubprocessFlags.NONE)
    } catch (e) {
      logError(e, 'logi-tune-linux: could not start the window')
    }
  }
})

export default class LogiTuneExtension extends Extension {
  enable() {
    this.initTranslations()
    this._settings = this.getSettings()
    this._profile = ''
    this._appGicon = null
    this._device = null
    this._changes = []
    this._battery = null
    this._daemonWatch = null
    this._daemonOwner = null

    this._indicator = new ProfileIndicator()
    Main.panel.addToStatusArea(this.uuid, this._indicator)
    this._settingsId = this._settings.connect('changed', () => this._updateIndicator())
    this._updateIndicator()

    this._focusId = global.display.connect('notify::focus-window', () => this._emitFocus())

    // Exported before the name is owned, so a client that sees the name appear
    // can call GetFocus straight away.
    this._dbus = Gio.DBusExportedObject.wrapJSObject(INTERFACE_XML, this)
    this._dbus.export(Gio.DBus.session, OBJECT_PATH)
    this._nameId = Gio.bus_own_name_on_connection(
      Gio.DBus.session, BUS_NAME, Gio.BusNameOwnerFlags.NONE, null, null)
  }

  disable() {
    if (this._focusId) {
      global.display.disconnect(this._focusId)
      this._focusId = null
    }
    if (this._nameId) {
      Gio.bus_unown_name(this._nameId)
      this._nameId = null
    }
    if (this._dbus) {
      try { this._dbus.unexport() } catch { /* already gone */ }
      this._dbus = null
    }
    this._unwatchDaemon()
    if (this._settingsId) {
      this._settings.disconnect(this._settingsId)
      this._settingsId = null
    }
    this._settings = null
    this._indicator?.destroy()
    this._indicator = null
  }

  // -- D-Bus ---------------------------------------------------------------

  GetFocus() {
    return describe(global.display.focus_window)
  }

  SetBatteryAsync([percent, charging], invocation) {
    this._watchDaemon(invocation.get_sender())
    this._battery = { percent, charging }
    this._updateIndicator()
    invocation.return_value(null)
  }

  ShowChangesAsync([lines], invocation) {
    this._watchDaemon(invocation.get_sender())
    this._changes = lines
    this._updateIndicator()
    invocation.return_value(null)
  }

  SetDeviceAsync([name], invocation) {
    this._watchDaemon(invocation.get_sender())
    this._device = name
    this._updateIndicator()
    invocation.return_value(null)
  }

  ShowProfileAsync([name], invocation) {
    this._watchDaemon(invocation.get_sender())
    this._profile = name
    // The daemon announces a profile because a matching window just came to
    // the front, so the focused window's app is the one the profile is for.
    const window = global.display.focus_window
    const app = name && window ? Shell.WindowTracker.get_default().get_window_app(window) : null
    this._appGicon = app?.get_icon() ?? null
    this._updateIndicator()
    invocation.return_value(null)
  }

  get Version() {
    return INTERFACE_VERSION
  }

  _emitFocus() {
    if (!this._dbus)
      return
    this._dbus.emit_signal('FocusChanged',
      new GLib.Variant('(sss)', describe(global.display.focus_window)))
  }

  // -- indicator -------------------------------------------------------------

  _updateIndicator() {
    if (!this._indicator)
      return
    this._indicator.setProfile(this._profile, this._appGicon ?? null,
      this._daemonOwner !== null, this._device, this._changes, this._battery)
    const show = this._settings.get_boolean('show-profile-indicator')
    const always = this._settings.get_boolean('always-show-indicator')
    this._indicator.visible = show && (always || this._profile !== '')
  }

  _watchDaemon(sender) {
    if (!sender || sender === this._daemonOwner)
      return
    this._unwatchDaemon()
    this._daemonOwner = sender
    this._daemonWatch = Gio.bus_watch_name_on_connection(
      Gio.DBus.session, sender, Gio.BusNameWatcherFlags.NONE, null,
      () => {
        // The daemon exited: nothing applies the profile any more.
        this._unwatchDaemon()
        this._profile = ''
        this._appGicon = null
        this._changes = []
        this._device = null
        this._battery = null
        this._updateIndicator()
      })
  }

  _unwatchDaemon() {
    if (this._daemonWatch) {
      Gio.bus_unwatch_name(this._daemonWatch)
      this._daemonWatch = null
    }
    this._daemonOwner = null
  }
}
