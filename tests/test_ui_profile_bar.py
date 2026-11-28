# SPDX-License-Identifier: GPL-3.0-or-later
"""A barra de abas de perfil, com widgets de verdade.

O botão de remover perfil só existia quando a barra era montada com um perfil
já escolhido. Trocar de aba não remonta a barra, então quem abria a janela no
Global e clicava num perfil ficava sem como removê-lo. Um teste pela árvore
sintática não pega isso; é preciso clicar na aba.
"""

from __future__ import annotations

from types import MethodType, SimpleNamespace

import pytest

from logitune.config import Config, Match, Profile, Settings

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gtk

    _TEM_TELA = Gtk.init_check()
except (ImportError, ValueError):  # pragma: no cover - depende do sistema
    _TEM_TELA = False

pytestmark = pytest.mark.skipif(not _TEM_TELA, reason="precisa do GTK 4 e de uma tela")


@pytest.fixture
def janela_vazia():
    """Só o que a barra de perfis toca, antes de a página ser montada."""
    from logitune.ui.window import LogituneWindow

    config = Config(
        profiles=[Profile(name="Jogo", match=Match(wm_class=["vdiablo"]), settings=Settings())]
    )
    falsa = SimpleNamespace(
        _profile_bar=Gtk.Box(),
        _store=SimpleNamespace(load=lambda: config),
        _profile_index=None,
        _refresh_group_scopes=lambda: None,
        _refresh_setting_rows=lambda: None,
        _refresh_all_button_rows=lambda: None,
        _add_profile=lambda: None,
        _remove_profile=lambda: None,
        _pending_profile=None,
        _remove_button=None,
        avisos=[],
    )
    falsa._toast = falsa.avisos.append
    for metodo in ("_on_profile_toggled", "_rebuild_profile_bar", "show_profile"):
        setattr(falsa, metodo, MethodType(getattr(LogituneWindow, metodo), falsa))
    return falsa


@pytest.fixture
def janela(janela_vazia):
    janela_vazia._rebuild_profile_bar()
    return janela_vazia


def _abas(janela) -> list:
    scroller = janela._profile_bar.get_first_child()
    caixa = scroller.get_child()
    if not isinstance(caixa, Gtk.Box):  # o ScrolledWindow embrulha num Viewport
        caixa = caixa.get_child()
    abas = []
    filho = caixa.get_first_child()
    while filho is not None:
        abas.append(filho)
        filho = filho.get_next_sibling()
    return abas


def test_no_global_nao_ha_o_que_remover(janela):
    assert janela._remove_button.get_visible() is False


def test_abrir_um_perfil_a_partir_do_global_mostra_o_remover(janela):
    _global, jogo = _abas(janela)
    jogo.set_active(True)
    assert janela._profile_index == 0
    assert janela._remove_button.get_visible() is True


def test_voltar_ao_global_esconde_o_remover(janela):
    global_, jogo = _abas(janela)
    jogo.set_active(True)
    global_.set_active(True)
    assert janela._remove_button.get_visible() is False


class TestAbrirNoPerfil:
    """O clique no indicador do GNOME Shell chega como --profile NOME."""

    def test_abre_a_aba_do_perfil(self, janela):
        janela.show_profile("Jogo")
        assert janela._profile_index == 0
        assert janela._remove_button.get_visible() is True

    def test_nome_desconhecido_avisa_e_fica_onde_esta(self, janela):
        janela.show_profile("Não existe")
        assert janela._profile_index is None
        assert len(janela.avisos) == 1

    def test_pedido_antes_da_pagina_fica_guardado(self, janela_vazia):
        janela_vazia.show_profile("Jogo")
        assert janela_vazia._profile_index is None
        assert janela_vazia._pending_profile == "Jogo"
