// SPDX-License-Identifier: GPL-3.0-or-later
//
// logi-tune-linux focus bridge.
//
// Why this exists: per-application profiles need to know which window is in
// front. X11 publishes that to every client (_NET_ACTIVE_WINDOW); Wayland
// deliberately does not, and GNOME closed its own D-Bus routes to it
// (Shell.Eval, Introspect) to ordinary clients in GNOME 41. Only code running
// inside the shell can see the focused window, so this extension does exactly
// that one thing and hands the answer to the daemon.
//
// What crosses the bus: the focused window's WM_CLASS, its instance and its
// title — the same three things any X11 client can read about any window. The
// daemon needs the title only for profiles that match on it; it never logs it.
//
// Interface (session bus):
//   name    io.github.renangraciano.LogiTuneLinux.Shell
//   path    /io/github/renangraciano/LogiTuneLinux/Focus
//   GetFocus() -> (wm_class, wm_class_instance, title)
//   signal FocusChanged(wm_class, wm_class_instance, title)
//   property Version (u) — bumped when the interface changes
// Empty strings mean no window has focus (the overview, an empty workspace).

import Gio from 'gi://Gio'
import GLib from 'gi://GLib'

import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js'

const BUS_NAME = 'io.github.renangraciano.LogiTuneLinux.Shell'
const OBJECT_PATH = '/io/github/renangraciano/LogiTuneLinux/Focus'
const INTERFACE_VERSION = 1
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

export default class LogiTuneFocusExtension extends Extension {
  enable() {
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
  }

  // -- D-Bus ---------------------------------------------------------------

  GetFocus() {
    return describe(global.display.focus_window)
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
}
