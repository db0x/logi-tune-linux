# SPDX-License-Identifier: GPL-3.0-or-later
"""O que um perfil de aplicativo muda em relação ao padrão, em poucas linhas.

Serve ao indicador do GNOME Shell: passando o mouse sobre ele aparece não só
qual perfil vale, mas o que ele faz de diferente — "Voltar → Tecla: 5", "DPI
3200 → 1600". Compara os ajustes *efetivos* (o perfil já combinado com o
padrão) com os do padrão, então um perfil que repete um valor do padrão não
gera linha nenhuma.

As linhas saem traduzidas: quem as mostra é o shell, que não tem o catálogo
de rótulos do programa.
"""

from __future__ import annotations

import logging

from logitune.actions.binding import BindingError, ButtonBinding, WheelBinding
from logitune.config import Settings
from logitune.hidpp.features.controls import CONTROL_LABELS
from logitune.i18n import _

logger = logging.getLogger(__name__)

#: Um tooltip não é uma tabela: além disto, uma linha resume o resto.
MAX_LINES = 8


def _on_off(valor: bool) -> str:
    return _("on") if valor else _("off")


def _control_label(chave: str) -> str:
    try:
        cid = int(chave, 16)
    except ValueError:
        return chave
    return CONTROL_LABELS.get(cid, _("Control 0x{:04X}").format(cid))


def _describe_button(raw) -> str:
    try:
        binding = ButtonBinding.parse(raw)
    except BindingError:
        return _("Unknown action: {}").format(raw)
    if binding.is_empty:
        return _("Button default")
    if binding.gestures:
        nomes = ", ".join(g.label for g in binding.gestures)
        return _("{} gestures: {}").format(len(binding.gestures), nomes)
    return _describe_action(binding.press)


def _describe_action(binding) -> str:
    from logitune.actions.backends.keys import format_shortcut
    from logitune.actions.registry import UnknownAction, default_registry

    try:
        rotulo = default_registry().require(binding.action).label
    except UnknownAction:
        return _("Unknown action: {}").format(binding.action)
    valores = []
    for nome, valor in binding.params.items():
        if valor in (None, ""):
            continue
        # Um atalho gravado é "ctrl+shift+t"; no painel ele aparece como no
        # resto da interface.
        valores.append(format_shortcut(str(valor)) if nome == "keys" else str(valor))
    return f"{rotulo}: {', '.join(valores)}" if valores else rotulo


def _describe_wheel(raw) -> str:
    try:
        roda = WheelBinding.parse(raw)
    except BindingError:
        return _("Unknown action: {}").format(raw)
    if roda.stateful == "window.switch_apps":
        return _("Switch applications")
    if roda.stateful == "wheel.off":
        return _("off")
    if roda.is_empty or roda.stateful == "wheel.scroll":
        return _("Scroll sideways")
    return _("An action for each direction")


def describe_changes(default: Settings, profile: Settings) -> list[str]:
    """As diferenças do perfil para o padrão, uma por linha."""
    efetivo = profile.merged_with(default)
    linhas: list[str] = []

    def numero(rotulo: str, antes, depois) -> None:
        if depois is None or depois == antes:
            return
        if antes is None:
            linhas.append(_("{}: {}").format(rotulo, depois))
        else:
            linhas.append(_("{}: {} → {}").format(rotulo, antes, depois))

    numero(_("Pointer speed (DPI)"), default.dpi, efetivo.dpi)
    numero(_("SmartShift threshold"), default.smartshift, efetivo.smartshift)

    for rotulo, antes, depois in (
        (_("Wheel locked (ratchet)"), default.ratchet, efetivo.ratchet),
        (_("Invert wheel direction"), default.invert_scroll, efetivo.invert_scroll),
        (_("High-resolution scrolling"), default.hires_scroll, efetivo.hires_scroll),
        (_("Invert the thumb wheel"), default.invert_thumb, efetivo.invert_thumb),
        (_("Haptic feedback"), default.wheel_haptics, efetivo.wheel_haptics),
    ):
        if depois is not None and depois != antes:
            linhas.append(_("{}: {}").format(rotulo, _on_off(depois)))

    for chave in sorted(set(efetivo.bindings) | set(default.bindings)):
        depois = efetivo.bindings.get(chave)
        if depois == default.bindings.get(chave):
            continue
        linhas.append(
            _("{} → {}").format(_control_label(chave), _describe_button(depois))
        )

    for chave in sorted(set(efetivo.buttons) | set(default.buttons)):
        depois = efetivo.buttons.get(chave)
        if depois is None or depois == default.buttons.get(chave):
            continue
        linhas.append(_("{} → {}").format(_control_label(chave), _control_label(depois)))

    if efetivo.thumbwheel != default.thumbwheel:
        linhas.append(_("{}: {}").format(_("Thumb wheel"), _describe_wheel(efetivo.thumbwheel)))

    if len(linhas) > MAX_LINES:
        resto = len(linhas) - (MAX_LINES - 1)
        linhas = [*linhas[: MAX_LINES - 1], _("… and {} more").format(resto)]
    return linhas
