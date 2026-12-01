# SPDX-License-Identifier: GPL-3.0-or-later
"""O resumo do que um perfil muda, para o tooltip do painel.

A suíte roda no inglês do código (conftest.py), então os textos esperados são
os originais.
"""

from __future__ import annotations

from logitune.config import Settings
from logitune.daemon.summary import MAX_LINES, describe_changes


def test_perfil_vazio_nao_muda_nada():
    assert describe_changes(Settings(dpi=1600), Settings()) == []


def test_valor_igual_ao_padrao_nao_conta():
    assert describe_changes(Settings(dpi=1600), Settings(dpi=1600)) == []


def test_numero_mostra_antes_e_depois():
    assert describe_changes(Settings(dpi=3200), Settings(dpi=1600)) == [
        "Pointer speed (DPI): 3200 → 1600"
    ]


def test_sem_valor_no_padrao_mostra_so_o_novo():
    assert describe_changes(Settings(), Settings(smartshift=10)) == [
        "SmartShift threshold: 10"
    ]


def test_liga_desliga():
    assert describe_changes(Settings(ratchet=True), Settings(ratchet=False)) == [
        "Wheel locked (ratchet): off"
    ]


def test_botao_com_tecla_mostra_o_atalho_como_na_interface():
    perfil = Settings(bindings={"0x0053": {"action": "key.shortcut", "keys": "ctrl+h"}})
    assert describe_changes(Settings(), perfil) == [
        "Back → Keyboard shortcut: Ctrl + H"
    ]


def test_segurar_tecla():
    perfil = Settings(bindings={"0x0052": {"action": "key.hold", "keys": "alt"}})
    assert describe_changes(Settings(), perfil) == ["Middle button → Hold a key: Alt"]


def test_botao_igual_ao_padrao_nao_conta():
    vinculo = {"0x0053": "browser.back"}
    assert describe_changes(Settings(bindings=vinculo), Settings(bindings=vinculo)) == []


def test_gestos():
    perfil = Settings(bindings={"0x00C3": {"tap": "media.play_pause", "hold": "media.next"}})
    (linha,) = describe_changes(Settings(), perfil)
    assert linha.startswith("Gesture button → 2 gestures: ")


def test_acao_desconhecida_nao_estoura():
    perfil = Settings(bindings={"0x0053": "nao.existe"})
    assert describe_changes(Settings(), perfil) == ["Back → Unknown action: nao.existe"]


def test_roda_do_polegar():
    perfil = Settings(thumbwheel="window.switch_apps")
    assert describe_changes(Settings(), perfil) == ["Thumb wheel: Switch applications"]


def test_muitas_mudancas_viram_um_resumo():
    vinculos = {f"0x{0x0100 + i:04X}": "browser.back" for i in range(MAX_LINES + 3)}
    linhas = describe_changes(Settings(), Settings(bindings=vinculos))
    assert len(linhas) == MAX_LINES
    assert linhas[-1] == "… and 4 more"
