# SPDX-License-Identifier: GPL-3.0-or-later
"""Gravar um atalho apertando as teclas, em vez de escrevê-lo.

O campo era uma caixa de texto onde se escrevia ``ctrl+shift+t``. Na prática
as pessoas escreviam ``"alt"`` com aspas, ``Strg+C`` no idioma do teclado ou
o nome errado da tecla, e o daemon só reclamava no journal na hora de usar.
Gravar resolve as três coisas: o que se aperta é o que se grava.

Grava-se a tecla física (o código de hardware), que é o mesmo código que o
daemon emite pelo uinput — então o resultado não depende do layout do teclado.
O GDK entrega esse código somado de 8, a convenção do XKB, no X11 e no Wayland.
"""

from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from logitune.actions.backends.keys import (  # noqa: E402
    CANCELLED,
    ShortcutCapture,
    format_shortcut,
)
from logitune.i18n import _  # noqa: E402

logger = logging.getLogger(__name__)

#: O GDK numera as teclas como o XKB: código do kernel + 8.
_XKB_OFFSET = 8

def recording_available() -> bool:
    """Gravar precisa do evdev, para traduzir o código da tecla em nome."""
    try:
        ShortcutCapture()
    except Exception:  # noqa: BLE001 - sem evdev, cai na caixa de texto
        return False
    return True


class _RecordDialog(Adw.Dialog):
    """Espera as teclas e devolve o atalho por ``on_done``."""

    __gtype_name__ = "LogituneRecordDialog"

    def __init__(self, on_done) -> None:
        super().__init__(title=_("Record a shortcut"), content_width=380)
        self._on_done = on_done
        self._captura = ShortcutCapture()
        self._inibido = None

        self._ao_vivo = Gtk.Label(css_classes=["title-2"])
        status = Adw.StatusPage(
            icon_name="input-keyboard-symbolic",
            title=_("Press the key or combination"),
            description=_("Esc cancels."),
            child=self._ao_vivo,
        )
        status.add_css_class("compact")
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        toolbar.set_content(status)
        self.set_child(toolbar)

        teclas = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        teclas.connect("key-pressed", self._apertou)
        teclas.connect("key-released", self._soltou)
        self.add_controller(teclas)

        self.connect("map", lambda _d: self._inibir())
        self.connect("closed", lambda _d: self._liberar())

    # O GNOME Shell pega Super, Alt+Tab e companhia antes da janela. Pedir a
    # inibição dos atalhos do sistema é o que as Configurações do GNOME fazem
    # ao gravar um atalho; na primeira vez o shell pergunta se pode.
    def _inibir(self) -> None:
        try:
            superficie = self.get_native().get_surface()
            if isinstance(superficie, Gdk.Toplevel):
                superficie.inhibit_system_shortcuts(None)
                self._inibido = superficie
        except Exception as exc:  # noqa: BLE001 - gravar funciona sem isso
            logger.debug("não consegui inibir os atalhos do sistema: %s", exc)

    def _liberar(self) -> None:
        if self._inibido is not None:
            self._inibido.restore_system_shortcuts()
            self._inibido = None

    def _apertou(self, _c, _keyval, keycode: int, _state) -> bool:
        resultado = self._captura.press(keycode - _XKB_OFFSET)
        self._ao_vivo.set_label(format_shortcut(self._captura.held))
        self._terminar(resultado)
        return True

    def _soltou(self, _c, _keyval, keycode: int, _state) -> None:
        self._terminar(self._captura.release(keycode - _XKB_OFFSET))

    def _terminar(self, resultado) -> None:
        if resultado is None:
            return
        self.close()
        if resultado is not CANCELLED:
            self._on_done(resultado)


class ShortcutRow(Adw.ActionRow):
    """Linha que mostra o atalho e grava um novo ao ser ativada.

    Tem a mesma interface de uma Adw.EntryRow (``get_text``/``set_text``), para
    o diálogo de parâmetros tratar os campos todos do mesmo jeito.
    """

    __gtype_name__ = "LogituneShortcutRow"

    def __init__(self, titulo: str, pai) -> None:
        super().__init__(title=titulo, activatable=True)
        self._valor = ""
        self._pai = pai
        self.add_prefix(Gtk.Image(icon_name="input-keyboard-symbolic"))
        self._teclas = Gtk.Label(css_classes=["dim-label"])
        self.add_suffix(self._teclas)
        botao = Gtk.Button(
            label=_("Record"), valign=Gtk.Align.CENTER, css_classes=["pill"]
        )
        botao.connect("clicked", lambda _b: self._gravar())
        self.add_suffix(botao)
        self.set_activatable_widget(botao)
        self._mostrar()

    def _gravar(self) -> None:
        def gravado(texto: str) -> None:
            self.remove_css_class("error")
            self.set_text(texto)

        _RecordDialog(gravado).present(self._pai)

    def _mostrar(self) -> None:
        self._teclas.set_label(GLib.markup_escape_text(format_shortcut(self._valor)))
        self.set_subtitle("" if self._valor else _("Not set yet"))

    def get_text(self) -> str:
        return self._valor

    def set_text(self, valor: str) -> None:
        self._valor = (valor or "").strip()
        self._mostrar()
