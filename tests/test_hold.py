# SPDX-License-Identifier: GPL-3.0-or-later
"""Segurar uma tecla enquanto o botão do mouse estiver em baixo.

O risco aqui não é a tecla não descer, é ela não subir: um Alt preso deixa a
sessão inteira com Alt pressionado. Por isso os testes insistem em todo
caminho pelo qual um botão pode deixar de estar em baixo.
"""

from __future__ import annotations

import pytest

from logitune.actions.registry import ResolvedAction
from logitune.actions.spec import ActionSpec, Category

evdev = pytest.importorskip("evdev")
from logitune.actions.backends import keys  # noqa: E402


class _TecladoFalso:
    def __init__(self) -> None:
        self.eventos: list[tuple[str, int]] = []

    def press(self, code: int) -> None:
        self.eventos.append(("desce", code))

    def release(self, code: int) -> None:
        self.eventos.append(("sobe", code))


@pytest.fixture
def teclado(monkeypatch):
    falso = _TecladoFalso()
    monkeypatch.setattr(keys, "keyboard", lambda: falso)
    return falso


class TestSegurarNoTeclado:
    def test_segura_e_solta_uma_tecla(self, teclado):
        keys.hold("alt")
        assert teclado.eventos == [("desce", evdev.ecodes.KEY_LEFTALT)]
        keys.let_go("alt")
        assert teclado.eventos[-1] == ("sobe", evdev.ecodes.KEY_LEFTALT)

    def test_combinacao_sobe_na_ordem_inversa(self, teclado):
        keys.hold("ctrl+shift")
        keys.let_go("ctrl+shift")
        ctrl, shift = evdev.ecodes.KEY_LEFTCTRL, evdev.ecodes.KEY_LEFTSHIFT
        assert teclado.eventos == [
            ("desce", ctrl), ("desce", shift), ("sobe", shift), ("sobe", ctrl),
        ]


class TestGravarAtalho:
    """A interface grava a tecla física e precisa devolver texto que o parser lê."""

    @pytest.mark.parametrize(
        "codigos, texto",
        [
            (["KEY_LEFTALT"], "alt"),
            (["KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_T"], "ctrl+shift+t"),
            (["KEY_1"], "1"),
            (["KEY_F5"], "f5"),
            (["KEY_RIGHTALT", "KEY_Q"], "altgr+q"),
            (["KEY_LEFTMETA"], "super"),
        ],
    )
    def test_ida_e_volta(self, codigos, texto):
        codes = [getattr(evdev.ecodes, c) for c in codigos]
        assert keys.shortcut_text(codes) == texto
        atalho = keys.parse_shortcut(texto)
        assert [*atalho.modifiers, atalho.key] == codes

    def test_sabe_quem_e_modificador(self):
        assert keys.is_modifier(evdev.ecodes.KEY_LEFTALT)
        assert not keys.is_modifier(evdev.ecodes.KEY_A)


# -- no daemon ----------------------------------------------------------------


class _MouseSemRecursos:
    name = "Mouse falso"

    def __getattr__(self, _nome):
        return None


@pytest.fixture
def daemon():
    from logitune.config import Config
    from logitune.daemon.service import Daemon

    return Daemon(Config(), _MouseSemRecursos())


def _acao(registro: list[str], segura: bool = True) -> ResolvedAction:
    spec = ActionSpec(
        id="teste.segurar",
        label="Segurar",
        category=Category.PERSONALIZADO,
        run=lambda _c: registro.append("desce"),
        release=(lambda _c: registro.append("sobe")) if segura else None,
    )
    return ResolvedAction(spec=spec)


class TestDaemonSegura:
    def test_segura_ate_o_botao_subir(self, daemon):
        registro: list[str] = []
        daemon._fire(0x0052, _acao(registro))
        assert registro == ["desce"]
        daemon._release(0x0052)
        assert registro == ["desce", "sobe"]

    def test_soltar_outro_botao_nao_solta(self, daemon):
        registro: list[str] = []
        daemon._fire(0x0052, _acao(registro))
        daemon._release(0x0053)
        assert registro == ["desce"]

    def test_gesto_ou_roda_vira_toque(self, daemon):
        """Sem botão para esperar, segurar para sempre seria uma tecla presa."""
        registro: list[str] = []
        daemon._run(_acao(registro))
        assert registro == ["desce", "sobe"]
        assert daemon._held == {}

    def test_trocar_de_perfil_solta(self, daemon):
        from logitune.config import Settings

        registro: list[str] = []
        daemon._fire(0x0052, _acao(registro))
        daemon._setup_actions(Settings())
        assert registro == ["desce", "sobe"]

    def test_sair_solta(self, daemon):
        registro: list[str] = []
        daemon._fire(0x0052, _acao(registro))
        daemon.restore()
        assert registro == ["desce", "sobe"]

    def test_acao_comum_nao_fica_segura(self, daemon):
        registro: list[str] = []
        daemon._fire(0x0052, _acao(registro, segura=False))
        assert daemon._held == {}


class TestCapturaDeTeclas:
    """O que a gravação na interface devolve para cada sequência de teclas."""

    @pytest.fixture
    def captura(self):
        return keys.ShortcutCapture()

    def test_tecla_comum_termina_na_hora(self, captura):
        assert captura.press(evdev.ecodes.KEY_1) == "1"

    def test_modificadores_mais_tecla(self, captura):
        assert captura.press(evdev.ecodes.KEY_LEFTCTRL) is None
        assert captura.press(evdev.ecodes.KEY_LEFTSHIFT) is None
        assert captura.held == "ctrl+shift"
        assert captura.press(evdev.ecodes.KEY_T) == "ctrl+shift+t"

    def test_alt_sozinho_termina_ao_soltar(self, captura):
        """O caso do jogo: apertar e soltar Alt grava Alt."""
        assert captura.press(evdev.ecodes.KEY_LEFTALT) is None
        assert captura.release(evdev.ecodes.KEY_LEFTALT) == "alt"

    def test_esc_sozinho_cancela(self, captura):
        assert captura.press(evdev.ecodes.KEY_ESC) is keys.CANCELLED

    def test_esc_com_modificador_e_tecla(self, captura):
        captura.press(evdev.ecodes.KEY_LEFTCTRL)
        assert captura.press(evdev.ecodes.KEY_ESC) == "ctrl+esc"

    def test_repeticao_do_modificador_nao_duplica(self, captura):
        """Segurar uma tecla gera vários "apertou" seguidos."""
        for _ in range(3):
            captura.press(evdev.ecodes.KEY_LEFTSHIFT)
        assert captura.release(evdev.ecodes.KEY_LEFTSHIFT) == "shift"

    @pytest.mark.parametrize(
        "texto, mostrado",
        [("ctrl+shift+t", "Ctrl + Shift + T"), ("alt", "Alt"), ("f5", "F5"), ("", "")],
    )
    def test_como_se_mostra(self, texto, mostrado):
        assert keys.format_shortcut(texto) == mostrado
