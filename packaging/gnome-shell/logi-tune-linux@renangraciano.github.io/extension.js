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
//   property Version (u) — bumped when the interface changes
// Empty strings mean no window has focus (the overview, an empty workspace).

import Gio from 'gi://Gio'
import GLib from 'gi://GLib'
import GObject from 'gi://GObject'
import St from 'gi://St'

import { Extension, gettext as _ } from 'resource:///org/gnome/shell/extensions/extension.js'
import * as Main from 'resource:///org/gnome/shell/ui/main.js'
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js'
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js'

const BUS_NAME = 'io.github.renangraciano.LogiTuneLinux.Shell'
const OBJECT_PATH = '/io/github/renangraciano/LogiTuneLinux/Focus'
const INTERFACE_VERSION = 2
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

// Only the icon sits in the panel; the profile's name is in the menu, so a
// long name does not eat the top bar. Clicking the name opens the window on
// that profile.
const ProfileIndicator = GObject.registerClass(
class ProfileIndicator extends PanelMenu.Button {
  _init() {
    super._init(0.0, _('Logi Tune Linux profile'))
    this.add_child(new St.Icon({ icon_name: 'input-mouse-symbolic', style_class: 'system-status-icon' }))

    this._title = new PopupMenu.PopupMenuItem(_('Active profile'), { reactive: false })
    this._title.label.add_style_class_name('popup-subtitle-menu-item')
    this.menu.addMenuItem(this._title)

    this._item = new PopupMenu.PopupImageMenuItem('', 'preferences-system-symbolic')
    this._item.connect('activate', () => this._openWindow())
    this.menu.addMenuItem(this._item)

    this._profile = ''
  }

  setProfile(name) {
    this._profile = name
    this._item.label.text = name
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
      Gio.Subprocess.new([gui, '--profile', this._profile], Gio.SubprocessFlags.NONE)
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
    this._daemonWatch = null
    this._daemonOwner = null

    this._indicator = new ProfileIndicator()
    Main.panel.addToStatusArea(this.uuid, this._indicator)
    this._settingsId = this._settings.connect('changed::show-profile-indicator',
      () => this._updateIndicator())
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

  ShowProfileAsync([name], invocation) {
    this._watchDaemon(invocation.get_sender())
    this._profile = name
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
    this._indicator.setProfile(this._profile)
    this._indicator.visible =
      this._profile !== '' && this._settings.get_boolean('show-profile-indicator')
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
