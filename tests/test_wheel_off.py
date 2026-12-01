# SPDX-License-Identifier: GPL-3.0-or-later
"""Desligar a roda do polegar, e um perfil conseguir voltar à rolagem.

O firmware não tem "desligar" — a 0x2150 só desvia e inverte —, então a roda
desligada é desviada para o daemon e o giro é ignorado.

O segundo problema veio junto: num perfil, não ter valor para a roda quer
dizer "como o global". Escolher "rolagem lateral" num perfil gravava
justamente esse vazio, e um jogo herdava o alternador de aplicativos do
global sem ter como fugir dele.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from logitune.actions.binding import WHEEL_OFF, WHEEL_SCROLL, WheelBinding
from logitune.config import Settings
from logitune.hidpp.notifications import ThumbWheelEvent, ThumbWheelStatus


class TestValores:
    def test_desligada_desvia(self):
        assert WheelBinding.parse(WHEEL_OFF).diverts

    def test_rolagem_explicita_nao_desvia(self):
        assert not WheelBinding.parse(WHEEL_SCROLL).diverts

    def test_vazia_nao_desvia(self):
        assert not WheelBinding.parse(None).diverts

    @pytest.mark.parametrize("valor", [WHEEL_OFF, WHEEL_SCROLL])
    def test_ida_e_volta_pelo_json(self, valor):
        assert WheelBinding.parse(valor).to_json() == valor


class TestPerfilSobrepoeOGlobal:
    padrao = Settings(thumbwheel="window.switch_apps")

    def test_perfil_sem_valor_herda(self):
        assert Settings().merged_with(self.padrao).wheel_binding().stateful == (
            "window.switch_apps"
        )

    def test_perfil_desliga(self):
        efetivo = Settings(thumbwheel=WHEEL_OFF).merged_with(self.padrao)
        assert efetivo.wheel_binding().stateful == WHEEL_OFF

    def test_perfil_volta_a_rolar(self):
        efetivo = Settings(thumbwheel=WHEEL_SCROLL).merged_with(self.padrao)
        assert not efetivo.wheel_binding().diverts


# -- no daemon ----------------------------------------------------------------


class _Roda:
    def __init__(self) -> None:
        self.desvios: list[bool] = []

    def set_state(self, diverted=None, **_kw):
        self.desvios.append(diverted)

    def get_info(self):
        return SimpleNamespace(native_resolution=20, diverted_resolution=120)


class _Mouse:
    name = "Mouse falso"

    def __init__(self) -> None:
        self.thumbwheel = _Roda()

    def __getattr__(self, _nome):
        return None


@pytest.fixture
def daemon():
    from logitune.config import Config
    from logitune.daemon.service import Daemon

    return Daemon(Config(), _Mouse())


class TestDaemon:
    def test_desligada_e_desviada(self, daemon):
        daemon._setup_wheel(Settings(thumbwheel=WHEEL_OFF))
        assert daemon.device.thumbwheel.desvios == [True]

    def test_rolagem_explicita_devolve_a_roda(self, daemon):
        daemon._setup_wheel(Settings(thumbwheel=WHEEL_OFF))
        daemon._setup_wheel(Settings(thumbwheel=WHEEL_SCROLL))
        assert daemon.device.thumbwheel.desvios == [True, False]

    def test_giro_na_roda_desligada_nao_faz_nada(self, daemon):
        daemon._setup_wheel(Settings(thumbwheel=WHEEL_OFF))
        disparos = []
        daemon._run = lambda *a, **k: disparos.append(a)
        daemon._switcher.step = lambda *a: disparos.append(a)
        for _ in range(5):
            daemon._handle_wheel(ThumbWheelEvent(delta=12, status=ThumbWheelStatus.ACTIVE))
        assert disparos == []


def test_resumo_do_perfil():
    from logitune.daemon.summary import describe_changes

    linhas = describe_changes(Settings(thumbwheel="window.switch_apps"), Settings(thumbwheel=WHEEL_OFF))
    assert linhas == ["Thumb wheel: off"]


# -- no editor ----------------------------------------------------------------

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw

    Adw.init()
    _tem_gtk = True
except (ImportError, ValueError):  # pragma: no cover - depende do ambiente
    _tem_gtk = False


class _Combo:
    def __init__(self, indice: int) -> None:
        self._indice = indice

    def get_selected(self) -> int:
        return self._indice


@pytest.mark.skipif(not _tem_gtk, reason="precisa do PyGObject com GTK4 e libadwaita")
class TestEditor:
    def _editor(self, perfil=None, inicial=None):
        from logitune.ui.wheel_dialog import WheelDialog

        gravado = [inicial]
        dialogo = WheelDialog(
            lambda: gravado[0], lambda v: gravado.__setitem__(0, v), profile=perfil
        )
        return dialogo, gravado

    def _escolher(self, dialogo, modo: str) -> None:
        dialogo._on_mode_changed(_Combo(dialogo._modos.index(modo)), None)

    def test_desligar_no_global(self):
        dialogo, gravado = self._editor()
        self._escolher(dialogo, "off")
        assert gravado[0] == WHEEL_OFF
        assert dialogo._modo(dialogo._binding()) == "off"

    def test_perfil_sem_valor_segue_o_global(self):
        dialogo, _gravado = self._editor(perfil="Diablo")
        assert dialogo._modo(dialogo._binding()) == "global"

    def test_rolagem_no_perfil_grava_valor_proprio(self):
        """Sem valor próprio, o perfil voltaria a herdar o alternador."""
        dialogo, gravado = self._editor(perfil="Diablo", inicial="window.switch_apps")
        self._escolher(dialogo, "scroll")
        assert gravado[0] == WHEEL_SCROLL

    def test_rolagem_no_global_continua_sem_valor(self):
        dialogo, gravado = self._editor(inicial="window.switch_apps")
        self._escolher(dialogo, "scroll")
        assert gravado[0] is None

    def test_voltar_a_seguir_o_global(self):
        dialogo, gravado = self._editor(perfil="Diablo", inicial=WHEEL_OFF)
        self._escolher(dialogo, "global")
        assert gravado[0] is None

    def test_global_nao_oferece_seguir_a_si_mesmo(self):
        dialogo, _gravado = self._editor()
        assert "global" not in dialogo._modos
