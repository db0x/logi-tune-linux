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

    const always = new Adw.SwitchRow({
      title: _('Always show the icon'),
      subtitle: _('Also with the default profile. The icon is coloured while an application profile applies, like the microphone indicator.'),
    })
    settings.bind('always-show-indicator', always, 'active', Gio.SettingsBindFlags.DEFAULT)
    // Only means something while the indicator is shown at all.
    settings.bind('show-profile-indicator', always, 'sensitive', Gio.SettingsBindFlags.GET)

    group.add(row)
    group.add(always)
    page.add(group)
    window.add(page)
  }
}
