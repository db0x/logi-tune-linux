// SPDX-License-Identifier: GPL-3.0-or-later
//
// Preferences for the logi-tune-linux extension. The mouse itself is
// configured in the logi-tune-linux window; this only covers what the
// extension shows in the shell.

import Adw from 'gi://Adw'
import Gio from 'gi://Gio'

import { ExtensionPreferences, gettext as _ } from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js'

export default class LogiTunePreferences extends ExtensionPreferences {
  fillPreferencesWindow(window) {
    const settings = this.getSettings()

    const page = new Adw.PreferencesPage()
    const group = new Adw.PreferencesGroup({
      title: _('Top bar'),
      description: _('The mouse itself is set up in the Logi Tune Linux window.'),
    })

    const row = new Adw.SwitchRow({
      title: _('Show the active profile'),
      subtitle: _('A mouse icon appears while an application profile overrides the default settings. Hovering it shows the profile and its app; its menu opens the profile in Logi Tune Linux.'),
    })
    settings.bind('show-profile-indicator', row, 'active', Gio.SettingsBindFlags.DEFAULT)

    group.add(row)
    page.add(group)
    window.add(page)
  }
}
