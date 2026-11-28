# SPDX-License-Identifier: GPL-3.0-or-later
"""Aplicação GTK do logi-tune-linux."""

from __future__ import annotations

import logging
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib  # noqa: E402

from logitune.i18n import _  # noqa: E402
from logitune.ui.window import LogituneWindow  # noqa: E402

APP_ID = "io.github.renangraciano.LogiTuneLinux"


class LogituneApplication(Adw.Application):
    def __init__(self) -> None:
        # HANDLES_COMMAND_LINE faz um segundo "logitune-gui --profile X" ser
        # entregue à janela que já está aberta, em vez de abrir outra.
        super().__init__(
            application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        )
        self.add_main_option(
            "profile",
            0,
            GLib.OptionFlags.NONE,
            GLib.OptionArg.STRING,
            _("Open the window on this profile"),
            _("NAME"),
        )
        self.create_action("quit", lambda *_args: self.quit(), ["<primary>q"])

    def _window(self) -> LogituneWindow:
        return self.props.active_window or LogituneWindow(application=self)

    def do_activate(self) -> None:
        self._window().present()

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        opcoes = command_line.get_options_dict().end().unpack()
        window = self._window()
        perfil = opcoes.get("profile")
        if perfil:
            window.show_profile(perfil)
        window.present()
        return 0

    def create_action(self, name: str, callback, shortcuts: list[str] | None = None) -> None:
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", callback)
        self.add_action(action)
        if shortcuts:
            self.set_accels_for_action(f"app.{name}", shortcuts)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    return LogituneApplication().run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    sys.exit(main())
